"""Typed per-source defaults and capability registry.

Every source keeps its own identity, pacing, browser profile, and supported
workflow flags here. Adapters read their entry directly; the shared CLI only
forwards explicit ``--delay``/``--jitter`` overrides and lets the adapter apply
its own defaults.
"""

from __future__ import annotations

from dataclasses import dataclass

import config
import fenrirealm.config as fenrir_config
import royalroad.config as royalroad_config


@dataclass(frozen=True, slots=True)
class SourceCapabilities:
    """Workflow flags a source supports."""

    build_only: bool
    list_only: bool
    volumes: bool
    free_only: bool
    updates: bool
    start: bool = True
    max: bool = True

    def as_dict(self) -> dict[str, bool]:
        """Return the legacy dict shape used by ``workflow`` consumers."""
        return {
            "build_only": self.build_only,
            "list_only": self.list_only,
            "volumes": self.volumes,
            "free_only": self.free_only,
            "updates": self.updates,
            "start": self.start,
            "max": self.max,
        }


@dataclass(frozen=True, slots=True)
class SourceConfig:
    """Everything the shared workflow needs to know about one source."""

    name: str
    display_name: str
    base_url: str
    default_title: str
    default_author: str
    default_slug: str
    request_delay: float
    request_jitter: float
    fast_delay: float
    fast_jitter: float
    browser_profile: str | None
    capabilities: SourceCapabilities


SOURCE_CONFIGS: dict[str, SourceConfig] = {
    "novelight": SourceConfig(
        name="novelight",
        display_name="Novelight",
        base_url=config.BASE_URL,
        default_title=config.BOOK_TITLE,
        default_author=config.BOOK_AUTHOR or "Unknown",
        default_slug=config.BOOK_SLUG,
        request_delay=config.REQUEST_DELAY,
        request_jitter=config.REQUEST_JITTER,
        fast_delay=config.FAST_DELAY,
        fast_jitter=config.FAST_JITTER,
        browser_profile=None,
        capabilities=SourceCapabilities(
            build_only=True,
            list_only=True,
            volumes=True,
            free_only=True,
            updates=True,
        ),
    ),
    "fenrirealm": SourceConfig(
        name="fenrirealm",
        display_name="Fenrir Realm",
        base_url=fenrir_config.BASE_URL,
        default_title=fenrir_config.SERIES_TITLE,
        default_author=fenrir_config.SERIES_AUTHOR,
        default_slug=fenrir_config.SERIES_SLUG,
        request_delay=fenrir_config.REQUEST_DELAY,
        request_jitter=fenrir_config.REQUEST_JITTER,
        fast_delay=fenrir_config.FAST_DELAY,
        fast_jitter=fenrir_config.FAST_JITTER,
        browser_profile=fenrir_config.USER_DATA_DIR,
        capabilities=SourceCapabilities(
            build_only=True,
            list_only=False,
            volumes=False,
            free_only=False,
            updates=False,
        ),
    ),
    "royalroad": SourceConfig(
        name="royalroad",
        display_name="Royal Road",
        base_url=royalroad_config.BASE_URL,
        default_title="",
        default_author="",
        default_slug="royalroad",
        request_delay=royalroad_config.REQUEST_DELAY,
        request_jitter=royalroad_config.REQUEST_JITTER,
        fast_delay=royalroad_config.FAST_DELAY,
        fast_jitter=royalroad_config.FAST_JITTER,
        browser_profile=royalroad_config.BROWSER_PROFILE_DIR,
        capabilities=SourceCapabilities(
            build_only=True,
            list_only=True,
            volumes=False,
            free_only=False,
            updates=True,
        ),
    ),
}


def get_source_config(source: str) -> SourceConfig:
    """Return the registry entry for ``source`` or raise ``ValueError``."""
    try:
        return SOURCE_CONFIGS[source]
    except KeyError as exc:
        raise ValueError(f"Unknown source {source!r}.") from exc


def resolve_pacing(
    source: str,
    *,
    fast_mode: bool = False,
    delay: float | None = None,
    jitter: float | None = None,
) -> tuple[float, float]:
    """Resolve the delay and jitter for one source.

    Explicit values always win; otherwise the source's fast or normal defaults
    are used. A ``None`` override means "use the source default".
    """
    source_config = get_source_config(source)
    resolved_delay = (
        delay
        if delay is not None
        else (
            source_config.fast_delay
            if fast_mode
            else source_config.request_delay
        )
    )
    resolved_jitter = (
        jitter
        if jitter is not None
        else (
            source_config.fast_jitter
            if fast_mode
            else source_config.request_jitter
        )
    )
    return float(resolved_delay), float(resolved_jitter)
