"""Pydantic request/response models for the local desktop API."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from service.wndownloader_service.core.types import (
    NovelMetadata,
    SourceCapabilities,
)
from service.wndownloader_service.models import (
    ChapterRow,
    EventRow,
    JobEventRow,
    JobRow,
    NovelRow,
)

NovelStatus = Literal["unknown", "up_to_date", "updates_available", "check_failed"]
ChapterStateName = Literal[
    "pending", "queued", "downloading", "complete", "failed", "missing", "removed"
]
JobStatusName = Literal[
    "queued", "running", "succeeded", "partial", "failed", "cancelled"
]


class ApiModel(BaseModel):
    """Base model that rejects unknown request fields."""

    model_config = ConfigDict(extra="forbid")


class CapabilitiesOut(ApiModel):
    has_index: bool
    has_stable_ids: bool
    supports_diff_update: bool
    supports_build_only: bool
    supports_list_only: bool
    update_note: str | None = None

    @classmethod
    def from_capabilities(cls, value: SourceCapabilities) -> CapabilitiesOut:
        return cls(
            has_index=value.has_index,
            has_stable_ids=value.has_stable_ids,
            supports_diff_update=value.supports_diff_update,
            supports_build_only=value.supports_build_only,
            supports_list_only=value.supports_list_only,
            update_note=value.update_note,
        )


class PreviewRequest(ApiModel):
    url: str = Field(min_length=1, max_length=4096)
    source: str | None = Field(default=None, max_length=32)


class DuplicateNovelOut(ApiModel):
    """Compact reference to the library entry that already owns this source."""

    id: str
    title: str
    author: str
    chapter_count: int | None


class NovelPreviewOut(ApiModel):
    preview_token: str
    expires_at: str
    source: str
    source_novel_id: str
    source_url: str
    title: str
    author: str
    description: str
    cover_url: str | None
    language: str
    slug: str
    chapter_count: int | None
    capabilities: CapabilitiesOut
    duplicate: DuplicateNovelOut | None = None

    @classmethod
    def from_metadata(
        cls,
        *,
        token: str,
        expires_at: str,
        metadata: NovelMetadata,
        chapter_count: int | None,
        capabilities: SourceCapabilities,
        duplicate: DuplicateNovelOut | None = None,
    ) -> NovelPreviewOut:
        return cls(
            preview_token=token,
            expires_at=expires_at,
            source=metadata.source,
            source_novel_id=metadata.source_novel_id,
            source_url=metadata.source_url,
            title=metadata.title,
            author=metadata.author,
            description=metadata.description,
            cover_url=metadata.cover_url,
            language=metadata.language,
            slug=metadata.slug,
            chapter_count=chapter_count,
            capabilities=CapabilitiesOut.from_capabilities(capabilities),
            duplicate=duplicate,
        )


class AddNovelRequest(ApiModel):
    preview_token: str | None = Field(default=None, min_length=1, max_length=128)
    url: str | None = Field(default=None, min_length=1, max_length=4096)
    source: str | None = Field(default=None, max_length=32)
    title: str | None = Field(default=None, min_length=1, max_length=500)
    slug: str | None = Field(default=None, min_length=1, max_length=120)
    auto_update: bool = True
    auto_apply_updates: bool = False
    check_interval_minutes: int = Field(default=1440, ge=15, le=525600)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("title cannot be blank.")
        return cleaned

    @field_validator("slug")
    @classmethod
    def _clean_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", cleaned):
            raise ValueError(
                "slug must use lowercase letters, numbers, and single hyphens."
            )
        return cleaned

    @model_validator(mode="after")
    def _exactly_one_identity(self) -> AddNovelRequest:
        if bool(self.preview_token) == bool(self.url):
            raise ValueError("provide exactly one of preview_token or url.")
        return self


class NovelPatch(ApiModel):
    title: str | None = Field(default=None, max_length=500)
    author: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=20000)
    language: str | None = Field(default=None, max_length=35)
    epub_filename: str | None = Field(default=None, max_length=200)
    cover_url: str | None = Field(default=None, max_length=4096)
    auto_update: bool | None = None
    auto_apply_updates: bool | None = None
    check_interval_minutes: int | None = Field(default=None, ge=15, le=525600)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("title cannot be blank.")
        return cleaned

    @field_validator("author", "description")
    @classmethod
    def _clean_text(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("language")
    @classmethod
    def _clean_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", cleaned):
            raise ValueError(
                "language must be a BCP 47 tag such as 'en' or 'pt-BR'."
            )
        return cleaned

    @field_validator("epub_filename")
    @classmethod
    def _clean_epub_filename(cls, value: str | None) -> str | None:
        return clean_epub_filename(value)

    @model_validator(mode="after")
    def _at_least_one_field(self) -> NovelPatch:
        if not self.model_dump(exclude_unset=True):
            raise ValueError("provide at least one field to update.")
        return self


class CssOverrideIn(ApiModel):
    content: str = Field(min_length=1, max_length=1_048_576)

    @field_validator("content")
    @classmethod
    def _clean_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("the stylesheet cannot be blank.")
        return value



class NovelOut(ApiModel):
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
    cover_origin: Literal["local", "source"] | None
    epub_filename: str | None
    css_path: str | None
    status: str
    auto_update: bool
    auto_apply_updates: bool
    check_interval_minutes: int
    last_checked_at: str | None
    next_check_at: str | None
    last_update_result: dict[str, Any] | None
    epub_path: str | None
    epub_size_bytes: int | None
    epub_chapter_count: int | None
    epub_updated_at: str | None
    export_mode: str
    export_formats: str
    metadata: dict[str, Any]
    chapter_count: int | None
    counts: dict[str, int]
    created_at: str
    updated_at: str
    capabilities: CapabilitiesOut | None = None

    @classmethod
    def from_row(
        cls,
        row: NovelRow,
        counts: dict[str, int],
        *,
        capabilities: SourceCapabilities | None = None,
    ) -> NovelOut:
        metadata = _loads_object(row.metadata_json)
        effective = row_capabilities(row, capabilities, metadata=metadata)
        return cls(
            id=row.id,
            source=row.source,
            source_novel_id=row.source_novel_id,
            source_url=row.source_url,
            slug=row.slug,
            title=row.title,
            author=row.author,
            description=row.description,
            language=row.language,
            cover_url=row.cover_url,
            cover_path=row.cover_path,
            cover_origin=_cover_origin(row),
            epub_filename=row.epub_filename,
            css_path=row.css_path,
            status=row.status,
            auto_update=row.auto_update,
            auto_apply_updates=row.auto_apply_updates,
            check_interval_minutes=row.check_interval_minutes,
            last_checked_at=row.last_checked_at,
            next_check_at=row.next_check_at,
            last_update_result=_loads_optional(row.last_update_result_json),
            epub_path=row.epub_path,
            epub_size_bytes=row.epub_size_bytes,
            epub_chapter_count=row.epub_chapter_count,
            epub_updated_at=row.epub_updated_at,
            export_mode=row.export_mode,
            export_formats=row.export_formats,
            metadata=metadata,
            chapter_count=(
                sum(counts.values())
                if effective is not None and effective.has_index
                else None
            ),
            counts=counts,
            created_at=row.created_at,
            updated_at=row.updated_at,
            capabilities=(
                CapabilitiesOut.from_capabilities(effective)
                if effective is not None
                else None
            ),
        )


class LibraryOut(ApiModel):
    items: list[NovelOut]
    total: int
    limit: int
    offset: int
    counts: dict[str, int]
    sources: dict[str, int]


class ChapterOut(ApiModel):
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
    downloaded_at: str | None
    error: str | None

    @classmethod
    def from_row(cls, row: ChapterRow) -> ChapterOut:
        return cls(
            id=row.id,
            novel_id=row.novel_id,
            source_chapter_id=row.source_chapter_id,
            ordinal=row.ordinal,
            volume=row.volume,
            chapter_number=row.chapter_number,
            title=row.title,
            source_url=row.source_url,
            state=row.state,
            file_path=row.file_path,
            content_hash=row.content_hash,
            byte_size=row.byte_size,
            is_locked=row.is_locked,
            downloaded_at=row.downloaded_at,
            error=row.error,
        )


class ChapterListOut(ApiModel):
    items: list[ChapterOut]
    total: int
    limit: int
    offset: int
    counts: dict[str, int]


class DownloadRequest(ApiModel):
    start: int = Field(default=1, ge=1)
    max_chapters: int | None = Field(default=None, ge=1)
    volumes: list[int] | None = None
    include_locked: bool = False
    force: bool = False
    build: bool = True


class UpdateRequest(ApiModel):
    build: bool = True


class RetryRequest(ApiModel):
    chapter_ids: list[str] | None = Field(default=None, max_length=1000)
    build: bool | None = None

    @field_validator("chapter_ids")
    @classmethod
    def _clean_chapter_ids(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned: list[str] = []
        for item in value:
            text = item.strip()
            if not text:
                continue
            if len(text) > 200:
                raise ValueError("chapter IDs must be 200 characters or fewer.")
            if text not in cleaned:
                cleaned.append(text)
        if not cleaned:
            raise ValueError("provide at least one chapter ID to retry.")
        return cleaned


class RebuildRequest(ApiModel):
    build: bool = True
    start: int | None = Field(default=None, ge=1)
    end: int | None = Field(default=None, ge=1)
    state: Literal["all", "complete", "removed"] | None = None
    current_remote_only: bool | None = None

    @model_validator(mode="after")
    def _validate_selection(self) -> RebuildRequest:
        if self.start is not None and self.end is not None and self.start > self.end:
            raise ValueError("start must be less than or equal to end.")
        if self.current_remote_only and self.state == "removed":
            raise ValueError(
                "current_remote_only cannot be combined with the removed state."
            )
        return self


class JobOut(ApiModel):
    id: str
    novel_id: str | None
    type: str
    status: str
    priority: int
    progress: float
    total: int
    completed: int
    message: str | None
    payload: dict[str, Any]
    result: dict[str, Any] | None
    error: dict[str, Any] | None
    cancel_requested: bool
    created_at: str
    started_at: str | None
    finished_at: str | None

    @classmethod
    def from_row(cls, row: JobRow) -> JobOut:
        return cls(
            id=row.id,
            novel_id=row.novel_id,
            type=row.type,
            status=row.status,
            priority=row.priority,
            progress=row.progress,
            total=row.total,
            completed=row.completed,
            message=row.message,
            payload=_loads_object(row.payload_json),
            result=_loads_optional(row.result_json),
            error=_loads_optional(row.error_json),
            cancel_requested=row.cancel_requested,
            created_at=row.created_at,
            started_at=row.started_at,
            finished_at=row.finished_at,
        )


class DeleteNovelOut(ApiModel):
    deleted: bool
    novel_id: str
    files_deleted: bool


class JobEventOut(ApiModel):
    id: int
    ts: str
    level: str
    message: str
    data: dict[str, Any]

    @classmethod
    def from_row(cls, row: JobEventRow) -> JobEventOut:
        return cls(
            id=row.id,
            ts=row.ts,
            level=row.level,
            message=row.message,
            data=_loads_object(row.data_json),
        )


class JobListOut(ApiModel):
    items: list[JobOut]
    total: int
    limit: int
    offset: int


class JobDetailOut(JobOut):
    events: list[JobEventOut]


class EventOut(ApiModel):
    id: int
    ts: str
    type: str
    novel_id: str | None
    job_id: str | None
    data: dict[str, Any]

    @classmethod
    def from_row(cls, row: EventRow) -> EventOut:
        return cls(
            id=row.id,
            ts=row.ts,
            type=row.type,
            novel_id=row.novel_id,
            job_id=row.job_id,
            data=_loads_object(row.data_json),
        )


class EventListOut(ApiModel):
    events: list[EventOut]
    last_id: int


class PathsOut(ApiModel):
    data_dir: str
    library_root: str
    database_path: str
    log_dir: str
    styles_path: str
    resources_dir: str
    novels_root: str


class ShutdownOut(ApiModel):
    status: str


class ProfileOut(ApiModel):
    source: str
    supports_profile: bool
    path: str | None = None
    exists: bool = False
    browser_open: bool = False
    browser_state: str | None = None
    browser_url: str | None = None
    opened_at: str | None = None
    login_url: str | None = None
    timeout_seconds: int | None = None
    error: str | None = None


class ProfilesOut(ApiModel):
    profiles: list[ProfileOut]


class ProfileResetRequest(ApiModel):
    confirm: bool = False


class ProfileResetOut(ApiModel):
    source: str
    path: str
    exists: bool
    removed: bool


class ProfileTestOut(ApiModel):
    source: str
    path: str
    ok: bool
    status: str
    message: str
    checked_at: str


class PandocDiagnosticsOut(ApiModel):
    available: bool
    version: str | None = None
    path: str | None = None
    source: str | None = None
    expected_major: int
    bundled_version: str | None = None
    error: str | None = None


class BrowserChannelOut(ApiModel):
    available: bool
    path: str | None = None


class ChromiumInstallOut(ApiModel):
    state: str
    message: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    expected_revision: str | None = None
    installed_revision: str | None = None
    error: str | None = None


class ChromiumDiagnosticsOut(ApiModel):
    installed: bool
    expected_revision: str | None = None
    installed_revision: str | None = None
    path: str | None = None
    mismatch: bool = False
    browsers_dir: str | None = None
    install: ChromiumInstallOut


class BrowserDiagnosticsOut(ApiModel):
    chrome: BrowserChannelOut
    edge: BrowserChannelOut
    channels: list[str]
    selected_channel: str | None = None
    chromium: ChromiumDiagnosticsOut
    ready: bool
    needs_chromium: bool


class DiagnosticsOut(ApiModel):
    pandoc: PandocDiagnosticsOut
    browser: BrowserDiagnosticsOut
    epub_available: bool


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WINDOWS_NAMES = {
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
    "CON",
    "PRN",
    "AUX",
    "NUL",
}


def clean_epub_filename(value: str | None) -> str | None:
    """Normalize an EPUB filename, or return None to use the title default."""
    if value is None:
        return None
    cleaned = value.strip().rstrip(" .")
    if not cleaned:
        return None
    if cleaned in {".", ".."} or _INVALID_FILENAME_CHARS.search(cleaned):
        raise ValueError(
            "EPUB filename cannot contain path separators or reserved characters."
        )
    if not cleaned.casefold().endswith(".epub"):
        cleaned = f"{cleaned}.epub"
    if len(cleaned) > 200:
        raise ValueError("EPUB filename must be 200 characters or fewer.")
    stem = cleaned[: -len(".epub")].strip()
    if not stem:
        raise ValueError("EPUB filename cannot be empty.")
    if stem.casefold() in {name.casefold() for name in _RESERVED_WINDOWS_NAMES}:
        raise ValueError("EPUB filename is reserved on Windows.")
    return cleaned


def row_capabilities(
    row: NovelRow,
    capabilities: SourceCapabilities | None,
    *,
    metadata: dict[str, Any] | None = None,
) -> SourceCapabilities | None:
    """Narrow capabilities for rows whose persisted Fenrir grid was unknown."""
    if capabilities is None or not capabilities.has_index:
        return capabilities
    if metadata is None:
        metadata = _loads_object(row.metadata_json)
    index_available = metadata.get("index_available")
    if index_available is False:
        return replace(capabilities, has_index=False)
    if row.source == "fenrirealm" and index_available is not True:
        return replace(capabilities, has_index=False)
    return capabilities


def _cover_origin(row: NovelRow) -> Literal["local", "source"] | None:
    if row.cover_local_path and row.cover_path == row.cover_local_path:
        return "local"
    if row.cover_source_path and row.cover_path == row.cover_source_path:
        return "source"
    return None


def _loads_object(value: str) -> dict[str, Any]:
    parsed = _loads(value)
    return parsed if isinstance(parsed, dict) else {}


def _loads_optional(value: str | None) -> dict[str, Any] | None:
    if value is None:
        return None
    parsed = _loads(value)
    return parsed if isinstance(parsed, dict) else None


def _loads(value: str) -> Any:
    try:
        return json.loads(value)
    except ValueError:
        return None
