"""Fetch, verify, and stage the pinned Pandoc bundle for the desktop app.

Downloads the pinned Windows archive, checks its SHA-256 against
``pandoc_runtime.PANDOC_SHA256``, extracts ``pandoc.exe`` and the license files
into ``desktop/src-tauri/resources/pandoc/``, and records ``version.json``.
The service resolves that bundled copy before ``PATH``.

Usage:
    python scripts/provision_pandoc.py            # download (cached) and stage
    python scripts/provision_pandoc.py --check    # verify the staged bundle
    python scripts/provision_pandoc.py --force    # re-stage from the cache
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pandoc_runtime import (  # noqa: E402
    PANDOC_ARCHIVE,
    PANDOC_SHA256,
    PANDOC_URL,
    PANDOC_VERSION,
    parse_pandoc_version,
)

DEFAULT_DEST = ROOT / "desktop" / "src-tauri" / "resources" / "pandoc"
DEFAULT_CACHE_DIR = ROOT / "build" / "cache"
EXECUTABLE_NAME = "pandoc.exe"
BUNDLED_FILES = ("pandoc.exe", "COPYRIGHT.txt", "COPYING.rtf")
VERSION_FILE = "version.json"
_CHUNK_SIZE = 1024 * 1024


def sha256_file(path: Path) -> str:
    """Return the lowercase SHA-256 hex digest of ``path``."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_archive(path: Path, expected: str | None = None) -> str:
    """Verify the archive hash and return it, raising ``ValueError`` on mismatch."""
    expected = PANDOC_SHA256 if expected is None else expected
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"SHA-256 mismatch for {path.name}: expected {expected}, got {actual}."
        )
    return actual


def download_archive(
    url: str = PANDOC_URL,
    destination: Path | None = None,
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,
    expected_sha256: str | None = None,
) -> Path:
    """Download the archive to ``destination`` and verify its hash."""
    expected_sha256 = PANDOC_SHA256 if expected_sha256 is None else expected_sha256
    target = destination or DEFAULT_CACHE_DIR / PANDOC_ARCHIVE
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    try:
        with opener(url) as response, open(partial, "wb") as handle:
            while True:
                chunk = response.read(_CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
                handle.write(chunk)
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    actual = digest.hexdigest()
    if actual != expected_sha256:
        partial.unlink(missing_ok=True)
        raise ValueError(
            f"SHA-256 mismatch for {url}: expected {expected_sha256}, got {actual}."
        )
    os.replace(partial, target)
    return target


def extract_bundle(archive: Path, destination: Path) -> list[str]:
    """Extract the executable and license files into ``destination``."""
    extracted: list[str] = []
    with zipfile.ZipFile(archive) as bundle:
        entries: dict[str, zipfile.ZipInfo] = {}
        for info in bundle.infolist():
            if info.is_dir():
                continue
            name = Path(info.filename).name
            if name in BUNDLED_FILES and name not in entries:
                entries[name] = info
        missing = [name for name in BUNDLED_FILES if name not in entries]
        if missing:
            raise ValueError(
                f"{archive.name} is missing expected files: {', '.join(missing)}"
            )
        destination.mkdir(parents=True, exist_ok=True)
        for name in BUNDLED_FILES:
            target = destination / name
            with bundle.open(entries[name]) as source, open(target, "wb") as sink:
                shutil.copyfileobj(source, sink, _CHUNK_SIZE)
            extracted.append(name)
    return extracted


def stage_pandoc(
    archive: Path,
    destination: Path = DEFAULT_DEST,
    *,
    expected_sha256: str | None = None,
    clock: Callable[[], str] | None = None,
) -> dict[str, Any]:
    """Verify ``archive`` and replace ``destination`` with the extracted bundle."""
    digest = verify_archive(archive, expected_sha256)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(
        tempfile.mkdtemp(prefix=".pandoc-staging-", dir=destination.parent)
    )
    try:
        files = extract_bundle(archive, staging)
        metadata: dict[str, Any] = {
            "name": "pandoc",
            "version": PANDOC_VERSION,
            "archive": PANDOC_ARCHIVE,
            "sha256": digest,
            "url": PANDOC_URL,
            "files": files,
            "provisioned_at": (clock or _utc_now)(),
        }
        (staging / VERSION_FILE).write_text(
            json.dumps(metadata, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        backup: Path | None = None
        if destination.exists():
            backup = destination.with_name(destination.name + ".old")
            if backup.exists():
                shutil.rmtree(backup)
            os.replace(destination, backup)
        os.replace(staging, destination)
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
        return metadata
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def check_installed(
    destination: Path = DEFAULT_DEST,
    *,
    run: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
) -> list[str]:
    """Return problems with a staged bundle; an empty list means it is valid."""
    destination = Path(destination)
    problems: list[str] = []
    for name in (*BUNDLED_FILES, VERSION_FILE):
        if not (destination / name).is_file():
            problems.append(f"missing {name}")
    version_path = destination / VERSION_FILE
    if version_path.is_file():
        try:
            metadata = json.loads(version_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            problems.append(f"unreadable {VERSION_FILE}: {exc}")
            metadata = {}
        if metadata:
            if metadata.get("version") != PANDOC_VERSION:
                problems.append(
                    f"version.json records {metadata.get('version')!r}, "
                    f"expected {PANDOC_VERSION!r}"
                )
            if metadata.get("sha256") != PANDOC_SHA256:
                problems.append("version.json SHA-256 does not match the pin")
    executable = destination / EXECUTABLE_NAME
    if executable.is_file():
        runner = run or _run_version
        try:
            result = runner([str(executable), "--version"])
        except Exception as exc:
            problems.append(f"pandoc.exe could not be executed: {exc}")
        else:
            reported = parse_pandoc_version(result.stdout or "")
            if result.returncode != 0:
                problems.append(
                    f"pandoc.exe --version failed with exit {result.returncode}"
                )
            elif reported != PANDOC_VERSION:
                problems.append(
                    f"pandoc.exe reports {reported!r}, expected {PANDOC_VERSION!r}"
                )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dest",
        type=Path,
        default=DEFAULT_DEST,
        help="staged bundle directory (default: desktop/src-tauri/resources/pandoc)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help="directory for the downloaded archive",
    )
    parser.add_argument(
        "--zip",
        type=Path,
        default=None,
        help="use a local archive instead of downloading",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="re-stage even when the destination already looks valid",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="only verify the staged bundle and exit",
    )
    args = parser.parse_args(argv)

    if args.check:
        problems = check_installed(args.dest)
        if problems:
            for problem in problems:
                print(f"pandoc bundle check failed: {problem}", file=sys.stderr)
            return 1
        print(
            f"pandoc {PANDOC_VERSION} staged and verified at {args.dest}"
        )
        return 0

    if not args.force and not args.zip and not check_installed(args.dest):
        print(f"pandoc {PANDOC_VERSION} already staged at {args.dest}")
        return 0

    if args.zip is not None:
        archive = args.zip
        if not archive.is_file():
            print(f"archive not found: {archive}", file=sys.stderr)
            return 1
    else:
        archive = args.cache_dir / PANDOC_ARCHIVE
        if archive.is_file() and sha256_file(archive) == PANDOC_SHA256:
            print(f"using cached archive {archive}")
        else:
            print(f"downloading {PANDOC_URL}")
            try:
                archive = download_archive(PANDOC_URL, archive)
            except Exception as exc:
                print(f"download failed: {exc}", file=sys.stderr)
                return 1

    try:
        metadata = stage_pandoc(archive, args.dest)
    except Exception as exc:
        print(f"staging failed: {exc}", file=sys.stderr)
        return 1
    print(
        f"staged pandoc {metadata['version']} ({metadata['sha256'][:12]}...) "
        f"at {args.dest}"
    )
    problems = check_installed(args.dest)
    if problems:
        for problem in problems:
            print(f"post-stage check failed: {problem}", file=sys.stderr)
        return 1
    return 0


def _run_version(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )


def _utc_now() -> str:
    return (
        datetime.now(UTC)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


if __name__ == "__main__":
    raise SystemExit(main())
