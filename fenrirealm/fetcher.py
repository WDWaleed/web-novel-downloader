"""
Playwright-based fetcher for Fenrir Realm.com.
Uses a persistent browser profile to store verification state and cookies.
"""

from __future__ import annotations

import logging
from typing import Any

from browser import PersistentBrowserSession
from fenrirealm.config import (
    BROWSER_TIMEOUT,
    FAST_DELAY,
    FAST_JITTER,
    HEADLESS,
    REQUEST_DELAY,
    REQUEST_JITTER,
    SELECTOR_CONTENT,
    USER_DATA_DIR,
)

logger = logging.getLogger(__name__)

_CHALLENGE_SELECTOR = "[data-testid='unlock-visible-challenge']"

_session = PersistentBrowserSession(
    profile_dir=USER_DATA_DIR,
    headless=HEADLESS,
    timeout_ms=BROWSER_TIMEOUT,
    ready_selectors=(SELECTOR_CONTENT,),
)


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
    resolved_delay = (
        delay
        if delay is not None
        else (FAST_DELAY if fast_mode else REQUEST_DELAY)
    )
    resolved_jitter = (
        jitter
        if jitter is not None
        else (FAST_JITTER if fast_mode else REQUEST_JITTER)
    )
    return float(resolved_delay), float(resolved_jitter)


def fetch_chapter_html(
    url: str,
    timeout: int = 60_000,
    session: PersistentBrowserSession | None = None,
) -> str:
    """
    Navigate to a Fenrir Realm chapter URL and return fully rendered HTML.
    Waits for Cloudflare Turnstile to resolve and content to appear.
    """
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
    Waits for the series title heading to appear (or times out gracefully).
    Used for --info lookups on series pages (e.g. https://fenrirealm.com/series/<slug>).
    """
    browser = session or _session

    def is_ready(page: Any, _html: str) -> bool:
        if _challenge_visible(page):
            return False
        # The series page is ready when an h1 or series-title element exists.
        return (
            page.locator("h1").count() > 0
            or page.locator(".series-title").count() > 0
        )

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
