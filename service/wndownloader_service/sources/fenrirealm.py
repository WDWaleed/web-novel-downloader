"""Fenrir Realm service adapter.

Fenrir has no remote chapter index, so the adapter plans a bounded sequential
probe range and surfaces the parser's explicit end marker and transient gaps
as typed control signals.
"""

from __future__ import annotations

import fenrirealm.config as fenrir_config
from fenrirealm.fetcher import (
    close_browser,
    fetch_chapter_html,
    fetch_series_page_html,
)
from fenrirealm.parser import (
    is_end_of_series,
    parse_fenrirealm_chapter,
    parse_fenrirealm_series_info,
)
from parser import Chapter, NovelInfo
from service.wndownloader_service.core.errors import (
    ChapterGap,
    EndOfSeries,
    ParseError,
    SourceError,
    UnsupportedCapability,
    ValidationError,
)
from service.wndownloader_service.core.types import (
    ChapterContent,
    ChapterRef,
    NovelMetadata,
    SourceCapabilities,
    SourceName,
)
from service.wndownloader_service.sources.common import content_hash
from utils import extract_novel_slug

DEFAULT_PROBE_WINDOW = 500


class FenrirAdapter:
    """Sequential adapter with stable local ordinals but no remote index."""

    name: SourceName = "fenrirealm"
    capabilities = SourceCapabilities(
        has_index=False,
        has_stable_ids=False,
        supports_diff_update=False,
        supports_build_only=True,
        supports_list_only=False,
        update_note=(
            "Fenrir Realm has no remote chapter index, so update checks and "
            "delta downloads are unavailable."
        ),
    )

    def __init__(self, probe_window: int = DEFAULT_PROBE_WINDOW) -> None:
        if probe_window < 1:
            raise ValueError("probe_window must be at least 1")
        self.probe_window = probe_window

    def fetch_metadata(self, url: str) -> NovelMetadata:
        canonical_url = _series_url(url)
        try:
            html = fetch_series_page_html(canonical_url)
            info = parse_fenrirealm_series_info(html, canonical_url)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        except Exception as exc:
            raise SourceError(
                f"Fenrir Realm metadata fetch failed: {exc}",
                details={"url": url, "error_type": type(exc).__name__},
            ) from exc
        return _metadata(info)

    def fetch_index(
        self, url: str, metadata: NovelMetadata
    ) -> list[ChapterRef]:
        raise UnsupportedCapability(
            "unsupported_capability: Fenrir Realm has no remote chapter index.",
            details={"source": self.name, "url": url},
        )

    def plan_chapters(
        self,
        metadata: NovelMetadata,
        *,
        start: int = 1,
        max_chapters: int | None = None,
        volumes: set[int] | None = None,
        include_locked: bool = False,
    ) -> list[ChapterRef]:
        if volumes:
            raise UnsupportedCapability(
                "unsupported_capability: Fenrir Realm has no volumes."
            )
        if include_locked:
            raise UnsupportedCapability(
                "unsupported_capability: Fenrir Realm has no locked chapters."
            )
        first = max(1, start)
        count = (
            max_chapters
            if max_chapters is not None and max_chapters > 0
            else self.probe_window
        )
        slug = str(
            metadata.metadata.get("series_slug")
            or extract_novel_slug(
                metadata.source_url,
                title=metadata.title,
                default_slug=fenrir_config.SERIES_SLUG,
            )
        )
        refs = [
            ChapterRef(
                source_chapter_id=str(number),
                ordinal=number,
                volume=0,
                chapter_number=str(number),
                title=f"Chapter {number}",
                source_url=f"{fenrir_config.BASE_URL}/series/{slug}/{number}",
            )
            for number in range(first, first + count)
        ]
        return refs

    def fetch_chapter(self, ref: ChapterRef) -> ChapterContent:
        try:
            html = fetch_chapter_html(ref.source_url)
        except Exception as exc:
            raise SourceError(
                f"Fenrir Realm chapter request failed: {exc}",
                details={
                    "chapter_number": ref.chapter_number,
                    "error_type": type(exc).__name__,
                },
            ) from exc
        return _content_from_html(html, ref)

    def parse_raw(self, raw: bytes, ref: ChapterRef) -> ChapterContent:
        try:
            html = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ParseError(
                f"Fenrir Realm raw chapter is not UTF-8: {exc}",
                details={"chapter_number": ref.chapter_number},
            ) from exc
        return _content_from_html(html, ref)

    def close(self) -> None:
        close_browser()


def _series_url(url: str) -> str:
    raw = (url or "").strip().rstrip("/")
    if not raw:
        slug = fenrir_config.SERIES_SLUG
    elif "/" not in raw:
        slug = raw
    else:
        slug = extract_novel_slug(raw, default_slug=fenrir_config.SERIES_SLUG)
    return f"{fenrir_config.BASE_URL}/series/{slug}"


def _metadata(info: NovelInfo) -> NovelMetadata:
    slug = extract_novel_slug(
        info.url,
        title=info.title,
        default_slug=fenrir_config.SERIES_SLUG,
    )
    return NovelMetadata(
        source="fenrirealm",
        source_novel_id=info.book_id or slug,
        source_url=info.url,
        title=info.title or fenrir_config.SERIES_TITLE,
        author=info.author or "Unknown",
        description=info.description,
        cover_url=info.cover_url or None,
        language="en",
        slug=slug,
        metadata={
            "series_slug": slug,
            "first_chapter": fenrir_config.FIRST_CHAPTER,
            "status": info.status,
            "genres": list(info.genres),
            "tags": list(info.tags),
            "translators": list(info.translators),
            "total_chapters": info.total_chapters,
            "free_chapter_range": info.free_chapter_range,
        },
    )


def _content_from_html(html: str, ref: ChapterRef) -> ChapterContent:
    if is_end_of_series(html):
        raise EndOfSeries(
            f"Fenrir Realm reported the end of the series at chapter "
            f"{ref.chapter_number}."
        )

    chapter: Chapter | None
    try:
        chapter = parse_fenrirealm_chapter(
            html,
            chapter_number=int(ref.chapter_number),
            url=ref.source_url,
        )
    except Exception as exc:
        raise ParseError(
            f"Fenrir Realm chapter parse failed: {exc}",
            details={"chapter_number": ref.chapter_number},
        ) from exc
    if chapter is None:
        raise ChapterGap(ref.chapter_number, url=ref.source_url)

    return ChapterContent(
        chapter_id=ref.source_chapter_id,
        title=chapter.display_title or ref.title,
        html=chapter.body_html,
        next_url=None,
        content_hash=content_hash(chapter.body_html),
    )
