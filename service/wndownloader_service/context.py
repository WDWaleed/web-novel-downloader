"""Resolved service dependencies shared by routes, jobs, and the scheduler."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field

from manifest import ManifestStore
from service.wndownloader_service.config import ServiceConfig
from service.wndownloader_service.db import Database
from service.wndownloader_service.file_store import FileStore
from service.wndownloader_service.models import JobRow
from service.wndownloader_service.repositories import (
    ChapterRepository,
    EventRepository,
    JobRepository,
    NovelRepository,
    SettingsRepository,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AppContext:
    """One service process's database, repositories, and filesystem root."""

    config: ServiceConfig
    database: Database
    novels: NovelRepository
    chapters: ChapterRepository
    jobs: JobRepository
    events: EventRepository
    settings: SettingsRepository
    files: FileStore
    _initialized: bool = field(default=False, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    @classmethod
    def create(
        cls, config: ServiceConfig, database: Database | None = None
    ) -> AppContext:
        db = database or Database(config.database_path)
        return cls(
            config=config,
            database=db,
            novels=NovelRepository(db),
            chapters=ChapterRepository(db),
            jobs=JobRepository(db),
            events=EventRepository(db),
            settings=SettingsRepository(db),
            files=FileStore(config.library_root),
        )

    @property
    def initialized(self) -> bool:
        return self._initialized

    def initialize(self) -> None:
        """Create directories, migrate the database, and recover jobs once."""
        with self._lock:
            if self._initialized:
                return
            self.config.ensure_directories()
            self.database.initialize()
            interrupted = self.jobs.recover_running_jobs(
                log_path=str(self.config.log_dir / "service.log")
            )
            self.files.ensure_library()
            self._reconcile_interrupted(interrupted)
            self._initialized = True

    def _reconcile_interrupted(self, jobs: list[JobRow]) -> None:
        """Sync chapter rows from manifests after a killed job.

        Chapter files and the manifest are written before the database is
        synced, so a crash can leave the database behind the library. Reading
        the manifest for each affected novel makes saved chapters visible
        immediately and leaves only genuinely unfinished work to retry.
        """
        novel_ids = {job.novel_id for job in jobs if job.novel_id}
        for novel_id in novel_ids:
            assert novel_id is not None
            novel = self.novels.get(novel_id)
            if novel is None:
                continue
            try:
                store = ManifestStore(
                    str(self.files.novel_dir(novel.id)),
                    source=novel.source,
                    source_novel_id=novel.source_novel_id,
                    source_url=novel.source_url,
                    title=novel.title,
                    author=novel.author,
                )
                self.chapters.sync_from_manifest(novel, store.manifest)
            except Exception:
                logger.exception(
                    "Could not reconcile interrupted chapters for %s.", novel_id
                )

    def close(self) -> None:
        """Release process resources. Connections are per-operation."""
