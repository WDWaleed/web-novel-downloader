"""Resolved service dependencies shared by routes, jobs, and the scheduler."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from service.wndownloader_service.config import ServiceConfig
from service.wndownloader_service.db import Database
from service.wndownloader_service.file_store import FileStore
from service.wndownloader_service.repositories import (
    ChapterRepository,
    EventRepository,
    JobRepository,
    NovelRepository,
    SettingsRepository,
)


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
            self.jobs.recover_running()
            self.files.ensure_library()
            self._initialized = True

    def close(self) -> None:
        """Release process resources. Connections are per-operation."""
