"""Novelight-specific network fetchers.

The generic retry/session helpers stay in the top-level ``fetcher`` module;
these functions only know the Novelight book and pagination endpoints.
"""

from __future__ import annotations

import config
from fetcher import fetch_json, fetch_page
from novelight.parser import (
    ChapterMeta,
    NovelInfo,
    parse_chapter_list,
    parse_novel_info,
)


def fetch_chapter_index(
    book_id: str = config.BOOK_ID,
    chapter_id: str = config.FIRST_CHAPTER_ID,
) -> list[ChapterMeta]:
    """
    Fetch all chapters from Novelight's pagination API in one request.
    Returns chapters sorted oldest-first (chronological reading order).
    """
    params = {
        "book_id": book_id,
        "current_id": chapter_id,
        "page": 1,
        "pagination": 0,
    }
    data = fetch_json(config.CHAPTER_PAGINATION_URL, params=params)
    html = data.get("html", "")
    chapters = parse_chapter_list(html, base_url=config.BASE_URL)
    # The API returns newest first; reverse so index is chronological
    return list(reversed(chapters))


def normalize_novel_url(url_or_slug: str, base_url: str = config.BASE_URL) -> str:
    """Normalize a novel URL, path, or slug into a canonical Novelight book URL."""
    url = url_or_slug.strip()
    if not url:
        return config.BOOK_URL
    if url.startswith("http://") or url.startswith("https://"):
        return url
    if url.startswith("/book/"):
        return f"{base_url.rstrip('/')}{url}"
    if url.startswith("/"):
        return f"{base_url.rstrip('/')}{url}"
    return f"{base_url.rstrip('/')}/book/{url}"


def fetch_novel_details(
    url_or_slug: str,
    base_url: str = config.BASE_URL,
) -> tuple[NovelInfo, list[ChapterMeta]]:
    """
    Fetch the novel overview page HTML and the full chapter pagination index.
    Returns the enriched NovelInfo and the chronological list of all chapters.
    """
    canonical_url = normalize_novel_url(url_or_slug, base_url=base_url)
    html = fetch_page(canonical_url)
    info = parse_novel_info(html, url=canonical_url, base_url=base_url)

    chapters: list[ChapterMeta] = []
    if info.book_id and info.first_chapter_id:
        chapters = fetch_chapter_index(
            book_id=info.book_id,
            chapter_id=info.first_chapter_id,
        )

    # Compute chapter statistics
    info.total_chapters = len(chapters)
    free_chapters = [ch for ch in chapters if not ch.is_locked]
    locked_chapters = [ch for ch in chapters if ch.is_locked]
    info.free_chapters_count = len(free_chapters)
    info.locked_chapters_count = len(locked_chapters)

    distinct_volumes = {ch.volume for ch in chapters if ch.volume > 0}
    explicit_vol_titles = any(
        "vol." in ch.raw_title.lower() or "vol." in ch.display_title.lower()
        for ch in chapters
    )
    has_volumes = len(distinct_volumes) > 1 and explicit_vol_titles

    if not has_volumes:
        for ch in chapters:
            ch.volume = 0
        info.volumes_count = 0
    else:
        info.volumes_count = len(distinct_volumes)

    if chapters:
        info.first_chapter_title = chapters[0].display_title
        info.latest_chapter_title = chapters[-1].display_title

    if free_chapters:
        info.free_chapter_range = (
            f"Ch. {free_chapters[0].chapter_number} - Ch. {free_chapters[-1].chapter_number} "
            f"({len(free_chapters):,} chapters)"
        )
    if locked_chapters:
        info.locked_chapter_range = (
            f"Ch. {locked_chapters[0].chapter_number} - Ch. {locked_chapters[-1].chapter_number} "
            f"({len(locked_chapters):,} chapters)"
        )

    return info, chapters
