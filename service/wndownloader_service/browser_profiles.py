"""Per-source browser profiles and the human-in-the-loop challenge flow.

Fenrir Realm and Royal Road each own one persistent Playwright profile
directory; Novelight has no browser profile. Profiles are never copied or
shared between sources. The service never solves CAPTCHAs: it opens a visible
browser on the source's own page, waits for the user to finish, and closes the
browser when the user is done or the challenge times out.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from typing import Any

from browser import PersistentBrowserSession
from profiles import (
    ProfileStatus,
    login_timeout_ms,
    login_url,
    resolve_profile_dir,
)
from profiles import reset_profile as _reset_profile_dir
from service.wndownloader_service.core.errors import (
    BrowserError,
    ConflictError,
    NotFoundError,
    UnsupportedCapability,
    ValidationError,
)
from service.wndownloader_service.db import utc_now

logger = logging.getLogger(__name__)

#: Sources that keep a persistent browser profile, in display order.
PROFILE_SOURCES: tuple[str, ...] = ("fenrirealm", "royalroad")
#: Every known source, including ones without a browser profile.
ALL_SOURCES: tuple[str, ...] = ("novelight", "fenrirealm", "royalroad")

#: Longest a profile test waits for the source page to settle.
TEST_TIMEOUT_MS = 20_000

_FENRIR_CHALLENGE_SELECTOR = "[data-testid='unlock-visible-challenge']"
_FENRIR_CHALLENGE_MARKERS = (
    "challenges.cloudflare.com",
    "cf_chl_opt",
    "just a moment",
    "verify you are human",
)


class _ProfileBrowser:
    """One visible persistent browser bound to a source's profile directory.

    All Playwright calls happen on the worker thread; ``close`` only signals
    that thread and waits for it to tear the browser down.
    """

    def __init__(
        self,
        *,
        source: str,
        profile_dir: str,
        url: str,
        timeout_ms: int,
        session_factory: Callable[..., Any],
        clock: Callable[[], str],
    ) -> None:
        self.source = source
        self.profile_dir = profile_dir
        self.url = url
        self.timeout_ms = timeout_ms
        self._session_factory = session_factory
        self._clock = clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._state = "opening"
        self._opened_at: str | None = None
        self._error: str | None = None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self._state,
                "opened_at": self._opened_at,
                "error": self._error,
            }

    @property
    def open(self) -> bool:
        return self.snapshot()["state"] in {"opening", "open"}

    def start(self) -> None:
        self._thread = threading.Thread(
            target=self._run,
            name=f"profile-browser-{self.source}",
            daemon=True,
        )
        self._thread.start()

    def wait_until_settled(self, timeout: float = 20.0) -> dict[str, Any]:
        """Wait until the browser is visible or the launch failed."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            snapshot = self.snapshot()
            if snapshot["state"] != "opening":
                return snapshot
            time.sleep(0.02)
        return self.snapshot()

    def _run(self) -> None:
        browser: Any = None
        try:
            browser = self._session_factory(
                profile_dir=self.profile_dir,
                headless=False,
                timeout_ms=self.timeout_ms,
            )
            page = browser.get_page()
            with self._lock:
                self._state = "open"
                self._opened_at = self._clock()
            try:
                page.goto(
                    self.url,
                    wait_until="domcontentloaded",
                    timeout=min(self.timeout_ms, 15_000),
                )
            except Exception as exc:  # navigation can stall behind a challenge
                logger.debug(
                    "Profile browser navigation did not settle for %s: %s",
                    self.source,
                    exc,
                )
            while not self._stop.wait(0.25):
                try:
                    if page.is_closed():
                        break
                except Exception:
                    break
        except Exception as exc:
            logger.warning(
                "Could not open the %s browser profile: %s", self.source, exc
            )
            with self._lock:
                self._state = "failed"
                self._error = str(exc)
        finally:
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass
            with self._lock:
                if self._state != "failed":
                    self._state = "closed"

    def close(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=15.0)


def _is_challenge_page(source: str, page: Any, html: str) -> bool:
    if source == "royalroad":
        from royalroad.fetcher import is_royalroad_challenge_page

        return is_royalroad_challenge_page(html)
    if source == "fenrirealm":
        try:
            if page.locator(_FENRIR_CHALLENGE_SELECTOR).count() > 0:
                return True
        except Exception:
            pass
        text = (html or "").casefold()
        return any(marker in text for marker in _FENRIR_CHALLENGE_MARKERS)
    return False


def probe_profile(
    source: str,
    profile_dir: str,
    url: str,
    timeout_ms: int,
) -> dict[str, Any]:
    """Load the source's page headlessly with this profile and classify it.

    Returns ``{"ok": True, "status": "ok", ...}`` when the page settles without
    a challenge, or ``{"ok": False, "status": "challenge_required", ...}`` when
    a challenge is still showing after the timeout.
    """
    timeout = min(int(timeout_ms), TEST_TIMEOUT_MS)
    session = PersistentBrowserSession(
        profile_dir=profile_dir,
        headless=True,
        timeout_ms=timeout,
        poll_seconds=0.5,
    )
    try:
        page = session.get_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception as exc:
            logger.debug("Profile test navigation did not settle: %s", exc)
        deadline = time.monotonic() + timeout / 1000.0
        while True:
            try:
                html = page.content()
                if not _is_challenge_page(source, page, html):
                    return {
                        "ok": True,
                        "status": "ok",
                        "message": (
                            "The source page loaded without a browser challenge."
                        ),
                    }
            except Exception as exc:
                return {
                    "ok": False,
                    "status": "error",
                    "message": f"The profile could not be tested: {exc}",
                }
            if time.monotonic() >= deadline:
                return {
                    "ok": False,
                    "status": "challenge_required",
                    "message": (
                        "The source still shows a browser challenge. Open the "
                        "browser and complete the verification."
                    ),
                }
            time.sleep(0.5)
    finally:
        session.close()


class BrowserProfileManager:
    """Resolve, open, test, and reset per-source persistent browser profiles."""

    def __init__(
        self,
        *,
        dir_resolver: Callable[[str], ProfileStatus] = resolve_profile_dir,
        login_url_for: Callable[[str], str] = login_url,
        timeout_ms_for: Callable[[str], int] = login_timeout_ms,
        session_factory: Callable[..., Any] = PersistentBrowserSession,
        probe: Callable[[str, str, str, int], dict[str, Any]] | None = None,
        clock: Callable[[], str] = utc_now,
    ) -> None:
        self._dir_resolver = dir_resolver
        self._login_url_for = login_url_for
        self._timeout_ms_for = timeout_ms_for
        self._session_factory = session_factory
        self._probe = probe or probe_profile
        self._clock = clock
        self._lock = threading.RLock()
        self._sessions: dict[str, _ProfileBrowser] = {}

    def _require_known(self, source: str) -> None:
        if source not in ALL_SOURCES:
            raise NotFoundError(
                f"unknown source {source!r}.", details={"source": source}
            )

    def _require_profile(self, source: str) -> ProfileStatus:
        self._require_known(source)
        if source not in PROFILE_SOURCES:
            raise UnsupportedCapability(
                f"unsupported_capability: source {source!r} does not use a "
                "persistent browser profile.",
                details={"source": source},
            )
        try:
            return self._dir_resolver(source)
        except ValueError as exc:
            raise UnsupportedCapability(
                str(exc), details={"source": source}
            ) from exc

    def status(self, source: str) -> dict[str, Any]:
        """Return one source's profile path, existence, and browser state."""
        self._require_known(source)
        if source not in PROFILE_SOURCES:
            return {
                "source": source,
                "supports_profile": False,
                "path": None,
                "exists": False,
                "browser_open": False,
                "browser_state": None,
                "browser_url": None,
                "opened_at": None,
                "login_url": None,
                "timeout_seconds": None,
                "error": None,
            }
        resolved = self._require_profile(source)
        with self._lock:
            session = self._sessions.get(source)
            snapshot = session.snapshot() if session is not None else None
        state = snapshot["state"] if snapshot is not None else None
        browser_open = state in {"opening", "open"}
        return {
            "source": source,
            "supports_profile": True,
            "path": resolved.path,
            "exists": resolved.exists,
            "browser_open": browser_open,
            "browser_state": state if browser_open else None,
            "browser_url": session.url if browser_open and session else None,
            "opened_at": (
                snapshot["opened_at"]
                if browser_open and snapshot is not None
                else None
            ),
            "login_url": self._login_url_for(source),
            "timeout_seconds": max(1, self._timeout_ms_for(source) // 1000),
            "error": (
                snapshot["error"]
                if snapshot is not None and snapshot["state"] == "failed"
                else None
            ),
        }

    def list_statuses(self) -> list[dict[str, Any]]:
        """Return every known source's profile state in display order."""
        return [self.status(source) for source in ALL_SOURCES]

    def open_browser(self, source: str) -> dict[str, Any]:
        """Open the source's visible persistent browser at its login page."""
        resolved = self._require_profile(source)
        with self._lock:
            existing = self._sessions.get(source)
            if existing is not None and existing.open:
                return self.status(source)
            session = _ProfileBrowser(
                source=source,
                profile_dir=resolved.path,
                url=self._login_url_for(source),
                timeout_ms=self._timeout_ms_for(source),
                session_factory=self._session_factory,
                clock=self._clock,
            )
            self._sessions[source] = session
            session.start()
        snapshot = session.wait_until_settled()
        if snapshot["state"] == "failed":
            with self._lock:
                self._sessions.pop(source, None)
            raise BrowserError(
                f"could not open the {source} browser: "
                f"{snapshot['error'] or 'browser unavailable'}.",
                details={"source": source},
                retryable=True,
            )
        return self.status(source)

    def close_browser(self, source: str) -> dict[str, Any]:
        """Close the source's visible browser, if one is open."""
        self._require_profile(source)
        with self._lock:
            session = self._sessions.pop(source, None)
        if session is not None:
            session.close()
        return self.status(source)

    def reset_profile(self, source: str, *, confirm: bool = False) -> dict[str, Any]:
        """Delete one source's profile directory after explicit confirmation."""
        resolved = self._require_profile(source)
        if not confirm:
            raise ValidationError(
                "Resetting a browser profile requires explicit confirmation.",
                details={"source": source, "confirm_required": True},
            )
        with self._lock:
            session = self._sessions.get(source)
            if session is not None and session.open:
                raise ConflictError(
                    f"Close the {source} browser before resetting its profile.",
                    details={"source": source},
                )
            self._sessions.pop(source, None)
        removed = False
        if resolved.exists:
            removed = _reset_profile_dir(resolved, assume_yes=True)
        return {
            "source": source,
            "path": resolved.path,
            "exists": os.path.exists(resolved.path),
            "removed": removed,
        }

    def test_profile(self, source: str) -> dict[str, Any]:
        """Probe the source page with this profile and report the outcome."""
        resolved = self._require_profile(source)
        with self._lock:
            session = self._sessions.get(source)
            if session is not None and session.open:
                raise ConflictError(
                    f"Close the {source} browser before testing its profile.",
                    details={"source": source},
                )
        checked_at = self._clock()
        try:
            result = self._probe(
                source,
                resolved.path,
                self._login_url_for(source),
                self._timeout_ms_for(source),
            )
        except Exception as exc:
            logger.warning("Browser profile test for %s failed: %s", source, exc)
            return {
                "source": source,
                "path": resolved.path,
                "ok": False,
                "status": "error",
                "message": f"The profile could not be tested: {exc}",
                "checked_at": checked_at,
            }
        return {
            "source": source,
            "path": resolved.path,
            "ok": bool(result.get("ok")),
            "status": str(result.get("status", "error")),
            "message": str(result.get("message", "")),
            "checked_at": checked_at,
        }

    def shutdown(self) -> None:
        """Close every visible profile browser (service shutdown)."""
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.close()
