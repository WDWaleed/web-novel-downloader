"""Royal Road HTTP fetching and pacing helpers.

The baseline uses the shared ``requests`` session and retry policy from the
top-level :mod:`fetcher` module. Royal Road-specific timeouts, headers, and
challenge handling stay isolated here so Novelight/Fenrir Realm fetch paths
remain unchanged. M9 adds an opt-in Playwright fallback for challenge pages;
the requests-only behavior remains the default for direct API callers.
"""

from __future__ import annotations

import atexit
import logging
import os
import time
from typing import Any, Optional

import requests

from fetcher import fetch_page, get_default_session, sleep_with_jitter
from royalroad.config import (
    BROWSER_CHALLENGE_POLL_SECONDS,
    BROWSER_HEADLESS,
    BROWSER_PROFILE_DIR,
    BROWSER_READY_SELECTORS,
    BROWSER_TIMEOUT_MS,
    CHALLENGE_HTML_SIGNATURES,
    CHALLENGE_HTTP_STATUSES,
    FAST_DELAY,
    FAST_JITTER,
    MAX_RETRIES,
    REQUEST_DELAY,
    REQUEST_JITTER,
    RETRY_BACKOFF,
    REQUEST_TIMEOUT,
)
from royalroad.parser import parse_royalroad_url

logger = logging.getLogger(__name__)

_CHALLENGE_SIGNATURES = tuple(
    signature.casefold() for signature in CHALLENGE_HTML_SIGNATURES
)

_playwright: Any = None
_browser_context: Any = None
_browser_is_headless: Optional[bool] = None


class RoyalRoadFetchError(RuntimeError):
    """Base error for Royal Road fetch failures."""

    def __init__(
        self,
        message: str,
        *,
        url: str = "",
        status_code: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.url = url
        self.status_code = status_code


class RoyalRoadChallengeError(RoyalRoadFetchError):
    """Raised when Royal Road returns an anti-bot challenge/interstitial page."""


def is_royalroad_challenge_page(html: str) -> bool:
    """Return True when ``html`` contains a known challenge/interstitial marker."""
    text = (html or "").casefold()
    return bool(text) and any(
        signature in text for signature in _CHALLENGE_SIGNATURES
    )


def _get_browser_context(headless: bool) -> Any:
    """Return a persistent Royal Road browser context, launching it lazily."""
    global _playwright, _browser_context, _browser_is_headless

    if _browser_context is not None and _browser_is_headless == headless:
        return _browser_context

    if _browser_context is not None:
        close_royalroad_browser()

    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        raise RoyalRoadFetchError(
            "Playwright is required for the Royal Road challenge fallback "
            "but is not available."
        ) from exc

    if _playwright is None:
        _playwright = sync_playwright().start()

    os.makedirs(BROWSER_PROFILE_DIR, exist_ok=True)
    launch_kwargs = {
        "user_data_dir": BROWSER_PROFILE_DIR,
        "headless": headless,
        "viewport": {"width": 1280, "height": 900},
        "args": ["--disable-blink-features=AutomationControlled"],
        "ignore_default_args": ["--enable-automation"],
    }

    # Prefer the installed Chrome channel, then fall back to bundled Chromium.
    try:
        _browser_context = _playwright.chromium.launch_persistent_context(
            channel="chrome", **launch_kwargs
        )
        logger.debug("Launched Royal Road browser using Chrome channel.")
    except Exception:
        _browser_context = _playwright.chromium.launch_persistent_context(
            **launch_kwargs
        )
        logger.debug("Launched Royal Road browser using default Chromium.")

    _browser_is_headless = headless
    return _browser_context


def get_active_browser_context() -> Any:
    """Return the persistent Royal Road browser context, if one is open."""
    return _browser_context


def close_royalroad_browser() -> None:
    """Tear down the persistent Royal Road browser context, if any."""
    global _playwright, _browser_context, _browser_is_headless

    if _browser_context is not None:
        try:
            _browser_context.close()
        except Exception:
            pass
        _browser_context = None

    if _playwright is not None:
        try:
            _playwright.stop()
        except Exception:
            pass
        _playwright = None

    _browser_is_headless = None


def _browser_has_ready_content(page: Any) -> bool:
    """Return True when a known Royal Road content selector is rendered."""
    for selector in BROWSER_READY_SELECTORS:
        try:
            if page.locator(selector).count() > 0:
                return True
        except Exception:
            continue
    return False


def _fetch_with_browser(
    url: str,
    *,
    timeout_ms: int = BROWSER_TIMEOUT_MS,
    headless: bool = BROWSER_HEADLESS,
) -> str:
    """Fetch a Royal Road page through Playwright and return rendered HTML.

    The persistent context lets a headed challenge be solved once and reused
    across chapter requests. Raises the same typed errors as the requests path
    when the browser cannot produce a non-challenge page.
    """
    page = None
    prompted = False

    try:
        context = _get_browser_context(headless)
        page = context.new_page()

        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        except Exception as exc:
            # A challenge can keep the page from reaching a load event; keep
            # polling for content before treating navigation as fatal.
            logger.debug(
                "Royal Road browser navigation did not settle for %s: %s",
                url,
                exc,
            )

        deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
        html = ""
        ready = False

        while True:
            html = page.content()
            challenge = is_royalroad_challenge_page(html)
            if not challenge and _browser_has_ready_content(page):
                ready = True
                break

            if challenge and not prompted:
                print(
                    "\n>>> [Action Required] Royal Road is showing a "
                    "Cloudflare challenge in the browser window.\n"
                    ">>> Please complete it once; the session is reused for "
                    "later chapters.\n"
                )
                prompted = True

            if time.monotonic() >= deadline:
                break
            time.sleep(BROWSER_CHALLENGE_POLL_SECONDS)

        if is_royalroad_challenge_page(html):
            raise RoyalRoadChallengeError(
                f"Royal Road still returned a challenge/interstitial page "
                f"in the browser for {url}",
                url=url,
            )

        if not ready:
            raise RoyalRoadFetchError(
                f"Timed out waiting for Royal Road content in the browser "
                f"for {url}",
                url=url,
            )

        logger.debug(
            "Royal Road browser fetched %d bytes from %s", len(html), url
        )
        return html
    except (RoyalRoadFetchError, RoyalRoadChallengeError):
        raise
    except Exception as exc:
        raise RoyalRoadFetchError(
            f"Playwright fallback failed for {url}: {exc}", url=url
        ) from exc
    finally:
        if page is not None:
            try:
                page.close()
            except Exception:
                pass


def _http_error_body(exc: requests.exceptions.HTTPError) -> str:
    """Return the response body for an HTTP error when available."""
    response = exc.response
    if response is None:
        return ""
    try:
        return response.text or ""
    except Exception:
        content = getattr(response, "content", b"")
        if isinstance(content, bytes):
            return content.decode("utf-8", errors="replace")
        return str(content or "")


def _fetch_requests_html(
    url: str,
    *,
    session: Optional[requests.Session] = None,
    timeout: int = REQUEST_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    retry_backoff: float = RETRY_BACKOFF,
) -> str:
    """Fetch HTML through the shared retry/session implementation."""
    client = session or get_default_session()
    logger.debug("Fetching Royal Road page: %s", url)
    try:
        html = fetch_page(
            url=url,
            session=client,
            timeout=timeout,
            max_retries=max_retries,
            retry_backoff=retry_backoff,
        )
    except requests.exceptions.HTTPError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        body = _http_error_body(exc)
        if status_code in CHALLENGE_HTTP_STATUSES or is_royalroad_challenge_page(
            body
        ):
            raise RoyalRoadChallengeError(
                "Royal Road returned a challenge/interstitial response "
                f"(HTTP {status_code}) for {url}",
                url=url,
                status_code=status_code,
            ) from exc
        raise

    if is_royalroad_challenge_page(html):
        raise RoyalRoadChallengeError(
            f"Royal Road returned a challenge/interstitial page for {url}",
            url=url,
        )
    return html


def _fetch_html(
    url: str,
    *,
    session: Optional[requests.Session] = None,
    timeout: int = REQUEST_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    retry_backoff: float = RETRY_BACKOFF,
    fallback: bool = False,
    headless: Optional[bool] = None,
) -> str:
    """Fetch Royal Road HTML, optionally retrying challenges in Playwright."""
    try:
        return _fetch_requests_html(
            url,
            session=session,
            timeout=timeout,
            max_retries=max_retries,
            retry_backoff=retry_backoff,
        )
    except RoyalRoadChallengeError as exc:
        if not fallback:
            raise

        browser_headless = (
            BROWSER_HEADLESS if headless is None else bool(headless)
        )
        logger.warning(
            "Royal Road challenge detected at %s; retrying with Playwright "
            "(headless=%s).",
            url,
            browser_headless,
        )
        return _fetch_with_browser(
            url,
            timeout_ms=BROWSER_TIMEOUT_MS,
            headless=browser_headless,
        )


def fetch_fiction_page(
    url: str,
    *,
    session: Optional[requests.Session] = None,
    timeout: int = REQUEST_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    retry_backoff: float = RETRY_BACKOFF,
    fallback: bool = False,
    headless: Optional[bool] = None,
) -> str:
    """Fetch a Royal Road fiction page and return its HTML.

    The URL is validated and canonicalized before fetching. When ``fallback``
    is true, a challenge response is retried once through Playwright.

    Raises:
        ValueError: If ``url`` is not a Royal Road fiction URL.
    """
    ref = parse_royalroad_url(url)
    if ref is None or ref.is_chapter:
        raise ValueError(f"not a Royal Road fiction URL: {url!r}")

    return _fetch_html(
        ref.fiction_url,
        session=session,
        timeout=timeout,
        max_retries=max_retries,
        retry_backoff=retry_backoff,
        fallback=fallback,
        headless=headless,
    )


def fetch_chapter_page(
    url: str,
    *,
    session: Optional[requests.Session] = None,
    timeout: int = REQUEST_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    retry_backoff: float = RETRY_BACKOFF,
    fallback: bool = False,
    headless: Optional[bool] = None,
) -> str:
    """Fetch a Royal Road chapter page and return its HTML.

    The URL is validated and canonicalized before fetching. When ``fallback``
    is true, a challenge response is retried once through Playwright.

    Raises:
        ValueError: If ``url`` is not a Royal Road chapter URL.
    """
    ref = parse_royalroad_url(url)
    if ref is None or not ref.is_chapter:
        raise ValueError(f"not a Royal Road chapter URL: {url!r}")

    return _fetch_html(
        ref.chapter_url,
        session=session,
        timeout=timeout,
        max_retries=max_retries,
        retry_backoff=retry_backoff,
        fallback=fallback,
        headless=headless,
    )


def resolve_pacing(
    fast_mode: bool = False,
    delay: Optional[float] = None,
    jitter: Optional[float] = None,
) -> tuple[float, float]:
    """Resolve Royal Road chapter-loop delay/jitter values.

    Explicit ``delay``/``jitter`` values win. Otherwise source defaults are used
    for normal mode and the shared fast-mode defaults for ``fast_mode=True``.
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


def wait_between_chapter_requests(
    fast_mode: bool = False,
    delay: Optional[float] = None,
    jitter: Optional[float] = None,
) -> float:
    """Pause between Royal Road chapter fetches using shared jitter handling.

    M5.1 calls this after each fetched chapter except the last. Returns the
    actual sleep duration reported by the shared fetcher.
    """
    resolved_delay, resolved_jitter = resolve_pacing(
        fast_mode=fast_mode, delay=delay, jitter=jitter
    )
    return sleep_with_jitter(resolved_delay, resolved_jitter)


atexit.register(close_royalroad_browser)
