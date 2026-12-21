"""
HTML parser for Fenrir Realm.com chapter pages and series overview pages.
Extracts title, body, and novel metadata using BeautifulSoup.
"""

from __future__ import annotations

import html as html_module
import logging
import re
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from fenrirealm.config import (
    BASE_URL,
    SELECTOR_CHAPTER_VIEW,
    SELECTOR_CONTENT,
    SELECTOR_TITLE,
)
from parser import Chapter, ChapterMeta, NovelInfo  # reuse existing dataclasses

logger = logging.getLogger(__name__)

_SITE_TITLE = "fenrir realm"
_STATUS_KEYWORDS = (
    "ongoing",
    "completed",
    "hiatus",
    "dropped",
    "releasing",
    "cancelled",
    "canceled",
    "finished",
)
_HIDDEN_CLASS_TOKENS = {
    "hidden",
    "sr-only",
    "invisible",
    "visually-hidden",
}
_CHAPTER_LABEL_RE = re.compile(r"\bch(?:apter)?\.?\s*\d+\b", re.IGNORECASE)
_LOADING_SELECTOR = (
    '[data-slot="skeleton"], .animate-pulse, [aria-busy="true"]'
)
_CHAPTER_SCOPE_SELECTORS = (
    "#panel-chapters",
    "#list-chapter",
    "[data-chapter-list]",
    ".chapter-list",
)
_EMPTY_CHAPTER_PHRASES = (
    "no chapters",
    "no released chapters",
    "no chapter has",
    "no chapter is",
    "no chapter available",
    "no chapter found",
)

IndexStatus = Literal["loaded", "empty", "loading", "unavailable"]


@dataclass(frozen=True, slots=True)
class FenrirChapterEntry:
    chapter_number: int
    source_url: str
    label: str


@dataclass(frozen=True, slots=True)
class FenrirChapterIndexState:
    status: IndexStatus
    entries: tuple[FenrirChapterEntry, ...] = ()

    @property
    def available(self) -> bool:
        return self.status in {"loaded", "empty"}

    @property
    def chapter_count(self) -> int | None:
        if not self.available:
            return None
        return len(self.entries)


def parse_fenrirealm_chapter(
    html: str,
    chapter_number: int,
    url: str,
) -> Chapter | None:
    """
    Parse a rendered Fenrir Realm chapter page.
    Returns None if the chapter does not exist (404-equivalent: no chapter-view div).
    """
    soup = BeautifulSoup(html, "html.parser")

    chapter_view = soup.select_one(SELECTOR_CHAPTER_VIEW)
    if not chapter_view:
        logger.info("No chapter-view found — chapter %d does not exist.", chapter_number)
        return None

    # Extract title
    h2 = chapter_view.select_one(SELECTOR_TITLE)
    raw_title = h2.get_text(strip=True) if h2 else f"Chapter {chapter_number}"

    # Extract content
    reader_area = (
        chapter_view.select_one(SELECTOR_CONTENT)
        or chapter_view.select_one("div[role='region'].reader-area")
        or chapter_view.select_one("div.reader-area")
    )
    if not reader_area:
        logger.warning("div.reader-area missing for chapter %d.", chapter_number)
        return None

    # Remove scripts, styles, iframes, ads, and challenge widgets
    for junk in reader_area.select(
        "script, style, noscript, iframe, .ad, .ads, [data-testid='unlock-visible-challenge'], [data-testid='turnstile-widget']"
    ):
        junk.decompose()

    # Collect paragraphs
    paragraphs: list[str] = []
    p_tags = reader_area.find_all("p")
    if p_tags:
        for p in p_tags:
            text = p.get_text(strip=True).replace("\xa0", "")
            if text:
                paragraphs.append(f"<p>{p.decode_contents().strip()}</p>")
    else:
        # Fallback: treat newline-separated lines as paragraphs. Escape the
        # decoded text so literal &, <, and > cannot break the saved markup.
        for line in reader_area.get_text().split("\n"):
            line = line.strip().replace("\xa0", "")
            if line:
                paragraphs.append(f"<p>{html_module.escape(line)}</p>")

    body_html = "\n".join(paragraphs)

    # Build ChapterMeta — Fenrir Realm has no volume concept; volume=0 marks flat chapter
    meta = ChapterMeta(
        chapter_id=str(chapter_number),
        volume=0,
        chapter_number=str(chapter_number),
        title=raw_title,
        raw_title=raw_title,
        url=url,
        is_locked=False,
    )

    display_title = f"Ch. {chapter_number} - {raw_title}" if raw_title else f"Ch. {chapter_number}"

    return Chapter(
        meta=meta,
        body_html=body_html,
        display_title=display_title,
        ordinal=chapter_number,
    )


# Explicit end markers only. Generic "404"/"not found" pages are transient
# gaps: Fenrir has no index, so a single miss must not truncate the series.
END_OF_SERIES_SIGNALS: tuple[str, ...] = (
    "no more chapters",
    "no further chapters",
    "you have reached the end",
    "reached the end of the series",
    "end of the series",
    "series has ended",
    "series is complete",
    "this is the last chapter",
)


def is_end_of_series(html: str) -> bool:
    """Return True only when the page carries an explicit end-of-series marker.

    A page without ``div.chapter-view`` is not enough: generic error and
    "not found" pages are treated as transient gaps by the caller so the
    ``MAX_GAP`` tolerance can advance past them.
    """
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one(SELECTOR_CHAPTER_VIEW):
        return False
    page_text = soup.get_text(separator=" ", strip=True).lower()
    return any(signal in page_text for signal in END_OF_SERIES_SIGNALS)


def _normalize_series_url(url_or_slug: str) -> str:
    """Convert a slug, chapter URL, or series URL into a canonical Fenrir Realm series URL."""
    s = url_or_slug.strip().rstrip("/")
    # Extract series slug if URL has /series/<slug>
    m = re.search(r"/series/([a-zA-Z0-9_-]+)", s)
    if m:
        slug = m.group(1).strip()
        return f"{BASE_URL}/series/{slug}"
    if "/" not in s:
        # bare slug
        return f"{BASE_URL}/series/{s}"
    if s.startswith("http://") or s.startswith("https://"):
        return s
    return f"{BASE_URL}{s if s.startswith('/') else '/' + s}"


def _clean_text(value: str) -> str:
    return " ".join((value or "").split())


def _is_hidden(element: Any) -> bool:
    current = element
    while current is not None and getattr(current, "name", None) not in (None, "[document]"):
        if current.has_attr("hidden"):
            return True
        if str(current.get("aria-hidden") or "").strip().lower() == "true":
            return True
        classes = {
            str(token).strip().lower()
            for token in (current.get("class") or [])
        }
        if classes & _HIDDEN_CLASS_TOKENS:
            return True
        style = str(current.get("style") or "").replace(" ", "").lower()
        if "display:none" in style or "visibility:hidden" in style:
            return True
        current = current.parent
    return False


def _title_candidate(value: str) -> str:
    text = _clean_text(value)
    if not text or text.lower() in {_SITE_TITLE, f"{_SITE_TITLE}.com"}:
        return ""
    return text


def _http_cover_url(raw: str, base_url: str) -> str:
    candidate = (raw or "").strip()
    if not candidate or candidate.lower().startswith("data:"):
        return ""
    resolved = urljoin(base_url or BASE_URL, candidate)
    parts = urlsplit(resolved)
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return ""
    return resolved


def _user_links(container: Any) -> list[Any]:
    links: list[Any] = []
    for anchor in container.select("a[href]"):
        href = str(anchor.get("href") or "").strip()
        if urlsplit(href).path.startswith("/user/"):
            links.append(anchor)
    return links


def _series_base(url: str) -> tuple[str, str] | None:
    """Return ``(base_url, slug)`` when ``url`` is an HTTP(S) series URL."""
    raw = (url or "").strip()
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return None
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if (
        scheme not in {"http", "https"}
        or not host
        or parts.username
        or parts.password
    ):
        return None
    match = re.match(r"^/series/([A-Za-z0-9_-]+)(?:/|$)", parts.path)
    if not match:
        return None
    netloc = host if port is None else f"{host}:{port}"
    return f"{scheme}://{netloc}", match.group(1)


def _chapter_link(
    href: str, base_url: str, slug: str
) -> tuple[int, str] | None:
    candidate = (href or "").strip()
    if not candidate or "?" in candidate or "#" in candidate:
        return None
    base_parts = urlsplit(base_url)
    try:
        resolved = urljoin(base_url.rstrip("/") + "/", candidate)
        parts = urlsplit(resolved)
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme.lower() not in {"http", "https"}
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        return None
    if (parts.hostname or "").lower() != (base_parts.hostname or "").lower():
        return None
    try:
        if port != base_parts.port:
            return None
    except ValueError:
        return None
    path_re = re.compile(rf"^/series/{re.escape(slug)}/([0-9]+)/?$")
    match = path_re.match(parts.path)
    if not match:
        return None
    number = int(match.group(1))
    canonical = (
        f"{parts.scheme.lower()}://{parts.netloc.lower()}"
        f"/series/{slug}/{number}"
    )
    return number, canonical


def _entry_label(anchor: Any, number: int) -> str:
    labels: list[str] = []
    for span in anchor.select("div > span"):
        if _is_hidden(span):
            continue
        text = _clean_text(span.get_text(" ", strip=True))
        if text:
            labels.append(text)
    for text in labels:
        if _CHAPTER_LABEL_RE.search(text):
            return text
    if labels:
        return labels[0]
    return f"Ch. {number}"


def _visible_grids(soup: BeautifulSoup) -> list[Any]:
    return [
        grid for grid in soup.select("div.grid-chapter") if not _is_hidden(grid)
    ]


def _index_entries(
    grids: list[Any], base_url: str, slug: str
) -> list[FenrirChapterEntry]:
    by_number: dict[int, FenrirChapterEntry] = {}
    for grid in grids:
        for anchor in grid.select("a.btn-chapter"):
            if _is_hidden(anchor):
                continue
            parsed = _chapter_link(
                str(anchor.get("href") or ""), base_url, slug
            )
            if parsed is None:
                continue
            number, source_url = parsed
            if number in by_number:
                continue
            by_number[number] = FenrirChapterEntry(
                chapter_number=number,
                source_url=source_url,
                label=_entry_label(anchor, number),
            )
    return [by_number[number] for number in sorted(by_number)]


def _chapter_scopes(
    soup: BeautifulSoup, grids: list[Any]
) -> list[Any]:
    scopes: list[Any] = []
    seen: set[int] = set()
    for selector in _CHAPTER_SCOPE_SELECTORS:
        for element in soup.select(selector):
            if _is_hidden(element) or id(element) in seen:
                continue
            seen.add(id(element))
            scopes.append(element)
    if not scopes:
        scopes.extend(grids)
    return scopes


def _is_loading_marker(element: Any) -> bool:
    classes = {
        str(token).strip().lower()
        for token in (element.get("class") or [])
    }
    return (
        str(element.get("data-slot") or "").strip().lower() == "skeleton"
        or "animate-pulse" in classes
        or str(element.get("aria-busy") or "").strip().lower() == "true"
    )


def _has_loading_marker(scopes: list[Any], soup: BeautifulSoup) -> bool:
    roots = scopes or [soup]
    for root in roots:
        if _is_loading_marker(root) and not _is_hidden(root):
            return True
        for marker in root.select(_LOADING_SELECTOR):
            if not _is_hidden(marker):
                return True
    return False


def _visible_text(root: Any) -> str:
    pieces: list[str] = []
    for text in root.find_all(string=True):
        parent = getattr(text, "parent", None)
        if parent is None or getattr(parent, "name", None) in {
            "script",
            "style",
            "noscript",
        }:
            continue
        if _is_hidden(parent):
            continue
        cleaned = _clean_text(str(text))
        if cleaned:
            pieces.append(cleaned)
    return " ".join(pieces).lower()


def _has_explicit_empty_state(
    grids: list[Any], scopes: list[Any]
) -> bool:
    has_empty_grid = bool(grids) and all(
        not grid.find_all("a") for grid in grids
    )
    if has_empty_grid:
        return True
    for scope in scopes:
        for marker in scope.select('[data-slot="empty"], [data-empty="true"]'):
            if not _is_hidden(marker):
                return True
        text = _visible_text(scope)
        if any(phrase in text for phrase in _EMPTY_CHAPTER_PHRASES):
            return True
    return False


def _chapter_index_state_from_soup(
    soup: BeautifulSoup, url: str
) -> FenrirChapterIndexState:
    base = _series_base(url)
    if base is None:
        return FenrirChapterIndexState("unavailable")
    base_url, slug = base
    grids = _visible_grids(soup)
    entries = _index_entries(grids, base_url, slug)
    if entries:
        return FenrirChapterIndexState("loaded", tuple(entries))
    scopes = _chapter_scopes(soup, grids)
    if _has_loading_marker(scopes, soup):
        return FenrirChapterIndexState("loading")
    if _has_explicit_empty_state(grids, scopes):
        return FenrirChapterIndexState("empty")
    return FenrirChapterIndexState("unavailable")


def parse_fenrirealm_chapter_index_state(
    html: str, url: str
) -> FenrirChapterIndexState:
    """Return the rendered chapter grid's state and deduplicated entries."""
    soup = BeautifulSoup(html or "", "html.parser")
    return _chapter_index_state_from_soup(soup, url)


def parse_fenrirealm_chapter_index(
    html: str, url: str
) -> list[FenrirChapterEntry]:
    """Parse visible ``div.grid-chapter`` chapter entries sorted by number."""
    return list(parse_fenrirealm_chapter_index_state(html, url).entries)


_SERIES_CHAPTER_LINK_RE = re.compile(r"/series/[^/]+/(\d+)(?:/|$)")


def parse_fenrirealm_chapter_numbers(html: str, url: str) -> list[int]:
    """Return the sorted chapter numbers listed on a series overview page.

    Reads the rendered chapter grid first and falls back to legacy
    ``/series/<slug>/<n>`` links when the grid carries no entries.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    index_state = _chapter_index_state_from_soup(soup, url)
    numbers: set[int] = set()
    if index_state.available:
        numbers.update(entry.chapter_number for entry in index_state.entries)
    else:
        for anchor in soup.select("a[href*='/series/'][href*='/']"):
            if _is_hidden(anchor):
                continue
            match = _SERIES_CHAPTER_LINK_RE.search(str(anchor.get("href") or ""))
            if match:
                numbers.add(int(match.group(1)))
    return sorted(numbers)


def has_fenrirealm_legacy_chapter_links(html: str) -> bool:
    """Return True when visible legacy ``/series/<slug>/<n>`` links exist."""
    soup = BeautifulSoup(html or "", "html.parser")
    pattern = re.compile(r"/series/[^/]+/\d+(?:/|$)")
    for anchor in soup.select("a[href*='/series/'][href*='/']"):
        if _is_hidden(anchor):
            continue
        if pattern.search(str(anchor.get("href") or "")):
            return True
    return False


def parse_fenrirealm_series_info(html: str, url: str) -> NovelInfo:
    """
    Parse a rendered Fenrir Realm series overview page and return a ``NovelInfo``
    instance populated with as many fields as the page exposes.

    Selector strategy (current markup first, legacy fallbacks last):
    - Title:        #series-title, non-hidden novel heading, cleaned <title>,
                    then og:title meta
    - Description:  .synopsis, .description, article, then og:description meta
    - Cover URL:    meta[property="og:image"], then non-placeholder lazy target
                    with an HTTP(S) data-src/src
    - Genres/Tags:  .genre a, .tag a, .genres a, .tags a
    - Author:       #series-info / #series-badges user links, then legacy classes
    - Status:       #series-badges / #series-info badge text, then legacy classes
    - Translators:  scoped .translator/.team containers, then legacy classes
    - Chapter count / range: chapter list links or list items
    """
    soup = BeautifulSoup(html, "html.parser")
    base_url = url or BASE_URL

    # ── Title ──────────────────────────────────────────────────────────────
    title = ""
    series_title = soup.select_one("#series-title")
    if series_title:
        title = _title_candidate(series_title.get_text(" ", strip=True))
    if not title:
        st = soup.select_one(".series-title")
        if st and not _is_hidden(st):
            title = _title_candidate(st.get_text(" ", strip=True))
    if not title:
        for heading in soup.find_all("h1"):
            if _is_hidden(heading):
                continue
            if heading.find_parent(["header", "nav", "footer", "aside"]):
                continue
            title = _title_candidate(heading.get_text(" ", strip=True))
            if title:
                break
    if not title and soup.title:
        raw_title = _clean_text(soup.title.get_text(" ", strip=True))
        cleaned_title = re.sub(
            r"\s*[-|–—]\s*Fenrir Realm\s*$",
            "",
            raw_title,
            flags=re.IGNORECASE,
        ).strip()
        if cleaned_title.casefold() == _SITE_TITLE:
            cleaned_title = ""
        if cleaned_title:
            title = _title_candidate(cleaned_title)
    if not title:
        og_title = soup.find("meta", property="og:title")
        if og_title:
            title = _title_candidate(str(og_title.get("content") or ""))

    # ── Description ────────────────────────────────────────────────────────
    description = ""
    for sel in (".synopsis", ".description", ".summary", "article", ".series-desc"):
        desc_el = soup.select_one(sel)
        if desc_el:
            paras = desc_el.find_all("p")
            if paras:
                description = "\n\n".join(
                    p.get_text(strip=True)
                    for p in paras
                    if p.get_text(strip=True)
                )
            else:
                description = desc_el.get_text(separator="\n", strip=True)
            if description:
                break
    if not description:
        og_desc = soup.find("meta", property="og:description")
        if og_desc:
            description = str(og_desc.get("content") or "").strip()
    if not description:
        meta_desc = soup.find("meta", attrs={"name": "description"})
        if meta_desc:
            description = str(meta_desc.get("content") or "").strip()

    # ── Cover Image URL ────────────────────────────────────────────────────
    cover_url = ""
    og_img = soup.find("meta", property="og:image")
    if og_img:
        cover_url = _http_cover_url(
            str(og_img.get("content") or ""), base_url
        )
    if not cover_url:
        seen: set[int] = set()
        for img in [
            *soup.select("img.lazy-image-target"),
            *soup.select(".lazy-image-wrapper img"),
        ]:
            if id(img) in seen:
                continue
            seen.add(id(img))
            classes = {
                str(token).strip().lower()
                for token in (img.get("class") or [])
            }
            if "lazy-image-placeholder" in classes:
                continue
            for attr in ("data-src", "src"):
                raw = img.get(attr)
                if not raw:
                    continue
                cover_url = _http_cover_url(str(raw), base_url)
                if cover_url:
                    break
            if cover_url:
                break

    # ── Author / Translators ───────────────────────────────────────────────
    author = ""
    translators: list[str] = []
    for scope_sel in ("#series-info", "#series-badges"):
        scope = soup.select_one(scope_sel)
        if scope is None:
            continue
        for link in _user_links(scope):
            author = _clean_text(link.get_text(" ", strip=True))
            if author:
                break
        if author:
            break
    if not author:
        for sel in ("#series-info .author", ".novel-author", ".author"):
            author_el = soup.select_one(sel)
            if author_el and not _is_hidden(author_el):
                author = _clean_text(author_el.get_text(" ", strip=True))
                if author:
                    break

    for sel in (
        "#series-info .translator",
        "#series-badges .translator",
        "#series-info .team",
        "#series-badges .team",
        ".translator",
        ".team",
    ):
        for el in soup.select(sel):
            links = el.select("a")
            names = (
                [a.get_text(" ", strip=True) for a in links]
                if links
                else [el.get_text(" ", strip=True)]
            )
            for name in names:
                cleaned = _clean_text(name)
                if cleaned and cleaned not in translators:
                    translators.append(cleaned)
        if translators:
            break

    # ── Genres / Tags ──────────────────────────────────────────────────────
    genres: list[str] = []
    tags: list[str] = []
    for sel in (".genre a", ".genres a", "[class*='genre'] a"):
        for a in soup.select(sel):
            g = a.get_text(strip=True)
            if g and g not in genres:
                genres.append(g)
        if genres:
            break

    for sel in (".tag a", ".tags a", "[class*='tag'] a"):
        for a in soup.select(sel):
            t = a.get_text(strip=True)
            if t and t not in tags:
                tags.append(t)
        if tags:
            break

    # ── Status ─────────────────────────────────────────────────────────────
    status = ""

    def status_from_scope(scope: Any) -> str:
        if scope is None:
            return ""
        for el in scope.select("span, strong, p, li, div"):
            text = _clean_text(el.get_text(" ", strip=True))
            if not text or len(text) > 80:
                continue
            if any(keyword in text.lower() for keyword in _STATUS_KEYWORDS):
                return text
        return ""

    for scope in (
        soup.select_one("#series-badges"),
        soup.select_one("#series-info"),
    ):
        status = status_from_scope(scope)
        if status:
            break
    if not status:
        for sel in (".status", ".badge", ".label"):
            for status_el in soup.select(sel):
                text = _clean_text(status_el.get_text(" ", strip=True))
                if any(
                    keyword in text.lower() for keyword in _STATUS_KEYWORDS
                ):
                    status = text
                    break
            if status:
                break

    # ── Chapter list ───────────────────────────────────────────────────────
    # Prefer the rendered chapter grid; fall back to legacy chapter links only
    # when the page has no loaded/empty grid state.
    index_state = _chapter_index_state_from_soup(soup, base_url)
    chapter_numbers: list[int] = []
    chapter_labels: dict[int, str] = {}
    if index_state.available:
        chapter_numbers = [entry.chapter_number for entry in index_state.entries]
        chapter_labels = {
            entry.chapter_number: entry.label for entry in index_state.entries
        }
    else:
        chapter_links = soup.select("a[href*='/series/'][href*='/']")
        # Keep only links that look like chapter URLs (end with a number)
        _ch_num_re = re.compile(r"/series/[^/]+/(\d+)(?:/|$)")
        for a in chapter_links:
            if _is_hidden(a):
                continue
            href = str(a.get("href") or "")
            m = _ch_num_re.search(href)
            if m:
                number = int(m.group(1))
                chapter_numbers.append(number)
                chapter_labels.setdefault(number, f"Ch. {number}")

    chapter_numbers = sorted(set(chapter_numbers))
    total_chapters = len(chapter_numbers)

    first_chapter_title = ""
    latest_chapter_title = ""
    free_chapter_range = ""

    if chapter_numbers:
        first_number = chapter_numbers[0]
        latest_number = chapter_numbers[-1]
        first_chapter_title = chapter_labels.get(
            first_number, f"Ch. {first_number}"
        )
        latest_chapter_title = chapter_labels.get(
            latest_number, f"Ch. {latest_number}"
        )
        free_chapter_range = (
            f"{first_chapter_title} - {latest_chapter_title} "
            f"({total_chapters:,} chapters)"
        )

    # Derive slug from URL for the book_id field (Fenrir Realm has no numeric book ID)
    slug = ""
    m_slug = re.search(r"/series/([a-zA-Z0-9_-]+)", url)
    if m_slug:
        slug = m_slug.group(1)

    return NovelInfo(
        url=url,
        book_id=slug,          # repurpose book_id as the series slug identifier
        first_chapter_id="1",  # Fenrir Realm chapters start at 1
        title=title or slug or "Unknown",
        author=author,
        description=description,
        cover_url=cover_url,
        genres=genres,
        tags=tags,
        status=status,
        translators=translators,
        total_chapters=total_chapters,
        free_chapters_count=total_chapters,  # all Fenrir Realm chapters are free
        locked_chapters_count=0,
        free_chapter_range=free_chapter_range,
        first_chapter_title=first_chapter_title,
        latest_chapter_title=latest_chapter_title,
    )


def fetch_fenrirealm_info(url_or_slug: str) -> NovelInfo:
    """
    Fetch and parse the Fenrir Realm series overview page for the given URL or slug.

    Args:
        url_or_slug: Full series URL (``https://fenrirealm.com/series/<slug>``)
                     or bare slug (``absolute-regression``).

    Returns:
        A populated :class:`~parser.NovelInfo` dataclass.
    """
    from fenrirealm.fetcher import fetch_series_page_html

    canonical_url = _normalize_series_url(url_or_slug)
    html = fetch_series_page_html(canonical_url)
    return parse_fenrirealm_series_info(html, url=canonical_url)
