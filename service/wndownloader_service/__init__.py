"""WNDownloader desktop service package."""

from __future__ import annotations

# Keep this identical to ``pyproject.toml``. ``importlib.metadata`` normalizes
# PEP 440 versions (``2.0.0-alpha.2`` becomes ``2.0.0a2``), which would make the
# handshake version disagree with the desktop app. ``scripts/sync_version.py``
# checks this literal in the same pass as every other manifest.
__version__ = "2.0.0-alpha.2"

__all__ = ["__version__"]
