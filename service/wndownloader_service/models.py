"""Typed rows for the desktop library database.

The models are read-only projections of SQLite rows. Repository methods accept
plain arguments and return these values so routes and jobs never handle SQL.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NovelRow:
    """One novel row from the library database."""

    id: str
    source: str
    source_novel_id: str
    source_url: str
    slug: str
    title: str
    author: str
    description: str
    language: str
    cover_url: str | None
    cover_path: str | None
    cover_local_path: str | None
    cover_source_path: str | None
    epub_filename: str | None
    css_path: str | None
    status: str
    auto_update: bool
    auto_apply_updates: bool
    check_interval_minutes: int
    last_checked_at: str | None
    next_check_at: str | None
    last_update_result_json: str | None
    epub_path: str | None
    epub_size_bytes: int | None
    epub_chapter_count: int | None
    epub_updated_at: str | None
    export_mode: str
    export_formats: str
    metadata_json: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> NovelRow:
        return cls(
            id=str(row["id"]),
            source=str(row["source"]),
            source_novel_id=str(row["source_novel_id"]),
            source_url=str(row["source_url"]),
            slug=str(row["slug"]),
            title=str(row["title"]),
            author=str(row["author"]),
            description=str(row["description"]),
            language=str(row["language"]),
            cover_url=_optional(row["cover_url"]),
            cover_path=_optional(row["cover_path"]),
            cover_local_path=_optional(row["cover_local_path"]),
            cover_source_path=_optional(row["cover_source_path"]),
            epub_filename=_optional(row["epub_filename"]),
            css_path=_optional(row["css_path"]),
            status=str(row["status"]),
            auto_update=bool(row["auto_update"]),
            auto_apply_updates=bool(row["auto_apply_updates"]),
            check_interval_minutes=int(row["check_interval_minutes"]),
            last_checked_at=_optional(row["last_checked_at"]),
            next_check_at=_optional(row["next_check_at"]),
            last_update_result_json=_optional(row["last_update_result_json"]),
            epub_path=_optional(row["epub_path"]),
            epub_size_bytes=_optional_int(row["epub_size_bytes"]),
            epub_chapter_count=_optional_int(row["epub_chapter_count"]),
            epub_updated_at=_optional(row["epub_updated_at"]),
            export_mode=str(row["export_mode"]),
            export_formats=str(row["export_formats"]),
            metadata_json=str(row["metadata_json"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )


@dataclass(frozen=True, slots=True)
class ChapterRow:
    """One chapter row from the library database."""

    id: int
    novel_id: str
    source_chapter_id: str
    ordinal: int
    volume: int
    chapter_number: str
    title: str
    source_url: str
    state: str
    file_path: str | None
    content_hash: str | None
    byte_size: int | None
    is_locked: bool
    raw_cache_path: str | None
    remote_seen_at: str | None
    downloaded_at: str | None
    error: str | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> ChapterRow:
        return cls(
            id=int(row["id"]),
            novel_id=str(row["novel_id"]),
            source_chapter_id=str(row["source_chapter_id"]),
            ordinal=int(row["ordinal"]),
            volume=int(row["volume"]),
            chapter_number=str(row["chapter_number"]),
            title=str(row["title"]),
            source_url=str(row["source_url"]),
            state=str(row["state"]),
            file_path=_optional(row["file_path"]),
            content_hash=_optional(row["content_hash"]),
            byte_size=int(row["byte_size"]) if row["byte_size"] is not None else None,
            is_locked=bool(row["is_locked"]),
            raw_cache_path=_optional(row["raw_cache_path"]),
            remote_seen_at=_optional(row["remote_seen_at"]),
            downloaded_at=_optional(row["downloaded_at"]),
            error=_optional(row["error"]),
        )


@dataclass(frozen=True, slots=True)
class JobRow:
    """One job row from the durable queue."""

    id: str
    novel_id: str | None
    type: str
    status: str
    priority: int
    progress: float
    total: int
    completed: int
    message: str | None
    payload_json: str
    result_json: str | None
    error_json: str | None
    cancel_requested: bool
    created_at: str
    started_at: str | None
    finished_at: str | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> JobRow:
        return cls(
            id=str(row["id"]),
            novel_id=_optional(row["novel_id"]),
            type=str(row["type"]),
            status=str(row["status"]),
            priority=int(row["priority"]),
            progress=float(row["progress"]),
            total=int(row["total"]),
            completed=int(row["completed"]),
            message=_optional(row["message"]),
            payload_json=str(row["payload_json"]),
            result_json=_optional(row["result_json"]),
            error_json=_optional(row["error_json"]),
            cancel_requested=bool(row["cancel_requested"]),
            created_at=str(row["created_at"]),
            started_at=_optional(row["started_at"]),
            finished_at=_optional(row["finished_at"]),
        )


@dataclass(frozen=True, slots=True)
class JobEventRow:
    """One persisted job event."""

    id: int
    job_id: str
    ts: str
    level: str
    message: str
    data_json: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> JobEventRow:
        return cls(
            id=int(row["id"]),
            job_id=str(row["job_id"]),
            ts=str(row["ts"]),
            level=str(row["level"]),
            message=str(row["message"]),
            data_json=str(row["data_json"]),
        )


@dataclass(frozen=True, slots=True)
class EventRow:
    """One persisted service-level event."""

    id: int
    ts: str
    type: str
    novel_id: str | None
    job_id: str | None
    data_json: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> EventRow:
        return cls(
            id=int(row["id"]),
            ts=str(row["ts"]),
            type=str(row["type"]),
            novel_id=_optional(row["novel_id"]),
            job_id=_optional(row["job_id"]),
            data_json=str(row["data_json"]),
        )


@dataclass(frozen=True, slots=True)
class IndexSync:
    """The result of reconciling a remote chapter index with the database."""

    added: tuple[str, ...] = ()
    updated: tuple[str, ...] = ()
    reactivated: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    reordered: tuple[str, ...] = ()
    unchanged: tuple[str, ...] = ()

    @property
    def changed(self) -> bool:
        return bool(
            self.added or self.updated or self.reactivated or self.removed or self.reordered
        )

    @property
    def has_updates(self) -> bool:
        """Return True when a daily check has something to report."""
        return bool(
            self.added or self.reactivated or self.removed or self.reordered
        )


def _optional(value: object) -> str | None:
    return None if value is None else str(value)


def _optional_int(value: object) -> int | None:
    return None if value is None else int(str(value))
