"""Novelight service adapter.

Reuses the source-local fetchers and parser from ``novelight/``. The adapter
never prints Rich output and converts network/parse failures into typed
service errors.
"""

from __future__ import annotations

import config
from fetcher import fetch_json
from novelight.fetcher import fetch_chapter_index, fetch_novel_details
from novelight.parser import (
    Chapter,
    ChapterMeta,
    NovelInfo,
    is_chapter_content_empty,
    parse_chapter,
)
from service.wndownloader_service.core.errors import (
    ParseError,
    SourceError,
    ValidationError,
)
from service.wndownloader_service.core.types import (
    ChapterContent,
    ChapterRef,
    NovelMetadata,
    SourceCapabilities,
    SourceName,
)
from service.wndownloader_service.sources.common import content_hash, page_slice
from utils import extract_novel_slug


class NovelightAdapter:
    """Stable-ID adapter backed by the Novelight pagination API."""

    name: SourceName = "novelight"
    capabilities = SourceCapabilities(
        has_index=True,
        has_stable_ids=True,
        supports_diff_update=True,
        supports_build_only=True,
        supports_list_only=True,
    )

    def __init__(self) -> None:
        self._chapters: dict[str, list[ChapterRef]] = {}

    def fetch_metadata(self, url: str) -> NovelMetadata:
        try:
            info, chapters = fetch_novel_details(url)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        except Exception as exc:
            raise SourceError(
                f"Novelight metadata fetch failed: {exc}",
                details={"url": url, "error_type": type(exc).__name__},
            ) from exc

        self._chapters[info.url] = [_ref(meta, ordinal) for ordinal, meta in enumerate(chapters, 1)]
        return _metadata(info)

    def fetch_index(
        self, url: str, metadata: NovelMetadata
    ) -> list[ChapterRef]:
        cached = self._chapters.get(metadata.source_url)
        if cached is not None:
            return list(cached)

        first_chapter_id = str(
            metadata.metadata.get("first_chapter_id") or config.FIRST_CHAPTER_ID
        )
        try:
            chapters = fetch_chapter_index(
                book_id=metadata.source_novel_id,
                chapter_id=first_chapter_id,
            )
        except Exception as exc:
            raise SourceError(
                f"Novelight chapter index fetch failed: {exc}",
                details={"url": url, "error_type": type(exc).__name__},
            ) from exc

        refs = [_ref(meta, ordinal) for ordinal, meta in enumerate(chapters, 1)]
        self._chapters[metadata.source_url] = refs
        return list(refs)

    def plan_chapters(
        self,
        metadata: NovelMetadata,
        *,
        start: int = 1,
        max_chapters: int | None = None,
        volumes: set[int] | None = None,
        include_locked: bool = False,
    ) -> list[ChapterRef]:
        refs = self.fetch_index(metadata.source_url, metadata)
        if not include_locked:
            refs = [ref for ref in refs if not ref.is_locked]
        if volumes:
            refs = [ref for ref in refs if ref.volume in volumes]
        return page_slice(refs, start=start, max_chapters=max_chapters)

    def fetch_chapter(self, ref: ChapterRef) -> ChapterContent:
        read_url = f"{config.READ_CHAPTER_URL}/{ref.source_chapter_id}"
        try:
            data = fetch_json(read_url)
        except Exception as exc:
            raise SourceError(
                f"Novelight chapter request failed: {exc}",
                details={
                    "chapter_id": ref.source_chapter_id,
                    "error_type": type(exc).__name__,
                },
            ) from exc

        content_html = str(data.get("content", "")) if isinstance(data, dict) else ""
        if is_chapter_content_empty(content_html):
            raise ParseError(
                "Novelight chapter content is empty (locked or unavailable).",
                details={"chapter_id": ref.source_chapter_id},
            )

        try:
            chapter = parse_chapter(
                content_html, meta=_meta(ref), ordinal=ref.ordinal
            )
        except Exception as exc:
            raise ParseError(
                f"Novelight chapter parse failed: {exc}",
                details={"chapter_id": ref.source_chapter_id},
            ) from exc
        return _content(ref, chapter)

    def parse_raw(self, raw: bytes, ref: ChapterRef) -> ChapterContent:
        try:
            chapter = parse_chapter(
                raw.decode("utf-8"), meta=_meta(ref), ordinal=ref.ordinal
            )
        except Exception as exc:
            raise ParseError(
                f"Novelight raw chapter parse failed: {exc}",
                details={"chapter_id": ref.source_chapter_id},
            ) from exc
        return _content(ref, chapter)

    def close(self) -> None:
        return None


def _ref(meta: ChapterMeta, ordinal: int) -> ChapterRef:
    return ChapterRef(
        source_chapter_id=meta.chapter_id,
        ordinal=ordinal,
        volume=meta.volume,
        chapter_number=meta.chapter_number,
        title=meta.display_title or meta.title,
        source_url=meta.url,
        is_locked=meta.is_locked,
    )


def _meta(ref: ChapterRef) -> ChapterMeta:
    return ChapterMeta(
        chapter_id=ref.source_chapter_id,
        volume=ref.volume,
        chapter_number=ref.chapter_number,
        title=ref.title,
        raw_title=ref.title,
        url=ref.source_url,
        is_locked=ref.is_locked,
    )


def _metadata(info: NovelInfo) -> NovelMetadata:
    return NovelMetadata(
        source="novelight",
        source_novel_id=info.book_id,
        source_url=info.url,
        title=info.title or config.BOOK_TITLE,
        author=info.author or "Unknown",
        description=info.description,
        cover_url=info.cover_url or None,
        language=config.BOOK_LANGUAGE,
        slug=extract_novel_slug(
            info.url,
            title=info.title,
            default_slug=config.BOOK_SLUG,
        ),
        metadata={
            "first_chapter_id": info.first_chapter_id,
            "alternative_title": info.alternative_title,
            "status": info.status,
            "translation_status": info.translation_status,
            "novel_type": info.novel_type,
            "country": info.country,
            "release_year": info.release_year,
            "genres": list(info.genres),
            "tags": list(info.tags),
            "rating": info.rating,
            "rating_count": info.rating_count,
            "translators": list(info.translators),
            "total_chapters": info.total_chapters,
            "free_chapters_count": info.free_chapters_count,
            "locked_chapters_count": info.locked_chapters_count,
            "volumes_count": info.volumes_count,
            "free_chapter_range": info.free_chapter_range,
        },
    )


def _content(ref: ChapterRef, chapter: Chapter) -> ChapterContent:
    return ChapterContent(
        chapter_id=ref.source_chapter_id,
        title=chapter.display_title or ref.title,
        html=chapter.body_html,
        next_url=chapter.next_url,
        content_hash=content_hash(chapter.body_html),
    )
