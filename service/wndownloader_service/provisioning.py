"""Runtime provisioning: Pandoc and browser availability for the desktop app.

Pandoc 3.x is bundled and resolved before ``PATH``. Browser sources use an
installed Chrome or Edge through Playwright; when neither is available the
user can run the pinned Playwright Chromium install from the app and the
service verifies the installed revision against Playwright's own
``browsers.json``. Chromium is never bundled by default.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from browser_runtime import detect_browsers
from pandoc_runtime import (
    PANDOC_MAJOR,
    PANDOC_VERSION,
    parse_pandoc_version,
    resolve_pandoc_executable,
)
from service.wndownloader_service.db import utc_now

logger = logging.getLogger(__name__)

BROWSERS_PATH_ENV = "PLAYWRIGHT_BROWSERS_PATH"

INSTALL_IDLE = "idle"
INSTALL_INSTALLING = "installing"
INSTALL_SUCCEEDED = "succeeded"
INSTALL_FAILED = "failed"



def pandoc_status(
    *,
    env: Mapping[str, str] | None = None,
    exists: Callable[[str], bool] = os.path.isfile,
    which: Callable[[str], str | None] | None = None,
    bundle_root: Path | None = None,
    run: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Resolve Pandoc and report its version, source, or a clear error."""
    values = os.environ if env is None else env
    if which is None:
        import shutil

        which = shutil.which
    resolution = resolve_pandoc_executable(
        env=values, exists=exists, which=which, bundle_root=bundle_root
    )
    base: dict[str, Any] = {
        "path": resolution.path,
        "source": resolution.source,
        "expected_major": PANDOC_MAJOR,
        "bundled_version": PANDOC_VERSION,
    }
    if resolution.path is None:
        return {
            **base,
            "available": False,
            "version": None,
            "error": resolution.error,
        }

    runner = run or _run_version
    try:
        result = runner([resolution.path, "--version"])
    except Exception as exc:
        return {
            **base,
            "available": False,
            "version": None,
            "error": f"Pandoc could not be executed: {exc}",
        }
    if result.returncode != 0:
        detail = ((result.stderr or "") or (result.stdout or "")).strip()
        return {
            **base,
            "available": False,
            "version": None,
            "error": (
                f"Pandoc --version failed (exit {result.returncode})"
                f"{': ' + detail.splitlines()[-1] if detail else ''}."
            ),
        }
    version = parse_pandoc_version(result.stdout or "")
    if version is None:
        return {
            **base,
            "available": False,
            "version": None,
            "error": "Pandoc did not report a version.",
        }
    if not version.startswith(f"{PANDOC_MAJOR}."):
        return {
            **base,
            "available": False,
            "version": version,
            "error": (
                f"Pandoc {PANDOC_MAJOR}.x is required; found {version} at "
                f"{resolution.path}."
            ),
        }
    return {**base, "available": True, "version": version, "error": None}


def _run_version(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )


def expected_chromium_revision(browsers_json: Path | None = None) -> str | None:
    """Return the Chromium revision pinned by the installed Playwright."""
    path = browsers_json or _playwright_browsers_json()
    if path is None:
        return None
    try:
        import json

        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for entry in payload.get("browsers", []):
        if entry.get("name") == "chromium" and entry.get("revision"):
            return str(entry["revision"])
    return None


def _playwright_browsers_json() -> Path | None:
    try:
        import playwright
    except Exception:
        return None
    return (
        Path(playwright.__file__).resolve().parent
        / "driver"
        / "package"
        / "browsers.json"
    )


def playwright_browsers_dir(env: Mapping[str, str] | None = None) -> Path:
    """Return the directory Playwright installs browsers into."""
    values = os.environ if env is None else env
    override = _env_value(values, BROWSERS_PATH_ENV)
    if override is not None and override != "0":
        return Path(override)
    if sys.platform == "win32":
        local = _env_value(values, "LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path.home() / ".cache" / "ms-playwright"


def chromium_status(
    *,
    expected_revision: str | None = None,
    browsers_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
    listdir: Callable[[str], list[str]] = os.listdir,
    is_dir: Callable[[str], bool] = os.path.isdir,
) -> dict[str, Any]:
    """Report whether the pinned Chromium revision is installed."""
    revision = (
        expected_revision
        if expected_revision is not None
        else expected_chromium_revision()
    )
    directory = browsers_dir or playwright_browsers_dir(env)
    try:
        names = listdir(str(directory))
    except OSError:
        names = []
    revisions = sorted(
        (
            name[len("chromium-") :]
            for name in names
            if name.startswith("chromium-")
            and name[len("chromium-") :].isdigit()
        ),
        key=int,
    )
    expected_dir = directory / f"chromium-{revision}" if revision else None
    installed = bool(expected_dir is not None and is_dir(str(expected_dir)))
    installed_revision = revision if installed else (revisions[-1] if revisions else None)
    return {
        "installed": installed,
        "expected_revision": revision,
        "installed_revision": installed_revision,
        "path": str(expected_dir) if installed and expected_dir else None,
        "mismatch": bool(not installed and revisions),
        "browsers_dir": str(directory),
    }


def install_playwright_chromium(env: Mapping[str, str] | None = None) -> None:
    """Run the pinned Playwright Chromium install through its Node driver."""
    from playwright._impl._driver import compute_driver_executable, get_driver_env

    node, cli = compute_driver_executable()
    process_env = get_driver_env()
    if env is not None:
        for name in (BROWSERS_PATH_ENV,):
            value = _env_value(env, name)
            if value is not None:
                process_env[name] = value
    try:
        result = subprocess.run(
            [node, cli, "install", "chromium"],
            env=process_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(
            f"Could not start the Playwright Chromium installer: {exc}"
        ) from exc
    if result.returncode != 0:
        lines = ((result.stderr or "") or (result.stdout or "")).strip().splitlines()
        tail = lines[-1] if lines else "no output"
        raise RuntimeError(
            f"Playwright Chromium install failed (exit {result.returncode}): {tail}"
        )


class RuntimeProvisioner:
    """Diagnostics for Pandoc and browsers plus a managed Chromium install."""

    def __init__(
        self,
        *,
        env: Mapping[str, str] | None = None,
        pandoc_resolver: Callable[[], dict[str, Any]] | None = None,
        browser_detector: Callable[[], dict[str, Any]] | None = None,
        chromium_status_reader: Callable[[], dict[str, Any]] | None = None,
        chromium_installer: Callable[[], None] | None = None,
        clock: Callable[[], str] = utc_now,
    ) -> None:
        self._pandoc_resolver = pandoc_resolver or (
            lambda: pandoc_status(env=env)
        )
        self._browser_detector = browser_detector or (
            lambda: detect_browsers(env=env)
        )
        self._chromium_status_reader = chromium_status_reader or (
            lambda: chromium_status(env=env)
        )
        self._chromium_installer = chromium_installer or (
            lambda: install_playwright_chromium(env)
        )
        self._clock = clock
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._install: dict[str, Any] = {
            "state": INSTALL_IDLE,
            "message": None,
            "started_at": None,
            "finished_at": None,
            "expected_revision": None,
            "installed_revision": None,
            "error": None,
        }

    def pandoc(self) -> dict[str, Any]:
        """Return the current Pandoc status."""
        return self._pandoc_resolver()

    def diagnostics(self) -> dict[str, Any]:
        """Return the full runtime snapshot for settings and first-run UI."""
        pandoc = self._pandoc_resolver()
        browsers = self._browser_detector()
        chromium = self._chromium_status_reader()
        with self._lock:
            install = dict(self._install)
        if install["expected_revision"] is None:
            install["expected_revision"] = chromium.get("expected_revision")
        browser_ready = bool(browsers["channels"]) or bool(chromium["installed"])
        browser = {
            **browsers,
            "chromium": {**chromium, "install": install},
            "ready": browser_ready,
            "needs_chromium": not browser_ready,
        }
        return {
            "pandoc": pandoc,
            "browser": browser,
            "epub_available": bool(pandoc.get("available")),
        }

    def start_chromium_install(self) -> dict[str, Any]:
        """Start the pinned Chromium download in the background.

        Calling this while an install is running returns the current state
        instead of starting a second download.
        """
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return dict(self._install)
            chromium = self._chromium_status_reader()
            expected = chromium.get("expected_revision")
            self._install = {
                "state": INSTALL_INSTALLING,
                "message": (
                    f"Installing Playwright Chromium revision {expected}..."
                    if expected
                    else "Installing Playwright Chromium..."
                ),
                "started_at": self._clock(),
                "finished_at": None,
                "expected_revision": expected,
                "installed_revision": None,
                "error": None,
            }
            thread = threading.Thread(
                target=self._run_install,
                name="wndownloader-chromium-install",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return dict(self._install)

    def wait_for_install(self, timeout: float = 10.0) -> dict[str, Any]:
        """Wait for a running install thread (used by tests and shutdown)."""
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        with self._lock:
            return dict(self._install)

    def _run_install(self) -> None:
        error: str | None = None
        try:
            self._chromium_installer()
        except Exception as exc:
            error = str(exc) or type(exc).__name__
        status = self._chromium_status_reader()
        expected = status.get("expected_revision")
        installed_revision = status.get("installed_revision")
        with self._lock:
            self._install["finished_at"] = self._clock()
            self._install["installed_revision"] = installed_revision
            if error is not None:
                self._install["state"] = INSTALL_FAILED
                self._install["error"] = error
                self._install["message"] = f"Chromium install failed: {error}"
            elif status.get("installed"):
                self._install["state"] = INSTALL_SUCCEEDED
                self._install["error"] = None
                self._install["message"] = (
                    f"Chromium revision {expected} installed and verified."
                )
            else:
                if status.get("mismatch"):
                    message = (
                        f"Installed Chromium revision {installed_revision} does "
                        f"not match the revision Playwright expects ({expected})."
                    )
                else:
                    message = (
                        f"Chromium revision {expected} was not found after the "
                        "install finished."
                    )
                self._install["state"] = INSTALL_FAILED
                self._install["error"] = message
                self._install["message"] = message


def _env_value(values: Mapping[str, str], name: str) -> str | None:
    raw: str | None
    if name in values:
        raw = values[name]
    else:
        lowered = name.casefold()
        raw = next(
            (value for key, value in values.items() if key.casefold() == lowered),
            None,
        )
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped or None
