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
from typing import Any

import requests

from browser import BrowserTimeoutError, PersistentBrowserSession
from fetcher import fetch_page, get_default_session, sleep_with_jitter
from royalroad.config import (
    BROWSER_CHALLENGE_POLL_SECONDS,
    BROWSER_HEADLESS,
    BROWSER_PROFILE_DIR,
    BROWSER_READY_SELECTORS,
    BROWSER_TIMEOUT_MS,
    CHALLENGE_HTML_SIGNATURES,
    CHALLENGE_HTTP_STATUSES,
    MAX_RETRIES,
    REQUEST_TIMEOUT,
    RETRY_BACKOFF,
)
from royalroad.parser import parse_royalroad_url
from source_config import resolve_pacing as _resolve_source_pacing

logger = logging.getLogger(__name__)

_CHALLENGE_SIGNATURES = tuple(
    signature.casefold() for signature in CHALLENGE_HTML_SIGNATURES
)

_session = PersistentBrowserSession(
    profile_dir=BROWSER_PROFILE_DIR,
    headless=BROWSER_HEADLESS,
    timeout_ms=BROWSER_TIMEOUT_MS,
    ready_selectors=BROWSER_READY_SELECTORS,
    poll_seconds=BROWSER_CHALLENGE_POLL_SECONDS,
)


def set_profile_dir(path: str) -> None:
    """Point the persistent profile at ``path`` before the first launch."""
    _session.close()
    _session.profile_dir = os.path.abspath(path)


class RoyalRoadFetchError(RuntimeError):
    """Base error for Royal Road fetch failures."""

    def __init__(
        self,
        message: str,
        *,
        url: str = "",
        status_code: int | None = None,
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


def get_active_browser_context() -> Any | None:
    """Return the persistent Royal Road browser context, if one is open."""
    return _session.active_context


def close_royalroad_browser() -> None:
    """Tear down the persistent Royal Road browser context, if any."""
    _session.close()


def _browser_has_ready_content(page: Any) -> bool:
    """Return True when a known Royal Road content selector is rendered."""
    for selector in BROWSER_READY_SELECTORS:
        try:
            if page.locator(selector).count() > 0:
                return True
        except Exception:
            continue
    return False


def _prompt_for_browser_challenge(
    _page: Any, html: str, prompted: bool
) -> bool:
    if prompted or not is_royalroad_challenge_page(html):
        return prompted
    print(
        "\n>>> [Action Required] Royal Road is showing a "
        "Cloudflare challenge in the browser window.\n"
        ">>> Please complete it once; the session is reused for "
        "later chapters.\n"
    )
    return True


def _fetch_with_browser(
    url: str,
    *,
    timeout_ms: int = BROWSER_TIMEOUT_MS,
    headless: bool = BROWSER_HEADLESS,
    session: PersistentBrowserSession | None = None,
) -> str:
    """Fetch a Royal Road page through Playwright and return rendered HTML.

    The persistent context lets a headed challenge be solved once and reused
    across chapter requests. Raises the same typed errors as the requests path
    when the browser cannot produce a non-challenge page.
    """
    browser = session or _session
    browser.headless = headless

    def is_ready(page: Any, html: str) -> bool:
        return not is_royalroad_challenge_page(html) and _browser_has_ready_content(page)

    try:
        html = browser.fetch_html(
            url,
            timeout_ms=timeout_ms,
            is_ready=is_ready,
            on_wait=_prompt_for_browser_challenge,
            raise_on_timeout=True,
            # A challenge can keep the page from reaching a load event; poll
            # for content before treating navigation as fatal.
            tolerate_navigation_errors=True,
        )
    except BrowserTimeoutError as exc:
        if is_royalroad_challenge_page(exc.html):
            raise RoyalRoadChallengeError(
                f"Royal Road still returned a challenge/interstitial page "
                f"in the browser for {url}",
                url=url,
            ) from exc
        raise RoyalRoadFetchError(
            f"Timed out waiting for Royal Road content in the browser "
            f"for {url}",
            url=url,
        ) from exc
    except (RoyalRoadFetchError, RoyalRoadChallengeError):
        raise
    except Exception as exc:
        raise RoyalRoadFetchError(
            f"Playwright fallback failed for {url}: {exc}", url=url
        ) from exc

    if is_royalroad_challenge_page(html):
        raise RoyalRoadChallengeError(
            f"Royal Road returned a challenge/interstitial page "
            f"in the browser for {url}",
            url=url,
        )

    logger.debug(
        "Royal Road browser fetched %d bytes from %s", len(html), url
    )
    return html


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
    session: requests.Session | None = None,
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
    session: requests.Session | None = None,
    timeout: int = REQUEST_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    retry_backoff: float = RETRY_BACKOFF,
    fallback: bool = False,
    headless: bool | None = None,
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
    except RoyalRoadChallengeError:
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
    session: requests.Session | None = None,
    timeout: int = REQUEST_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    retry_backoff: float = RETRY_BACKOFF,
    fallback: bool = False,
    headless: bool | None = None,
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
    session: requests.Session | None = None,
    timeout: int = REQUEST_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    retry_backoff: float = RETRY_BACKOFF,
    fallback: bool = False,
    headless: bool | None = None,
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
    delay: float | None = None,
    jitter: float | None = None,
) -> tuple[float, float]:
    """Resolve Royal Road chapter-loop delay/jitter values.

    Explicit ``delay``/``jitter`` values win. Otherwise source defaults are used
    for normal mode and the shared fast-mode defaults for ``fast_mode=True``.
    """
    return _resolve_source_pacing(
        "royalroad",
        fast_mode=fast_mode,
        delay=delay,
        jitter=jitter,
    )


def wait_between_chapter_requests(
    fast_mode: bool = False,
    delay: float | None = None,
    jitter: float | None = None,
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
