"""The source adapter protocol used by every service source.

Adapters live under ``service/wndownloader_service/sources/`` in M4.2 and
reuse the existing source-local fetchers/parsers. The protocol is intentionally
small so it can be implemented by a fake for offline tests.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from service.wndownloader_service.core.types import (
    ChapterContent,
    ChapterRef,
    NovelMetadata,
    SourceCapabilities,
    SourceName,
)


@runtime_checkable
class SourceAdapter(Protocol):
    """Structural contract for Novelight, Fenrir Realm, and Royal Road."""

    name: SourceName
    capabilities: SourceCapabilities

    def fetch_metadata(self, url: str) -> NovelMetadata:
        """Fetch and normalize novel metadata for ``url``."""
        ...

    def fetch_index(
        self, url: str, metadata: NovelMetadata
    ) -> list[ChapterRef]:
        """Return the remote chapter index in reading order."""
        ...

    def plan_chapters(
        self,
        metadata: NovelMetadata,
        *,
        start: int = 1,
        max_chapters: int | None = None,
        volumes: set[int] | None = None,
        include_locked: bool = False,
    ) -> list[ChapterRef]:
        """Return the ordered chapter refs the engine should attempt."""
        ...

    def fetch_chapter(self, ref: ChapterRef) -> ChapterContent:
        """Fetch and parse one chapter."""
        ...

    def parse_raw(self, raw: bytes, ref: ChapterRef) -> ChapterContent:
        """Parse a previously saved raw payload (reserved for FF-07)."""
        ...

    def close(self) -> None:
        """Release browser, HTTP, or other source-local resources."""
        ...
