"""Library, novel, chapter, job-enqueue, and file-streaming routes."""

from __future__ import annotations

import logging
import mimetypes
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Body, Query, Request, Response

from service.wndownloader_service.api.deps import (
    AdapterFactory,
    AdapterFactoryDep,
    ContextDep,
    CoverFetcherDep,
    PreviewsDep,
    ProvisionerDep,
)
from service.wndownloader_service.api.previews import PreviewEntry
from service.wndownloader_service.api.schemas import (
    AddNovelRequest,
    ChapterListOut,
    ChapterOut,
    CssOverrideIn,
    DeleteNovelOut,
    DownloadRequest,
    DuplicateNovelOut,
    JobOut,
    LibraryOut,
    NovelOut,
    NovelPatch,
    NovelPreviewOut,
    PreviewRequest,
    RebuildRequest,
    RetryRequest,
    UpdateRequest,
    row_capabilities,
)
from service.wndownloader_service.api.streaming import stream_file
from service.wndownloader_service.checks import next_check_time
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.core.errors import (
    ConflictError,
    EpubUnavailable,
    FilesystemError,
    NotFoundError,
    SourceError,
    UnsupportedCapability,
    ValidationError,
)
from service.wndownloader_service.core.types import (
    ChapterRef,
    NovelMetadata,
    SourceCapabilities,
)
from service.wndownloader_service.models import NovelRow
from service.wndownloader_service.presentation import (
    MAX_COVER_BYTES,
    cache_source_cover,
    fetch_remote_cover,
    remove_css,
    remove_local_cover,
    sniff_image_type,
    store_css,
    store_local_cover,
    store_source_cover,
)
from service.wndownloader_service.recovery import enqueue_novel_retry
from service.wndownloader_service.repositories import CHAPTER_STATES
from service.wndownloader_service.sources import (
    create_adapter,
    source_capabilities,
)
from utils import detect_source

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["library"])

EPUB_MEDIA_TYPE = "application/epub+zip"


@router.get("/library", response_model=LibraryOut)
def list_library(
    context: ContextDep,
    adapter_factory: AdapterFactoryDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    source: Annotated[
        str | None,
        Query(pattern="^(novelight|fenrirealm|royalroad)$"),
    ] = None,
    status: Annotated[str | None, Query(max_length=32)] = None,
    sort: Annotated[str, Query(pattern="^(updated|created|title|checked)$")] = "updated",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LibraryOut:
    """Return one paged, filtered library slice with status/source counts."""
    rows, total = context.novels.list_library(
        query=q,
        source=source,
        status=status,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    counts = context.chapters.counts_for_novels(row.id for row in rows)
    capabilities_by_source: dict[str, SourceCapabilities | None] = {}
    for row in rows:
        if row.source not in capabilities_by_source:
            capabilities_by_source[row.source] = _capabilities(
                adapter_factory, row.source
            )
    return LibraryOut(
        items=[
            NovelOut.from_row(
                row,
                counts.get(row.id, {}),
                capabilities=capabilities_by_source[row.source],
            )
            for row in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
        counts=context.novels.counts_by_status(),
        sources=context.novels.counts_by_source(),
    )


@router.post("/novels/preview", response_model=NovelPreviewOut)
def preview_novel(
    payload: PreviewRequest,
    context: ContextDep,
    previews: PreviewsDep,
    adapter_factory: AdapterFactoryDep,
) -> NovelPreviewOut:
    """Fetch metadata and the index without saving anything."""
    metadata, chapters, capabilities = _fetch_preview(
        payload.url, payload.source, adapter_factory
    )
    entry = previews.add(metadata, chapters, capabilities)
    return _preview_out(context, entry)


@router.post("/novels", response_model=NovelOut, status_code=201)
def add_novel(
    payload: AddNovelRequest,
    context: ContextDep,
    previews: PreviewsDep,
    adapter_factory: AdapterFactoryDep,
    cover_fetcher: CoverFetcherDep,
) -> NovelOut:
    """Add a novel from a live preview token or a freshly fetched URL."""
    preview: PreviewEntry | None = None
    if payload.preview_token is not None:
        preview = previews.require(payload.preview_token)
        metadata = preview.metadata
        chapters = preview.chapters
        capabilities = preview.capabilities
    else:
        metadata, chapters, capabilities = _fetch_preview(
            payload.url or "", payload.source, adapter_factory
        )

    existing = context.novels.get_by_source(
        metadata.source, metadata.source_novel_id
    )
    if existing is not None:
        raise ConflictError(
            "this novel is already in the library.",
            details={
                "source": metadata.source,
                "source_novel_id": metadata.source_novel_id,
                "existing_novel_id": existing.id,
                "existing_title": existing.title,
            },
        )

    novel = context.novels.create(
        source=metadata.source,
        source_novel_id=metadata.source_novel_id,
        source_url=metadata.source_url,
        slug=payload.slug or metadata.slug,
        title=payload.title or metadata.title,
        author=metadata.author,
        description=metadata.description,
        language=metadata.language,
        cover_url=metadata.cover_url,
        auto_update=payload.auto_update,
        auto_apply_updates=payload.auto_apply_updates,
        check_interval_minutes=payload.check_interval_minutes,
        next_check_at=next_check_time(payload.check_interval_minutes),
        metadata=metadata.metadata,
    )
    try:
        context.chapters.sync_index(novel.id, chapters)
        context.files.ensure_novel_dir(novel.id)
    except BaseException:
        context.novels.delete(novel.id)
        raise
    cached = cache_source_cover(context, novel, fetcher=cover_fetcher)
    if cached is not None:
        novel = cached
    if preview is not None:
        previews.remove(preview.token)
    context.events.append(
        "library_changed",
        novel_id=novel.id,
        data={"action": "added", "title": novel.title},
    )
    return _novel_out(context, novel, capabilities)


@router.get("/novels/{novel_id}", response_model=NovelOut)
def get_novel(
    novel_id: str,
    context: ContextDep,
    adapter_factory: AdapterFactoryDep,
) -> NovelOut:
    """Return one novel with chapter counts and source capabilities."""
    novel = context.novels.require(novel_id)
    return _novel_out(context, novel, _capabilities(adapter_factory, novel.source))


@router.patch("/novels/{novel_id}", response_model=NovelOut)
def patch_novel(
    novel_id: str,
    payload: NovelPatch,
    context: ContextDep,
    adapter_factory: AdapterFactoryDep,
) -> NovelOut:
    """Update display, presentation, and auto-update settings."""
    context.novels.require(novel_id)
    fields = payload.model_dump(exclude_unset=True)
    if "title" in fields and fields["title"] is None:
        raise ValidationError(
            "title cannot be null.", details={"field": "title"}
        )
    if "author" in fields and fields["author"] is None:
        fields["author"] = ""
    if "description" in fields and fields["description"] is None:
        fields["description"] = ""
    if "language" in fields and fields["language"] is None:
        fields["language"] = "en"
    updated = context.novels.update(novel_id, **fields)
    if updated is None:
        raise NotFoundError("novel not found.", details={"novel_id": novel_id})
    context.events.append(
        "library_changed",
        novel_id=novel_id,
        data={"action": "updated", "title": updated.title},
    )
    return _novel_out(
        context, updated, _capabilities(adapter_factory, updated.source)
    )


@router.delete("/novels/{novel_id}", response_model=DeleteNovelOut)
def delete_novel(
    novel_id: str,
    context: ContextDep,
    delete_files: Annotated[bool, Query()] = False,
) -> DeleteNovelOut:
    """Remove a novel row and optionally its library directory."""
    novel = context.novels.require(novel_id)
    context.novels.delete(novel_id)
    files_deleted = False
    if delete_files:
        try:
            files_deleted = context.files.delete_novel(novel_id)
        except FilesystemError:
            logger.exception("Could not delete files for novel %s", novel_id)
    context.events.append(
        "library_changed",
        novel_id=novel_id,
        data={"action": "deleted", "title": novel.title},
    )
    return DeleteNovelOut(
        deleted=True, novel_id=novel_id, files_deleted=files_deleted
    )


@router.get("/novels/{novel_id}/chapters", response_model=ChapterListOut)
def list_chapters(
    novel_id: str,
    context: ContextDep,
    state: Annotated[list[str] | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ChapterListOut:
    """Return ordered chapter rows with optional state filters."""
    context.novels.require(novel_id)
    states = tuple(dict.fromkeys(state or ()))
    unknown = sorted(set(states) - set(CHAPTER_STATES))
    if unknown:
        raise ValidationError(
            "unknown chapter state filter.",
            details={"states": unknown, "allowed": list(CHAPTER_STATES)},
        )
    rows, total = context.chapters.list_chapters(
        novel_id, states=states, limit=limit, offset=offset
    )
    return ChapterListOut(
        items=[ChapterOut.from_row(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
        counts=context.chapters.counts(novel_id),
    )


@router.post("/novels/{novel_id}/check", response_model=JobOut, status_code=202)
def enqueue_check(novel_id: str, context: ContextDep) -> JobOut:
    """Enqueue an update check for one novel."""
    return _enqueue(context, context.novels.require(novel_id), "check", {})


@router.post("/novels/{novel_id}/download", response_model=JobOut, status_code=202)
def enqueue_download(
    novel_id: str,
    context: ContextDep,
    payload: Annotated[DownloadRequest | None, Body()] = None,
) -> JobOut:
    """Enqueue a selection download for one novel."""
    options = payload or DownloadRequest()
    return _enqueue(
        context,
        context.novels.require(novel_id),
        "download",
        options.model_dump(exclude_none=True),
    )


@router.post("/novels/{novel_id}/update", response_model=JobOut, status_code=202)
def enqueue_update(
    novel_id: str,
    context: ContextDep,
    payload: Annotated[UpdateRequest | None, Body()] = None,
) -> JobOut:
    """Enqueue a new-chapter update for one novel."""
    options = payload or UpdateRequest()
    return _enqueue(
        context,
        context.novels.require(novel_id),
        "update",
        options.model_dump(),
    )


@router.post("/novels/{novel_id}/retry", response_model=JobOut, status_code=202)
def enqueue_retry(
    novel_id: str,
    context: ContextDep,
    payload: Annotated[RetryRequest | None, Body()] = None,
) -> JobOut:
    """Enqueue a targeted retry for failed chapters of one novel."""
    options = payload or RetryRequest()
    job = enqueue_novel_retry(
        context,
        novel_id,
        chapter_ids=options.chapter_ids,
        build=options.build,
    )
    return JobOut.from_row(job)


@router.post("/novels/{novel_id}/rebuild", response_model=JobOut, status_code=202)
def enqueue_rebuild(
    novel_id: str,
    context: ContextDep,
    provisioner: ProvisionerDep,
    payload: Annotated[RebuildRequest | None, Body()] = None,
) -> JobOut:
    """Enqueue an EPUB rebuild for one novel."""
    pandoc = provisioner.pandoc()
    if not pandoc.get("available"):
        raise EpubUnavailable(
            "EPUB generation is unavailable: "
            f"{pandoc.get('error') or 'Pandoc 3.x was not found.'}",
            details={"engine": "pandoc"},
        )
    options = payload or RebuildRequest()
    return _enqueue(
        context,
        context.novels.require(novel_id),
        "rebuild",
        options.model_dump(exclude_none=True),
    )


@router.post("/novels/{novel_id}/metadata", response_model=JobOut, status_code=202)
def enqueue_metadata(novel_id: str, context: ContextDep) -> JobOut:
    """Enqueue a metadata and cover refresh for one novel."""
    return _enqueue(context, context.novels.require(novel_id), "metadata", {})


@router.get("/novels/{novel_id}/epub")
def download_epub(
    novel_id: str,
    request: Request,
    context: ContextDep,
) -> Response:
    """Stream the stored EPUB, honoring a single byte range."""
    novel = context.novels.require(novel_id)
    if not novel.epub_path:
        raise NotFoundError(
            "this novel has no EPUB yet.", details={"novel_id": novel_id}
        )
    path = _stored_file(context, novel.epub_path, novel_id)
    return stream_file(
        path,
        media_type=EPUB_MEDIA_TYPE,
        filename=Path(novel.epub_path).name or f"{novel.slug}.epub",
        range_header=request.headers.get("range"),
    )


@router.get("/novels/{novel_id}/cover")
def download_cover(novel_id: str, context: ContextDep) -> Response:
    """Stream the stored cover image when one exists."""
    novel = context.novels.require(novel_id)
    if not novel.cover_path:
        raise NotFoundError(
            "this novel has no local cover.", details={"novel_id": novel_id}
        )
    path = _stored_file(context, novel.cover_path, novel_id)
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return stream_file(
        path,
        media_type=media_type,
        filename=path.name,
        range_header=None,
    )


@router.put("/novels/{novel_id}/cover/local", response_model=NovelOut)
async def upload_local_cover(
    novel_id: str,
    request: Request,
    context: ContextDep,
    adapter_factory: AdapterFactoryDep,
) -> NovelOut:
    """Store a user-uploaded cover as the highest-priority image."""
    novel = context.novels.require(novel_id)
    data = await request.body()
    if not data:
        raise ValidationError(
            "the cover image is empty.", details={"novel_id": novel_id}
        )
    if len(data) > MAX_COVER_BYTES:
        raise ValidationError(
            "cover images must be 5 MB or smaller.",
            details={"novel_id": novel_id, "max_bytes": MAX_COVER_BYTES},
        )
    suffix = sniff_image_type(data)
    if suffix is None:
        raise ValidationError(
            "cover images must be JPEG, PNG, or WebP.",
            details={
                "novel_id": novel_id,
                "allowed": ["image/jpeg", "image/png", "image/webp"],
            },
        )
    updated = store_local_cover(context, novel, data, suffix=suffix)
    context.events.append(
        "library_changed",
        novel_id=novel_id,
        data={"action": "cover", "origin": "local"},
    )
    return _novel_out(
        context, updated, _capabilities(adapter_factory, updated.source)
    )


@router.delete("/novels/{novel_id}/cover/local", response_model=NovelOut)
def delete_local_cover(
    novel_id: str,
    context: ContextDep,
    adapter_factory: AdapterFactoryDep,
) -> NovelOut:
    """Remove the local override and fall back to the source image."""
    novel = context.novels.require(novel_id)
    updated = remove_local_cover(context, novel)
    context.events.append(
        "library_changed",
        novel_id=novel_id,
        data={
            "action": "cover",
            "origin": "source" if updated.cover_path else "fallback",
        },
    )
    return _novel_out(
        context, updated, _capabilities(adapter_factory, updated.source)
    )


@router.post("/novels/{novel_id}/cover/refresh", response_model=NovelOut)
def refresh_source_cover(
    novel_id: str,
    context: ContextDep,
    adapter_factory: AdapterFactoryDep,
) -> NovelOut:
    """Fetch the source cover now and keep a local override on top."""
    novel = context.novels.require(novel_id)
    if not novel.cover_url:
        raise ValidationError(
            "this novel has no source cover URL.",
            details={"novel_id": novel_id, "field": "cover_url"},
        )
    fetched = fetch_remote_cover(novel.cover_url)
    if fetched is None:
        raise SourceError(
            "could not download the source cover image.",
            details={"novel_id": novel_id, "url": novel.cover_url},
        )
    data, suffix = fetched
    updated = store_source_cover(context, novel, data, suffix=suffix)
    context.events.append(
        "library_changed",
        novel_id=novel_id,
        data={"action": "cover", "origin": "source"},
    )
    return _novel_out(
        context, updated, _capabilities(adapter_factory, updated.source)
    )


@router.put("/novels/{novel_id}/css", response_model=NovelOut)
def set_css_override(
    novel_id: str,
    payload: CssOverrideIn,
    context: ContextDep,
    adapter_factory: AdapterFactoryDep,
) -> NovelOut:
    """Store an EPUB stylesheet override for this novel."""
    novel = context.novels.require(novel_id)
    updated = store_css(context, novel, payload.content)
    context.events.append(
        "library_changed",
        novel_id=novel_id,
        data={"action": "css"},
    )
    return _novel_out(
        context, updated, _capabilities(adapter_factory, updated.source)
    )


@router.delete("/novels/{novel_id}/css", response_model=NovelOut)
def delete_css_override(
    novel_id: str,
    context: ContextDep,
    adapter_factory: AdapterFactoryDep,
) -> NovelOut:
    """Remove the EPUB stylesheet override and use the bundled stylesheet."""
    novel = context.novels.require(novel_id)
    updated = remove_css(context, novel)
    context.events.append(
        "library_changed",
        novel_id=novel_id,
        data={"action": "css", "reset": True},
    )
    return _novel_out(
        context, updated, _capabilities(adapter_factory, updated.source)
    )


def _preview_out(
    context: AppContext, entry: PreviewEntry
) -> NovelPreviewOut:
    existing = context.novels.get_by_source(
        entry.metadata.source, entry.metadata.source_novel_id
    )
    duplicate = None
    if existing is not None:
        counts = context.chapters.counts(existing.id)
        existing_capabilities = row_capabilities(existing, entry.capabilities)
        duplicate = DuplicateNovelOut(
            id=existing.id,
            title=existing.title,
            author=existing.author,
            chapter_count=(
                sum(counts.values())
                if existing_capabilities is not None
                and existing_capabilities.has_index
                else None
            ),
        )
    return NovelPreviewOut.from_metadata(
        token=entry.token,
        expires_at=entry.expires_at_iso,
        metadata=entry.metadata,
        chapter_count=(
            len(entry.chapters) if entry.capabilities.has_index else None
        ),
        capabilities=entry.capabilities,
        duplicate=duplicate,
    )


def _fetch_preview(
    url: str,
    source: str | None,
    adapter_factory: AdapterFactory,
) -> tuple[NovelMetadata, tuple[ChapterRef, ...], SourceCapabilities]:
    _require_http_url(url)
    source_name = source or detect_source(url)
    adapter = adapter_factory(source_name)
    try:
        metadata = adapter.fetch_metadata(url)
        chapters = (
            tuple(adapter.fetch_index(metadata.source_url, metadata))
            if adapter.capabilities.has_index
            else ()
        )
        return metadata, chapters, adapter.capabilities
    finally:
        adapter.close()


def _require_http_url(url: str) -> None:
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValidationError(
            "url must be an absolute http(s) URL.",
            details={"url": url},
        )


def _novel_out(
    context: AppContext,
    novel: NovelRow,
    capabilities: SourceCapabilities | None,
) -> NovelOut:
    return NovelOut.from_row(
        novel,
        context.chapters.counts(novel.id),
        capabilities=capabilities,
    )


def _capabilities(
    adapter_factory: AdapterFactory, source: str
) -> SourceCapabilities | None:
    if adapter_factory is create_adapter:
        return source_capabilities(source)
    try:
        adapter = adapter_factory(source)
    except UnsupportedCapability:
        return None
    try:
        return adapter.capabilities
    finally:
        adapter.close()


def _stored_file(context: AppContext, relative: str, novel_id: str) -> Path:
    try:
        path = context.files.resolve(relative)
    except FilesystemError as exc:
        raise NotFoundError(
            "the stored file path is invalid.",
            details={"novel_id": novel_id},
        ) from exc
    if not path.is_file():
        raise NotFoundError(
            "the stored file is missing.", details={"novel_id": novel_id}
        )
    return path


def _enqueue(
    context: AppContext,
    novel: NovelRow,
    job_type: str,
    payload: dict[str, object],
) -> JobOut:
    job = context.jobs.enqueue(job_type, novel_id=novel.id, payload=payload)
    context.events.append(
        "job_queued",
        novel_id=novel.id,
        job_id=job.id,
        data={"type": job_type},
    )
    return JobOut.from_row(job)
