"""Typed repositories for the desktop library.

Routes and jobs call these methods; SQL and JSON serialization stay here. Every
write opens its own immediate transaction so the API thread pool and the single
job worker can share the WAL database safely.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing, contextmanager
from typing import Any

from manifest import STATE_COMPLETE, STATE_ERROR, STATE_MISSING, ChapterRecord, NovelManifest
from service.wndownloader_service.core.errors import ConflictError, NotFoundError
from service.wndownloader_service.core.types import ChapterRef
from service.wndownloader_service.db import Database, transaction, utc_now
from service.wndownloader_service.models import (
    ChapterRow,
    EventRow,
    IndexSync,
    JobEventRow,
    JobRow,
    NovelRow,
)

NOVEL_STATUSES = ("unknown", "up_to_date", "updates_available", "check_failed")
NOVEL_SOURCES = ("novelight", "fenrirealm", "royalroad")
CHAPTER_STATES = (
    "pending",
    "queued",
    "downloading",
    "complete",
    "failed",
    "missing",
    "removed",
)
JOB_STATUSES = ("queued", "running", "succeeded", "partial", "failed", "cancelled")
JOB_TYPES = ("check", "download", "update", "retry", "rebuild", "metadata")


def _dump(value: object) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


class NovelRepository:
    """CRUD, paging, counts, and scheduler queries for novels."""

    _UPDATABLE = frozenset(
        {
            "source_url",
            "slug",
            "title",
            "author",
            "description",
            "language",
            "cover_url",
            "cover_path",
            "cover_local_path",
            "cover_source_path",
            "epub_filename",
            "css_path",
            "status",
            "auto_update",
            "auto_apply_updates",
            "check_interval_minutes",
            "last_checked_at",
            "next_check_at",
            "last_update_result_json",
            "epub_path",
            "epub_size_bytes",
            "epub_chapter_count",
            "epub_updated_at",
            "export_mode",
            "export_formats",
            "metadata_json",
        }
    )
    _SORTS = {
        "updated": "updated_at DESC, title COLLATE NOCASE ASC",
        "created": "created_at DESC, title COLLATE NOCASE ASC",
        "title": "title COLLATE NOCASE ASC, created_at DESC",
        "checked": "last_checked_at DESC, title COLLATE NOCASE ASC",
    }

    def __init__(self, database: Database) -> None:
        self.database = database

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        with closing(self.database.connect()) as connection:
            yield connection

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with closing(self.database.connect()) as connection:
            with transaction(connection):
                yield connection

    def create(
        self,
        *,
        source: str,
        source_novel_id: str,
        source_url: str,
        slug: str,
        title: str,
        author: str = "",
        description: str = "",
        language: str = "en",
        cover_url: str | None = None,
        status: str = "unknown",
        auto_update: bool = True,
        auto_apply_updates: bool = False,
        check_interval_minutes: int = 1440,
        next_check_at: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> NovelRow:
        novel_id = str(uuid.uuid4())
        now = utc_now()
        try:
            with self._write() as connection:
                connection.execute(
                    """
                    INSERT INTO novels(
                        id, source, source_novel_id, source_url, slug, title,
                        author, description, language, cover_url, status,
                        auto_update, auto_apply_updates, check_interval_minutes,
                        next_check_at, metadata_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        novel_id,
                        source,
                        source_novel_id,
                        source_url,
                        slug,
                        title,
                        author,
                        description,
                        language,
                        cover_url,
                        status,
                        int(auto_update),
                        int(auto_apply_updates),
                        check_interval_minutes,
                        next_check_at,
                        _dump(dict(metadata or {})),
                        now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "this novel is already in the library.",
                details={"source": source, "source_novel_id": source_novel_id},
            ) from exc
        row = self.get(novel_id)
        if row is None:  # pragma: no cover - insert succeeded above
            raise RuntimeError("novel row disappeared after insert")
        return row

    def get(self, novel_id: str) -> NovelRow | None:
        with self._read() as connection:
            row = connection.execute(
                "SELECT * FROM novels WHERE id = ?", (novel_id,)
            ).fetchone()
        return NovelRow.from_row(row) if row is not None else None

    def require(self, novel_id: str) -> NovelRow:
        row = self.get(novel_id)
        if row is None:
            raise NotFoundError(
                "novel not found.", details={"novel_id": novel_id}
            )
        return row

    def get_by_source(
        self, source: str, source_novel_id: str
    ) -> NovelRow | None:
        with self._read() as connection:
            row = connection.execute(
                "SELECT * FROM novels WHERE source = ? AND source_novel_id = ?",
                (source, source_novel_id),
            ).fetchone()
        return NovelRow.from_row(row) if row is not None else None

    def list_library(
        self,
        *,
        query: str | None = None,
        source: str | None = None,
        status: str | None = None,
        sort: str = "updated",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[NovelRow], int]:
        limit = max(1, min(limit, 500))
        offset = max(0, offset)
        clauses: list[str] = []
        parameters: list[object] = []
        if query:
            pattern = f"%{_escape_like(query.strip())}%"
            clauses.append(
                "(title LIKE ? ESCAPE '\\' OR author LIKE ? ESCAPE '\\' "
                "OR slug LIKE ? ESCAPE '\\')"
            )
            parameters.extend([pattern, pattern, pattern])
        if source:
            clauses.append("source = ?")
            parameters.append(source)
        if status:
            clauses.append("status = ?")
            parameters.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order = self._SORTS.get(sort, self._SORTS["updated"])
        with self._read() as connection:
            total_row = connection.execute(
                f"SELECT COUNT(*) FROM novels {where}", parameters
            ).fetchone()
            rows = connection.execute(
                f"SELECT * FROM novels {where} ORDER BY {order} LIMIT ? OFFSET ?",
                (*parameters, limit, offset),
            ).fetchall()
        total = int(total_row[0]) if total_row is not None else 0
        return [NovelRow.from_row(row) for row in rows], total

    def list_missing_source_covers(self, *, limit: int = 25) -> list[NovelRow]:
        """Return rows with a source URL but no cached source or local cover."""
        bounded = max(1, min(limit, 100))
        with self._read() as connection:
            rows = connection.execute(
                """
                SELECT * FROM novels
                WHERE cover_url IS NOT NULL AND TRIM(cover_url) != ''
                  AND (cover_source_path IS NULL OR TRIM(cover_source_path) = '')
                  AND (cover_local_path IS NULL OR TRIM(cover_local_path) = '')
                ORDER BY created_at ASC, rowid ASC
                LIMIT ?
                """,
                (bounded,),
            ).fetchall()
        return [NovelRow.from_row(row) for row in rows]

    def counts_by_status(self) -> dict[str, int]:
        counts = {status: 0 for status in NOVEL_STATUSES}
        with self._read() as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) AS total FROM novels GROUP BY status"
            ).fetchall()
        for row in rows:
            counts[str(row["status"])] = int(row["total"])
        return counts

    def counts_by_source(self) -> dict[str, int]:
        counts = {source: 0 for source in NOVEL_SOURCES}
        with self._read() as connection:
            rows = connection.execute(
                "SELECT source, COUNT(*) AS total FROM novels GROUP BY source"
            ).fetchall()
        for row in rows:
            counts[str(row["source"])] = int(row["total"])
        return counts

    def update(self, novel_id: str, **fields: Any) -> NovelRow | None:
        unknown = set(fields) - self._UPDATABLE
        if unknown:
            raise ValueError(f"unsupported novel fields: {sorted(unknown)}")
        if not fields:
            return self.get(novel_id)
        assignments: list[str] = []
        values: list[object] = []
        for name, value in fields.items():
            if name in {"auto_update", "auto_apply_updates"}:
                value = int(bool(value))
            elif name in {"metadata_json", "last_update_result_json"} and isinstance(
                value, Mapping
            ):
                value = _dump(dict(value))
            assignments.append(f"{name} = ?")
            values.append(value)
        assignments.append("updated_at = ?")
        values.append(utc_now())
        values.append(novel_id)
        with self._write() as connection:
            cursor = connection.execute(
                f"UPDATE novels SET {', '.join(assignments)} WHERE id = ?",
                values,
            )
            changed = cursor.rowcount
        return self.get(novel_id) if changed else None

    def record_check(
        self,
        novel_id: str,
        *,
        status: str,
        checked_at: str,
        next_check_at: str | None,
        result: Mapping[str, Any] | None = None,
    ) -> NovelRow | None:
        return self.update(
            novel_id,
            status=status,
            last_checked_at=checked_at,
            next_check_at=next_check_at,
            last_update_result_json=result,
        )

    def set_epub(
        self,
        novel_id: str,
        epub_path: str | None,
        *,
        size_bytes: int | None = None,
        chapter_count: int | None = None,
    ) -> NovelRow | None:
        return self.update(
            novel_id,
            epub_path=epub_path,
            epub_size_bytes=size_bytes if epub_path else None,
            epub_chapter_count=chapter_count if epub_path else None,
            epub_updated_at=utc_now() if epub_path else None,
        )

    def delete(self, novel_id: str) -> bool:
        with self._write() as connection:
            cursor = connection.execute("DELETE FROM novels WHERE id = ?", (novel_id,))
            changed = cursor.rowcount
        return bool(changed)

    def next_due(self, now: str, *, limit: int = 50) -> list[NovelRow]:
        with self._read() as connection:
            rows = connection.execute(
                """
                SELECT * FROM novels
                WHERE auto_update = 1
                  AND (next_check_at IS NULL OR next_check_at <= ?)
                ORDER BY CASE WHEN next_check_at IS NULL THEN 0 ELSE 1 END,
                         next_check_at ASC, created_at ASC
                LIMIT ?
                """,
                (now, max(1, limit)),
            ).fetchall()
        return [NovelRow.from_row(row) for row in rows]


class ChapterRepository:
    """Chapter identity, ordering, state, and manifest projections."""

    def __init__(self, database: Database) -> None:
        self.database = database

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        with closing(self.database.connect()) as connection:
            yield connection

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with closing(self.database.connect()) as connection:
            with transaction(connection):
                yield connection

    def get(self, novel_id: str, chapter_id: int) -> ChapterRow | None:
        with self._read() as connection:
            row = connection.execute(
                "SELECT * FROM chapters WHERE id = ? AND novel_id = ?",
                (chapter_id, novel_id),
            ).fetchone()
        return ChapterRow.from_row(row) if row is not None else None

    def get_by_source_id(
        self, novel_id: str, source_chapter_id: str
    ) -> ChapterRow | None:
        with self._read() as connection:
            row = connection.execute(
                """
                SELECT * FROM chapters
                WHERE novel_id = ? AND source_chapter_id = ?
                """,
                (novel_id, source_chapter_id),
            ).fetchone()
        return ChapterRow.from_row(row) if row is not None else None

    def all_for_novel(self, novel_id: str) -> list[ChapterRow]:
        with self._read() as connection:
            rows = connection.execute(
                """
                SELECT * FROM chapters WHERE novel_id = ?
                ORDER BY ordinal ASC, id ASC
                """,
                (novel_id,),
            ).fetchall()
        return [ChapterRow.from_row(row) for row in rows]

    def rebuild_rows(
        self,
        novel_id: str,
        *,
        start: int | None = None,
        end: int | None = None,
        states: Iterable[str] | None = None,
        current_remote_only: bool = False,
    ) -> list[ChapterRow]:
        """Return complete and retained removed rows that have a chapter file.

        This is the update/rebuild rule from Appendix A.2: both ``complete``
        and ``removed`` rows stay in the rebuild input, ordered by ordinal, so
        retained removed chapters are compiled unless the user explicitly
        chooses a current-remote-only rebuild or narrows the state filter.
        """
        selected = (
            ("complete",)
            if current_remote_only
            else tuple(states or ("complete", "removed"))
        )
        clauses = [
            "novel_id = ?",
            f"state IN ({', '.join('?' for _ in selected)})",
            "file_path IS NOT NULL",
        ]
        parameters: list[object] = [novel_id, *selected]
        if start is not None:
            clauses.append("ordinal >= ?")
            parameters.append(start)
        if end is not None:
            clauses.append("ordinal <= ?")
            parameters.append(end)
        with self._read() as connection:
            rows = connection.execute(
                f"""
                SELECT * FROM chapters
                WHERE {' AND '.join(clauses)}
                ORDER BY ordinal ASC, id ASC
                """,
                parameters,
            ).fetchall()
        return [ChapterRow.from_row(row) for row in rows]

    def list_chapters(
        self,
        novel_id: str,
        *,
        states: Iterable[str] | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[ChapterRow], int]:
        limit = max(1, min(limit, 500))
        offset = max(0, offset)
        selected = tuple(states or ())
        placeholders = ""
        parameters: list[object] = [novel_id]
        if selected:
            placeholders = f" AND state IN ({', '.join('?' for _ in selected)})"
            parameters.extend(selected)
        with self._read() as connection:
            total_row = connection.execute(
                f"SELECT COUNT(*) FROM chapters WHERE novel_id = ?{placeholders}",
                parameters,
            ).fetchone()
            rows = connection.execute(
                f"""
                SELECT * FROM chapters
                WHERE novel_id = ?{placeholders}
                ORDER BY ordinal ASC, id ASC
                LIMIT ? OFFSET ?
                """,
                (*parameters, limit, offset),
            ).fetchall()
        total = int(total_row[0]) if total_row is not None else 0
        return [ChapterRow.from_row(row) for row in rows], total

    def counts(self, novel_id: str) -> dict[str, int]:
        counts = {state: 0 for state in CHAPTER_STATES}
        with self._read() as connection:
            rows = connection.execute(
                """
                SELECT state, COUNT(*) AS total FROM chapters
                WHERE novel_id = ? GROUP BY state
                """,
                (novel_id,),
            ).fetchall()
        for row in rows:
            counts[str(row["state"])] = int(row["total"])
        return counts

    def counts_for_novels(
        self, novel_ids: Iterable[str]
    ) -> dict[str, dict[str, int]]:
        ids = list(dict.fromkeys(novel_ids))
        result = {novel_id: {state: 0 for state in CHAPTER_STATES} for novel_id in ids}
        if not ids:
            return result
        for chunk in _chunks(ids, 500):
            placeholders = ", ".join("?" for _ in chunk)
            with self._read() as connection:
                rows = connection.execute(
                    f"""
                    SELECT novel_id, state, COUNT(*) AS total
                    FROM chapters WHERE novel_id IN ({placeholders})
                    GROUP BY novel_id, state
                    """,
                    chunk,
                ).fetchall()
            for row in rows:
                result.setdefault(str(row["novel_id"]), {})
                result[str(row["novel_id"])][str(row["state"])] = int(row["total"])
        return result

    def sync_index(
        self,
        novel_id: str,
        refs: Iterable[ChapterRef],
        *,
        mark_removed: bool = True,
        now: str | None = None,
    ) -> IndexSync:
        remote = list(refs)
        remote_ids = {ref.source_chapter_id for ref in remote}
        timestamp = now or utc_now()
        added: list[str] = []
        updated: list[str] = []
        reactivated: list[str] = []
        removed: list[str] = []
        reordered: list[str] = []
        unchanged: list[str] = []

        with self._write() as connection:
            existing_rows = connection.execute(
                "SELECT * FROM chapters WHERE novel_id = ?", (novel_id,)
            ).fetchall()
            existing = {str(row["source_chapter_id"]): row for row in existing_rows}

            for ref in remote:
                row = existing.get(ref.source_chapter_id)
                if row is None:
                    connection.execute(
                        """
                        INSERT INTO chapters(
                            novel_id, source_chapter_id, ordinal, volume,
                            chapter_number, title, source_url, state,
                            is_locked, remote_seen_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                        """,
                        (
                            novel_id,
                            ref.source_chapter_id,
                            ref.ordinal,
                            ref.volume,
                            ref.chapter_number,
                            ref.title,
                            ref.source_url,
                            int(ref.is_locked),
                            timestamp,
                        ),
                    )
                    added.append(ref.source_chapter_id)
                    continue

                was_removed = str(row["state"]) == "removed"
                if was_removed:
                    reactivated.append(ref.source_chapter_id)
                if int(row["ordinal"]) != ref.ordinal:
                    reordered.append(ref.source_chapter_id)
                elif not was_removed:
                    unchanged.append(ref.source_chapter_id)
                connection.execute(
                    """
                    UPDATE chapters SET
                        ordinal = ?, volume = ?, chapter_number = ?,
                        title = ?, source_url = ?, is_locked = ?,
                        remote_seen_at = ?,
                        state = CASE WHEN state = 'removed' THEN 'pending' ELSE state END,
                        error = CASE WHEN state = 'removed' THEN NULL ELSE error END
                    WHERE novel_id = ? AND source_chapter_id = ?
                    """,
                    (
                        ref.ordinal,
                        ref.volume,
                        ref.chapter_number,
                        ref.title,
                        ref.source_url,
                        int(ref.is_locked),
                        timestamp,
                        novel_id,
                        ref.source_chapter_id,
                    ),
                )
                updated.append(ref.source_chapter_id)

            if mark_removed:
                for source_chapter_id, row in existing.items():
                    if (
                        source_chapter_id not in remote_ids
                        and str(row["state"]) != "removed"
                    ):
                        connection.execute(
                            """
                            UPDATE chapters SET state = 'removed'
                            WHERE novel_id = ? AND source_chapter_id = ?
                            """,
                            (novel_id, source_chapter_id),
                        )
                        removed.append(source_chapter_id)

        return IndexSync(
            added=tuple(added),
            updated=tuple(updated),
            reactivated=tuple(reactivated),
            removed=tuple(removed),
            reordered=tuple(reordered),
            unchanged=tuple(unchanged),
        )

    def sync_from_manifest(
        self,
        novel: NovelRow,
        manifest: NovelManifest,
        *,
        mark_removed: bool = False,
        now: str | None = None,
    ) -> IndexSync:
        timestamp = now or utc_now()
        prefix = f"novels/{novel.id}/"
        records = list(manifest.chapters.values())
        record_ids = {record.chapter_id for record in records}
        added: list[str] = []
        updated: list[str] = []
        reactivated: list[str] = []
        removed: list[str] = []
        reordered: list[str] = []

        with self._write() as connection:
            existing_rows = connection.execute(
                "SELECT * FROM chapters WHERE novel_id = ?", (novel.id,)
            ).fetchall()
            existing = {str(row["source_chapter_id"]): row for row in existing_rows}

            for record in records:
                state = _manifest_state(record.state)
                raw_path = record.file_path
                if raw_path and not raw_path.startswith(prefix):
                    raw_path = prefix + raw_path.lstrip("/")
                stored_path = _posix(raw_path) if raw_path else None
                row = existing.get(record.chapter_id)
                downloaded_at = (
                    record.updated_at or timestamp
                    if state == "complete"
                    else None
                )
                if row is None:
                    connection.execute(
                        """
                        INSERT INTO chapters(
                            novel_id, source_chapter_id, ordinal, volume,
                            chapter_number, title, source_url, state, file_path,
                            content_hash, byte_size, remote_seen_at, downloaded_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            novel.id,
                            record.chapter_id,
                            record.ordinal,
                            record.volume,
                            record.chapter_number,
                            record.title,
                            record.source_url,
                            state,
                            stored_path,
                            record.content_hash or None,
                            record.byte_size or None,
                            timestamp,
                            downloaded_at,
                        ),
                    )
                    added.append(record.chapter_id)
                    continue

                was_removed = str(row["state"]) == "removed"
                if was_removed and state != "removed":
                    reactivated.append(record.chapter_id)
                if int(row["ordinal"]) != record.ordinal:
                    reordered.append(record.chapter_id)
                connection.execute(
                    """
                    UPDATE chapters SET
                        ordinal = ?, volume = ?, chapter_number = ?, title = ?,
                        source_url = ?, state = ?, file_path = ?,
                        content_hash = ?, byte_size = ?, remote_seen_at = ?,
                        downloaded_at = COALESCE(downloaded_at, ?),
                        error = CASE WHEN ? = 'complete' THEN NULL ELSE error END
                    WHERE novel_id = ? AND source_chapter_id = ?
                    """,
                    (
                        record.ordinal,
                        record.volume,
                        record.chapter_number,
                        record.title,
                        record.source_url,
                        state,
                        stored_path,
                        record.content_hash or None,
                        record.byte_size or None,
                        timestamp,
                        downloaded_at,
                        state,
                        novel.id,
                        record.chapter_id,
                    ),
                )
                updated.append(record.chapter_id)

            if mark_removed:
                for source_chapter_id, row in existing.items():
                    if (
                        source_chapter_id not in record_ids
                        and str(row["state"]) != "removed"
                    ):
                        connection.execute(
                            """
                            UPDATE chapters SET state = 'removed'
                            WHERE novel_id = ? AND source_chapter_id = ?
                            """,
                            (novel.id, source_chapter_id),
                        )
                        removed.append(source_chapter_id)

        return IndexSync(
            added=tuple(added),
            updated=tuple(updated),
            reactivated=tuple(reactivated),
            removed=tuple(removed),
            reordered=tuple(reordered),
        )

    def mark_downloaded(
        self,
        novel_id: str,
        source_chapter_id: str,
        *,
        file_path: str,
        content_hash: str,
        byte_size: int,
        downloaded_at: str | None = None,
    ) -> ChapterRow | None:
        with self._write() as connection:
            connection.execute(
                """
                UPDATE chapters SET
                    state = 'complete', file_path = ?, content_hash = ?,
                    byte_size = ?, downloaded_at = ?, error = NULL
                WHERE novel_id = ? AND source_chapter_id = ?
                """,
                (
                    _posix(file_path),
                    content_hash,
                    byte_size,
                    downloaded_at or utc_now(),
                    novel_id,
                    source_chapter_id,
                ),
            )
        return self.get_by_source_id(novel_id, source_chapter_id)

    def mark_failed(
        self,
        novel_id: str,
        source_chapter_id: str,
        error: str,
    ) -> ChapterRow | None:
        with self._write() as connection:
            connection.execute(
                """
                UPDATE chapters SET state = 'failed', error = ?
                WHERE novel_id = ? AND source_chapter_id = ?
                """,
                (error, novel_id, source_chapter_id),
            )
        return self.get_by_source_id(novel_id, source_chapter_id)

    def mark_missing(
        self,
        novel_id: str,
        source_chapter_id: str,
        error: str | None = None,
    ) -> ChapterRow | None:
        with self._write() as connection:
            connection.execute(
                """
                UPDATE chapters SET state = 'missing', error = ?
                WHERE novel_id = ? AND source_chapter_id = ?
                """,
                (error, novel_id, source_chapter_id),
            )
        return self.get_by_source_id(novel_id, source_chapter_id)

    def record_failed_chapters(
        self,
        novel_id: str,
        entries: Iterable[Mapping[str, Any]],
        *,
        now: str | None = None,
    ) -> list[str]:
        """Persist failed chapter rows from a job result or error payload.

        A failed chapter may not exist in the manifest yet (it was never saved),
        so insert an explicit ``failed`` row and keep any existing row's
        metadata. Complete rows are never downgraded.
        """
        timestamp = now or utc_now()
        recorded: list[str] = []
        with self._write() as connection:
            for entry in entries:
                chapter_id = str(entry.get("chapter_id") or "").strip()
                if not chapter_id:
                    continue
                raw_error = entry.get("error")
                error_text = _chapter_error_text(raw_error)
                details = (
                    raw_error.get("details")
                    if isinstance(raw_error, Mapping)
                    else None
                )
                source_url = entry.get("source_url")
                if not isinstance(source_url, str) or not source_url:
                    source_url = (
                        details.get("url")
                        if isinstance(details, Mapping)
                        else None
                    )
                if not isinstance(source_url, str):
                    source_url = ""
                ordinal = entry.get("ordinal")
                ordinal_value = (
                    int(ordinal)
                    if isinstance(ordinal, (int, str))
                    and not isinstance(ordinal, bool)
                    and str(ordinal).lstrip("-").isdigit()
                    else 0
                )
                title = entry.get("title")
                title_value = title if isinstance(title, str) else ""
                connection.execute(
                    """
                    INSERT INTO chapters(
                        novel_id, source_chapter_id, ordinal, volume,
                        chapter_number, title, source_url, state, error,
                        remote_seen_at
                    ) VALUES (?, ?, ?, 0, '', ?, ?, 'failed', ?, ?)
                    ON CONFLICT(novel_id, source_chapter_id) DO UPDATE SET
                        state = 'failed',
                        error = excluded.error,
                        ordinal = CASE
                            WHEN excluded.ordinal > 0 THEN excluded.ordinal
                            ELSE chapters.ordinal
                        END,
                        title = CASE
                            WHEN excluded.title <> '' THEN excluded.title
                            ELSE chapters.title
                        END,
                        source_url = CASE
                            WHEN excluded.source_url <> '' THEN excluded.source_url
                            ELSE chapters.source_url
                        END,
                        remote_seen_at = excluded.remote_seen_at
                    WHERE chapters.state <> 'complete'
                    """,
                    (
                        novel_id,
                        chapter_id,
                        ordinal_value,
                        title_value,
                        source_url,
                        error_text,
                        timestamp,
                    ),
                )
                recorded.append(chapter_id)
        return recorded

    def mark_removed(
        self, novel_id: str, source_chapter_id: str
    ) -> ChapterRow | None:
        with self._write() as connection:
            connection.execute(
                """
                UPDATE chapters SET state = 'removed'
                WHERE novel_id = ? AND source_chapter_id = ?
                """,
                (novel_id, source_chapter_id),
            )
        return self.get_by_source_id(novel_id, source_chapter_id)

    def manifest_for(self, novel: NovelRow) -> NovelManifest:
        prefix = f"novels/{novel.id}/"
        manifest = NovelManifest(
            source=novel.source,
            source_novel_id=novel.source_novel_id,
            source_url=novel.source_url,
            title=novel.title,
            author=novel.author,
        )
        for row in self.all_for_novel(novel.id):
            relative = row.file_path or ""
            if relative.startswith(prefix):
                relative = relative[len(prefix) :]
            manifest.chapters[row.source_chapter_id] = ChapterRecord(
                chapter_id=row.source_chapter_id,
                ordinal=row.ordinal,
                volume=row.volume,
                chapter_number=row.chapter_number,
                title=row.title,
                source_url=row.source_url,
                file_path=relative,
                state=_record_state(row.state),
                content_hash=row.content_hash or "",
                byte_size=row.byte_size or 0,
                created_at=row.downloaded_at or row.remote_seen_at or "",
                updated_at=row.downloaded_at or row.remote_seen_at or "",
            )
        return manifest

    def delete(self, novel_id: str, chapter_id: int) -> bool:
        with self._write() as connection:
            cursor = connection.execute(
                "DELETE FROM chapters WHERE id = ? AND novel_id = ?",
                (chapter_id, novel_id),
            )
            changed = cursor.rowcount
        return bool(changed)


class JobRepository:
    """Durable FIFO queue, job state, and persisted job events."""

    def __init__(self, database: Database) -> None:
        self.database = database

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        with closing(self.database.connect()) as connection:
            yield connection

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with closing(self.database.connect()) as connection:
            with transaction(connection):
                yield connection

    def create(
        self,
        job_type: str,
        *,
        novel_id: str | None = None,
        payload: Mapping[str, Any] | None = None,
        priority: int = 100,
    ) -> JobRow:
        if job_type not in JOB_TYPES:
            raise ValueError(f"unsupported job type {job_type!r}")
        job_id = str(uuid.uuid4())
        with self._write() as connection:
            connection.execute(
                """
                INSERT INTO jobs(
                    id, novel_id, type, status, priority, payload_json, created_at
                ) VALUES (?, ?, ?, 'queued', ?, ?, ?)
                """,
                (
                    job_id,
                    novel_id,
                    job_type,
                    priority,
                    _dump(dict(payload or {})),
                    utc_now(),
                ),
            )
        row = self.get(job_id)
        if row is None:  # pragma: no cover - insert succeeded above
            raise RuntimeError("job row disappeared after insert")
        return row

    def enqueue(
        self,
        job_type: str,
        *,
        novel_id: str | None = None,
        payload: Mapping[str, Any] | None = None,
        priority: int = 100,
        ignore_active: bool = False,
    ) -> JobRow:
        """Insert a job, atomically rejecting a second active job per novel.

        The active check and the insert share one immediate transaction so the
        scheduler and an API request cannot both queue work for one novel.
        """
        if job_type not in JOB_TYPES:
            raise ValueError(f"unsupported job type {job_type!r}")
        job_id = str(uuid.uuid4())
        with self._write() as connection:
            if novel_id is not None and not ignore_active:
                active = connection.execute(
                    """
                    SELECT id, status FROM jobs
                    WHERE novel_id = ? AND status IN ('queued', 'running')
                    ORDER BY created_at ASC LIMIT 1
                    """,
                    (novel_id,),
                ).fetchone()
                if active is not None:
                    raise ConflictError(
                        "a job is already active for this novel.",
                        details={
                            "novel_id": novel_id,
                            "job_id": str(active["id"]),
                            "status": str(active["status"]),
                        },
                    )
            connection.execute(
                """
                INSERT INTO jobs(
                    id, novel_id, type, status, priority, payload_json, created_at
                ) VALUES (?, ?, ?, 'queued', ?, ?, ?)
                """,
                (
                    job_id,
                    novel_id,
                    job_type,
                    priority,
                    _dump(dict(payload or {})),
                    utc_now(),
                ),
            )
        row = self.get(job_id)
        if row is None:  # pragma: no cover - insert succeeded above
            raise RuntimeError("job row disappeared after insert")
        return row

    def get(self, job_id: str) -> JobRow | None:
        with self._read() as connection:
            row = connection.execute(
                "SELECT * FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return JobRow.from_row(row) if row is not None else None

    def require(self, job_id: str) -> JobRow:
        row = self.get(job_id)
        if row is None:
            raise NotFoundError("job not found.", details={"job_id": job_id})
        return row

    def list_jobs(
        self,
        *,
        status: str | None = None,
        novel_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[JobRow], int]:
        limit = max(1, min(limit, 200))
        offset = max(0, offset)
        clauses: list[str] = []
        parameters: list[object] = []
        if status:
            clauses.append("status = ?")
            parameters.append(status)
        if novel_id:
            clauses.append("novel_id = ?")
            parameters.append(novel_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._read() as connection:
            total_row = connection.execute(
                f"SELECT COUNT(*) FROM jobs {where}", parameters
            ).fetchone()
            rows = connection.execute(
                f"""
                SELECT * FROM jobs {where}
                ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?
                """,
                (*parameters, limit, offset),
            ).fetchall()
        total = int(total_row[0]) if total_row is not None else 0
        return [JobRow.from_row(row) for row in rows], total

    def active_for_novel(self, novel_id: str) -> JobRow | None:
        with self._read() as connection:
            row = connection.execute(
                """
                SELECT * FROM jobs
                WHERE novel_id = ? AND status IN ('queued', 'running')
                ORDER BY created_at ASC LIMIT 1
                """,
                (novel_id,),
            ).fetchone()
        return JobRow.from_row(row) if row is not None else None

    def claim_next(self) -> JobRow | None:
        with self._write() as connection:
            row = connection.execute(
                """
                SELECT * FROM jobs WHERE status = 'queued'
                ORDER BY priority ASC, created_at ASC, rowid ASC LIMIT 1
                """
            ).fetchone()
            if row is None:
                return None
            job_id = str(row["id"])
            cursor = connection.execute(
                """
                UPDATE jobs SET status = 'running', started_at = ?
                WHERE id = ? AND status = 'queued'
                """,
                (utc_now(), job_id),
            )
            if cursor.rowcount == 0:
                return None
            claimed = connection.execute(
                "SELECT * FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            return JobRow.from_row(claimed) if claimed is not None else None

    def recover_running_jobs(
        self, *, log_path: str | None = None
    ) -> list[JobRow]:
        """Mark interrupted running jobs failed and return the updated rows.

        The queue never silently resumes work after a restart: a killed job is
        terminal so the UI can offer an explicit retry/resume action. Already
        written chapter files and the manifest stay untouched, and the caller
        can reconcile chapter rows from that manifest before serving requests.
        Each failed job gets the same safe diagnostics block as a live failure.
        """
        with self._write() as connection:
            rows = connection.execute(
                """
                SELECT jobs.*, novels.source AS novel_source,
                       novels.source_url AS novel_source_url
                FROM jobs LEFT JOIN novels ON novels.id = jobs.novel_id
                WHERE jobs.status = 'running'
                ORDER BY jobs.created_at ASC
                """
            ).fetchall()
            if not rows:
                return []
            job_ids = [str(row["id"]) for row in rows]
            timestamp = utc_now()
            updates: list[tuple[str, str, str]] = []
            for row in rows:
                diagnostics: dict[str, Any] = {
                    "job_id": str(row["id"]),
                    "source": str(row["novel_source"] or "unknown"),
                    "url": row["novel_source_url"],
                    "code": "job_interrupted",
                }
                if log_path:
                    diagnostics["log_path"] = log_path
                error_json = _dump(
                    {
                        "code": "job_interrupted",
                        "message": "service restarted while the job was running",
                        "retryable": True,
                        "details": {
                            "reason": "service_restart",
                            "diagnostics": diagnostics,
                        },
                    }
                )
                updates.append((timestamp, error_json, str(row["id"])))
            connection.executemany(
                """
                UPDATE jobs SET
                    status = 'failed',
                    finished_at = ?,
                    error_json = ?,
                    message = 'interrupted by service restart'
                WHERE id = ? AND status = 'running'
                """,
                updates,
            )
            placeholders = ",".join("?" for _ in job_ids)
            updated = connection.execute(
                f"""
                SELECT * FROM jobs WHERE id IN ({placeholders})
                ORDER BY created_at ASC
                """,
                job_ids,
            ).fetchall()
            return [JobRow.from_row(row) for row in updated]

    def recover_running(self) -> int:
        """Mark interrupted running jobs failed and return how many changed."""
        return len(self.recover_running_jobs())

    def update_progress(
        self,
        job_id: str,
        *,
        completed: int,
        total: int,
        message: str | None = None,
    ) -> None:
        progress = (completed / total * 100.0) if total > 0 else 0.0
        with self._write() as connection:
            connection.execute(
                """
                UPDATE jobs SET completed = ?, total = ?, progress = ?, message = ?
                WHERE id = ? AND status = 'running'
                """,
                (completed, total, progress, message, job_id),
            )

    def finish(
        self,
        job_id: str,
        status: str,
        *,
        result: Mapping[str, Any] | None = None,
        error: Mapping[str, Any] | None = None,
        message: str | None = None,
    ) -> JobRow:
        if status not in {"succeeded", "partial", "failed", "cancelled"}:
            raise ValueError(f"invalid terminal job status {status!r}")
        with self._write() as connection:
            connection.execute(
                """
                UPDATE jobs SET
                    status = ?, finished_at = ?, result_json = ?,
                    error_json = ?, message = ?,
                    progress = CASE WHEN ? = 'succeeded' THEN 100.0 ELSE progress END
                WHERE id = ?
                """,
                (
                    status,
                    utc_now(),
                    _dump(dict(result)) if result is not None else None,
                    _dump(dict(error)) if error is not None else None,
                    message,
                    status,
                    job_id,
                ),
            )
        return self.require(job_id)

    def request_cancel(self, job_id: str) -> JobRow:
        row = self.require(job_id)
        if row.status == "queued":
            return self.finish(
                job_id,
                "cancelled",
                message="cancelled before it started",
            )
        if row.status != "running":
            raise ConflictError(
                "job has already finished.",
                details={"job_id": job_id, "status": row.status},
            )
        with self._write() as connection:
            connection.execute(
                "UPDATE jobs SET cancel_requested = 1 WHERE id = ?", (job_id,)
            )
        return self.require(job_id)

    def is_cancel_requested(self, job_id: str) -> bool:
        with self._read() as connection:
            row = connection.execute(
                "SELECT cancel_requested FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
        return bool(row[0]) if row is not None else True

    def append_event(
        self,
        job_id: str,
        *,
        level: str,
        message: str,
        data: Mapping[str, Any] | None = None,
    ) -> int:
        with self._write() as connection:
            cursor = connection.execute(
                """
                INSERT INTO job_events(job_id, ts, level, message, data_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    utc_now(),
                    level,
                    message,
                    _dump(dict(data or {})),
                ),
            )
            return int(cursor.lastrowid) if cursor.lastrowid is not None else 0

    def events(
        self, job_id: str, *, after_id: int = 0, limit: int = 200
    ) -> list[JobEventRow]:
        with self._read() as connection:
            rows = connection.execute(
                """
                SELECT * FROM job_events
                WHERE job_id = ? AND id > ?
                ORDER BY id ASC LIMIT ?
                """,
                (job_id, after_id, max(1, min(limit, 1000))),
            ).fetchall()
        return [JobEventRow.from_row(row) for row in rows]

    def delete(self, job_id: str) -> bool:
        with self._write() as connection:
            cursor = connection.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            changed = cursor.rowcount
        return bool(changed)


class EventRepository:
    """Bounded, monotonically ordered service event stream."""

    def __init__(self, database: Database, *, keep: int = 1000) -> None:
        self.database = database
        self.keep = max(1, keep)

    def append(
        self,
        event_type: str,
        *,
        novel_id: str | None = None,
        job_id: str | None = None,
        data: Mapping[str, Any] | None = None,
    ) -> EventRow:
        timestamp = utc_now()
        payload = _dump(dict(data or {}))
        with closing(self.database.connect()) as connection:
            with transaction(connection):
                cursor = connection.execute(
                    """
                    INSERT INTO service_events(
                        ts, type, novel_id, job_id, data_json
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (timestamp, event_type, novel_id, job_id, payload),
                )
                event_id = (
                    int(cursor.lastrowid) if cursor.lastrowid is not None else 0
                )
                if event_id > self.keep:
                    connection.execute(
                        "DELETE FROM service_events WHERE id <= ?",
                        (event_id - self.keep,),
                    )
        return EventRow(
            id=event_id,
            ts=timestamp,
            type=event_type,
            novel_id=novel_id,
            job_id=job_id,
            data_json=payload,
        )

    def events_after(
        self, after_id: int = 0, *, limit: int = 200
    ) -> list[EventRow]:
        with closing(self.database.connect()) as connection:
            rows = connection.execute(
                """
                SELECT * FROM service_events
                WHERE id > ?
                ORDER BY id ASC LIMIT ?
                """,
                (max(0, after_id), max(1, min(limit, 500))),
            ).fetchall()
        return [EventRow.from_row(row) for row in rows]

    def latest_id(self) -> int:
        with closing(self.database.connect()) as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(id), 0) FROM service_events"
            ).fetchone()
        return int(row[0]) if row is not None else 0


class SettingsRepository:
    """JSON key/value application settings."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def get(self, key: str, default: Any = None) -> Any:
        with closing(self.database.connect()) as connection:
            row = connection.execute(
                "SELECT value_json FROM settings WHERE key = ?", (key,)
            ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(str(row[0]))
        except ValueError:
            return default

    def get_all(self) -> dict[str, Any]:
        with closing(self.database.connect()) as connection:
            rows = connection.execute(
                "SELECT key, value_json FROM settings ORDER BY key"
            ).fetchall()
        values: dict[str, Any] = {}
        for row in rows:
            try:
                values[str(row["key"])] = json.loads(str(row["value_json"]))
            except ValueError:
                continue
        return values

    def set(self, key: str, value: Any) -> None:
        self.set_many({key: value})

    def set_many(self, values: Mapping[str, Any]) -> None:
        if not values:
            return
        now = utc_now()
        with closing(self.database.connect()) as connection:
            with transaction(connection):
                for key, value in values.items():
                    connection.execute(
                        """
                        INSERT INTO settings(key, value_json, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(key) DO UPDATE SET
                            value_json = excluded.value_json,
                            updated_at = excluded.updated_at
                        """,
                        (key, _dump(value), now),
                    )

    def delete(self, key: str) -> bool:
        with closing(self.database.connect()) as connection:
            with transaction(connection):
                cursor = connection.execute(
                    "DELETE FROM settings WHERE key = ?", (key,)
                )
                return bool(cursor.rowcount)


def _chapter_error_text(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    if isinstance(value, Mapping):
        message = value.get("message")
        if isinstance(message, str) and message:
            return message
        code = value.get("code")
        if isinstance(code, str) and code:
            return code
    return None


def _manifest_state(state: str) -> str:
    if state == STATE_COMPLETE:
        return "complete"
    if state == STATE_ERROR:
        return "failed"
    if state == STATE_MISSING:
        return "missing"
    return "pending"


def _record_state(state: str) -> str:
    if state == "complete":
        return STATE_COMPLETE
    if state == "failed":
        return STATE_ERROR
    return STATE_MISSING


def _posix(path: str) -> str:
    return path.replace("\\", "/").lstrip("/")


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _chunks(values: list[str], size: int) -> Iterable[list[str]]:
    for index in range(0, len(values), size):
        yield values[index : index + size]
