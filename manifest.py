"""Versioned per-novel manifest and atomic file writes.

The manifest is the source of truth for chapter identity. Filenames remain
positional so Pandoc and humans can read them in order, but resume decisions
use the source chapter ID plus the recorded file hash rather than a filtered
position.

Layout (one manifest per novel)::

    <novel>/manifest.json
    <novel>/chapters/chapter_0001.html
    <novel>/chapters/vol_02/chapter_0042.html

All manifest and chapter writes go through :func:`atomic_write_text`, which
writes a sibling temporary file and then calls :func:`os.replace`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

logger = logging.getLogger(__name__)

MANIFEST_VERSION = 1
MANIFEST_FILENAME = "manifest.json"

STATE_COMPLETE = "complete"
STATE_MISSING = "missing"
STATE_ERROR = "error"

_HASH_CHUNK_SIZE = 1024 * 1024


def utc_now() -> str:
    """Return a stable, timezone-aware ISO-8601 timestamp."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path: str) -> str:
    """Return the SHA-256 hex digest of a file's bytes."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(_HASH_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_text(path: str, text: str, encoding: str = "utf-8") -> None:
    """Write ``text`` atomically: temp file first, then ``os.replace``.

    The temporary file is created in the destination directory so the final
    replace stays on one filesystem and does not expose a partially written
    chapter or manifest.
    """
    destination = os.path.abspath(path)
    directory = os.path.dirname(destination) or "."
    os.makedirs(directory, exist_ok=True)

    fd, temp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(destination)}.",
        suffix=".tmp",
        dir=directory,
    )
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, destination)
    except BaseException:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


@dataclass
class ChapterRecord:
    """A single chapter's identity and on-disk state inside a novel manifest."""

    chapter_id: str
    ordinal: int
    volume: int
    chapter_number: str
    title: str
    source_url: str
    file_path: str
    state: str = STATE_COMPLETE
    content_hash: str = ""
    byte_size: int = 0
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict:
        return {
            "chapter_id": self.chapter_id,
            "ordinal": self.ordinal,
            "volume": self.volume,
            "chapter_number": self.chapter_number,
            "title": self.title,
            "source_url": self.source_url,
            "file_path": self.file_path,
            "state": self.state,
            "content_hash": self.content_hash,
            "byte_size": self.byte_size,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "ChapterRecord":
        return cls(
            chapter_id=str(data.get("chapter_id", "")),
            ordinal=int(data.get("ordinal", 0) or 0),
            volume=int(data.get("volume", 0) or 0),
            chapter_number=str(data.get("chapter_number", "")),
            title=str(data.get("title", "")),
            source_url=str(data.get("source_url", "")),
            file_path=str(data.get("file_path", "")),
            state=str(data.get("state", STATE_MISSING)),
            content_hash=str(data.get("content_hash", "")),
            byte_size=int(data.get("byte_size", 0) or 0),
            created_at=str(data.get("created_at", "")) or utc_now(),
            updated_at=str(data.get("updated_at", "")) or utc_now(),
        )


@dataclass
class NovelManifest:
    """Versioned manifest for one novel, keyed by stable source chapter ID."""

    version: int = MANIFEST_VERSION
    source: str = ""
    source_novel_id: str = ""
    source_url: str = ""
    title: str = ""
    author: str = ""
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    chapters: dict[str, ChapterRecord] = field(default_factory=dict)

    def get_chapter(self, chapter_id: str) -> Optional[ChapterRecord]:
        return self.chapters.get(str(chapter_id))

    def upsert(self, record: ChapterRecord) -> ChapterRecord:
        """Insert or replace a record while preserving its original created_at."""
        existing = self.chapters.get(record.chapter_id)
        if existing is not None and existing.created_at:
            record.created_at = existing.created_at
        record.updated_at = utc_now()
        self.chapters[record.chapter_id] = record
        return record

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "source": self.source,
            "source_novel_id": self.source_novel_id,
            "source_url": self.source_url,
            "title": self.title,
            "author": self.author,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "chapters": [record.to_dict() for record in self.chapters.values()],
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "NovelManifest":
        if not isinstance(data, Mapping):
            raise ValueError("manifest root must be a JSON object")

        version = int(data.get("version", 0) or 0)
        if version > MANIFEST_VERSION:
            raise ValueError(
                f"manifest version {version} is newer than supported "
                f"version {MANIFEST_VERSION}"
            )

        chapters: dict[str, ChapterRecord] = {}
        for raw in data.get("chapters", []) or []:
            if not isinstance(raw, Mapping):
                continue
            record = ChapterRecord.from_dict(raw)
            if record.chapter_id:
                chapters[record.chapter_id] = record

        return cls(
            version=version or MANIFEST_VERSION,
            source=str(data.get("source", "")),
            source_novel_id=str(data.get("source_novel_id", "")),
            source_url=str(data.get("source_url", "")),
            title=str(data.get("title", "")),
            author=str(data.get("author", "")),
            created_at=str(data.get("created_at", "")) or utc_now(),
            updated_at=str(data.get("updated_at", "")) or utc_now(),
            chapters=chapters,
        )


@dataclass(frozen=True)
class ChapterLocation:
    """The current index position and expected file path for a chapter."""

    chapter_id: str
    ordinal: int
    volume: int
    chapter_number: str
    title: str
    source_url: str
    file_path: str


def manifest_path(novel_dir: str) -> str:
    """Return the manifest path for a per-novel directory."""
    return os.path.join(os.path.abspath(novel_dir), MANIFEST_FILENAME)


def save_manifest(manifest: NovelManifest, novel_dir: str) -> str:
    """Atomically write ``manifest`` under ``novel_dir`` and return its path."""
    path = manifest_path(novel_dir)
    manifest.updated_at = utc_now()
    payload = json.dumps(
        manifest.to_dict(), ensure_ascii=False, indent=2
    ) + "\n"
    atomic_write_text(path, payload)
    return path


def load_manifest(novel_dir: str) -> Optional[NovelManifest]:
    """Load a manifest, returning ``None`` when absent or unreadable.

    A corrupt manifest is treated as absent so a damaged JSON file cannot stop
    the downloader. The caller creates a fresh manifest and atomically replaces
    the bad file on the next write.
    """
    path = manifest_path(novel_dir)
    if not os.path.isfile(path):
        return None

    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return NovelManifest.from_dict(data)
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("Ignoring unreadable manifest %s: %s", path, exc)
        return None


class ManifestStore:
    """Load, validate, and persist one novel's chapter manifest."""

    def __init__(
        self,
        novel_dir: str,
        *,
        source: str,
        source_novel_id: str,
        source_url: str,
        title: str = "",
        author: str = "",
    ):
        self.novel_dir = os.path.abspath(novel_dir)
        self.path = manifest_path(self.novel_dir)

        loaded = load_manifest(self.novel_dir)
        if loaded is not None and source and loaded.source and loaded.source != source:
            logger.warning(
                "Manifest source %r does not match %r; starting a fresh manifest.",
                loaded.source,
                source,
            )
            loaded = None
        if (
            loaded is not None
            and source_novel_id
            and loaded.source_novel_id
            and loaded.source_novel_id != str(source_novel_id)
        ):
            logger.warning(
                "Manifest novel ID %r does not match %r; starting a fresh manifest.",
                loaded.source_novel_id,
                source_novel_id,
            )
            loaded = None

        self.manifest = loaded or NovelManifest(
            source=source,
            source_novel_id=str(source_novel_id),
            source_url=source_url,
            title=title,
            author=author,
        )

        # Keep identity fields current without erasing known values.
        self.manifest.source = source or self.manifest.source
        if source_novel_id:
            self.manifest.source_novel_id = str(source_novel_id)
        if source_url:
            self.manifest.source_url = source_url
        if title:
            self.manifest.title = title
        if author:
            self.manifest.author = author

    def save(self) -> None:
        """Atomically persist the manifest."""
        save_manifest(self.manifest, self.novel_dir)

    def relative_path(self, path: str) -> str:
        """Return ``path`` relative to the novel directory using POSIX separators."""
        absolute = os.path.abspath(path)
        if not self._is_within_novel_dir(absolute):
            raise ValueError(f"path is outside the novel directory: {path!r}")
        return os.path.relpath(absolute, self.novel_dir).replace(os.sep, "/")

    def absolute_path(self, relative_path: str) -> str:
        """Resolve a manifest ``file_path`` against the novel directory."""
        normalized = str(relative_path).replace("\\", "/")
        if os.path.isabs(normalized) or ".." in normalized.split("/"):
            raise ValueError(f"invalid manifest file path: {relative_path!r}")
        return os.path.join(self.novel_dir, *normalized.split("/"))

    def is_complete(self, chapter_id: str) -> bool:
        """Return True only when the record's file still matches its hash and size."""
        record = self.manifest.get_chapter(chapter_id)
        if record is None or record.state != STATE_COMPLETE or not record.file_path:
            return False

        if not self._record_matches_file(record):
            self._mark_missing(record)
            return False
        return True

    def cached_path(self, chapter_id: str) -> Optional[str]:
        """Return the absolute path of a valid cached chapter, if any."""
        if not self.is_complete(chapter_id):
            return None
        record = self.manifest.get_chapter(chapter_id)
        return self.absolute_path(record.file_path) if record else None

    def record_saved(self, chapter, filepath: str) -> ChapterRecord:
        """Record a successfully saved chapter and atomically update the manifest."""
        absolute = os.path.abspath(filepath)
        relative = self.relative_path(absolute)
        stat = os.stat(absolute)
        digest = sha256_file(absolute)

        meta = chapter.meta
        record = ChapterRecord(
            chapter_id=str(meta.chapter_id),
            ordinal=int(chapter.ordinal),
            volume=int(getattr(meta, "volume", 0) or 0),
            chapter_number=str(getattr(meta, "chapter_number", "")),
            title=str(getattr(chapter, "display_title", "") or getattr(meta, "title", "")),
            source_url=str(getattr(meta, "url", "")),
            file_path=relative,
            state=STATE_COMPLETE,
            content_hash=digest,
            byte_size=stat.st_size,
        )

        previous = self.manifest.get_chapter(record.chapter_id)
        old_relative = previous.file_path if previous else ""
        self.manifest.upsert(record)
        self.save()

        if old_relative and old_relative != relative:
            self._remove_if_unreferenced(old_relative, ignore_chapter_id=record.chapter_id)
        return record

    def sync_index(self, locations: Iterable[ChapterLocation]) -> None:
        """Refresh index metadata and move complete files to their positional paths.

        All moves are staged through temporary names before any destination is
        populated, so a TOC reorder that swaps two ordinals cannot clobber a
        cached chapter. Files are only moved after their recorded hash matches.
        """
        moves: list[tuple[ChapterRecord, str]] = []
        changed = False

        for location in locations:
            record = self.manifest.get_chapter(location.chapter_id)
            if record is None:
                continue

            if (
                record.ordinal != location.ordinal
                or record.volume != location.volume
                or record.chapter_number != location.chapter_number
                or record.title != location.title
                or record.source_url != location.source_url
            ):
                record.ordinal = location.ordinal
                record.volume = location.volume
                record.chapter_number = location.chapter_number
                record.title = location.title
                record.source_url = location.source_url
                changed = True

            if (
                record.state == STATE_COMPLETE
                and record.file_path
                and record.file_path != location.file_path
                and self._record_matches_file(record)
            ):
                moves.append((record, location.file_path))

        if moves:
            self._move_staged(moves)
            changed = True

        if changed:
            self.save()

    def _move_staged(self, moves: list[tuple[ChapterRecord, str]]) -> None:
        """Move cached chapter files to new paths without overwriting in-flight sources."""
        staged: list[tuple[ChapterRecord, str, str]] = []
        try:
            for record, target_relative in moves:
                source = self.absolute_path(record.file_path)
                target = self.absolute_path(target_relative)
                os.makedirs(os.path.dirname(target) or self.novel_dir, exist_ok=True)
                temp = target + f".mvtmp-{uuid.uuid4().hex}"
                os.replace(source, temp)
                staged.append((record, target_relative, temp))

            for record, target_relative, temp in staged:
                target = self.absolute_path(target_relative)
                os.replace(temp, target)
                record.file_path = target_relative
                record.updated_at = utc_now()
        except BaseException:
            # Best effort: put any still-staged files back where they came from.
            for record, _target_relative, temp in staged:
                if os.path.exists(temp):
                    try:
                        os.replace(temp, self.absolute_path(record.file_path))
                    except OSError:
                        logger.exception(
                            "Could not roll back staged chapter move for %s",
                            record.chapter_id,
                        )
            raise

    def _record_matches_file(self, record: ChapterRecord) -> bool:
        try:
            path = self.absolute_path(record.file_path)
        except ValueError:
            return False

        try:
            size = os.path.getsize(path)
        except OSError:
            return False

        if size <= 0 or size != record.byte_size or not record.content_hash:
            return False

        try:
            return sha256_file(path) == record.content_hash
        except OSError:
            return False

    def _mark_missing(self, record: ChapterRecord) -> None:
        if record.state == STATE_MISSING:
            return
        record.state = STATE_MISSING
        record.updated_at = utc_now()
        self.save()

    def _remove_if_unreferenced(
        self, relative_path: str, *, ignore_chapter_id: str = ""
    ) -> None:
        """Delete a stale file only when no other complete record points at it."""
        for chapter_id, record in self.manifest.chapters.items():
            if chapter_id == ignore_chapter_id:
                continue
            if record.file_path == relative_path and record.state == STATE_COMPLETE:
                return

        try:
            path = self.absolute_path(relative_path)
        except ValueError:
            return
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError as exc:
            logger.debug("Could not remove stale chapter file %s: %s", path, exc)

    def _is_within_novel_dir(self, path: str) -> bool:
        try:
            return os.path.commonpath(
                [os.path.abspath(path), self.novel_dir]
            ) == self.novel_dir
        except ValueError:
            return False
