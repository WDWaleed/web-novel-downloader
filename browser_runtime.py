"""Detect installed Chrome and Edge for Playwright channel launches.

Browser sources prefer the user's installed Chrome, fall back to Edge when
Chrome is absent, and only then use the managed Playwright Chromium. This
module only inspects well-known install paths; it never launches anything.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Any

CHROME_ENV = "WNDOWNLOADER_CHROME_PATH"
EDGE_ENV = "WNDOWNLOADER_EDGE_PATH"

_CHROME_RELATIVE = (("Google", "Chrome", "Application", "chrome.exe"),)
_EDGE_RELATIVE = (("Microsoft", "Edge", "Application", "msedge.exe"),)


def detect_browsers(
    *,
    env: Mapping[str, str] | None = None,
    exists: Callable[[str], bool] = os.path.isfile,
) -> dict[str, Any]:
    """Return Chrome/Edge availability, channels in preference order, and the pick."""
    values = os.environ if env is None else env
    chrome = _find_browser(values, CHROME_ENV, _CHROME_RELATIVE, exists)
    edge = _find_browser(values, EDGE_ENV, _EDGE_RELATIVE, exists)
    channels: list[str] = []
    if chrome is not None:
        channels.append("chrome")
    if edge is not None:
        channels.append("msedge")
    return {
        "chrome": {"available": chrome is not None, "path": chrome},
        "edge": {"available": edge is not None, "path": edge},
        "channels": channels,
        "selected_channel": channels[0] if channels else None,
    }


def detect_browser_channels(
    *,
    env: Mapping[str, str] | None = None,
    exists: Callable[[str], bool] = os.path.isfile,
) -> list[str]:
    """Return the Playwright channel names for installed browsers."""
    return list(detect_browsers(env=env, exists=exists)["channels"])


def _find_browser(
    env: Mapping[str, str],
    override_name: str,
    relative: tuple[tuple[str, ...], ...],
    exists: Callable[[str], bool],
) -> str | None:
    override = _env_value(env, override_name)
    if override is not None:
        return override if exists(override) else None
    roots: list[str] = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        value = _env_value(env, variable)
        if value is not None and value not in roots:
            roots.append(value)
    for root in roots:
        for parts in relative:
            candidate = os.path.join(root, *parts)
            if exists(candidate):
                return candidate
    return None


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
