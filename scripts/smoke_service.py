"""Smoke-test a built WNDownloader service executable.

Launches the executable from a throwaway working directory with a throwaway
data/log root and a random API token, waits for the one-line JSON handshake on
stdout, calls ``/api/health`` and an authenticated route, requests a graceful
shutdown, and verifies the process exits cleanly. Exits non-zero on any failure
or when startup exceeds the limit (10 seconds by default on the dev machine).
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

# Environment variables that would let the executable accidentally fall back to
# the developer Python instead of its bundled runtime.
_SCRUBBED_ENV = (
    "PYTHONPATH",
    "PYTHONHOME",
    "VIRTUAL_ENV",
    "WNDOWNLOADER_DEV",
    "WNDOWNLOADER_SERVICE_PORT",
    "WNDOWNLOADER_SERVICE_HOST",
)


def expected_version() -> str | None:
    """Return the repository service version when importable, else ``None``."""
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from service.wndownloader_service import __version__

        return __version__
    except Exception:
        return None


def directory_size(path: Path) -> tuple[int, int]:
    """Return ``(bytes, files)`` for a file or a directory tree."""
    if path.is_file():
        return path.stat().st_size, 1
    total = 0
    files = 0
    for item in path.rglob("*"):
        if item.is_file():
            total += item.stat().st_size
            files += 1
    return total, files


def parse_handshake(line: str) -> dict[str, Any]:
    """Validate one handshake line from the service stdout contract."""
    payload = json.loads(line)
    if not isinstance(payload, dict):
        raise ValueError("handshake is not a JSON object")
    if payload.get("event") != "ready":
        raise ValueError(f"unexpected handshake event: {payload.get('event')!r}")
    host = payload.get("host")
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError(f"handshake host is not loopback: {host!r}")
    port = payload.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or port <= 0:
        raise ValueError(f"handshake port is invalid: {port!r}")
    version = payload.get("version")
    if not isinstance(version, str) or not version.strip():
        raise ValueError("handshake version is missing")
    return payload


def _read_stdout(stream: Any, sink: queue.Queue[str]) -> None:
    try:
        for line in iter(stream.readline, ""):
            sink.put(line)
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def _read_stderr(stream: Any, lines: list[str]) -> None:
    try:
        for line in iter(stream.readline, ""):
            lines.append(line)
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def _http_json(
    url: str,
    *,
    token: str | None = None,
    method: str = "GET",
    timeout: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(url, method=method)
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            return response.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body) if body else {}
        except ValueError:
            parsed = {"raw": body[:500]}
        return exc.code, parsed


def run_smoke(
    exe: Path,
    *,
    startup_limit: float = 10.0,
    handshake_timeout: float = 30.0,
    expect_version: str | None = None,
) -> dict[str, Any]:
    """Run the full smoke sequence and return a JSON-ready result."""
    exe = exe.resolve()
    if not exe.is_file():
        raise FileNotFoundError(f"service executable not found: {exe}")

    token = secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="wndownloader-smoke-") as temp:
        root = Path(temp)
        data_dir = root / "data"
        log_dir = root / "logs"
        env = dict(os.environ)
        for name in _SCRUBBED_ENV:
            env.pop(name, None)
        # Prove the executable does not rely on a Python installation or the
        # developer virtual environment being on PATH.
        if os.name == "nt":
            system_root = os.environ.get("SystemRoot", r"C:\Windows")
            env["PATH"] = os.pathsep.join(
                [os.path.join(system_root, "System32"), system_root]
            )
        else:
            env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
        env["WNDOWNLOADER_DATA_DIR"] = str(data_dir)
        env["WNDOWNLOADER_LOG_DIR"] = str(log_dir)
        env["WNDOWNLOADER_API_TOKEN"] = token

        started = time.perf_counter()
        process = subprocess.Popen(
            [str(exe)],
            cwd=str(root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        stdout_queue: queue.Queue[str] = queue.Queue()
        stderr_lines: list[str] = []
        threading.Thread(
            target=_read_stdout, args=(process.stdout, stdout_queue), daemon=True
        ).start()
        threading.Thread(
            target=_read_stderr, args=(process.stderr, stderr_lines), daemon=True
        ).start()
        try:
            try:
                line = stdout_queue.get(timeout=handshake_timeout)
            except queue.Empty as exc:
                tail = "".join(stderr_lines)[-1200:]
                raise RuntimeError(
                    f"no handshake within {handshake_timeout:.0f}s; stderr: {tail}"
                ) from exc
            startup_seconds = time.perf_counter() - started
            handshake = parse_handshake(line.strip())

            base_url = f"http://{handshake['host']}:{handshake['port']}"
            status, health = _http_json(f"{base_url}/api/health")
            if status != 200 or health.get("status") != "ok":
                raise RuntimeError(f"/api/health returned {status}: {health}")
            if expect_version and health.get("version") != expect_version:
                raise RuntimeError(
                    f"/api/health version {health.get('version')!r} "
                    f"does not match expected {expect_version!r}"
                )

            status, paths = _http_json(f"{base_url}/api/system/paths", token=token)
            if status != 200:
                raise RuntimeError(
                    f"authenticated /api/system/paths returned {status}: {paths}"
                )
            if Path(str(paths.get("data_dir", ""))) != data_dir:
                raise RuntimeError(
                    "the service did not use the smoke data directory: "
                    f"{paths.get('data_dir')!r}"
                )

            status, _ = _http_json(f"{base_url}/api/system/paths")
            if status != 401:
                raise RuntimeError(
                    f"unauthenticated /api/system/paths returned {status}, expected 401"
                )

            status, _ = _http_json(
                f"{base_url}/api/system/shutdown", token=token, method="POST"
            )
            if status not in {200, 202}:
                raise RuntimeError(f"/api/system/shutdown returned {status}")
            try:
                exit_code = process.wait(timeout=15.0)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(
                    "the service did not exit after the shutdown request"
                ) from exc
            if exit_code != 0:
                tail = "".join(stderr_lines)[-1200:]
                raise RuntimeError(
                    f"the service exited with code {exit_code}; stderr: {tail}"
                )
        finally:
            if process.poll() is None:
                process.kill()
                try:
                    process.wait(timeout=5.0)
                except Exception:
                    pass

        exe_bytes, _ = directory_size(exe)
        artifact_bytes, artifact_files = directory_size(exe.parent)
        result: dict[str, Any] = {
            "exe": str(exe),
            "version": handshake["version"],
            "startup_seconds": round(startup_seconds, 3),
            "startup_limit_seconds": startup_limit,
            "exe_bytes": exe_bytes,
            "artifact_bytes": artifact_bytes,
            "artifact_files": artifact_files,
            "health_ok": True,
            "auth_checked": True,
            "shutdown_ok": True,
            "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        if startup_seconds > startup_limit:
            result["error"] = (
                f"startup {startup_seconds:.2f}s exceeded the "
                f"{startup_limit:.1f}s limit"
            )
        return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--startup-limit", type=float, default=10.0)
    parser.add_argument("--handshake-timeout", type=float, default=30.0)
    parser.add_argument("--expect-version", default=None)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args(argv)

    expect = args.expect_version or expected_version()
    try:
        result = run_smoke(
            args.exe,
            startup_limit=args.startup_limit,
            handshake_timeout=args.handshake_timeout,
            expect_version=expect,
        )
    except Exception as exc:
        print(f"smoke test failed: {exc}", file=sys.stderr)
        return 1

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    print(json.dumps(result, indent=2, sort_keys=True))
    if result.get("error"):
        print(f"smoke test failed: {result['error']}", file=sys.stderr)
        return 1
    size_mib = result["artifact_bytes"] / (1024 * 1024)
    print(
        f"smoke test passed: startup {result['startup_seconds']:.2f}s, "
        f"artifact {size_mib:.1f} MiB in {result['artifact_files']} files, "
        f"version {result['version']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
