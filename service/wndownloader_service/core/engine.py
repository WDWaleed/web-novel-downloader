"""Cancellable service engine for downloads, checks, updates, and rebuilds.

The engine owns one source adapter per job, reuses the CLI's manifest, diff,
and EPUB helpers, and emits ordered :class:`JobEvent` values through a plain
callback. It never prints Rich output, never exits the process, and stops at
chapter boundaries when ``cancel()`` returns True.

Modes:

* ``download_selection`` - resolve metadata and a selected chapter range, then
  fetch, save, and optionally compile an EPUB.
* ``check_updates`` - diff the remote index against the local manifest without
  fetching a chapter or writing files.
* ``update_new`` - download only new or incomplete chapters and rebuild the
  library-scope EPUB only when every requested chapter succeeds.
* ``retry_chapters`` - retry only an explicit set of chapter IDs (for example
  the failed chapters from a previous job) and rebuild when they all succeed.
* ``rebuild`` - recompile an EPUB from complete local chapters with no source
  network access.
"""

from __future__ import annotations

import logging
import os
import random
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from epub_builder import build_epub, get_chapter_write_path, save_chapter_file
from manifest import STATE_COMPLETE, ChapterLocation, ManifestStore
from pandoc_runtime import PandocUnavailableError
from parser import Chapter, ChapterMeta
from service.wndownloader_service.config import resolve_style_path
from service.wndownloader_service.core.errors import (
    ChallengeRequired,
    ConflictError,
    EndOfSeries,
    EpubUnavailable,
    FilesystemError,
    InternalError,
    ParseError,
    ServiceError,
    UnsupportedCapability,
    ValidationError,
)
from service.wndownloader_service.core.events import (
    EventSink,
    JobEvent,
    JobEventType,
)
from service.wndownloader_service.core.protocol import SourceAdapter
from service.wndownloader_service.core.types import (
    ChapterContent,
    ChapterRef,
    NovelMetadata,
)
from service.wndownloader_service.sources import create_adapter
from source_config import resolve_pacing
from updates import ChapterDiff, RemoteChapter, diff_manifest
from utils import detect_source, slugify

logger = logging.getLogger(__name__)

# Mirrors the Fenrir Realm CLI tolerance for consecutive missing chapters.
DEFAULT_MAX_GAP = 3

# One source job at a time: the sites and browser profiles are not safe to run
# in parallel, and the future job queue will serialize jobs the same way.
_SOURCE_JOB_LOCK = threading.Lock()

JobMode = Literal[
    "download_selection",
    "check_updates",
    "update_new",
    "retry_chapters",
    "rebuild",
]
JobStatus = Literal[
    "complete", "partial", "up_to_date", "cancelled", "no_chapters"
]
ChapterOutcomeStatus = Literal["saved", "cached", "failed"]

EpubBuilder = Callable[..., str]
AdapterFactory = Callable[[str], SourceAdapter]
RebuildFiles = Callable[[], list[str]]


@dataclass(frozen=True, slots=True)
class ChapterOutcome:
    """One chapter's result inside a job."""

    chapter_id: str
    ordinal: int
    title: str
    status: ChapterOutcomeStatus
    path: str | None = None
    error: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class JobResult:
    """The final summary returned by an engine mode."""

    mode: JobMode
    job_id: str
    metadata: NovelMetadata
    status: JobStatus
    outcomes: tuple[ChapterOutcome, ...] = ()
    epub_path: str | None = None
    epub_chapter_count: int | None = None
    retained_epub: str | None = None
    diff: ChapterDiff | None = None
    reason: str | None = None

    @property
    def saved(self) -> int:
        """Return the number of chapters written in this job."""
        return sum(1 for row in self.outcomes if row.status == "saved")

    @property
    def cached(self) -> int:
        """Return the number of chapters skipped because a valid file exists."""
        return sum(1 for row in self.outcomes if row.status == "cached")

    @property
    def failed(self) -> int:
        """Return the number of chapters that failed or were reported as gaps."""
        return sum(1 for row in self.outcomes if row.status == "failed")


@dataclass(slots=True)
class _LoopState:
    """Mutable state for one chapter loop."""

    total: int
    outcomes: list[ChapterOutcome] = field(default_factory=list)
    cancelled: bool = False
    reason: str | None = None
    consecutive_failures: int = 0

    @property
    def failed(self) -> int:
        return sum(1 for row in self.outcomes if row.status == "failed")


class Engine:
    """Run one service job with one adapter and one cooperative cancel flag."""

    def __init__(
        self,
        *,
        library_root: str | Path,
        job_id: str = "",
        progress: EventSink | None = None,
        cancel: Callable[[], bool] | None = None,
        adapter_factory: AdapterFactory = create_adapter,
        epub_builder: EpubBuilder = build_epub,
        css_file: str | Path | None = None,
        cover_path: str | None = None,
        epub_filename: str | None = None,
        delay: float | None = None,
        jitter: float | None = None,
        fast_mode: bool = False,
        max_gap: int = DEFAULT_MAX_GAP,
        sleep: Callable[[float], None] = time.sleep,
        novel_dir: str | Path | None = None,
        rebuild_files: RebuildFiles | None = None,
        log_path: str | Path | None = None,
    ) -> None:
        if max_gap < 1:
            raise ValueError("max_gap must be at least 1")
        self.library_root = Path(library_root)
        self._novel_dir_override = (
            Path(novel_dir).resolve() if novel_dir is not None else None
        )
        self._rebuild_files_provider = rebuild_files
        self.job_id = job_id
        self._progress = progress
        self._cancel = cancel
        self._adapter_factory = adapter_factory
        self._epub_builder = epub_builder
        self.css_file = (
            str(resolve_style_path()) if css_file is None else str(css_file)
        )
        self.cover_path = cover_path
        self.epub_filename = epub_filename
        self._delay = delay
        self._jitter = jitter
        self._fast_mode = fast_mode
        self.max_gap = max_gap
        self._sleep = sleep
        self._sequence = 0
        self._active_source = "novelight"
        self._log_path = str(log_path) if log_path is not None else None

    # ------------------------------------------------------------------
    # Public modes
    # ------------------------------------------------------------------

    def download_selection(
        self,
        url: str,
        *,
        source: str | None = None,
        start: int = 1,
        max_chapters: int | None = None,
        volumes: Iterable[int] | None = None,
        include_locked: bool = False,
        force: bool = False,
        build: bool = True,
    ) -> JobResult:
        """Download a selected chapter range and optionally build an EPUB."""
        with self._source_job("download_selection", url, source) as adapter:
            metadata = self._resolve_metadata(adapter, url)
            volume_filter = set(volumes) if volumes else None

            full_refs = self._full_index(adapter, metadata)
            selected = adapter.plan_chapters(
                metadata,
                start=start,
                max_chapters=max_chapters,
                volumes=volume_filter,
                include_locked=include_locked,
            )
            self._emit(
                "index_resolved",
                {
                    "total": len(full_refs if full_refs is not None else selected),
                    "selected": len(selected),
                },
            )

            novel_dir = self._novel_dir(metadata)
            chapters_dir = str(novel_dir / "chapters")
            manifest = self._manifest(metadata)
            layout_refs = full_refs if full_refs is not None else selected
            use_volumes = self._use_volumes(layout_refs)

            manifest.sync_index(
                self._locations(layout_refs, chapters_dir, use_volumes)
            )
            manifest.save()

            state = self._download_loop(
                adapter,
                manifest,
                selected,
                metadata,
                chapters_dir=chapters_dir,
                use_volumes=use_volumes,
                force=force,
            )

            epub_path: str | None = None
            epub_chapters: int | None = None
            retained: str | None = None
            if state.cancelled:
                retained = self._existing_epub(metadata)
            elif build and state.outcomes:
                saved_files = [
                    str(novel_dir / row.path)
                    for row in state.outcomes
                    if row.path and row.status in ("saved", "cached")
                ]
                if saved_files:
                    epub_path = self._build_epub(
                        metadata,
                        saved_files,
                        use_volumes=use_volumes,
                    )
                    epub_chapters = len(saved_files)

            status: JobStatus = (
                "cancelled"
                if state.cancelled
                else ("partial" if state.failed else "complete")
            )
            result = JobResult(
                mode="download_selection",
                job_id=self.job_id,
                metadata=metadata,
                status=status,
                outcomes=tuple(state.outcomes),
                epub_path=epub_path,
                epub_chapter_count=epub_chapters,
                retained_epub=retained,
                reason=state.reason,
            )
            self._finish(result)
            return result

    def check_updates(
        self, url: str, *, source: str | None = None
    ) -> JobResult:
        """Report new, removed, reordered, and incomplete chapters."""
        with self._source_job("check_updates", url, source) as adapter:
            self._require_diff_support(adapter)
            metadata = self._resolve_metadata(adapter, url)
            refs = adapter.fetch_index(metadata.source_url, metadata)
            self._emit("index_resolved", {"total": len(refs), "selected": 0})

            manifest = self._manifest(metadata)
            diff = diff_manifest(
                manifest.manifest,
                self._remote(refs),
                is_complete=manifest.is_complete,
            )
            status: JobStatus = "up_to_date" if diff.up_to_date else "complete"
            result = JobResult(
                mode="check_updates",
                job_id=self.job_id,
                metadata=metadata,
                status=status,
                diff=diff,
            )
            self._finish(result)
            return result

    def update_new(
        self,
        url: str,
        *,
        source: str | None = None,
        build: bool = True,
    ) -> JobResult:
        """Download only new/incomplete chapters and rebuild when safe."""
        with self._source_job("update_new", url, source) as adapter:
            self._require_diff_support(adapter)
            metadata = self._resolve_metadata(adapter, url)
            refs = adapter.fetch_index(metadata.source_url, metadata)
            self._emit("index_resolved", {"total": len(refs), "selected": 0})

            novel_dir = self._novel_dir(metadata)
            chapters_dir = str(novel_dir / "chapters")
            manifest = self._manifest(metadata)
            diff = diff_manifest(
                manifest.manifest,
                self._remote(refs),
                is_complete=manifest.is_complete,
            )

            if diff.up_to_date:
                result = JobResult(
                    mode="update_new",
                    job_id=self.job_id,
                    metadata=metadata,
                    status="up_to_date",
                    diff=diff,
                )
                self._finish(result)
                return result

            use_volumes = self._use_volumes(refs)
            # Sync only after the diff: sync updates ordinals, which would
            # otherwise hide reorders detected by the identity-level diff.
            manifest.sync_index(self._locations(refs, chapters_dir, use_volumes))
            manifest.save()

            download_ids = diff.download_ids
            targets = [
                ref for ref in refs if ref.source_chapter_id in download_ids
            ]
            state = self._download_loop(
                adapter,
                manifest,
                targets,
                metadata,
                chapters_dir=chapters_dir,
                use_volumes=use_volumes,
                force=False,
            )

            epub_path: str | None = None
            epub_chapters: int | None = None
            retained: str | None = None
            if state.cancelled or state.failed:
                retained = self._existing_epub(metadata)
            elif build:
                files = self._rebuild_files(manifest)
                if files:
                    epub_path = self._build_epub(
                        metadata,
                        files,
                        use_volumes=use_volumes,
                    )
                    epub_chapters = len(files)

            if state.cancelled:
                status: JobStatus = "cancelled"
            elif state.failed:
                status = "partial"
            else:
                status = "complete"
            result = JobResult(
                mode="update_new",
                job_id=self.job_id,
                metadata=metadata,
                status=status,
                outcomes=tuple(state.outcomes),
                epub_path=epub_path,
                epub_chapter_count=epub_chapters,
                retained_epub=retained,
                diff=diff,
                reason=state.reason,
            )
            self._finish(result)
            return result

    def retry_chapters(
        self,
        metadata: NovelMetadata,
        chapter_ids: Iterable[str],
        *,
        build: bool = True,
        fallback_refs: Iterable[ChapterRef] = (),
    ) -> JobResult:
        """Retry only explicit chapter IDs and rebuild when all succeed.

        The targets come from a previous job's failed chapters (or from the
        library's failed/incomplete rows). Only those IDs are fetched; complete
        chapters with a valid cached file are reported as cached and never
        re-downloaded. The previous EPUB is retained on cancel or failure.
        ``fallback_refs`` supplies metadata for non-indexed sources whose
        failed chapters were never written to the manifest.
        """
        target_ids = list(
            dict.fromkeys(str(cid) for cid in chapter_ids if str(cid))
        )
        if not target_ids:
            raise ValidationError(
                "provide at least one chapter ID to retry.",
                details={"chapter_ids": []},
            )

        with self._source_job(
            "retry_chapters", metadata.source_url, metadata.source
        ) as adapter:
            manifest = self._manifest(metadata)
            refs_by_id = self._manifest_refs(manifest)
            for ref in fallback_refs:
                refs_by_id.setdefault(ref.source_chapter_id, ref)
            if adapter.capabilities.has_index:
                remote = adapter.fetch_index(metadata.source_url, metadata)
                self._emit(
                    "index_resolved",
                    {"total": len(remote), "selected": len(target_ids)},
                )
                for ref in remote:
                    if ref.source_chapter_id in target_ids:
                        refs_by_id[ref.source_chapter_id] = ref
            else:
                self._emit(
                    "index_resolved",
                    {
                        "total": len(refs_by_id),
                        "selected": min(len(target_ids), len(refs_by_id)),
                    },
                )

            known = sorted(
                (
                    refs_by_id[cid]
                    for cid in target_ids
                    if cid in refs_by_id
                ),
                key=lambda ref: (ref.ordinal, ref.source_chapter_id),
            )
            unknown = [cid for cid in target_ids if cid not in refs_by_id]

            novel_dir = self._novel_dir(metadata)
            chapters_dir = str(novel_dir / "chapters")
            use_volumes = self._use_volumes(refs_by_id.values())
            if known:
                manifest.sync_index(
                    self._locations(known, chapters_dir, use_volumes)
                )
            state = self._download_loop(
                adapter,
                manifest,
                known,
                metadata,
                chapters_dir=chapters_dir,
                use_volumes=use_volumes,
                force=False,
            )
            for chapter_id in unknown:
                error = self._with_diagnostics(
                    {
                        "code": "not_found",
                        "message": (
                            "chapter is not available in the library or "
                            "source index."
                        ),
                        "retryable": False,
                        "details": {"chapter_id": chapter_id},
                    }
                )
                state.outcomes.append(
                    ChapterOutcome(
                        chapter_id=chapter_id,
                        ordinal=0,
                        title=chapter_id,
                        status="failed",
                        error=error,
                    )
                )
                self._emit(
                    "chapter_failed",
                    {
                        "chapter_id": chapter_id,
                        "ordinal": 0,
                        "title": chapter_id,
                        "error": error,
                    },
                )
            if unknown:
                state.total = len(target_ids)
                self._emit_progress(state)

            epub_path: str | None = None
            epub_chapters: int | None = None
            retained: str | None = None
            if state.cancelled or state.failed:
                retained = self._existing_epub(metadata)
            elif build:
                files = self._rebuild_files(manifest)
                if files:
                    epub_path = self._build_epub(
                        metadata,
                        files,
                        use_volumes=use_volumes,
                    )
                    epub_chapters = len(files)

            status: JobStatus = (
                "cancelled"
                if state.cancelled
                else ("partial" if state.failed else "complete")
            )
            result = JobResult(
                mode="retry_chapters",
                job_id=self.job_id,
                metadata=metadata,
                status=status,
                outcomes=tuple(state.outcomes),
                epub_path=epub_path,
                epub_chapter_count=epub_chapters,
                retained_epub=retained,
                reason=state.reason,
            )
            self._finish(result)
            return result

    def rebuild(
        self,
        metadata: NovelMetadata,
        *,
        build: bool = True,
    ) -> JobResult:
        """Recompile the EPUB from complete local chapters without the network."""
        with self._exclusive_job("rebuild", metadata):
            manifest = self._manifest(metadata)
            files = self._rebuild_files(manifest)
            if not files:
                result = JobResult(
                    mode="rebuild",
                    job_id=self.job_id,
                    metadata=metadata,
                    status="no_chapters",
                    reason="no_chapters",
                )
                self._finish(result)
                return result

            use_volumes = self._use_volumes_from_manifest(manifest)
            epub_path = (
                self._build_epub(metadata, files, use_volumes=use_volumes)
                if build
                else None
            )
            result = JobResult(
                mode="rebuild",
                job_id=self.job_id,
                metadata=metadata,
                status="complete",
                epub_path=epub_path,
                epub_chapter_count=len(files) if build else None,
            )
            self._finish(result)
            return result

    # ------------------------------------------------------------------
    # Job wrappers
    # ------------------------------------------------------------------

    @contextmanager
    def _source_job(
        self, mode: JobMode, url: str, source: str | None
    ) -> Iterator[SourceAdapter]:
        """Acquire the source lock, create one adapter, and always close it."""
        if not _SOURCE_JOB_LOCK.acquire(blocking=False):
            raise ConflictError(
                "conflict: another source job is already running.",
                details={"mode": mode},
            )
        source_name = source or detect_source(url)
        self._active_source = source_name
        self._emit(
            "job_started",
            {"mode": mode, "source": source_name, "url": url},
        )
        adapter: SourceAdapter | None = None
        try:
            adapter = self._adapter_factory(source_name)
            yield adapter
        except ServiceError as exc:
            self._emit(
                "job_failed",
                {
                    "mode": mode,
                    "error": self._with_diagnostics(exc.to_dict(), url=url),
                },
            )
            raise
        except Exception as exc:
            error = InternalError(
                f"{mode} failed: {exc}",
                details={"mode": mode, "error_type": type(exc).__name__},
            )
            self._emit(
                "job_failed",
                {
                    "mode": mode,
                    "error": self._with_diagnostics(
                        error.to_dict(), url=url
                    ),
                },
            )
            raise error from exc
        finally:
            if adapter is not None:
                try:
                    adapter.close()
                except Exception:  # pragma: no cover - close must not mask errors
                    logger.warning("Adapter close failed.", exc_info=True)
            _SOURCE_JOB_LOCK.release()

    @contextmanager
    def _exclusive_job(
        self, mode: JobMode, metadata: NovelMetadata
    ) -> Iterator[None]:
        """Serialize local-only jobs against any running source job."""
        if not _SOURCE_JOB_LOCK.acquire(blocking=False):
            raise ConflictError(
                "conflict: another source job is already running.",
                details={"mode": mode},
            )
        self._active_source = metadata.source
        self._emit(
            "job_started",
            {
                "mode": mode,
                "source": metadata.source,
                "url": metadata.source_url,
            },
        )
        try:
            yield
        except ServiceError as exc:
            self._emit(
                "job_failed",
                {
                    "mode": mode,
                    "error": self._with_diagnostics(
                        exc.to_dict(), url=metadata.source_url
                    ),
                },
            )
            raise
        except Exception as exc:
            error = InternalError(
                f"{mode} failed: {exc}",
                details={"mode": mode, "error_type": type(exc).__name__},
            )
            self._emit(
                "job_failed",
                {
                    "mode": mode,
                    "error": self._with_diagnostics(
                        error.to_dict(), url=metadata.source_url
                    ),
                },
            )
            raise error from exc
        finally:
            _SOURCE_JOB_LOCK.release()

    # ------------------------------------------------------------------
    # Download loop
    # ------------------------------------------------------------------

    def _download_loop(
        self,
        adapter: SourceAdapter,
        manifest: ManifestStore,
        refs: list[ChapterRef],
        metadata: NovelMetadata,
        *,
        chapters_dir: str,
        use_volumes: bool,
        force: bool,
    ) -> _LoopState:
        state = _LoopState(total=len(refs))

        for position, ref in enumerate(refs):
            if self._is_cancelled():
                state.cancelled = True
                break

            if not force:
                cached_path = manifest.cached_path(ref.source_chapter_id)
                if cached_path is not None:
                    path = manifest.relative_path(cached_path)
                    state.outcomes.append(
                        ChapterOutcome(
                            chapter_id=ref.source_chapter_id,
                            ordinal=ref.ordinal,
                            title=ref.title,
                            status="cached",
                            path=path,
                        )
                    )
                    self._emit(
                        "chapter_skipped",
                        {
                            "chapter_id": ref.source_chapter_id,
                            "ordinal": ref.ordinal,
                            "title": ref.title,
                            "path": path,
                            "reason": "cached",
                        },
                    )
                    self._emit_progress(state)
                    continue

            self._emit(
                "chapter_started",
                {
                    "chapter_id": ref.source_chapter_id,
                    "ordinal": ref.ordinal,
                    "title": ref.title,
                },
            )

            try:
                content = adapter.fetch_chapter(ref)
                if not content.html.strip():
                    raise ParseError(
                        "chapter content is empty.",
                        details={
                            "chapter_id": ref.source_chapter_id,
                            "ordinal": ref.ordinal,
                        },
                    )
                chapter = self._to_chapter(ref, content, use_volumes)
                saved_path = save_chapter_file(
                    chapter,
                    output_dir=chapters_dir,
                    lang=metadata.language,
                    use_volumes=use_volumes,
                    manifest=manifest,
                )
            except EndOfSeries as exc:
                state.reason = "end_of_series"
                logger.info("End of series at %s: %s", ref.source_chapter_id, exc)
                break
            except ChallengeRequired as exc:
                # A human-in-the-loop challenge is not a per-chapter failure:
                # stop the job so the UI can route to the browser flow instead
                # of hammering the source for every remaining chapter.
                self._record_failure(state, ref, exc.to_dict())
                exc.details.setdefault("chapter_id", ref.source_chapter_id)
                exc.details.setdefault("ordinal", ref.ordinal)
                exc.details.setdefault("title", ref.title)
                raise
            except ServiceError as exc:
                self._record_failure(state, ref, exc.to_dict())
                state.consecutive_failures += 1
                if not adapter.capabilities.has_index and (
                    state.consecutive_failures >= self.max_gap
                ):
                    state.reason = "max_gap"
                    break
            except Exception as exc:
                error = InternalError(
                    f"chapter {ref.source_chapter_id} failed: {exc}",
                    details={
                        "chapter_id": ref.source_chapter_id,
                        "ordinal": ref.ordinal,
                        "error_type": type(exc).__name__,
                    },
                )
                self._record_failure(state, ref, error.to_dict())
                state.consecutive_failures += 1
                if not adapter.capabilities.has_index and (
                    state.consecutive_failures >= self.max_gap
                ):
                    state.reason = "max_gap"
                    break
            else:
                state.consecutive_failures = 0
                relative = manifest.relative_path(saved_path)
                state.outcomes.append(
                    ChapterOutcome(
                        chapter_id=ref.source_chapter_id,
                        ordinal=ref.ordinal,
                        title=ref.title,
                        status="saved",
                        path=relative,
                    )
                )
                self._emit(
                    "chapter_saved",
                    {
                        "chapter_id": ref.source_chapter_id,
                        "ordinal": ref.ordinal,
                        "title": ref.title,
                        "path": relative,
                    },
                )

            self._emit_progress(state)
            if self._is_cancelled():
                state.cancelled = True
                break

            if position < len(refs) - 1:
                self._pace()
                if self._is_cancelled():
                    state.cancelled = True
                    break

        return state

    def _record_failure(
        self,
        state: _LoopState,
        ref: ChapterRef,
        error: dict[str, Any],
    ) -> None:
        enriched = self._with_diagnostics(error, url=ref.source_url)
        state.outcomes.append(
            ChapterOutcome(
                chapter_id=ref.source_chapter_id,
                ordinal=ref.ordinal,
                title=ref.title,
                status="failed",
                error=enriched,
            )
        )
        self._emit(
            "chapter_failed",
            {
                "chapter_id": ref.source_chapter_id,
                "ordinal": ref.ordinal,
                "title": ref.title,
                "error": enriched,
            },
        )

    def _with_diagnostics(
        self,
        error: dict[str, Any],
        *,
        url: str | None = None,
    ) -> dict[str, Any]:
        """Copy ``error`` with a safe diagnostics block (never cookies/prose)."""
        payload = dict(error)
        raw_details = payload.get("details")
        details = dict(raw_details) if isinstance(raw_details, dict) else {}
        failing_url = (
            details.get("url") or details.get("chapter_url") or url
        )
        if failing_url:
            details.setdefault("url", failing_url)
        diagnostics: dict[str, Any] = {
            "job_id": self.job_id,
            "source": self._active_source,
            "url": failing_url,
            "code": payload.get("code"),
        }
        if self._log_path:
            diagnostics["log_path"] = self._log_path
        details["diagnostics"] = diagnostics
        payload["details"] = details
        return payload

    @staticmethod
    def _manifest_refs(manifest: ManifestStore) -> dict[str, ChapterRef]:
        """Rebuild chapter refs from manifest records for retry targets."""
        refs: dict[str, ChapterRef] = {}
        for chapter_id, record in manifest.manifest.chapters.items():
            refs[chapter_id] = ChapterRef(
                source_chapter_id=chapter_id,
                ordinal=record.ordinal,
                volume=record.volume,
                chapter_number=record.chapter_number,
                title=record.title,
                source_url=record.source_url,
            )
        return refs

    # ------------------------------------------------------------------
    # Resolution and storage helpers
    # ------------------------------------------------------------------

    def _resolve_metadata(
        self, adapter: SourceAdapter, url: str
    ) -> NovelMetadata:
        metadata = adapter.fetch_metadata(url)
        self._emit(
            "metadata_resolved",
            {
                "source": metadata.source,
                "source_novel_id": metadata.source_novel_id,
                "title": metadata.title,
                "author": metadata.author,
                "slug": metadata.slug,
            },
        )
        return metadata

    @staticmethod
    def _full_index(
        adapter: SourceAdapter, metadata: NovelMetadata
    ) -> list[ChapterRef] | None:
        if not adapter.capabilities.has_index:
            return None
        return adapter.fetch_index(metadata.source_url, metadata)

    @staticmethod
    def _require_diff_support(adapter: SourceAdapter) -> None:
        if not adapter.capabilities.supports_diff_update:
            raise UnsupportedCapability(
                "unsupported_capability: this source has no remote index for "
                "update checks.",
                details={
                    "source": adapter.name,
                    "note": adapter.capabilities.update_note,
                },
            )

    def _novel_dir(self, metadata: NovelMetadata) -> Path:
        if self._novel_dir_override is not None:
            return self._novel_dir_override
        slug = metadata.slug or slugify(metadata.title) or "novel"
        return (self.library_root / slug).resolve()

    def _manifest(self, metadata: NovelMetadata) -> ManifestStore:
        return ManifestStore(
            str(self._novel_dir(metadata)),
            source=metadata.source,
            source_novel_id=metadata.source_novel_id,
            source_url=metadata.source_url,
            title=metadata.title,
            author=metadata.author,
        )

    @staticmethod
    def _remote(refs: Iterable[ChapterRef]) -> list[RemoteChapter]:
        return [
            RemoteChapter(
                chapter_id=ref.source_chapter_id,
                ordinal=ref.ordinal,
                volume=ref.volume,
                title=ref.title,
                chapter_number=ref.chapter_number,
            )
            for ref in refs
        ]

    @staticmethod
    def _use_volumes(refs: Iterable[ChapterRef]) -> bool:
        refs = list(refs)
        distinct = {ref.volume for ref in refs if ref.volume > 0}
        if len(distinct) <= 1:
            return False
        return any(
            "vol" in (ref.title or "").casefold() for ref in refs
        )

    @staticmethod
    def _use_volumes_from_manifest(manifest: ManifestStore) -> bool:
        records = list(manifest.manifest.chapters.values())
        distinct = {record.volume for record in records if record.volume > 0}
        if len(distinct) <= 1:
            return False
        return any(
            "vol" in (record.title or "").casefold() for record in records
        )

    @staticmethod
    def _locations(
        refs: Iterable[ChapterRef],
        chapters_dir: str,
        use_volumes: bool,
    ) -> list[ChapterLocation]:
        locations: list[ChapterLocation] = []
        for ref in refs:
            volume = ref.volume if use_volumes else 0
            expected = get_chapter_write_path(
                ref.ordinal,
                volume=volume,
                raw_title=ref.title,
                display_title=ref.title,
                output_dir=chapters_dir,
                use_volumes=use_volumes,
            )
            locations.append(
                ChapterLocation(
                    chapter_id=ref.source_chapter_id,
                    ordinal=ref.ordinal,
                    volume=volume,
                    chapter_number=ref.chapter_number,
                    title=ref.title,
                    source_url=ref.source_url,
                    file_path=os.path.relpath(
                        os.path.abspath(expected),
                        os.path.dirname(os.path.abspath(chapters_dir)),
                    ).replace(os.sep, "/"),
                )
            )
        return locations

    def _to_chapter(
        self,
        ref: ChapterRef,
        content: ChapterContent,
        use_volumes: bool,
    ) -> Chapter:
        title = content.title or ref.title
        meta = ChapterMeta(
            chapter_id=ref.source_chapter_id,
            volume=ref.volume if use_volumes else 0,
            chapter_number=ref.chapter_number,
            title=title,
            raw_title=title,
            url=ref.source_url,
            is_locked=ref.is_locked,
        )
        return Chapter(
            meta=meta,
            body_html=content.html,
            display_title=title,
            ordinal=ref.ordinal,
            next_url=content.next_url,
        )

    # ------------------------------------------------------------------
    # EPUB helpers
    # ------------------------------------------------------------------

    def _epub_filename(self, metadata: NovelMetadata) -> str:
        if self.epub_filename:
            name = Path(self.epub_filename).name.strip()
            if name and name.casefold() != ".epub":
                return name if name.casefold().endswith(".epub") else f"{name}.epub"
        return f"{slugify(metadata.title or metadata.slug) or 'novel'}.epub"

    def _existing_epub(self, metadata: NovelMetadata) -> str | None:
        path = self._novel_dir(metadata) / self._epub_filename(metadata)
        return str(path) if path.is_file() else None

    def _rebuild_files(self, manifest: ManifestStore) -> list[str]:
        if self._rebuild_files_provider is not None:
            return [
                os.path.abspath(path)
                for path in self._rebuild_files_provider()
                if path
            ]
        return self._complete_files(manifest)

    def _complete_files(self, manifest: ManifestStore) -> list[str]:
        records = sorted(
            manifest.manifest.chapters.values(),
            key=lambda record: (record.ordinal, record.chapter_id),
        )
        files: list[str] = []
        for record in records:
            if record.state != STATE_COMPLETE or not record.file_path:
                continue
            if not manifest.is_complete(record.chapter_id):
                continue
            files.append(manifest.absolute_path(record.file_path))
        return files

    def _build_epub(
        self,
        metadata: NovelMetadata,
        chapter_files: list[str],
        *,
        use_volumes: bool,
    ) -> str:
        try:
            return self._epub_builder(
                chapter_files=[os.path.abspath(path) for path in chapter_files],
                output_dir=str(self._novel_dir(metadata)),
                epub_filename=self._epub_filename(metadata),
                book_title=metadata.title,
                book_author=metadata.author,
                book_language=metadata.language,
                book_description=metadata.description or None,
                cover_image=self.cover_path,
                css_file=self.css_file,
                use_volumes=use_volumes,
            )
        except ServiceError:
            raise
        except PandocUnavailableError as exc:
            raise EpubUnavailable(
                f"EPUB generation is unavailable: {exc}",
                details={"slug": metadata.slug, "engine": "pandoc"},
            ) from exc
        except Exception as exc:
            raise FilesystemError(
                f"EPUB build failed: {exc}",
                details={
                    "slug": metadata.slug,
                    "error_type": type(exc).__name__,
                },
            ) from exc

    # ------------------------------------------------------------------
    # Events and pacing
    # ------------------------------------------------------------------

    def _emit(self, event: JobEventType, data: dict[str, Any]) -> None:
        self._sequence += 1
        payload = JobEvent(
            event=event,
            job_id=self.job_id,
            sequence=self._sequence,
            data=data,
        )
        if self._progress is not None:
            self._progress(payload)

    def _emit_progress(self, state: _LoopState) -> None:
        self._emit(
            "job_progress",
            {
                "completed": len(state.outcomes),
                "total": state.total,
                "saved": sum(
                    1 for row in state.outcomes if row.status == "saved"
                ),
                "cached": sum(
                    1 for row in state.outcomes if row.status == "cached"
                ),
                "failed": state.failed,
            },
        )

    def _finish(self, result: JobResult) -> None:
        data: dict[str, Any] = {
            "mode": result.mode,
            "status": result.status,
            "saved": result.saved,
            "cached": result.cached,
            "failed": result.failed,
            "epub_path": result.epub_path,
            "retained_epub": result.retained_epub,
            "reason": result.reason,
        }
        if result.diff is not None:
            data["diff"] = result.diff.to_dict()
        failed_chapters = failed_chapter_details(result)
        if failed_chapters:
            data["failed_chapters"] = failed_chapters
        if result.status == "cancelled":
            self._emit("job_cancelled", data)
        else:
            self._emit("job_completed", data)

    def _is_cancelled(self) -> bool:
        return bool(self._cancel and self._cancel())

    def _pace(self) -> None:
        delay, jitter = resolve_pacing(
            self._source_name(),
            fast_mode=self._fast_mode,
            delay=self._delay,
            jitter=self._jitter,
        )
        if delay <= 0:
            return
        seconds = max(0.0, delay + random.uniform(-jitter, jitter))
        while seconds > 0:
            if self._is_cancelled():
                return
            step = min(0.1, seconds)
            self._sleep(step)
            seconds -= step

    def _source_name(self) -> str:
        return self._active_source


def failed_chapter_details(result: JobResult) -> list[dict[str, Any]]:
    """Return serializable details for chapters that failed in this job."""
    return [
        {
            "chapter_id": row.chapter_id,
            "ordinal": row.ordinal,
            "title": row.title,
            "error": row.error,
        }
        for row in result.outcomes
        if row.status == "failed"
    ]
