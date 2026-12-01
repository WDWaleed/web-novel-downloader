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

from fetcher import fetch_page, get_default_session
from royalroad.config import (
    MAX_RETRIES,
    RETRY_BACKOFF,
    REQUEST_TIMEOUT,
)
from royalroad.parser import parse_royalroad_url

logger = logging.getLogger(__name__)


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
    return fetch_page(
        url=url,
        session=client,
        timeout=timeout,
        max_retries=max_retries,
        retry_backoff=retry_backoff,
    )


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
