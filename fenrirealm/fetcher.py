"""
Playwright-based fetcher for Fenrir Realm.com.
Uses a persistent browser profile to store verification state and cookies.
"""

from __future__ import annotations
import logging
import os
import time
from typing import Optional

from playwright.sync_api import sync_playwright, Page, BrowserContext, Playwright

from fenrirealm.config import (
    HEADLESS,
    BROWSER_TIMEOUT,
    CF_WAIT_SELECTOR,
    SELECTOR_CONTENT,
    USER_DATA_DIR,
    REQUEST_DELAY,
    REQUEST_JITTER,
    FAST_DELAY,
    FAST_JITTER,
)

logger = logging.getLogger(__name__)

_playwright: Optional[Playwright] = None
_context: Optional[BrowserContext] = None
_is_headless: bool = HEADLESS


def _get_context() -> BrowserContext:
    """Return a persistent browser context, launching one if needed."""
    global _playwright, _context, _is_headless
    if _context is None:
        if _playwright is None:
            _playwright = sync_playwright().start()

        os.makedirs(USER_DATA_DIR, exist_ok=True)

        launch_kwargs = {
            "user_data_dir": USER_DATA_DIR,
            "headless": _is_headless,
            "viewport": {"width": 1280, "height": 900},
            "args": ["--disable-blink-features=AutomationControlled"],
            "ignore_default_args": ["--enable-automation"],
        }

        # Prefer real installed Google Chrome if available, otherwise bundled Chromium
        try:
            _context = _playwright.chromium.launch_persistent_context(
                channel="chrome", **launch_kwargs
            )
            logger.debug("Launched persistent context using Chrome channel.")
        except Exception:
            _context = _playwright.chromium.launch_persistent_context(**launch_kwargs)
            logger.debug("Launched persistent context using default Chromium.")

    return _context


def get_active_context() -> Optional[BrowserContext]:
    """Return the persistent Fenrir Realm browser context, if one is open."""
    return _context


def resolve_pacing(
    fast_mode: bool = False,
    delay: Optional[float] = None,
    jitter: Optional[float] = None,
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


def fetch_chapter_html(url: str, timeout: int = 60_000) -> str:
    """
    Navigate to a Fenrir Realm chapter URL and return fully rendered HTML.
    Waits for Cloudflare Turnstile to resolve and content to appear.
    """
    ctx = _get_context()
    page: Page = ctx.new_page()
    try:
        logger.debug("Navigating to %s", url)
        page.goto(url, wait_until="domcontentloaded", timeout=timeout)

        # Scroll to reader area to trigger hydration / Turnstile widget
        page.evaluate("window.scrollTo(0, document.body.scrollHeight / 3)")

        start_time = time.time()
        timeout_sec = timeout / 1000.0
        prompted = False

        while time.time() - start_time < timeout_sec:
            has_challenge = page.locator("[data-testid='unlock-visible-challenge']").count() > 0
            has_content_el = page.locator(SELECTOR_CONTENT).count() > 0
            p_count = page.locator(f"{SELECTOR_CONTENT} p").count() if has_content_el else 0

            # Content is ready when reader-area has novel paragraphs and no active challenge box
            if has_content_el and not has_challenge and p_count > 0:
                logger.debug("Chapter unlocked with %d paragraphs.", p_count)
                break

            if has_challenge and not prompted:
                print(
                    "\n>>> [Action Required] Cloudflare Turnstile challenge displayed in browser window.\n"
                    ">>> Please click the 'Confirm you are human' checkbox in the open browser...\n"
                )
                prompted = True

            time.sleep(1)
        else:
            logger.warning(
                "Timed out waiting for chapter challenge to unlock at %s. Proceeding with page content.",
                url,
            )

        html = page.content()
        logger.debug("Fetched %d bytes from %s", len(html), url)
        return html
    finally:
        page.close()


def fetch_series_page_html(url: str, timeout: int = 60_000) -> str:
    """
    Navigate to a Fenrir Realm series overview URL and return fully rendered HTML.
    Waits for the series title heading to appear (or times out gracefully).
    Used for --info lookups on series pages (e.g. https://fenrirealm.com/series/<slug>).
    """
    ctx = _get_context()
    page: Page = ctx.new_page()
    try:
        logger.debug("Navigating to series page %s", url)
        page.goto(url, wait_until="domcontentloaded", timeout=timeout)

        start_time = time.time()
        timeout_sec = timeout / 1000.0
        prompted = False

        while time.time() - start_time < timeout_sec:
            has_challenge = page.locator("[data-testid='unlock-visible-challenge']").count() > 0
            # Series page is ready when an h1 heading or series-title element is present
            has_title = (
                page.locator("h1").count() > 0
                or page.locator(".series-title").count() > 0
            )

            if has_title and not has_challenge:
                logger.debug("Series page loaded at %s.", url)
                break

            if has_challenge and not prompted:
                print(
                    "\n>>> [Action Required] Cloudflare Turnstile challenge displayed in browser window.\n"
                    ">>> Please click the 'Confirm you are human' checkbox in the open browser...\n"
                )
                prompted = True

            time.sleep(1)
        else:
            logger.warning(
                "Timed out waiting for series page at %s. Proceeding with current content.",
                url,
            )

        html = page.content()
        logger.debug("Fetched %d bytes from series page %s", len(html), url)
        return html
    finally:
        page.close()


def close_browser() -> None:
    """Tear down the persistent Playwright context (call at program exit)."""
    global _playwright, _context
    if _context:
        try:
            _context.close()
        except Exception:
            pass
        _context = None
    if _playwright:
        try:
            _playwright.stop()
        except Exception:
            pass
        _playwright = None
