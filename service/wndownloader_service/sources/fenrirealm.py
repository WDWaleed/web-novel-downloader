"""Fenrir Realm service adapter.

The rendered chapter grid is parsed into a chapter index for display counts and
selection when it is available. Update checks and delta downloads remain
disabled until stable chapter identity, missing chapters, and pagination are
validated, so the adapter keeps the bounded sequential probe fallback for
loading, unavailable, or legacy pages.
"""

from __future__ import annotations

from dataclasses import replace

import fenrirealm.config as fenrir_config
from fenrirealm.fetcher import (
    close_browser,
    fetch_chapter_html,
    fetch_series_page_html,
)
from fenrirealm.parser import (
    FenrirChapterIndexState,
    is_end_of_series,
    parse_fenrirealm_chapter,
    parse_fenrirealm_chapter_index_state,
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
from service.wndownloader_service.sources.common import content_hash, page_slice
from utils import extract_novel_slug

DEFAULT_PROBE_WINDOW = 500


class FenrirAdapter:
    """Rendered-grid index adapter with a bounded sequential probe fallback."""

    name: SourceName = "fenrirealm"
    capabilities = SourceCapabilities(
        has_index=True,
        has_stable_ids=False,
        supports_diff_update=False,
        supports_build_only=True,
        supports_list_only=False,
        update_note=(
            "Fenrir Realm's rendered chapter grid provides chapter counts and "
            "selection, but stable chapter IDs, missing chapters, and "
            "pagination are not yet validated, so update checks and delta "
            "downloads are unavailable."
        ),
    )

    def __init__(self, probe_window: int = DEFAULT_PROBE_WINDOW) -> None:
        if probe_window < 1:
            raise ValueError("probe_window must be at least 1")
        self.probe_window = probe_window
        self.capabilities = FenrirAdapter.capabilities
        self._index_cache: dict[
            str, tuple[NovelMetadata, FenrirChapterIndexState]
        ] = {}

    def fetch_metadata(self, url: str) -> NovelMetadata:
        canonical_url = _series_url(url)
        try:
            html = fetch_series_page_html(canonical_url)
            info = parse_fenrirealm_series_info(html, canonical_url)
            index_state = parse_fenrirealm_chapter_index_state(
                html, canonical_url
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        except Exception as exc:
            raise SourceError(
                f"Fenrir Realm metadata fetch failed: {exc}",
                details={"url": url, "error_type": type(exc).__name__},
            ) from exc
        metadata = _metadata(info, index_state)
        self._index_cache[canonical_url] = (metadata, index_state)
        self.capabilities = (
            FenrirAdapter.capabilities
            if index_state.available
            else replace(FenrirAdapter.capabilities, has_index=False)
        )
        return metadata

    def fetch_index(
        self, url: str, metadata: NovelMetadata
    ) -> list[ChapterRef]:
        canonical_url = _series_url(url)
        cached = self._index_cache.get(canonical_url)
        if cached is None:
            self.fetch_metadata(canonical_url)
            cached = self._index_cache.get(canonical_url)
        if cached is None:
            raise UnsupportedCapability(
                "unsupported_capability: Fenrir Realm's rendered chapter grid "
                "is unavailable.",
                details={"source": self.name, "url": url},
            )
        _, index_state = cached
        if not index_state.available or not self.capabilities.has_index:
            raise UnsupportedCapability(
                "unsupported_capability: Fenrir Realm's rendered chapter grid "
                "is unavailable.",
                details={
                    "source": self.name,
                    "url": url,
                    "status": index_state.status,
                },
            )
        return self._index_refs(index_state)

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
        index_state = self._state_for(metadata)
        if index_state.available:
            return page_slice(
                self._index_refs(index_state),
                start=start,
                max_chapters=max_chapters,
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

    def _state_for(self, metadata: NovelMetadata) -> FenrirChapterIndexState:
        canonical_url = _series_url(metadata.source_url)
        cached = self._index_cache.get(canonical_url)
        if cached is not None:
            return cached[1]
        marker = metadata.metadata.get("index_available")
        status = str(metadata.metadata.get("index_status") or "")
        if marker is False or marker is None:
            return FenrirChapterIndexState("unavailable")
        if status == "loading":
            return FenrirChapterIndexState("loading")
        if status == "empty":
            return FenrirChapterIndexState("empty")
        if marker is True:
            self.fetch_metadata(canonical_url)
            cached = self._index_cache.get(canonical_url)
            if cached is not None:
                return cached[1]
        return FenrirChapterIndexState("unavailable")

    @staticmethod
    def _index_refs(state: FenrirChapterIndexState) -> list[ChapterRef]:
        return [
            ChapterRef(
                source_chapter_id=str(entry.chapter_number),
                ordinal=ordinal,
                volume=0,
                chapter_number=str(entry.chapter_number),
                title=entry.label or f"Ch. {entry.chapter_number}",
                source_url=entry.source_url,
            )
            for ordinal, entry in enumerate(state.entries, start=1)
        ]


def _series_url(url: str) -> str:
    raw = (url or "").strip().rstrip("/")
    if not raw:
        slug = fenrir_config.SERIES_SLUG
    elif "/" not in raw:
        slug = raw
    else:
        slug = extract_novel_slug(raw, default_slug=fenrir_config.SERIES_SLUG)
    return f"{fenrir_config.BASE_URL}/series/{slug}"


def _metadata(
    info: NovelInfo,
    index_state: FenrirChapterIndexState | None = None,
) -> NovelMetadata:
    slug = extract_novel_slug(
        info.url,
        title=info.title,
        default_slug=fenrir_config.SERIES_SLUG,
    )
    metadata = {
        "series_slug": slug,
        "first_chapter": fenrir_config.FIRST_CHAPTER,
        "status": info.status,
        "genres": list(info.genres),
        "tags": list(info.tags),
        "translators": list(info.translators),
        "total_chapters": info.total_chapters,
        "free_chapter_range": info.free_chapter_range,
        "first_chapter_title": info.first_chapter_title,
        "latest_chapter_title": info.latest_chapter_title,
    }
    if index_state is not None:
        metadata["index_available"] = index_state.available
        metadata["index_status"] = index_state.status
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
        metadata=metadata,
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
