"""Database-aware update checks and scheduler timing.

A check reads the source's full chapter index and compares stable IDs with the
library rows. It never fetches a chapter page, never consults the file
manifest, and never deletes files: removed rows stay in the database so a
rebuild can still include their local chapters.

The scheduler only decides *when* to enqueue a durable ``check`` job. The
worker owns the network call, and the queue guarantees one active job per
novel.
"""

from __future__ import annotations

import logging
import random
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from service.wndownloader_service.context import AppContext
from service.wndownloader_service.core.errors import (
    JobCancelled,
    ServiceError,
    UnsupportedCapability,
)
from service.wndownloader_service.core.protocol import SourceAdapter
from service.wndownloader_service.core.types import ChapterRef
from service.wndownloader_service.models import ChapterRow, NovelRow
from service.wndownloader_service.sources import ADAPTER_FACTORIES, create_adapter

logger = logging.getLogger(__name__)

CHECK_JITTER_MINUTES = 60
AdapterFactory = Callable[[str], SourceAdapter]
Uniform = Callable[[float, float], float]


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    """One completed or failed daily update check."""

    status: str
    checked_at: str
    next_check_at: str
    new: tuple[dict[str, Any], ...] = ()
    removed: tuple[dict[str, Any], ...] = ()
    reordered: tuple[dict[str, Any], ...] = ()
    reactivated: tuple[str, ...] = ()
    unchanged: tuple[str, ...] = ()
    total_remote: int = 0
    total_local: int = 0
    error: dict[str, Any] | None = None

    @property
    def up_to_date(self) -> bool:
        return self.status == "up_to_date"

    @property
    def has_updates(self) -> bool:
        return bool(self.new or self.removed or self.reordered or self.reactivated)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready result stored on the novel row."""
        payload: dict[str, Any] = {
            "status": self.status,
            "up_to_date": self.up_to_date,
            "checked_at": self.checked_at,
            "next_check_at": self.next_check_at,
            "new": [dict(entry) for entry in self.new],
            "removed": [dict(entry) for entry in self.removed],
            "reordered": [dict(entry) for entry in self.reordered],
            "reactivated": list(self.reactivated),
            "unchanged": list(self.unchanged),
            "counts": {
                "new": len(self.new),
                "removed": len(self.removed),
                "reordered": len(self.reordered),
                "reactivated": len(self.reactivated),
                "unchanged": len(self.unchanged),
                "remote": self.total_remote,
                "local": self.total_local,
            },
        }
        if self.error is not None:
            payload["error"] = dict(self.error)
        return payload


def run_update_check(
    context: AppContext,
    novel: NovelRow,
    *,
    adapter_factory: AdapterFactory = create_adapter,
    cancel: Callable[[], bool] | None = None,
    now: str | None = None,
    uniform: Uniform = random.uniform,
) -> CheckOutcome:
    """Fetch a source index, reconcile it with the DB, and record the result."""
    if cancel is not None and cancel():
        raise JobCancelled("the update check was cancelled.")

    adapter = adapter_factory(novel.source)
    try:
        capabilities = adapter.capabilities
        if not capabilities.supports_diff_update:
            raise UnsupportedCapability(
                "unsupported_capability: this source has no remote index for "
                "update checks.",
                details={
                    "source": novel.source,
                    "note": capabilities.update_note,
                },
            )
        metadata = adapter.fetch_metadata(novel.source_url)
        if cancel is not None and cancel():
            raise JobCancelled("the update check was cancelled.")
        refs = list(adapter.fetch_index(metadata.source_url, metadata))
    finally:
        adapter.close()

    checked_dt = parse_utc(now) if now is not None else datetime.now(UTC)
    checked_at = format_utc(checked_dt)
    before = context.chapters.all_for_novel(novel.id)
    local_rows = {row.source_chapter_id: row for row in before}
    present = [row for row in before if row.state != "removed"]

    sync = context.chapters.sync_index(novel.id, refs, now=checked_at)
    remote_by_id = _remote_by_id(refs)
    new = tuple(
        _remote_entry(remote_by_id[chapter_id])
        for chapter_id in sync.added
        if chapter_id in remote_by_id
    )
    removed = tuple(
        {
            "chapter_id": row.source_chapter_id,
            "ordinal": row.ordinal,
            "title": row.title,
        }
        for row in present
        if row.source_chapter_id in sync.removed
    )
    reordered = tuple(
        _reordered_entry(local_rows.get(chapter_id), remote_by_id.get(chapter_id))
        for chapter_id in sync.reordered
        if chapter_id in remote_by_id
    )
    status = "updates_available" if sync.has_updates else "up_to_date"
    next_at = next_check_time(
        novel.check_interval_minutes, now=checked_dt, uniform=uniform
    )
    outcome = CheckOutcome(
        status=status,
        checked_at=checked_at,
        next_check_at=next_at,
        new=new,
        removed=removed,
        reordered=reordered,
        reactivated=sync.reactivated,
        unchanged=sync.unchanged,
        total_remote=len(remote_by_id),
        total_local=len(present),
    )
    context.novels.record_check(
        novel.id,
        status=status,
        checked_at=checked_at,
        next_check_at=next_at,
        result=outcome.to_dict(),
    )
    return outcome


def record_check_failure(
    context: AppContext,
    novel: NovelRow,
    error: ServiceError | Mapping[str, Any],
    *,
    now: str | None = None,
    uniform: Uniform = random.uniform,
) -> CheckOutcome:
    """Persist a failed check and schedule the next interval's retry."""
    checked_dt = parse_utc(now) if now is not None else datetime.now(UTC)
    checked_at = format_utc(checked_dt)
    retry_at = next_check_time(
        novel.check_interval_minutes, now=checked_dt, uniform=uniform
    )
    payload = error.to_dict() if isinstance(error, ServiceError) else dict(error)
    outcome = CheckOutcome(
        status="check_failed",
        checked_at=checked_at,
        next_check_at=retry_at,
        error=payload,
    )
    try:
        context.novels.record_check(
            novel.id,
            status="check_failed",
            checked_at=checked_at,
            next_check_at=retry_at,
            result=outcome.to_dict(),
        )
    except ServiceError:
        logger.warning(
            "Could not record a failed check for novel %s.", novel.id, exc_info=True
        )
    return outcome


def check_capable(
    source: str, adapter_factory: AdapterFactory = create_adapter
) -> bool:
    """Return whether ``source`` can answer an index-based update check.

    Built-in sources answer from their class capability matrix, so a probe
    never constructs a browser-backed adapter or touches a live session.
    Injected (test or future) factories are only asked for their declared
    capability attribute as well.
    """
    if adapter_factory is create_adapter:
        factory = ADAPTER_FACTORIES.get(source)
        if factory is None:
            return False
        capabilities = getattr(factory, "capabilities", None)
        if capabilities is not None:
            return bool(capabilities.supports_diff_update)
    try:
        adapter = adapter_factory(source)
    except UnsupportedCapability:
        return False
    return bool(adapter.capabilities.supports_diff_update)


def next_check_time(
    interval_minutes: int,
    *,
    now: datetime | None = None,
    uniform: Uniform = random.uniform,
) -> str:
    """Return ``interval`` plus a bounded ±60 minute jitter as UTC ISO-8601."""
    base = now if now is not None else datetime.now(UTC)
    if base.tzinfo is None:
        base = base.replace(tzinfo=UTC)
    interval = max(1, int(interval_minutes))
    jitter = min(float(CHECK_JITTER_MINUTES), interval / 2.0)
    offset = float(interval)
    if jitter > 0:
        offset += uniform(-jitter, jitter)
    return format_utc(base + timedelta(minutes=offset))


def parse_utc(value: str) -> datetime:
    """Parse the service's persisted UTC timestamps."""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def format_utc(value: datetime) -> str:
    """Format a datetime exactly like :func:`service...db.utc_now`."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return (
        value.astimezone(UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _remote_by_id(refs: list[ChapterRef]) -> dict[str, ChapterRef]:
    remote: dict[str, ChapterRef] = {}
    for ref in refs:
        remote.setdefault(ref.source_chapter_id, ref)
    return remote


def _remote_entry(ref: ChapterRef) -> dict[str, Any]:
    return {
        "chapter_id": ref.source_chapter_id,
        "ordinal": ref.ordinal,
        "volume": ref.volume,
        "title": ref.title,
        "chapter_number": ref.chapter_number,
    }


def _reordered_entry(
    row: ChapterRow | None, ref: ChapterRef | None
) -> dict[str, Any]:
    if row is None or ref is None:  # pragma: no cover - guarded by caller
        return {}
    return {
        "chapter_id": ref.source_chapter_id,
        "title": ref.title,
        "old_ordinal": row.ordinal,
        "new_ordinal": ref.ordinal,
    }
