"""Targeted retry and resume job planning for interrupted or partial work."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from service.wndownloader_service.context import AppContext
from service.wndownloader_service.core.errors import (
    ConflictError,
    NotFoundError,
    ValidationError,
)
from service.wndownloader_service.models import JobRow, NovelRow


def enqueue_job_retry(
    context: AppContext,
    job_id: str,
    *,
    chapter_ids: Iterable[str] | None = None,
    build: bool | None = None,
) -> JobRow:
    """Retry failed chapters from a job, or resume the same job when none exist.

    A job with failed chapters in its result becomes a targeted ``retry`` job
    for only those chapter IDs. A cancelled or interrupted job (or a job that
    failed before producing a result) is resumed by queueing the same type and
    payload; cached chapters and the manifest let it continue without redoing
    work or replacing the previous EPUB.
    """
    job = context.jobs.require(job_id)
    if job.status in {"queued", "running"}:
        raise ConflictError(
            "this job is still active.",
            details={"job_id": job.id, "status": job.status},
        )
    if job.novel_id is None:
        raise ConflictError(
            "this job is not linked to a novel.",
            details={"job_id": job.id},
        )
    novel = context.novels.get(job.novel_id)
    if novel is None:
        raise NotFoundError(
            "the novel for this job no longer exists.",
            details={"job_id": job.id, "novel_id": job.novel_id},
        )

    explicit = _clean_chapter_ids(chapter_ids)
    if explicit:
        return _queue_retry(
            context,
            novel,
            explicit,
            build=True if build is None else build,
            retry_of=job.id,
        )

    if explicit is None:
        failed = _failed_ids_from_result(job.result_json)
        if failed:
            return _queue_retry(
                context,
                novel,
                failed,
                build=True if build is None else build,
                retry_of=job.id,
            )

    payload = _json_object(job.payload_json)
    if build is not None:
        payload["build"] = build
    return _queue_same_type(
        context,
        novel,
        job_type=job.type,
        payload=payload,
        retry_of=job.id,
        mode="resume",
    )


def enqueue_novel_retry(
    context: AppContext,
    novel_id: str,
    *,
    chapter_ids: Iterable[str] | None = None,
    build: bool | None = None,
) -> JobRow:
    """Retry explicit IDs, or failed/missing chapters known for one novel."""
    novel = context.novels.require(novel_id)
    explicit = _clean_chapter_ids(chapter_ids)
    targets = explicit if explicit is not None else _novel_failed_ids(context, novel)
    if not targets:
        raise ValidationError(
            "no failed chapters to retry.",
            details={"novel_id": novel.id},
        )
    return _queue_retry(
        context,
        novel,
        targets,
        build=True if build is None else build,
        retry_of=None,
    )


def _queue_retry(
    context: AppContext,
    novel: NovelRow,
    chapter_ids: list[str],
    *,
    build: bool,
    retry_of: str | None,
) -> JobRow:
    payload: dict[str, Any] = {"chapter_ids": chapter_ids, "build": build}
    job = context.jobs.enqueue("retry", novel_id=novel.id, payload=payload)
    event_data: dict[str, Any] = {
        "type": "retry",
        "mode": "retry_failed",
        "chapters": len(chapter_ids),
    }
    if retry_of is not None:
        event_data["retry_of"] = retry_of
    context.events.append(
        "job_queued",
        novel_id=novel.id,
        job_id=job.id,
        data=event_data,
    )
    return job


def _queue_same_type(
    context: AppContext,
    novel: NovelRow,
    *,
    job_type: str,
    payload: dict[str, Any],
    retry_of: str,
    mode: str,
) -> JobRow:
    job = context.jobs.enqueue(job_type, novel_id=novel.id, payload=payload)
    context.events.append(
        "job_queued",
        novel_id=novel.id,
        job_id=job.id,
        data={"type": job_type, "mode": mode, "retry_of": retry_of},
    )
    return job


def _novel_failed_ids(context: AppContext, novel: NovelRow) -> list[str]:
    rows = [
        row
        for row in context.chapters.all_for_novel(novel.id)
        if row.state in {"failed", "missing"}
    ]
    rows.sort(key=lambda row: (row.ordinal, row.source_chapter_id))
    ids = list(dict.fromkeys(row.source_chapter_id for row in rows))
    if ids:
        return ids
    recent, _ = context.jobs.list_jobs(novel_id=novel.id, limit=20)
    for job in recent:
        failed = _failed_ids_from_result(job.result_json)
        if failed:
            return failed
    return []


def _failed_ids_from_result(result_json: str | None) -> list[str]:
    if not result_json:
        return []
    result = _json_object(result_json)
    entries = result.get("failed_chapters")
    if not isinstance(entries, list):
        return []
    ids: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        chapter_id = entry.get("chapter_id")
        if isinstance(chapter_id, (str, int)) and not isinstance(chapter_id, bool):
            text = str(chapter_id).strip()
            if text and text not in ids:
                ids.append(text)
    return ids


def _clean_chapter_ids(values: Iterable[str] | None) -> list[str] | None:
    if values is None:
        return None
    cleaned: list[str] = []
    for value in values:
        text = str(value).strip()
        if not text:
            continue
        if text not in cleaned:
            cleaned.append(text)
    if not cleaned:
        raise ValidationError(
            "provide at least one chapter ID to retry.",
            details={"chapter_ids": []},
        )
    return cleaned


def _json_object(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except ValueError:
        return {}
    return dict(parsed) if isinstance(parsed, dict) else {}
