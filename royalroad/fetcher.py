"""Royal Road HTTP fetching and pacing helpers.

The baseline uses the shared ``requests`` session and retry policy from the
top-level :mod:`fetcher` module. Royal Road-specific timeouts, headers, and
future challenge handling stay isolated here so Novelight/Fenrir Realm fetch
paths remain unchanged. Playwright fallback remains deferred to M9 (A2/D14).
"""

from __future__ import annotations

import logging
from typing import Optional

import requests

from fetcher import fetch_page, get_default_session, sleep_with_jitter
from royalroad.config import (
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


def _fetch_html(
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


def fetch_fiction_page(
    url: str,
    *,
    session: Optional[requests.Session] = None,
    timeout: int = REQUEST_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    retry_backoff: float = RETRY_BACKOFF,
) -> str:
    """Fetch a Royal Road fiction page and return its HTML.

    The URL is validated and canonicalized before fetching.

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
    )


def fetch_chapter_page(
    url: str,
    *,
    session: Optional[requests.Session] = None,
    timeout: int = REQUEST_TIMEOUT,
    max_retries: int = MAX_RETRIES,
    retry_backoff: float = RETRY_BACKOFF,
) -> str:
    """Fetch a Royal Road chapter page and return its HTML.

    The URL is validated and canonicalized before fetching.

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
