"""Durable single-worker job queue and the service job executor."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, cast

from manifest import ManifestStore
from service.wndownloader_service.checks import (
    next_check_time,
    record_check_failure,
    run_update_check,
)
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.core.engine import (
    Engine,
    EpubBuilder,
    JobResult,
    failed_chapter_details,
)
from service.wndownloader_service.core.errors import (
    JobCancelled,
    ServiceError,
)
from service.wndownloader_service.core.events import EventSink, JobEvent, JobEventType
from service.wndownloader_service.core.protocol import SourceAdapter
from service.wndownloader_service.core.types import (
    ChapterRef,
    NovelMetadata,
    SourceName,
)
from service.wndownloader_service.models import JobRow, NovelRow
from service.wndownloader_service.presentation import (
    CoverFetcher,
    fetch_remote_cover,
    store_source_cover,
)
from service.wndownloader_service.sources import create_adapter

logger = logging.getLogger(__name__)

TERMINAL_STATUSES = {"succeeded", "partial", "failed", "cancelled"}
AdapterFactory = Callable[[str], SourceAdapter]


def _attach_diagnostics(
    context: AppContext,
    job: JobRow,
    error: dict[str, Any],
    novel: NovelRow | None = None,
) -> dict[str, Any]:
    """Copy ``error`` with safe job/source/URL/code/log-path diagnostics.

    Only allowlisted metadata is added: never cookies, headers, or prose.
    """
    payload = dict(error)
    details_raw = payload.get("details")
    details = dict(details_raw) if isinstance(details_raw, dict) else {}
    existing = details.get("diagnostics")
    if novel is None and job.novel_id is not None:
        novel = context.novels.get(job.novel_id)
    source = (
        details.get("source")
        or (novel.source if novel is not None else None)
        or "unknown"
    )
    failing_url = (
        details.get("url")
        or details.get("chapter_url")
        or (novel.source_url if novel is not None else None)
    )
    diagnostics: dict[str, Any] = (
        dict(existing) if isinstance(existing, dict) else {}
    )
    diagnostics.setdefault("job_id", job.id)
    diagnostics.setdefault("source", source)
    diagnostics.setdefault("url", failing_url)
    diagnostics.setdefault("code", payload.get("code"))
    diagnostics.setdefault(
        "log_path", str(context.config.log_dir / "service.log")
    )
    details["diagnostics"] = diagnostics
    payload["details"] = details
    return payload


@dataclass(frozen=True, slots=True)
class JobExecution:
    """The executor's terminal result before it is written to the queue."""

    status: str = "succeeded"
    result: dict[str, Any] = field(default_factory=dict)
    message: str | None = None


class JobExecutor(Protocol):
    """A callable unit of work for one claimed job."""

    def run(
        self,
        job: JobRow,
        sink: EventSink,
        cancel: Callable[[], bool],
    ) -> JobExecution:
        """Run ``job`` and return its terminal summary."""
        ...


class JobWorker:
    """One background thread that serializes every queued job."""

    def __init__(
        self,
        context: AppContext,
        *,
        executor: JobExecutor | None = None,
        poll_interval: float = 0.25,
    ) -> None:
        self.context = context
        self.executor = executor or ServiceJobExecutor(context)
        self.poll_interval = max(0.01, poll_interval)
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        """Start the worker thread once."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._wake.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="wndownloader-worker",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Ask the worker to finish and wait for its thread."""
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                logger.warning("Job worker did not stop within %.1fs.", timeout)

    def wake(self) -> None:
        """Nudge an idle worker after an enqueue."""
        self._wake.set()

    def run_once(self) -> bool:
        """Claim and run at most one job. Returns False when the queue is empty."""
        job = self.context.jobs.claim_next()
        if job is None:
            return False
        self._run_job(job)
        return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if self.run_once():
                    continue
            except Exception:
                logger.exception("Job worker iteration failed.")
                if self._stop.wait(self.poll_interval):
                    break
                continue
            self._wake.wait(self.poll_interval)
            self._wake.clear()

    def _run_job(self, job: JobRow) -> None:
        self.context.events.append(
            "job_started",
            novel_id=job.novel_id,
            job_id=job.id,
            data={"type": job.type},
        )

        def cancel() -> bool:
            return self._stop.is_set() or self.context.jobs.is_cancel_requested(
                job.id
            )

        def sink(event: JobEvent) -> None:
            self._record_event(job, event)

        try:
            execution = self.executor.run(job, sink, cancel)
        except JobCancelled:
            self._finish(job, "cancelled", message="cancelled")
        except ServiceError as exc:
            error = self._with_diagnostics(job, exc.to_dict())
            self._record_error_chapter(job, error)
            self._finish(job, "failed", error=error, message=exc.message)
        except BaseException:
            logger.exception("Job %s failed unexpectedly.", job.id)
            error = self._with_diagnostics(
                job,
                {
                    "code": "internal_error",
                    "message": "the job failed unexpectedly.",
                    "retryable": True,
                },
            )
            self._finish(
                job,
                "failed",
                error=error,
                message="the job failed unexpectedly.",
            )
        else:
            status = (
                execution.status
                if execution.status in TERMINAL_STATUSES
                else "succeeded"
            )
            if status == "cancelled":
                self._finish(job, status, message=execution.message)
            else:
                self._finish(
                    job,
                    status,
                    result=execution.result,
                    message=execution.message,
                )

    def _finish(
        self,
        job: JobRow,
        status: str,
        *,
        result: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
        message: str | None = None,
    ) -> None:
        self.context.jobs.finish(
            job.id,
            status,
            result=result,
            error=error,
            message=message,
        )
        data: dict[str, Any] = {
            "type": job.type,
            "status": status,
            "message": message,
        }
        if error is not None:
            data["error"] = error
        self.context.events.append(
            "job_finished",
            novel_id=job.novel_id,
            job_id=job.id,
            data=data,
        )

    def _with_diagnostics(
        self, job: JobRow, error: dict[str, Any]
    ) -> dict[str, Any]:
        return _attach_diagnostics(self.context, job, error)

    def _record_error_chapter(
        self, job: JobRow, error: dict[str, Any]
    ) -> None:
        """Persist a fatal chapter failure (for example a challenge) as failed."""
        if job.novel_id is None:
            return
        details = error.get("details")
        if not isinstance(details, dict):
            return
        chapter_id = details.get("chapter_id")
        if not chapter_id:
            return
        try:
            self.context.chapters.record_failed_chapters(
                job.novel_id,
                [
                    {
                        "chapter_id": str(chapter_id),
                        "ordinal": details.get("ordinal"),
                        "title": details.get("title"),
                        "source_url": details.get("url"),
                        "error": error,
                    }
                ],
            )
        except Exception:
            logger.exception("Could not record failed chapter for job %s.", job.id)

    def _record_event(self, job: JobRow, event: JobEvent) -> None:
        data = dict(event.data)
        data["sequence"] = event.sequence
        level = "error" if event.event in {"chapter_failed", "job_failed"} else "info"
        self.context.jobs.append_event(
            job.id,
            level=level,
            message=event.event,
            data=data,
        )
        if event.event == "job_progress":
            total = int(event.data.get("total", 0))
            completed = int(event.data.get("completed", 0))
            self.context.jobs.update_progress(
                job.id,
                completed=completed,
                total=total,
                message=f"{completed}/{total} chapters",
            )
        if event.event == "chapter_failed" and job.novel_id is not None:
            self._record_failed_event(job, event.data)
        self.context.events.append(
            "job_event",
            novel_id=job.novel_id,
            job_id=job.id,
            data={
                "event": event.event,
                "sequence": event.sequence,
                "data": event.data,
                "timestamp": event.timestamp,
            },
        )

    def _record_failed_event(self, job: JobRow, data: dict[str, Any]) -> None:
        """Persist each failed chapter immediately, including before a challenge."""
        chapter_id = data.get("chapter_id")
        if not chapter_id or job.novel_id is None:
            return
        try:
            self.context.chapters.record_failed_chapters(
                job.novel_id,
                [
                    {
                        "chapter_id": str(chapter_id),
                        "ordinal": data.get("ordinal"),
                        "title": data.get("title"),
                        "error": data.get("error"),
                    }
                ],
            )
        except Exception:
            logger.exception(
                "Could not record failed chapter %s for job %s.",
                chapter_id,
                job.id,
            )


class ServiceJobExecutor:
    """Run a queued job through the shared source adapters and engine."""

    def __init__(
        self,
        context: AppContext,
        *,
        adapter_factory: AdapterFactory = create_adapter,
        cover_fetcher: CoverFetcher = fetch_remote_cover,
        epub_builder: EpubBuilder | None = None,
    ) -> None:
        self.context = context
        self.adapter_factory = adapter_factory
        self.cover_fetcher = cover_fetcher
        self.epub_builder = epub_builder

    def run(
        self,
        job: JobRow,
        sink: EventSink,
        cancel: Callable[[], bool],
    ) -> JobExecution:
        if job.novel_id is None:
            raise ServiceError(
                "job is not linked to a novel.",
                details={"job_id": job.id},
            )
        novel = self.context.novels.require(job.novel_id)
        payload = _payload(job)
        if job.type == "check":
            return self._run_check(job, novel, sink, cancel)
        if job.type == "metadata":
            return self._refresh_metadata(novel)
        if job.type not in {"download", "update", "retry", "rebuild"}:
            raise ServiceError(
                "unsupported job type.",
                details={"job_id": job.id, "type": job.type},
            )

        novel_dir = self.context.files.ensure_novel_dir(novel.id)
        metadata = _metadata(novel)
        engine_options: dict[str, Any] = {
            "library_root": self.context.files.library_root,
            "novel_dir": novel_dir,
            "job_id": job.id,
            "progress": sink,
            "cancel": cancel,
            "adapter_factory": self.adapter_factory,
            "cover_path": _absolute_cover(self.context, novel),
            "css_file": _absolute_css(self.context, novel),
            "epub_filename": novel.epub_filename,
            "rebuild_files": lambda: self._resolve_rebuild_files(novel, payload),
            "log_path": str(self.context.config.log_dir / "service.log"),
        }
        if self.epub_builder is not None:
            engine_options["epub_builder"] = self.epub_builder
        engine = Engine(**engine_options)
        try:
            if job.type == "download":
                result = engine.download_selection(
                    novel.source_url,
                    source=novel.source,
                    start=int(payload.get("start", 1)),
                    max_chapters=_optional_int(payload.get("max_chapters")),
                    volumes=_optional_volumes(payload.get("volumes")),
                    include_locked=bool(payload.get("include_locked", False)),
                    force=bool(payload.get("force", False)),
                    build=bool(payload.get("build", True)),
                )
            elif job.type == "update":
                result = engine.update_new(
                    novel.source_url,
                    source=novel.source,
                    build=bool(payload.get("build", True)),
                )
            elif job.type == "retry":
                chapter_ids = _chapter_ids(payload)
                result = engine.retry_chapters(
                    metadata,
                    chapter_ids,
                    build=bool(payload.get("build", True)),
                    fallback_refs=self._fallback_refs(novel, chapter_ids),
                )
            else:
                result = engine.rebuild(
                    metadata, build=bool(payload.get("build", True))
                )
        except BaseException:
            # Partial progress is already in the manifest; project it into the
            # database so the UI shows saved chapters after a challenge/crash.
            self._sync_chapters(novel)
            raise

        self._sync_chapters(novel)
        self._record_failed_chapters(novel, result)
        self._store_epub(novel, result)
        self._settle_update_state(novel, result)
        return _execution(result)

    def _fallback_refs(
        self, novel: NovelRow, chapter_ids: list[str]
    ) -> list[ChapterRef]:
        """Resolve retry targets from database rows for non-indexed sources."""
        if not chapter_ids:
            return []
        wanted = set(chapter_ids)
        rows = {
            row.source_chapter_id: row
            for row in self.context.chapters.all_for_novel(novel.id)
            if row.source_chapter_id in wanted
        }
        refs: list[ChapterRef] = []
        for chapter_id in chapter_ids:
            row = rows.get(chapter_id)
            if row is None:
                continue
            refs.append(
                ChapterRef(
                    source_chapter_id=row.source_chapter_id,
                    ordinal=row.ordinal,
                    volume=row.volume,
                    chapter_number=row.chapter_number,
                    title=row.title,
                    source_url=row.source_url,
                    is_locked=row.is_locked,
                )
            )
        return refs

    def _record_failed_chapters(
        self, novel: NovelRow, result: JobResult
    ) -> None:
        entries = failed_chapter_details(result)
        if not entries:
            return
        try:
            self.context.chapters.record_failed_chapters(novel.id, entries)
        except Exception:
            logger.exception(
                "Could not record failed chapters for novel %s.", novel.id
            )

    def _settle_update_state(
        self, novel: NovelRow, result: JobResult
    ) -> None:
        """Clear stale "updates available" state after a complete update.

        A partial update deliberately leaves the check result in place so the
        user can retry it. Once every chapter is complete (for example after a
        successful retry), the old new-chapter list would be misleading, so
        the novel is reported up to date without running another network check.
        """
        if result.mode not in {"update_new", "retry_chapters"}:
            return
        if result.status != "complete":
            return
        current = self.context.novels.require(novel.id)
        if current.status != "updates_available":
            return
        counts = self.context.chapters.counts(novel.id)
        if any(
            counts.get(state, 0) > 0
            for state in ("pending", "queued", "downloading", "failed", "missing")
        ):
            return
        complete = counts.get("complete", 0)
        self.context.novels.update(
            novel.id,
            status="up_to_date",
            last_update_result_json={
                "status": "up_to_date",
                "up_to_date": True,
                "checked_at": current.last_checked_at,
                "next_check_at": current.next_check_at,
                "new": [],
                "removed": [],
                "reordered": [],
                "reactivated": [],
                "unchanged": [],
                "counts": {
                    "new": 0,
                    "removed": 0,
                    "reordered": 0,
                    "reactivated": 0,
                    "unchanged": complete,
                    "remote": complete,
                    "local": complete,
                },
            },
        )

    def _run_check(
        self,
        job: JobRow,
        novel: NovelRow,
        sink: EventSink,
        cancel: Callable[[], bool],
    ) -> JobExecution:
        """Run a database-aware check without fetching a chapter page."""
        sequence = 0

        def emit(event: JobEventType, data: dict[str, Any]) -> None:
            nonlocal sequence
            sequence += 1
            sink(
                JobEvent(
                    event=event,
                    job_id=job.id,
                    sequence=sequence,
                    data=data,
                )
            )

        emit(
            "job_started",
            {
                "mode": "check_updates",
                "source": novel.source,
                "url": novel.source_url,
            },
        )
        try:
            outcome = run_update_check(
                self.context,
                novel,
                adapter_factory=self.adapter_factory,
                cancel=cancel,
            )
        except JobCancelled:
            self.context.novels.update(
                novel.id,
                next_check_at=next_check_time(
                    novel.check_interval_minutes
                ),
            )
            raise
        except Exception as exc:
            base_error = (
                exc.to_dict()
                if isinstance(exc, ServiceError)
                else {
                    "code": "internal_error",
                    "message": "the update check failed unexpectedly.",
                    "retryable": True,
                }
            )
            error = _attach_diagnostics(
                self.context, job, base_error, novel=novel
            )
            record_check_failure(self.context, novel, error)
            self.context.events.append(
                "library_changed",
                novel_id=novel.id,
                data={"action": "checked", "status": "check_failed"},
            )
            emit("job_failed", {"mode": "check_updates", "error": error})
            raise

        summary = outcome.to_dict()
        emit(
            "index_resolved",
            {
                "total": outcome.total_remote,
                "new": len(outcome.new),
                "removed": len(outcome.removed),
                "reordered": len(outcome.reordered),
                "unchanged": len(outcome.unchanged),
            },
        )
        emit(
            "job_completed",
            {
                "mode": "check_updates",
                "status": outcome.status,
                "diff": summary,
            },
        )
        self.context.events.append(
            "library_changed",
            novel_id=novel.id,
            data={
                "action": "checked",
                "status": outcome.status,
                "new": len(outcome.new),
                "removed": len(outcome.removed),
                "reordered": len(outcome.reordered),
            },
        )

        auto_applied = False
        if outcome.new and novel.auto_apply_updates:
            try:
                update = self.context.jobs.enqueue(
                    "update",
                    novel_id=novel.id,
                    payload={"build": True, "reason": "auto_apply"},
                    ignore_active=True,
                )
            except Exception:
                logger.exception(
                    "Could not queue the automatic update for %s.", novel.id
                )
            else:
                auto_applied = True
                self.context.events.append(
                    "job_queued",
                    novel_id=novel.id,
                    job_id=update.id,
                    data={"type": "update", "reason": "auto_apply"},
                )

        message = (
            "up to date"
            if outcome.up_to_date
            else (
                f"{len(outcome.new)} new, {len(outcome.removed)} removed, "
                f"{len(outcome.reordered)} reordered"
            )
        )
        return JobExecution(
            status="succeeded",
            result={
                "status": outcome.status,
                "diff": summary,
                "auto_apply_queued": auto_applied,
            },
            message=message,
        )

    def _refresh_metadata(self, novel: NovelRow) -> JobExecution:
        adapter = self.adapter_factory(novel.source)
        try:
            metadata = adapter.fetch_metadata(novel.source_url)
        finally:
            adapter.close()
        updated = self.context.novels.update(
            novel.id,
            title=metadata.title,
            author=metadata.author,
            description=metadata.description,
            language=metadata.language,
            cover_url=metadata.cover_url,
            metadata_json=metadata.metadata,
        )
        current = updated or self.context.novels.require(novel.id)
        cover_saved = False
        if metadata.cover_url:
            fetched = self.cover_fetcher(metadata.cover_url)
            if fetched is not None:
                data, suffix = fetched
                current = store_source_cover(
                    self.context, current, data, suffix=suffix
                )
                cover_saved = True
            else:
                logger.info(
                    "Metadata refresh kept the existing cover for %s.",
                    novel.id,
                )
        return JobExecution(
            result={
                "title": metadata.title,
                "author": metadata.author,
                "updated": updated is not None,
                "cover_saved": cover_saved,
            }
        )

    def _sync_chapters(self, novel: NovelRow) -> None:
        removed_ids = {
            row.source_chapter_id
            for row in self.context.chapters.all_for_novel(novel.id)
            if row.state == "removed"
        }
        novel_dir = self.context.files.novel_dir(novel.id)
        store = ManifestStore(
            str(novel_dir),
            source=novel.source,
            source_novel_id=novel.source_novel_id,
            source_url=novel.source_url,
            title=novel.title,
            author=novel.author,
        )
        self.context.chapters.sync_from_manifest(novel, store.manifest)
        for chapter_id in removed_ids:
            self.context.chapters.mark_removed(novel.id, chapter_id)

    def _resolve_rebuild_files(
        self, novel: NovelRow, payload: dict[str, Any] | None = None
    ) -> list[str]:
        """Return the Appendix A.2 rebuild input from the chapter table.

        Sync the manifest first so newly downloaded chapters are reflected as
        complete rows, then read complete and retained removed rows with
        files in ordinal order. The manifest is never globbed directly.
        Optional rebuild selection filters (start/end ordinals, state, or
        current-remote-only) narrow that query without changing the default.
        """
        options = payload or {}
        self._sync_chapters(novel)
        files: list[str] = []
        rows = self.context.chapters.rebuild_rows(
            novel.id,
            start=_optional_int(options.get("start")),
            end=_optional_int(options.get("end")),
            states=_rebuild_states(options),
            current_remote_only=bool(options.get("current_remote_only", False)),
        )
        for row in rows:
            if not row.file_path:
                continue
            try:
                path = self.context.files.resolve(row.file_path)
            except ServiceError:
                logger.warning(
                    "Skipping chapter %s with an invalid file path: %s",
                    row.source_chapter_id,
                    row.file_path,
                )
                continue
            if path.is_file():
                files.append(str(path))
        return files

    def _store_epub(self, novel: NovelRow, result: JobResult) -> None:
        if not result.epub_path:
            return
        path = Path(result.epub_path)
        if not self.context.files.is_inside(path):
            logger.warning(
                "Refusing to record an EPUB outside the library: %s", path
            )
            return
        size_bytes: int | None = None
        try:
            size_bytes = path.stat().st_size
        except OSError:
            logger.warning("Could not read EPUB size for %s.", path)
        self.context.novels.set_epub(
            novel.id,
            self.context.files.relative(path),
            size_bytes=size_bytes,
            chapter_count=(
                result.epub_chapter_count if size_bytes is not None else None
            ),
        )


def _execution(result: JobResult) -> JobExecution:
    status = {
        "complete": "succeeded",
        "partial": "partial",
        "cancelled": "cancelled",
        "up_to_date": "succeeded",
        "no_chapters": "succeeded",
    }.get(result.status, "succeeded")
    payload: dict[str, Any] = {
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
        payload["diff"] = result.diff.to_dict()
    if result.epub_chapter_count is not None:
        payload["epub_chapter_count"] = result.epub_chapter_count
    failed_chapters = failed_chapter_details(result)
    if failed_chapters:
        payload["failed_chapters"] = failed_chapters
    return JobExecution(status=status, result=payload, message=result.reason)


def _metadata(novel: NovelRow) -> NovelMetadata:
    metadata = _optional_json_object(novel.metadata_json)
    return NovelMetadata(
        source=cast(SourceName, novel.source),
        source_novel_id=novel.source_novel_id,
        source_url=novel.source_url,
        title=novel.title,
        author=novel.author,
        description=novel.description,
        cover_url=novel.cover_url,
        language=novel.language,
        slug=novel.slug,
        metadata=metadata,
    )


def _payload(job: JobRow) -> dict[str, Any]:
    return _optional_json_object(job.payload_json)


def _optional_json_object(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _chapter_ids(payload: dict[str, Any]) -> list[str]:
    raw = payload.get("chapter_ids")
    if not isinstance(raw, list):
        return []
    chapter_ids: list[str] = []
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, (str, int)):
            continue
        text = str(item).strip()
        if text and text not in chapter_ids:
            chapter_ids.append(text)
    return chapter_ids


def _optional_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return int(value)
    return None


def _optional_volumes(value: object) -> set[int] | None:
    if not isinstance(value, list):
        return None
    return {int(item) for item in value}


def _rebuild_states(options: dict[str, Any]) -> tuple[str, ...] | None:
    """Resolve an explicit rebuild state filter; None means complete+removed."""
    state = options.get("state")
    if state == "complete":
        return ("complete",)
    if state == "removed":
        return ("removed",)
    return None


def _absolute_cover(context: AppContext, novel: NovelRow) -> str | None:
    if not novel.cover_path:
        return None
    try:
        path = context.files.resolve(novel.cover_path)
    except Exception:
        return None
    return str(path) if path.is_file() else None


def _absolute_css(context: AppContext, novel: NovelRow) -> str | None:
    if not novel.css_path:
        return None
    try:
        path = context.files.resolve(novel.css_path)
    except Exception:
        return None
    return str(path) if path.is_file() else None
