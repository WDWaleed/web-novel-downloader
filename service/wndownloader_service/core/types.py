"""Typed source, metadata, chapter, and job values.

These dataclasses mirror the source adapter contract in the implementation
plan (section 7.3). They intentionally stay independent of the CLI modules so
the service boundary can be tested without network, browser, or Rich imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

SourceName = Literal["novelight", "fenrirealm", "royalroad"]
ChapterState = Literal[
    "pending",
    "queued",
    "downloading",
    "complete",
    "failed",
    "missing",
    "removed",
]


@dataclass(frozen=True, slots=True)
class SourceCapabilities:
    """What a source adapter can promise the engine and API."""

    has_index: bool
    has_stable_ids: bool
    supports_diff_update: bool
    supports_build_only: bool
    supports_list_only: bool
    update_note: str | None = None


@dataclass(frozen=True, slots=True)
class NovelMetadata:
    """Everything the service needs to add and display one novel."""

    source: SourceName
    source_novel_id: str
    source_url: str
    title: str
    author: str
    description: str
    cover_url: str | None
    language: str
    slug: str
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ChapterRef:
    """A remote chapter before its content is fetched."""

    source_chapter_id: str
    ordinal: int
    volume: int
    chapter_number: str
    title: str
    source_url: str
    is_locked: bool = False


@dataclass(frozen=True, slots=True)
class ChapterContent:
    """Fetched and parsed chapter content ready for an atomic save."""

    chapter_id: str
    title: str
    html: str
    next_url: str | None
    content_hash: str
    raw_payload: bytes | None = None
