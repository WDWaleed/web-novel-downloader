"""Service configuration, environment overrides, and bundle-safe resources.

The CLI keeps its own defaults. The service resolves its data and log roots
once at startup, and every resource lookup is anchored to the installed
package or the frozen bundle rather than the current working directory.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import platformdirs

from service.wndownloader_service import __version__

APP_NAME = "WNDownloader"
DATA_DIR_ENV = "WNDOWNLOADER_DATA_DIR"
LOG_DIR_ENV = "WNDOWNLOADER_LOG_DIR"
HOST_ENV = "WNDOWNLOADER_SERVICE_HOST"
PORT_ENV = "WNDOWNLOADER_SERVICE_PORT"
TOKEN_ENV = "WNDOWNLOADER_API_TOKEN"
DEV_ENV = "WNDOWNLOADER_DEV"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 0
TAURI_ORIGINS = ("tauri://localhost", "http://tauri.localhost")
DEV_ORIGIN = "http://localhost:1420"

_PACKAGE_DIR = Path(__file__).resolve().parent

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}


@dataclass(frozen=True, slots=True)
class FeatureFlags:
    """Feature switches resolved from the environment at startup."""

    scheduler: bool = False
    browser_fallback: bool = True
    raw_cache: bool = False


@dataclass(frozen=True, slots=True)
class ServiceConfig:
    """Resolved service paths, version, and runtime settings."""

    version: str
    data_dir: Path
    log_dir: Path
    styles_path: Path
    resources_dir: Path
    feature_flags: FeatureFlags
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    api_token: str | None = field(default=None, repr=False, compare=False)
    dev_mode: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ServiceConfig:
        """Build a config from ``env`` (defaults to the process environment)."""
        values = os.environ if env is None else env
        data_dir = _resolve_dir(
            values.get(DATA_DIR_ENV), platformdirs.user_data_dir(APP_NAME)
        )
        log_dir = _resolve_dir(values.get(LOG_DIR_ENV), data_dir / "logs")
        return cls(
            version=__version__,
            data_dir=data_dir,
            log_dir=log_dir,
            styles_path=resolve_style_path(),
            resources_dir=resolve_resources_dir(),
            feature_flags=FeatureFlags(
                scheduler=_env_bool(values, "WNDOWNLOADER_FEATURE_SCHEDULER", False),
                browser_fallback=_env_bool(
                    values, "WNDOWNLOADER_FEATURE_BROWSER_FALLBACK", True
                ),
                raw_cache=_env_bool(values, "WNDOWNLOADER_FEATURE_RAW_CACHE", False),
            ),
            host=_env_str(values, HOST_ENV, DEFAULT_HOST),
            port=_env_port(values),
            api_token=_env_token(values),
            dev_mode=_env_bool(values, DEV_ENV, False),
        )

    @property
    def database_path(self) -> Path:
        """Return the SQLite library path below the data root."""
        return self.data_dir / "library.db"

    @property
    def library_root(self) -> Path:
        """Return the mutable library root containing ``novels/``."""
        return self.data_dir

    @property
    def cors_origins(self) -> tuple[str, ...]:
        """Return the Tauri origins, plus Vite in explicit dev mode."""
        if self.dev_mode:
            return (*TAURI_ORIGINS, DEV_ORIGIN)
        return TAURI_ORIGINS

    def ensure_directories(self) -> None:
        """Create the mutable data and log roots if they are missing."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)


def bundle_root() -> Path:
    """Return the PyInstaller bundle root, or the repository root in source."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return _PACKAGE_DIR.parents[1]


def resolve_style_path() -> Path:
    """Resolve the bundled ``styles.css`` without relying on the CWD."""
    root = bundle_root()
    candidates = (
        root / "styles.css",
        root / "service" / "resources" / "styles.css",
        _PACKAGE_DIR / "resources" / "styles.css",
    )
    return _first_existing(candidates)


def resolve_resources_dir() -> Path:
    """Resolve ``service/resources/`` in a source tree or frozen bundle."""
    root = bundle_root()
    candidates = (
        root / "service" / "resources",
        root / "resources",
        _PACKAGE_DIR / "resources",
    )
    return _first_existing(candidates)


def _first_existing(candidates: tuple[Path, ...]) -> Path:
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[-1]


def _resolve_dir(value: str | None, default: str | Path) -> Path:
    raw = value or str(default)
    return Path(os.path.abspath(os.path.expanduser(raw)))


def _env_str(values: Mapping[str, str], name: str, default: str) -> str:
    raw = values.get(name)
    return raw.strip() if raw and raw.strip() else default


def _env_token(values: Mapping[str, str]) -> str | None:
    raw = values.get(TOKEN_ENV)
    return raw.strip() if raw and raw.strip() else None


def _env_port(values: Mapping[str, str]) -> int:
    raw = values.get(PORT_ENV)
    if raw is None or not raw.strip():
        return DEFAULT_PORT
    try:
        port = int(raw)
    except ValueError as exc:
        raise ValueError(f"{PORT_ENV} must be an integer port.") from exc
    if not 0 <= port <= 65535:
        raise ValueError(f"{PORT_ENV} must be between 0 and 65535.")
    return port


def _env_bool(values: Mapping[str, str], name: str, default: bool) -> bool:
    raw = values.get(name)
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().casefold()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ValueError(f"{name} must be a boolean (true/false).")
