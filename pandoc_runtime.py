"""Resolve the Pandoc executable for the CLI and the desktop service.

Pandoc 3.x is the only v2.0.0 EPUB engine. Resolution is deterministic and
offline: an explicit override wins, then the copy bundled under
``resources/pandoc/`` (source tree or packaged resource directory), then
``PATH``, then the usual Windows install locations. Nothing is downloaded at
runtime; ``scripts/provision_pandoc.py`` fetches and verifies the pinned
archive.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

#: Pinned Pandoc release bundled with the desktop app.
PANDOC_VERSION = "3.8.3"
#: SHA-256 of the official ``pandoc-<version>-windows-x86_64.zip`` archive.
PANDOC_SHA256 = "a77c14078a5c4c6e396d5f5c03f4849eff4a858414bb9e69560bb35528cbf57a"
PANDOC_ARCHIVE = f"pandoc-{PANDOC_VERSION}-windows-x86_64.zip"
PANDOC_URL = (
    f"https://github.com/jgm/pandoc/releases/download/"
    f"{PANDOC_VERSION}/{PANDOC_ARCHIVE}"
)
PANDOC_MAJOR = 3

PANDOC_EXE_ENV = "WNDOWNLOADER_PANDOC_EXE"
PANDOC_DIR_ENV = "WNDOWNLOADER_PANDOC_DIR"
PYPANDOC_PANDOC_ENV = "PYPANDOC_PANDOC"

_VERSION_LINE = re.compile(r"^pandoc(?:\.exe)?\s+(\d+\.\d+(?:\.\d+)?)", re.IGNORECASE)


class PandocUnavailableError(RuntimeError):
    """Raised when no usable Pandoc executable can be resolved."""


@dataclass(frozen=True, slots=True)
class PandocResolution:
    """Where the Pandoc executable came from, or why none was found."""

    path: str | None
    source: str | None
    error: str | None = None


def pandoc_executable_name() -> str:
    """Return the platform executable name."""
    return "pandoc.exe" if os.name == "nt" else "pandoc"


def parse_pandoc_version(output: str) -> str | None:
    """Extract the version from ``pandoc --version`` output."""
    for line in (output or "").splitlines():
        match = _VERSION_LINE.match(line.strip())
        if match:
            return match.group(1)
    return None


def bundled_pandoc_dirs(
    env: Mapping[str, str] | None = None,
    bundle_root: Path | None = None,
) -> list[Path]:
    """Return bundled Pandoc directories in resolution order.

    The packaged sidecar lives at ``resources/service/wndownloader-service.exe``,
    so its bundled Pandoc is a sibling directory at ``resources/pandoc``. In a
    source checkout the staged copy is
    ``desktop/src-tauri/resources/pandoc``.
    """
    root = Path(bundle_root) if bundle_root is not None else _source_root()
    directories: list[Path] = []
    if getattr(sys, "frozen", False):
        directories.append(Path(sys.executable).resolve().parent.parent / "pandoc")
    directories.append(root / "desktop" / "src-tauri" / "resources" / "pandoc")
    directories.append(root / "resources" / "pandoc")
    return directories


def resolve_pandoc_executable(
    *,
    env: Mapping[str, str] | None = None,
    exists: Callable[[str], bool] = os.path.isfile,
    which: Callable[[str], str | None] = shutil.which,
    bundle_root: Path | None = None,
) -> PandocResolution:
    """Locate Pandoc without running it.

    Precedence: ``WNDOWNLOADER_PANDOC_EXE``, ``WNDOWNLOADER_PANDOC_DIR``,
    bundled directories, ``PATH``, ``PYPANDOC_PANDOC``, then common Windows
    install locations.
    """
    values = os.environ if env is None else env
    exe_name = pandoc_executable_name()

    explicit_exe = _env_value(values, PANDOC_EXE_ENV)
    if explicit_exe is not None:
        if exists(explicit_exe):
            return PandocResolution(path=explicit_exe, source="explicit")
        return PandocResolution(
            path=None,
            source="explicit",
            error=f"{PANDOC_EXE_ENV} points at a missing file: {explicit_exe}",
        )

    explicit_dir = _env_value(values, PANDOC_DIR_ENV)
    if explicit_dir is not None:
        candidate = os.path.join(explicit_dir, exe_name)
        if exists(candidate):
            return PandocResolution(path=candidate, source="bundled")
        return PandocResolution(
            path=None,
            source="bundled",
            error=f"{PANDOC_DIR_ENV} does not contain {exe_name}: {explicit_dir}",
        )

    for directory in bundled_pandoc_dirs(values, bundle_root):
        candidate = str(directory / exe_name)
        if exists(candidate):
            return PandocResolution(path=candidate, source="bundled")

    found = which("pandoc")
    if found:
        return PandocResolution(path=found, source="path")

    pypandoc_exe = _env_value(values, PYPANDOC_PANDOC_ENV)
    if pypandoc_exe is not None and exists(pypandoc_exe):
        return PandocResolution(path=pypandoc_exe, source="system")

    for candidate in system_pandoc_candidates(values, exe_name):
        if exists(candidate):
            return PandocResolution(path=candidate, source="system")

    return PandocResolution(
        path=None,
        source=None,
        error=(
            f"Pandoc {PANDOC_MAJOR}.x was not found. Bundle it with "
            "`python scripts/provision_pandoc.py` or install Pandoc 3.x."
        ),
    )


def system_pandoc_candidates(
    env: Mapping[str, str] | None = None, exe_name: str | None = None
) -> list[str]:
    """Return common install locations checked after ``PATH``."""
    values = os.environ if env is None else env
    name = exe_name or pandoc_executable_name()
    candidates: list[str] = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = _env_value(values, variable)
        if base is not None:
            candidates.append(os.path.join(base, "Pandoc", name))
    return candidates


def _source_root() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent


def _env_value(values: Mapping[str, str], name: str) -> str | None:
    raw = values.get(name)
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped or None
