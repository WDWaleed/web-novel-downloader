"""Due-novel scheduler for daily update checks.

The scheduler is the only component that decides when a novel is due. It runs
on a 60-second tick, enqueues one durable ``check`` job per due novel, and
pushes ``next_check_at`` forward with jitter so a restart or a cancelled queued
check cannot hot-loop. The worker remains the only component that touches a
source adapter.
"""

from __future__ import annotations

import logging
import random
import threading
from collections.abc import Callable

from service.wndownloader_service.checks import (
    AdapterFactory,
    check_capable,
    next_check_time,
    parse_utc,
)
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.core.errors import ConflictError
from service.wndownloader_service.db import utc_now
from service.wndownloader_service.models import JobRow
from service.wndownloader_service.sources import create_adapter
from service.wndownloader_service.worker import JobWorker

logger = logging.getLogger(__name__)

TICK_SECONDS = 60.0
Uniform = Callable[[float, float], float]


class JobScheduler:
    """Enqueue due check jobs on a fixed tick."""

    def __init__(
        self,
        context: AppContext,
        worker: JobWorker | None = None,
        *,
        tick_interval: float = TICK_SECONDS,
        uniform: Uniform = random.uniform,
        adapter_factory: AdapterFactory = create_adapter,
    ) -> None:
        self.context = context
        self.worker = worker
        self.tick_interval = max(0.01, tick_interval)
        self._uniform = uniform
        self._adapter_factory = adapter_factory
        self._checkable: dict[str, bool] = {}
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        """Start the scheduler thread once."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="wndownloader-scheduler",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        """Ask the scheduler to finish and wait for its thread."""
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                logger.warning(
                    "Job scheduler did not stop within %.1fs.", timeout
                )

    def run_once(self, now: str | None = None) -> list[JobRow]:
        """Enqueue every due novel once and return the new jobs."""
        timestamp = now or utc_now()
        current = parse_utc(timestamp)
        enqueued: list[JobRow] = []
        for novel in self.context.novels.next_due(timestamp):
            if not self._checkable_source(novel.source):
                self.context.novels.update(
                    novel.id,
                    next_check_at=next_check_time(
                        novel.check_interval_minutes,
                        now=current,
                        uniform=self._uniform,
                    ),
                )
                continue
            try:
                job = self.context.jobs.enqueue(
                    "check",
                    novel_id=novel.id,
                    payload={"reason": "scheduled"},
                )
            except ConflictError:
                continue
            next_at = next_check_time(
                novel.check_interval_minutes,
                now=current,
                uniform=self._uniform,
            )
            self.context.novels.update(novel.id, next_check_at=next_at)
            self.context.events.append(
                "job_queued",
                novel_id=novel.id,
                job_id=job.id,
                data={"type": "check", "reason": "scheduled"},
            )
            enqueued.append(job)
        if enqueued and self.worker is not None:
            self.worker.wake()
        return enqueued

    def _checkable_source(self, source: str) -> bool:
        cached = self._checkable.get(source)
        if cached is None:
            cached = check_capable(source, self._adapter_factory)
            self._checkable[source] = cached
        return cached

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:
                logger.exception("Scheduler tick failed.")
            if self._stop.wait(self.tick_interval):
                break
