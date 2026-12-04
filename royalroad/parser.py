"""Royal Road HTML parsing and URL helpers.

M1.2 provides URL reference parsing. M2 and M3 add fiction metadata,
table-of-contents row parsing, and chapter body extraction. Selector defaults
live in :mod:`royalroad.config`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from html import escape
from typing import Optional
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from royalroad.config import (
    BASE_URL,
    SELECTOR_CHAPTER_CONTENT,
    SELECTOR_CHAPTER_CONTENT_FALLBACKS,
    SELECTOR_CHAPTER_CONTENT_REMOVE,
    SELECTOR_CHAPTER_LINK,
    SELECTOR_CHAPTER_NAV_LINKS,
    SELECTOR_CHAPTER_NEXT_TEXT,
    SELECTOR_CHAPTER_PREV_TEXT,
    SELECTOR_CHAPTER_ROWS,
    SELECTOR_CHAPTER_TITLE,
    SELECTOR_FICTION_AUTHOR,
    SELECTOR_FICTION_COVER,
    SELECTOR_FICTION_COVER_FALLBACK,
    SELECTOR_FICTION_DESCRIPTION,
    SELECTOR_FICTION_DESCRIPTION_FALLBACK,
    SELECTOR_FICTION_TITLE,
)

_FICTION_PATH_RE = re.compile(
    r"/fiction/(?P<fiction_id>\d+)/(?P<fiction_slug>[A-Za-z0-9][A-Za-z0-9_-]*)"
)
_CHAPTER_PATH_RE = re.compile(
    r"/fiction/(?P<fiction_id>\d+)/(?P<fiction_slug>[A-Za-z0-9][A-Za-z0-9_-]*)"
    r"/chapter/(?P<chapter_id>\d+)(?:/(?P<chapter_slug>[A-Za-z0-9][A-Za-z0-9_-]*))?"
)
_EMBEDDED_CHAPTERS_RE = re.compile(r"window\.chapters\s*=\s*")

# Royal Road injects a paraphrased anti-piracy notice into the rendered chapter
# DOM as a standalone <span> wrapped in <br> tags. The class name is random per
# chapter and shared with ordinary paragraphs, so detection uses the element
# shape and the notice's semantics instead.
_WATERMARK_PERMISSION_RE = re.compile(
    r"(?i)(?:"
    r"without\s+(?:the\s+)?(?:author['’]s?\s+|their\s+)?"
    r"(?:permission|consent|approval)"
    r"|unapproved"
    r"|did\s+not\s+(?:give\s+)?(?:permission|consent|approval)"
    r"|did\s+not\s+permit"
    r"|not\s+permitted"
    r"|no\s+(?:the\s+)?(?:author['’]s?\s+|their\s+)?"
    r"(?:permission|consent|approval)"
    r"|not\s+permission\s+to\s+copy"
    r"|not\s+been\s+given\s+permission"
    r")"
)
_WATERMARK_AUTHOR_RE = re.compile(
    r"(?i)(?:author|creator|writer|publish|posting|official)"
)
_WATERMARK_READ_RE = re.compile(
    r"(?i)(?:read|support|copy|copied|reproduce|taken|appears|"
    r"comes\s+from|provided|supplied)"
)


class RoyalRoadParseError(ValueError):
    """Base error for Royal Road HTML that cannot be parsed safely."""


class RoyalRoadChapterParseError(RoyalRoadParseError):
    """Raised when a chapter page has no usable title/body content."""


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


@dataclass(frozen=True)
class RoyalRoadNovelInfo:
    """Fiction-level metadata parsed from a Royal Road fiction page.

    M2.2 fills ``total_chapters``/``first_chapter_url`` from the TOC parser;
    metadata parsing leaves them at their empty defaults.
    """

    url: str
    title: str
    author: str = ""
    description: str = ""
    cover_url: str = ""
    fiction_id: str = ""
    fiction_slug: str = ""
    total_chapters: int = 0
    first_chapter_url: str = ""


@dataclass(frozen=True)
class RoyalRoadChapterMeta:
    """One chapter row from a Royal Road fiction table of contents."""

    fiction_id: str
    fiction_slug: str
    chapter_id: str
    chapter_slug: str
    ordinal: int
    title: str
    chapter_url: str
    release_text: str = ""


@dataclass(frozen=True)
class RoyalRoadChapter:
    """A parsed Royal Road chapter: TOC identity plus cleaned prose HTML."""

    meta: RoyalRoadChapterMeta
    title: str
    body_html: str


@dataclass(frozen=True)
class RoyalRoadChapterNavigation:
    """Next/previous chapter links parsed from a chapter page's navigation."""

    chapter_url: str
    previous_url: str = ""
    next_url: str = ""

    @property
    def has_previous(self) -> bool:
        """True when the page exposes an enabled previous-chapter link."""
        return bool(self.previous_url)

    @property
    def has_next(self) -> bool:
        """True when the page exposes an enabled next-chapter link."""
        return bool(self.next_url)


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


def _clean_text(node) -> str:
    """Return collapsed, non-breaking-space-free text for a soup node or string."""
    if node is None:
        return ""
    if isinstance(node, str):
        text = node.replace("\xa0", " ")
    else:
        text = node.get_text(" ", strip=True).replace("\xa0", " ")
    return " ".join(text.split())


def _meta_content(soup: BeautifulSoup, selector: str) -> str:
    """Read and trim a ``<meta content="...">`` value."""
    node = soup.select_one(selector)
    if node is None:
        return ""
    return str(node.get("content") or "").strip()


def _http_url(base_url: str, raw_url: str) -> str:
    """Resolve ``raw_url`` against ``base_url``, rejecting non-HTTP schemes."""
    raw_url = (raw_url or "").strip()
    if not raw_url:
        return ""
    resolved = urljoin(base_url, raw_url)
    parts = urlsplit(resolved)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        return ""
    return resolved


def _extract_description(soup: BeautifulSoup) -> str:
    """Plain-text fiction description, one paragraph per block."""
    node = soup.select_one(SELECTOR_FICTION_DESCRIPTION)
    if node is None:
        node = soup.select_one(SELECTOR_FICTION_DESCRIPTION_FALLBACK)
    if node is None:
        return ""

    for junk in node.select("script, style"):
        junk.decompose()

    paragraphs = [_clean_text(paragraph) for paragraph in node.find_all("p")]
    if not paragraphs:
        paragraphs = [_clean_text(node)]
    return "\n\n".join(paragraph for paragraph in paragraphs if paragraph)


def parse_royalroad_fiction_info(html: str, base_url: str) -> RoyalRoadNovelInfo:
    """Parse fiction-level metadata from a Royal Road fiction page.

    ``base_url`` may be the fiction URL or any chapter URL for the same
    fiction; it supplies the stable fiction identity and the base for relative
    cover URLs. Missing optional fields (author, description, cover) are
    returned as empty strings rather than failing the parse.

    Raises:
        ValueError: If ``base_url`` is not a Royal Road fiction/chapter URL.
    """
    ref = parse_royalroad_url(base_url)
    if ref is None:
        raise ValueError(f"not a Royal Road fiction URL: {base_url!r}")

    soup = BeautifulSoup(html or "", "html.parser")

    title = _clean_text(soup.select_one(SELECTOR_FICTION_TITLE))
    if not title:
        title = _meta_content(soup, 'meta[property="og:title"]')
    if not title:
        title = _meta_content(soup, 'meta[name="twitter:title"]')
    if not title:
        page_title = _clean_text(soup.title)
        title = re.sub(r"\s*\|\s*Royal Road\s*$", "", page_title, flags=re.I)

    author_node = soup.select_one(SELECTOR_FICTION_AUTHOR)
    if author_node is None:
        author_node = soup.select_one("h4 a[href*='/profile/']")
    author = _clean_text(author_node)
    if not author:
        author = re.sub(r"^by\s+", "", _clean_text(soup.select_one("h4")), flags=re.I)

    cover_node = soup.select_one(SELECTOR_FICTION_COVER)
    if cover_node is None:
        cover_node = soup.select_one(SELECTOR_FICTION_COVER_FALLBACK)
    cover_raw = ""
    if cover_node is not None:
        cover_raw = str(cover_node.get("src") or cover_node.get("data-src") or "")
    if not cover_raw:
        cover_raw = _meta_content(soup, 'meta[property="og:image"]')
    cover_url = _http_url(ref.fiction_url, cover_raw)

    return RoyalRoadNovelInfo(
        url=ref.fiction_url,
        title=title,
        author=author,
        description=_extract_description(soup),
        cover_url=cover_url,
        fiction_id=ref.fiction_id,
        fiction_slug=ref.fiction_slug,
    )


def _parse_table_chapter_rows(
    soup: BeautifulSoup, ref: RoyalRoadUrlRef
) -> list[RoyalRoadChapterMeta]:
    """Parse chapter rows out of the rendered table of contents."""
    chapters: list[RoyalRoadChapterMeta] = []
    seen: set[str] = set()

    for row in soup.select(SELECTOR_CHAPTER_ROWS):
        cells = row.find_all("td")
        link = (
            cells[0].select_one(SELECTOR_CHAPTER_LINK)
            if cells
            else row.select_one(SELECTOR_CHAPTER_LINK)
        )
        href = str(link.get("href") or "") if link is not None else ""

        link_ref = parse_royalroad_url(href) if href else None
        chapter_ref = link_ref if link_ref and link_ref.is_chapter else None
        if chapter_ref is None:
            fallback_href = str(row.get("data-url") or "")
            chapter_ref = (
                parse_royalroad_url(fallback_href) if fallback_href else None
            )

        if (
            chapter_ref is None
            or not chapter_ref.is_chapter
            or chapter_ref.fiction_id != ref.fiction_id
            or chapter_ref.chapter_id in seen
        ):
            continue

        title = _clean_text(link) if chapter_ref is link_ref else ""
        if not title and cells:
            title = _clean_text(cells[0])

        release_text = _clean_text(cells[-1]) if len(cells) >= 2 else ""
        if not release_text:
            time_node = row.select_one("time")
            if time_node is not None:
                release_text = _clean_text(time_node.parent) or _clean_text(time_node)

        seen.add(chapter_ref.chapter_id)
        chapters.append(
            RoyalRoadChapterMeta(
                fiction_id=chapter_ref.fiction_id,
                fiction_slug=chapter_ref.fiction_slug,
                chapter_id=chapter_ref.chapter_id,
                chapter_slug=chapter_ref.chapter_slug,
                ordinal=len(chapters) + 1,
                title=title,
                chapter_url=chapter_ref.chapter_url,
                release_text=release_text,
            )
        )

    return chapters


def _parse_embedded_chapter_index(
    html: str, ref: RoyalRoadUrlRef
) -> list[RoyalRoadChapterMeta]:
    """Parse Royal Road's inline ``window.chapters`` index when present.

    Some layouts paginate the visible table while the inline JSON still holds
    the complete reading order. Entries are validated with the same URL rules
    as table rows so malformed or foreign entries are ignored.
    """
    match = _EMBEDDED_CHAPTERS_RE.search(html or "")
    if match is None:
        return []

    try:
        entries, _ = json.JSONDecoder().raw_decode(html, match.end())
    except (TypeError, ValueError):
        return []
    if not isinstance(entries, list):
        return []

    chapters: list[RoyalRoadChapterMeta] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue

        chapter_ref = parse_royalroad_url(str(entry.get("url") or ""))
        if (
            chapter_ref is None
            or not chapter_ref.is_chapter
            or chapter_ref.fiction_id != ref.fiction_id
            or chapter_ref.chapter_id in seen
        ):
            continue

        seen.add(chapter_ref.chapter_id)
        title_value = entry.get("title")
        title = _clean_text(title_value) if isinstance(title_value, str) else ""
        chapters.append(
            RoyalRoadChapterMeta(
                fiction_id=chapter_ref.fiction_id,
                fiction_slug=chapter_ref.fiction_slug,
                chapter_id=chapter_ref.chapter_id,
                chapter_slug=chapter_ref.chapter_slug,
                ordinal=len(chapters) + 1,
                title=title,
                chapter_url=chapter_ref.chapter_url,
                release_text="",
            )
        )

    return chapters


def _merge_chapter_sources(
    table_chapters: list[RoyalRoadChapterMeta],
    embedded_chapters: list[RoyalRoadChapterMeta],
) -> list[RoyalRoadChapterMeta]:
    """Prefer table display data while filling gaps from the embedded index."""
    if not embedded_chapters:
        return table_chapters
    if not table_chapters:
        return embedded_chapters
    if len(embedded_chapters) <= len(table_chapters):
        return table_chapters

    by_id = {chapter.chapter_id: chapter for chapter in table_chapters}
    merged: list[RoyalRoadChapterMeta] = []
    seen: set[str] = set()

    for embedded in embedded_chapters:
        if embedded.chapter_id in seen:
            continue
        seen.add(embedded.chapter_id)
        chapter = by_id.get(embedded.chapter_id, embedded)
        merged.append(replace(chapter, ordinal=len(merged) + 1))

    for chapter in table_chapters:
        if chapter.chapter_id in seen:
            continue
        seen.add(chapter.chapter_id)
        merged.append(replace(chapter, ordinal=len(merged) + 1))

    return merged


def parse_royalroad_chapter_index(
    html: str, fiction_url: str
) -> list[RoyalRoadChapterMeta]:
    """Parse a fiction page table of contents into reading-order chapters.

    Each row's first cell supplies the chapter title link; rows without a
    usable title link fall back to the row's ``data-url`` attribute. Rows that
    do not resolve to a chapter of ``fiction_url`` are skipped, and duplicate
    chapter IDs keep their first occurrence.

    When the rendered table is paginated, the inline ``window.chapters`` JSON
    is used to fill in the omitted chapters. Table titles and release text are
    kept for chapters present in both sources.

    Raises:
        ValueError: If ``fiction_url`` is not a Royal Road fiction/chapter URL.
    """
    ref = parse_royalroad_url(fiction_url)
    if ref is None:
        raise ValueError(f"not a Royal Road fiction URL: {fiction_url!r}")

    soup = BeautifulSoup(html or "", "html.parser")
    table_chapters = _parse_table_chapter_rows(soup, ref)
    embedded_chapters = _parse_embedded_chapter_index(html or "", ref)
    return _merge_chapter_sources(table_chapters, embedded_chapters)


def _select_chapter_content(soup: BeautifulSoup):
    """Return the chapter prose container, trying guarded fallback selectors."""
    content = soup.select_one(SELECTOR_CHAPTER_CONTENT)
    if content is not None:
        return content

    for selector in SELECTOR_CHAPTER_CONTENT_FALLBACKS:
        content = soup.select_one(selector)
        if content is not None:
            return content
    return None


def _looks_like_royalroad_watermark(text: str) -> bool:
    """Return True when ``text`` matches Royal Road's anti-piracy notice."""
    text = _clean_text(text)
    if not 60 <= len(text) <= 500:
        return False
    return bool(
        _WATERMARK_PERMISSION_RE.search(text)
        and _WATERMARK_AUTHOR_RE.search(text)
        and _WATERMARK_READ_RE.search(text)
    )


def _is_royalroad_watermark_node(node: Tag) -> bool:
    """Return True for a ``<br>``-wrapped standalone anti-piracy notice."""
    if node.name != "span":
        return False

    child_tags = [child for child in node.children if isinstance(child, Tag)]
    if len(child_tags) != 2 or any(child.name != "br" for child in child_tags):
        return False

    return _looks_like_royalroad_watermark(node.get_text(" ", strip=True))


def strip_royalroad_watermarks(content: Tag) -> int:
    """Remove Royal Road's injected anti-piracy notices from ``content``.

    The notice is a standalone ``<span>`` wrapped in exactly two ``<br>`` tags
    and uses a paraphrased sentence, so detection uses that shape plus the
    notice's semantics. Royal Road's random per-chapter class is deliberately
    ignored, and ordinary prose paragraphs are left alone.

    Returns:
        The number of notice blocks removed.
    """
    removed = 0
    for node in list(content.find_all("span")):
        if node.parent is None:
            continue
        if _is_royalroad_watermark_node(node):
            node.decompose()
            removed += 1
    return removed


def _remove_empty_prose_containers(content: Tag) -> None:
    """Drop empty wrappers left after junk or watermark removal."""
    for node in content.find_all(["p", "span", "div"]):
        if node.parent is None:
            continue
        if node.find(["img", "hr"]) is not None:
            continue
        if not _clean_text(node):
            node.decompose()


def _clean_chapter_body(content) -> str:
    """Remove non-prose containers from ``content`` and preserve prose HTML.

    Royal Road paragraphs may carry random presentation classes. The cleaner
    only removes scripts, ads, author-note/portlet blocks, injected anti-piracy
    notices, and empty wrappers; inline formatting and separators inside the
    surviving prose are untouched.
    """
    for selector in SELECTOR_CHAPTER_CONTENT_REMOVE:
        for junk in content.select(selector):
            junk.decompose()

    strip_royalroad_watermarks(content)
    _remove_empty_prose_containers(content)

    if not _clean_text(content):
        return ""

    if content.find("p") is not None:
        return content.decode_contents().strip()

    # Fallback for templates that use plain text or non-paragraph blocks.
    text = content.get_text("\n", strip=True).replace("\xa0", " ")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(f"<p>{escape(line)}</p>" for line in lines if line)


def parse_royalroad_chapter(
    html: str, meta: RoyalRoadChapterMeta
) -> RoyalRoadChapter:
    """Parse a Royal Road chapter page into a clean prose chapter.

    The chapter title comes from the page ``h1`` (falling back to ``meta.title``
    and document metadata). The body is taken from ``.chapter-content`` or a
    guarded fallback container, with non-prose blocks removed.

    Raises:
        TypeError: If ``meta`` is not a :class:`RoyalRoadChapterMeta`.
        RoyalRoadChapterParseError: If the chapter content container is missing
            or contains no usable prose.
    """
    if not isinstance(meta, RoyalRoadChapterMeta):
        raise TypeError("meta must be a RoyalRoadChapterMeta")

    soup = BeautifulSoup(html or "", "html.parser")
    content = _select_chapter_content(soup)
    if content is None:
        chapter_ref = meta.chapter_url or meta.chapter_id or "unknown chapter"
        raise RoyalRoadChapterParseError(
            f"Royal Road chapter content container missing for {chapter_ref!r}"
        )

    body_html = _clean_chapter_body(content)
    if not body_html:
        chapter_ref = meta.chapter_url or meta.chapter_id or "unknown chapter"
        raise RoyalRoadChapterParseError(
            f"Royal Road chapter content is empty for {chapter_ref!r}"
        )

    title = _clean_text(soup.select_one(SELECTOR_CHAPTER_TITLE))
    if not title:
        title = _clean_text(meta.title)
    if not title:
        title = _meta_content(soup, 'meta[property="og:title"]')

    return RoyalRoadChapter(meta=meta, title=title, body_html=body_html)


def parse_royalroad_chapter_navigation(
    html: str, chapter_url: str
) -> RoyalRoadChapterNavigation:
    """Parse next/previous chapter links by their visible anchor text.

    Disabled previous/next controls render as ``<button>`` elements with no
    ``href``, so the first chapter naturally yields an empty ``previous_url``.
    Links pointing outside the same fiction, non-chapter links, and malformed
    hrefs are ignored.

    Raises:
        ValueError: If ``chapter_url`` is not a Royal Road chapter URL.
    """
    ref = parse_royalroad_url(chapter_url)
    if ref is None or not ref.is_chapter:
        raise ValueError(f"not a Royal Road chapter URL: {chapter_url!r}")

    soup = BeautifulSoup(html or "", "html.parser")
    previous_url = ""
    next_url = ""
    next_text = SELECTOR_CHAPTER_NEXT_TEXT.casefold()
    previous_text = SELECTOR_CHAPTER_PREV_TEXT.casefold()

    for anchor in soup.select(SELECTOR_CHAPTER_NAV_LINKS):
        anchor_text = _clean_text(anchor).casefold()
        target_ref = parse_royalroad_url(str(anchor.get("href") or ""))
        if (
            target_ref is None
            or not target_ref.is_chapter
            or target_ref.fiction_id != ref.fiction_id
        ):
            continue

        if not next_url and next_text in anchor_text:
            next_url = target_ref.chapter_url
        elif not previous_url and previous_text in anchor_text:
            previous_url = target_ref.chapter_url

        if next_url and previous_url:
            break

    return RoyalRoadChapterNavigation(
        chapter_url=ref.chapter_url,
        previous_url=previous_url,
        next_url=next_url,
    )
