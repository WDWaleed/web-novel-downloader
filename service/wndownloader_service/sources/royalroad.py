"""Royal Road service adapter.

Preserves the existing merged inline/table table of contents, challenge typing,
and Playwright fallback. The adapter never prints Rich output or exits.
"""

from __future__ import annotations

from royalroad.fetcher import (
    RoyalRoadChallengeError,
    RoyalRoadFetchError,
    close_royalroad_browser,
    fetch_chapter_page,
    fetch_fiction_page,
)
from royalroad.parser import (
    RoyalRoadChapterMeta,
    RoyalRoadNovelInfo,
    RoyalRoadParseError,
    parse_royalroad_chapter,
    parse_royalroad_chapter_index,
    parse_royalroad_chapter_navigation,
    parse_royalroad_fiction_info,
    parse_royalroad_url,
)
from service.wndownloader_service.core.errors import (
    ChallengeRequired,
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


class RoyalRoadAdapter:
    """Stable-ID adapter backed by the Royal Road fiction TOC."""

    name: SourceName = "royalroad"
    capabilities = SourceCapabilities(
        has_index=True,
        has_stable_ids=True,
        supports_diff_update=True,
        supports_build_only=True,
        supports_list_only=True,
    )

    def __init__(
        self, *, fallback: bool = True, headless: bool | None = None
    ) -> None:
        self.fallback = fallback
        self.headless = headless
        self._cache: dict[
            str, tuple[RoyalRoadNovelInfo, list[RoyalRoadChapterMeta]]
        ] = {}

    def fetch_metadata(self, url: str) -> NovelMetadata:
        info, chapters = self._load(url)
        return _metadata(info, chapters)

    def fetch_index(
        self, url: str, metadata: NovelMetadata
    ) -> list[ChapterRef]:
        cached = self._cache.get(metadata.source_url)
        if cached is None:
            cached = self._load(metadata.source_url)
        _info, chapters = cached
        return [_ref(meta) for meta in chapters]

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
                "unsupported_capability: Royal Road has no volumes."
            )
        if include_locked:
            raise UnsupportedCapability(
                "unsupported_capability: Royal Road has no locked chapters."
            )
        refs = self.fetch_index(metadata.source_url, metadata)
        return page_slice(refs, start=start, max_chapters=max_chapters)

    def fetch_chapter(self, ref: ChapterRef) -> ChapterContent:
        try:
            html = fetch_chapter_page(
                ref.source_url,
                fallback=self.fallback,
                headless=self.headless,
            )
        except RoyalRoadChallengeError as exc:
            raise ChallengeRequired(
                f"Royal Road requires a browser challenge: {exc}",
                details={"url": ref.source_url},
                retryable=True,
            ) from exc
        except RoyalRoadFetchError as exc:
            raise SourceError(
                f"Royal Road chapter request failed: {exc}",
                details={
                    "chapter_id": ref.source_chapter_id,
                    "url": ref.source_url,
                },
            ) from exc
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        return _content_from_html(html, ref)

    def parse_raw(self, raw: bytes, ref: ChapterRef) -> ChapterContent:
        try:
            html = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ParseError(
                f"Royal Road raw chapter is not UTF-8: {exc}",
                details={"chapter_id": ref.source_chapter_id},
            ) from exc
        return _content_from_html(html, ref)

    def close(self) -> None:
        close_royalroad_browser()

    def _load(
        self, url: str
    ) -> tuple[RoyalRoadNovelInfo, list[RoyalRoadChapterMeta]]:
        ref = parse_royalroad_url(url)
        if ref is None:
            raise ValidationError(f"not a Royal Road URL: {url!r}")

        try:
            html = fetch_fiction_page(
                ref.fiction_url,
                fallback=self.fallback,
                headless=self.headless,
            )
        except RoyalRoadChallengeError as exc:
            raise ChallengeRequired(
                f"Royal Road requires a browser challenge: {exc}",
                details={"url": ref.fiction_url},
                retryable=True,
            ) from exc
        except RoyalRoadFetchError as exc:
            raise SourceError(
                f"Royal Road fiction request failed: {exc}",
                details={"url": ref.fiction_url},
            ) from exc

        try:
            info = parse_royalroad_fiction_info(html, ref.fiction_url)
            chapters = parse_royalroad_chapter_index(html, info.url)
        except (RoyalRoadParseError, ValueError) as exc:
            raise ParseError(
                f"Royal Road fiction parse failed: {exc}",
                details={"url": ref.fiction_url},
            ) from exc

        self._cache[info.url] = (info, chapters)
        return info, chapters


def _ref(meta: RoyalRoadChapterMeta) -> ChapterRef:
    return ChapterRef(
        source_chapter_id=meta.chapter_id,
        ordinal=meta.ordinal,
        volume=0,
        chapter_number=str(meta.ordinal),
        title=meta.title,
        source_url=meta.chapter_url,
    )


def _metadata(
    info: RoyalRoadNovelInfo, chapters: list[RoyalRoadChapterMeta]
) -> NovelMetadata:
    return NovelMetadata(
        source="royalroad",
        source_novel_id=info.fiction_id,
        source_url=info.url,
        title=info.title or "Royal Road Fiction",
        author=info.author or "Unknown",
        description=info.description,
        cover_url=info.cover_url or None,
        language="en",
        slug=info.fiction_slug,
        metadata={
            "total_chapters": len(chapters),
            "first_chapter_url": info.first_chapter_url,
        },
    )


def _chapter_meta(ref: ChapterRef) -> RoyalRoadChapterMeta:
    url_ref = parse_royalroad_url(ref.source_url)
    if url_ref is None or not url_ref.is_chapter:
        raise ValidationError(
            f"not a Royal Road chapter URL: {ref.source_url!r}"
        )
    return RoyalRoadChapterMeta(
        fiction_id=url_ref.fiction_id,
        fiction_slug=url_ref.fiction_slug,
        chapter_id=url_ref.chapter_id,
        chapter_slug=url_ref.chapter_slug,
        ordinal=ref.ordinal,
        title=ref.title,
        chapter_url=url_ref.chapter_url,
    )


def _content_from_html(html: str, ref: ChapterRef) -> ChapterContent:
    try:
        chapter = parse_royalroad_chapter(html, _chapter_meta(ref))
    except (RoyalRoadParseError, ValueError) as exc:
        raise ParseError(
            f"Royal Road chapter parse failed: {exc}",
            details={"chapter_id": ref.source_chapter_id},
        ) from exc

    next_url: str | None = None
    try:
        navigation = parse_royalroad_chapter_navigation(
            html, ref.source_url
        )
        next_url = navigation.next_url or None
    except ValueError:
        next_url = None

    return ChapterContent(
        chapter_id=ref.source_chapter_id,
        title=chapter.title or ref.title,
        html=chapter.body_html,
        next_url=next_url,
        content_hash=content_hash(chapter.body_html),
    )
