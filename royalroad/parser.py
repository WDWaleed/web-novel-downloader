"""Royal Road HTML parsing and URL helpers.

M1.2 provides URL reference parsing. M2 and M3 add fiction metadata,
table-of-contents row parsing, and chapter body extraction. Selector defaults
live in :mod:`royalroad.config`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urljoin, urlsplit

from royalroad.config import BASE_URL

_FICTION_PATH_RE = re.compile(
    r"/fiction/(?P<fiction_id>\d+)/(?P<fiction_slug>[A-Za-z0-9][A-Za-z0-9_-]*)"
)
_CHAPTER_PATH_RE = re.compile(
    r"/fiction/(?P<fiction_id>\d+)/(?P<fiction_slug>[A-Za-z0-9][A-Za-z0-9_-]*)"
    r"/chapter/(?P<chapter_id>\d+)(?:/(?P<chapter_slug>[A-Za-z0-9][A-Za-z0-9_-]*))?"
)


@dataclass(frozen=True)
class RoyalRoadUrlRef:
    """Stable identifiers extracted from a Royal Road fiction or chapter URL."""

    fiction_id: str
    fiction_slug: str
    fiction_url: str
    chapter_id: str = ""
    chapter_slug: str = ""
    chapter_url: str = ""

    @property
    def is_chapter(self) -> bool:
        """True when the source URL pointed at a chapter page."""
        return bool(self.chapter_id)


def parse_royalroad_url(url: str) -> Optional[RoyalRoadUrlRef]:
    """Parse a Royal Road fiction or chapter URL into stable identifiers.

    Accepts absolute URLs (with or without ``www``), protocol-relative URLs,
    and root-relative paths, because Royal Road TOC links are often relative.
    Query strings and fragments are ignored. Returns ``None`` for other domains
    or malformed paths.
    """
    raw = (url or "").strip()
    if not raw:
        return None

    parts = urlsplit(urljoin(f"{BASE_URL}/", raw))
    if parts.scheme.lower() not in ("http", "https"):
        return None

    host = (parts.hostname or "").lower().rstrip(".")
    if host != "royalroad.com" and not host.endswith(".royalroad.com"):
        return None

    path = parts.path.rstrip("/")
    chapter_match = _CHAPTER_PATH_RE.fullmatch(path)
    if chapter_match:
        fiction_id = chapter_match.group("fiction_id")
        fiction_slug = chapter_match.group("fiction_slug")
        chapter_id = chapter_match.group("chapter_id")
        chapter_slug = chapter_match.group("chapter_slug") or ""
        fiction_url = f"{BASE_URL}/fiction/{fiction_id}/{fiction_slug}"
        chapter_url = f"{fiction_url}/chapter/{chapter_id}"
        if chapter_slug:
            chapter_url += f"/{chapter_slug}"
        return RoyalRoadUrlRef(
            fiction_id=fiction_id,
            fiction_slug=fiction_slug,
            fiction_url=fiction_url,
            chapter_id=chapter_id,
            chapter_slug=chapter_slug,
            chapter_url=chapter_url,
        )

    fiction_match = _FICTION_PATH_RE.fullmatch(path)
    if fiction_match:
        fiction_id = fiction_match.group("fiction_id")
        fiction_slug = fiction_match.group("fiction_slug")
        return RoyalRoadUrlRef(
            fiction_id=fiction_id,
            fiction_slug=fiction_slug,
            fiction_url=f"{BASE_URL}/fiction/{fiction_id}/{fiction_slug}",
        )

    return None
