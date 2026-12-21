"""
Playwright-based fetcher for Fenrir Realm.com.
Uses a persistent browser profile to store verification state and cookies.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from browser import PersistentBrowserSession
from fenrirealm.config import (
    BROWSER_TIMEOUT,
    HEADLESS,
    SELECTOR_CONTENT,
    USER_DATA_DIR,
)
from fenrirealm.parser import (
    has_fenrirealm_legacy_chapter_links,
    parse_fenrirealm_chapter_index_state,
)
from flaresolverr import (
    DEFAULT_SESSION_NAME,
    FlareSolverrClient,
    FlareSolverrError,
)
from source_config import resolve_pacing as _resolve_source_pacing

logger = logging.getLogger(__name__)

_CHALLENGE_SELECTOR = "[data-testid='unlock-visible-challenge']"
_SERIES_EXPECT_MARKER = "/series/"
_SERIES_MIN_BYTES = 10_000

_session = PersistentBrowserSession(
    profile_dir=USER_DATA_DIR,
    headless=HEADLESS,
    timeout_ms=BROWSER_TIMEOUT,
    ready_selectors=(SELECTOR_CONTENT,),
)

_flaresolverr: FlareSolverrClient | None = None


def configure_flaresolverr(base_url: str | None, session_name: str | None = None) -> None:
    """Route fetches through the FlareSolverr at ``base_url``; None restores Playwright-only."""
    global _flaresolverr
    if base_url:
        _flaresolverr = FlareSolverrClient(base_url, session_name or DEFAULT_SESSION_NAME)
    else:
        _flaresolverr = None


def set_profile_dir(path: str) -> None:
    """Point the persistent profile at ``path`` before the first launch."""
    _session.close()
    _session.profile_dir = os.path.abspath(path)


def _challenge_visible(page: Any) -> bool:
    return page.locator(_CHALLENGE_SELECTOR).count() > 0


def _prompt_for_challenge(page: Any, _html: str, prompted: bool) -> bool:
    if prompted or not _challenge_visible(page):
        return prompted
    print(
        "\n>>> [Action Required] Cloudflare Turnstile challenge displayed in browser window.\n"
        ">>> Please click the 'Confirm you are human' checkbox in the open browser...\n"
    )
    return True


def get_active_context() -> Any | None:
    """Return the persistent Fenrir Realm browser context, if one is open."""
    return _session.active_context


def resolve_pacing(
    fast_mode: bool = False,
    delay: float | None = None,
    jitter: float | None = None,
) -> tuple[float, float]:
    """Resolve Fenrir Realm chapter-loop delay/jitter values.

    Explicit ``delay``/``jitter`` values win. Otherwise the source-local Fenrir
    defaults are used for normal mode and the source-local fast defaults for
    ``fast_mode=True``. The adapter calls this so Novelight's global defaults
    cannot leak into Fenrir runs.
    """
    return _resolve_source_pacing(
        "fenrirealm",
        fast_mode=fast_mode,
        delay=delay,
        jitter=jitter,
    )


def fetch_chapter_html(
    url: str,
    timeout: int = 60_000,
    session: PersistentBrowserSession | None = None,
) -> str:
    """
    Navigate to a Fenrir Realm chapter URL and return fully rendered HTML.
    Routes through FlareSolverr when configured (content-validated), otherwise
    waits for Cloudflare Turnstile to resolve and content to appear via Playwright.
    """
    if _flaresolverr is not None:
        try:
            html = _flaresolverr.fetch(url, timeout_ms=timeout)
            logger.debug("Fetched %d bytes from %s via FlareSolverr", len(html), url)
            return html
        except FlareSolverrError as exc:
            logger.warning(
                "FlareSolverr fetch failed for %s: %s. Falling back to Playwright.",
                url,
                exc,
            )

    browser = session or _session

    def is_ready(page: Any, _html: str) -> bool:
        if _challenge_visible(page):
            return False
        return (
            page.locator(SELECTOR_CONTENT).count() > 0
            and page.locator(f"{SELECTOR_CONTENT} p").count() > 0
        )

    def after_navigation(page: Any) -> None:
        # Scroll to the reader area to trigger hydration / the Turnstile widget.
        page.evaluate("window.scrollTo(0, document.body.scrollHeight / 3)")

    html = browser.fetch_html(
        url,
        timeout_ms=timeout,
        is_ready=is_ready,
        on_wait=_prompt_for_challenge,
        after_navigation=after_navigation,
    )
    logger.debug("Fetched %d bytes from %s", len(html), url)
    return html


def fetch_series_page_html(
    url: str,
    timeout: int = 60_000,
    session: PersistentBrowserSession | None = None,
) -> str:
    """
    Navigate to a Fenrir Realm series overview URL and return fully rendered HTML.
    Routes through FlareSolverr when configured (validated for chapter links),
    otherwise waits for the visible chapter grid or an explicit loaded-empty state
    while treating loading skeletons as not ready. Falls back to legacy chapter-list
    markup or, on the bounded timeout, returns the final HTML for sequential
    probing.
    """
    if _flaresolverr is not None:
        try:
            html = _flaresolverr.fetch(
                url,
                timeout_ms=timeout,
                expect_marker=_SERIES_EXPECT_MARKER,
                min_bytes=_SERIES_MIN_BYTES,
            )
            logger.debug(
                "Fetched %d bytes from series page %s via FlareSolverr", len(html), url
            )
            return html
        except FlareSolverrError as exc:
            logger.warning(
                "FlareSolverr fetch failed for series page %s: %s. "
                "Falling back to Playwright.",
                url,
                exc,
            )

    browser = session or _session

    def is_ready(page: Any, html: str) -> bool:
        if _challenge_visible(page):
            return False
        try:
            state = parse_fenrirealm_chapter_index_state(html, url)
        except Exception:
            return False
        if state.available:
            return True
        if state.status == "unavailable" and has_fenrirealm_legacy_chapter_links(
            html
        ):
            return True
        return False

    html = browser.fetch_html(
        url,
        timeout_ms=timeout,
        is_ready=is_ready,
        on_wait=_prompt_for_challenge,
    )
    logger.debug("Fetched %d bytes from series page %s", len(html), url)
    return html


def close_browser() -> None:
    """Tear down the persistent Playwright context (call at program exit)."""
    _session.close()
