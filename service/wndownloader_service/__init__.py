"""WNDownloader desktop service package."""

from __future__ import annotations

from importlib import metadata

try:
    __version__ = metadata.version("wndownloader")
except metadata.PackageNotFoundError:  # pragma: no cover - source tree without install
    __version__ = "1.3.0"

__all__ = ["__version__"]
