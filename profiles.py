"""Source-aware browser profile inspection, reset, and login helpers.

Profiles are never copied between sources: every command resolves exactly one
source's directory and operates only on that path. Destructive resets require an
explicit confirmation, with ``--yes`` for non-interactive use.
"""

from __future__ import annotations

import logging
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import fenrirealm.config as fenrir_config
import royalroad.config as royalroad_config
from browser import PersistentBrowserSession
from source_config import get_source_config

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ProfileStatus:
    """The resolved profile path for one source."""

    source: str
    path: str
    exists: bool


def resolve_profile_dir(
    source: str, override: str | None = None
) -> ProfileStatus:
    """Resolve one source's profile directory, honoring an explicit override."""
    entry = get_source_config(source)
    raw = override or entry.browser_profile
    if not raw:
        raise ValueError(
            f"unsupported_capability: source {source!r} does not use a "
            "persistent browser profile."
        )
    path = os.path.abspath(os.path.expanduser(str(raw)))
    return ProfileStatus(
        source=source,
        path=path,
        exists=os.path.exists(path),
    )


def print_profile_status(status: ProfileStatus) -> None:
    """Print the resolved path and whether it already exists."""
    state = "exists" if status.exists else "not created yet"
    print(f"Browser profile ({status.source}): {status.path} [{state}]")


def apply_profile_override(
    source: str, override: str | None
) -> ProfileStatus | None:
    """Point this run's source session at ``--profile-dir`` before launch."""
    if not override:
        return None
    status = resolve_profile_dir(source, override)
    if source == "fenrirealm":
        from fenrirealm.fetcher import set_profile_dir
    elif source == "royalroad":
        from royalroad.fetcher import set_profile_dir
    else:
        raise ValueError(
            f"unsupported_capability: source {source!r} does not use a "
            "persistent browser profile."
        )
    set_profile_dir(status.path)
    return status


def reset_profile(
    status: ProfileStatus,
    *,
    assume_yes: bool = False,
    confirm: Callable[[str], bool] | None = None,
    remove: Callable[[str], Any] | None = None,
) -> bool:
    """Delete one profile after confirmation; return True when removed."""
    if not status.exists:
        return False
    if not assume_yes:
        ask = confirm or _ask_yes_no
        if not ask(
            f"Delete the {status.source} browser profile at {status.path}?"
        ):
            return False

    _assert_safe_profile_path(status.path)
    remover = remove or _remove_path
    remover(status.path)
    return True


def login_url(source: str, explicit: str | None = None) -> str:
    """Return the page to open for a manual challenge/login."""
    if explicit:
        return explicit
    if source == "fenrirealm":
        return f"{fenrir_config.BASE_URL}/series/{fenrir_config.SERIES_SLUG}"
    if source == "royalroad":
        return royalroad_config.SAMPLE_FICTION_URL
    raise ValueError(
        f"unsupported_capability: source {source!r} has no login page."
    )


def login_timeout_ms(source: str) -> int:
    """Return the source's browser navigation timeout in milliseconds."""
    if source == "fenrirealm":
        return int(fenrir_config.BROWSER_TIMEOUT)
    return int(royalroad_config.BROWSER_TIMEOUT_MS)


def open_login(
    status: ProfileStatus,
    *,
    url: str,
    timeout_ms: int,
    wait_for_user: Callable[[], Any] | None = None,
    session_factory: Callable[..., Any] | None = None,
) -> None:
    """Open a headed persistent browser, wait for the user, then close."""
    wait = wait_for_user or input
    factory = session_factory or PersistentBrowserSession
    print(f"Opening {url} in a headed browser ...")
    session = factory(
        profile_dir=status.path,
        headless=False,
        timeout_ms=timeout_ms,
    )
    try:
        page = session.get_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        except Exception as exc:
            logger.warning("Browser navigation did not settle: %s", exc)
        print(
            "Complete any challenge or login in the browser, then press "
            "Enter here to close it."
        )
        wait()
    finally:
        session.close()
    print("Browser closed. The profile is saved for later runs.")


def run_profile_command(args) -> None:
    """Execute ``--reset-profile`` or ``--open-login`` and return."""
    source = str(getattr(args, "source", "") or "")
    status = resolve_profile_dir(source, getattr(args, "profile_dir", None))
    print_profile_status(status)

    if getattr(args, "reset_profile", False):
        removed = reset_profile(
            status, assume_yes=bool(getattr(args, "yes", False))
        )
        if removed:
            print(f"Removed the {source} browser profile.")
        elif status.exists:
            print("Reset cancelled; the profile was left unchanged.")
        else:
            print("No profile to remove; nothing was deleted.")
        return

    if getattr(args, "open_login", False):
        open_login(
            status,
            url=login_url(source, getattr(args, "url", None)),
            timeout_ms=login_timeout_ms(source),
        )
        return

    raise ValueError("No browser profile command was selected.")


def _ask_yes_no(prompt: str) -> bool:
    try:
        answer = input(f"{prompt} [y/N] ")
    except (EOFError, KeyboardInterrupt):
        return False
    return answer.strip().casefold() in {"y", "yes"}


def _remove_path(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def _assert_safe_profile_path(path: str) -> None:
    absolute = os.path.normcase(os.path.abspath(path))
    protected = {
        os.path.normcase(os.path.abspath(os.sep)),
        os.path.normcase(os.path.abspath(os.path.expanduser("~"))),
        os.path.normcase(os.path.abspath(os.getcwd())),
    }
    if absolute in protected:
        raise ValueError(
            f"Refusing to delete protected path {path!r} as a browser profile."
        )
