"""Shared fake source adapter and HTTP helpers for service tests."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import httpx

from service.wndownloader_service.core.errors import ChallengeRequired, SourceError
from service.wndownloader_service.core.types import (
    ChapterContent,
    ChapterRef,
    NovelMetadata,
    SourceCapabilities,
    SourceName,
)

TOKEN = "test-token-with-enough-entropy"


def fixture_metadata() -> NovelMetadata:
    return NovelMetadata(
        source="novelight",
        source_novel_id="42",
        source_url="https://novelight.net/novel/42",
        title="Fixture Novel",
        author="Fixture Author",
        description="A novel used by offline service tests.",
        cover_url="https://novelight.net/cover/42.jpg",
        language="en",
        slug="fixture-novel",
        metadata={"rating": 4.5},
    )


def fixture_chapters(count: int = 3) -> list[ChapterRef]:
    return [
        ChapterRef(
            source_chapter_id=str(index),
            ordinal=index,
            volume=0,
            chapter_number=str(index),
            title=f"Chapter {index}",
            source_url=f"https://novelight.net/chapter/{index}",
        )
        for index in range(1, count + 1)
    ]


class FakeAdapter:
    """Offline adapter that records preview/index/chapter calls."""

    capabilities = SourceCapabilities(
        has_index=True,
        has_stable_ids=True,
        supports_diff_update=True,
        supports_build_only=True,
        supports_list_only=True,
    )

    def __init__(
        self,
        metadata: NovelMetadata | None = None,
        chapters: list[ChapterRef] | None = None,
        *,
        name: SourceName = "novelight",
        fail_ids: set[str] | None = None,
        challenge_ids: set[str] | None = None,
        on_fetch: Callable[[ChapterRef], None] | None = None,
    ) -> None:
        self.name = name
        self.metadata = metadata or fixture_metadata()
        self.chapters = list(fixture_chapters() if chapters is None else chapters)
        self.fail_ids = set(fail_ids or ())
        self.challenge_ids = set(challenge_ids or ())
        self.on_fetch = on_fetch
        self.fetched: list[str] = []
        self.metadata_calls = 0
        self.index_calls = 0
        self.chapter_calls = 0
        self.close_calls = 0

    def fetch_metadata(self, url: str) -> NovelMetadata:
        self.metadata_calls += 1
        return replace(self.metadata, source_url=url)

    def fetch_index(
        self, url: str, metadata: NovelMetadata
    ) -> list[ChapterRef]:
        self.index_calls += 1
        return list(self.chapters)

    def plan_chapters(
        self,
        metadata: NovelMetadata,
        *,
        start: int = 1,
        max_chapters: int | None = None,
        volumes: set[int] | None = None,
        include_locked: bool = False,
    ) -> list[ChapterRef]:
        selected = [
            ref for ref in self.chapters if ref.ordinal >= start
        ]
        if volumes is not None:
            selected = [ref for ref in selected if ref.volume in volumes]
        if not include_locked:
            selected = [ref for ref in selected if not ref.is_locked]
        if max_chapters is not None:
            selected = selected[:max_chapters]
        return selected

    def fetch_chapter(self, ref: ChapterRef) -> ChapterContent:
        self.chapter_calls += 1
        self.fetched.append(ref.source_chapter_id)
        if self.on_fetch is not None:
            self.on_fetch(ref)
        if ref.source_chapter_id in self.challenge_ids:
            raise ChallengeRequired(
                "A human verification challenge is required.",
                details={"url": ref.source_url},
            )
        if ref.source_chapter_id in self.fail_ids:
            raise SourceError(
                "chapter failed",
                details={
                    "chapter_id": ref.source_chapter_id,
                    "ordinal": ref.ordinal,
                },
            )
        return ChapterContent(
            chapter_id=ref.source_chapter_id,
            title=ref.title,
            html=f"<p>{ref.title}</p>",
            next_url=None,
            content_hash=f"hash-{ref.source_chapter_id}",
        )

    def parse_raw(self, raw: bytes, ref: ChapterRef) -> ChapterContent:
        raise NotImplementedError

    def close(self) -> None:
        self.close_calls += 1


class FakeFactory:
    """Adapter factory returning one shared fake adapter."""

    def __init__(self, adapter: FakeAdapter | None = None) -> None:
        self.adapter = adapter or FakeAdapter()
        self.sources: list[str] = []

    def __call__(self, source: str) -> FakeAdapter:
        self.sources.append(source)
        return self.adapter


def api_request(
    app: Any,
    method: str,
    path: str,
    *,
    token: str | None = TOKEN,
    json: Any = None,
    content: bytes | str | None = None,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await client.request(
                method,
                path,
                headers=request_headers,
                json=json,
                content=content,
                params=params,
            )

    return asyncio.run(send())
