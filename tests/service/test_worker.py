"""Offline tests for the durable worker, cancellation, and event APIs."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
import unittest
from collections.abc import Callable
from pathlib import Path

from service.wndownloader_service.config import (
    DATA_DIR_ENV,
    LOG_DIR_ENV,
    TOKEN_ENV,
    ServiceConfig,
)
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.core.events import EventSink, JobEvent
from service.wndownloader_service.db import Database
from service.wndownloader_service.main import create_app
from service.wndownloader_service.models import JobRow
from service.wndownloader_service.repositories import EventRepository
from service.wndownloader_service.worker import (
    JobExecution,
    JobWorker,
)
from tests.service.api_helpers import (
    TOKEN,
    FakeFactory,
    api_request,
    fixture_metadata,
)


class RecordingExecutor:
    """Deterministic fake executor that records serialization and order."""

    def __init__(self, *, steps: int = 10, delay: float = 0.0) -> None:
        self.steps = steps
        self.delay = delay
        self.order: list[str] = []
        self.active = 0
        self.max_active = 0
        self.cancelled_checks = 0
        self._lock = threading.Lock()

    def run(
        self,
        job: JobRow,
        sink: EventSink,
        cancel: Callable[[], bool],
    ) -> JobExecution:
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.order.append(job.id)
        try:
            for step in range(1, self.steps + 1):
                if cancel():
                    self.cancelled_checks += 1
                    return JobExecution(
                        status="cancelled",
                        result={"cancelled_at": step},
                    )
                if self.delay:
                    time.sleep(self.delay)
                sink(
                    JobEvent(
                        event="job_progress",
                        job_id=job.id,
                        sequence=step,
                        data={"completed": step, "total": self.steps},
                    )
                )
            return JobExecution(
                status="succeeded", result={"steps": self.steps}
            )
        finally:
            with self._lock:
                self.active -= 1


class WorkerTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.config = ServiceConfig.from_env(
            {
                DATA_DIR_ENV: str(self.temp_dir / "data"),
                LOG_DIR_ENV: str(self.temp_dir / "logs"),
                TOKEN_ENV: TOKEN,
            }
        )
        self.context = AppContext.create(self.config)
        self.context.initialize()
        self.addCleanup(self.context.close)

    def new_context(self) -> AppContext:
        context = AppContext.create(
            self.config, Database(self.config.database_path)
        )
        context.initialize()
        self.addCleanup(context.close)
        return context

    def wait_for(self, predicate, timeout: float = 3.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False


class WorkerQueueTests(WorkerTestBase):
    def test_fifo_order_and_single_worker_serialization(self) -> None:
        executor = RecordingExecutor(steps=2)
        worker = JobWorker(
            self.context, executor=executor, poll_interval=0.01
        )
        first = self.context.jobs.create("download")
        second = self.context.jobs.create("check")
        third = self.context.jobs.create("rebuild")

        self.assertTrue(worker.run_once())
        self.assertTrue(worker.run_once())
        self.assertTrue(worker.run_once())
        self.assertFalse(worker.run_once())

        self.assertEqual(executor.order, [first.id, second.id, third.id])
        self.assertEqual(executor.max_active, 1)
        self.assertEqual(self.context.jobs.require(first.id).status, "succeeded")
        self.assertEqual(self.context.jobs.require(third.id).progress, 100.0)

    def test_priority_is_claimed_before_older_fifo_jobs(self) -> None:
        executor = RecordingExecutor(steps=1)
        worker = JobWorker(
            self.context, executor=executor, poll_interval=0.01
        )
        low = self.context.jobs.create("download", priority=100)
        high = self.context.jobs.create("rebuild", priority=1)

        worker.run_once()
        worker.run_once()

        self.assertEqual(executor.order, [high.id, low.id])

    def test_ten_step_job_emits_ordered_events(self) -> None:
        executor = RecordingExecutor(steps=10)
        worker = JobWorker(
            self.context, executor=executor, poll_interval=0.01
        )
        job = self.context.jobs.create("download")

        self.assertTrue(worker.run_once())

        finished = self.context.jobs.require(job.id)
        self.assertEqual(finished.status, "succeeded")
        self.assertEqual(finished.completed, 10)
        self.assertEqual(finished.total, 10)
        self.assertEqual(finished.progress, 100.0)

        events = self.context.jobs.events(job.id)
        self.assertEqual(len(events), 10)
        self.assertEqual([event.message for event in events], ["job_progress"] * 10)
        self.assertEqual(
            [json.loads(event.data_json)["sequence"] for event in events],
            list(range(1, 11)),
        )

        stream = self.context.events.events_after(0)
        self.assertEqual(stream[0].type, "job_started")
        self.assertEqual(stream[-1].type, "job_finished")
        self.assertEqual(
            [event.id for event in stream],
            list(range(stream[0].id, stream[0].id + len(stream))),
        )
        self.assertTrue(
            all(event.type == "job_event" for event in stream[1:-1])
        )
        self.assertIn('"status":"succeeded"', stream[-1].data_json)

    def test_cancellation_stops_within_two_seconds(self) -> None:
        executor = RecordingExecutor(steps=500, delay=0.02)
        worker = JobWorker(
            self.context, executor=executor, poll_interval=0.01
        )
        job = self.context.jobs.create("download")
        worker.start()
        try:
            self.assertTrue(
                self.wait_for(
                    lambda: self.context.jobs.require(job.id).status
                    == "running"
                )
            )
            started = time.monotonic()
            e = self.context.jobs.request_cancel(job.id)
            self.assertTrue(e.cancel_requested)
            self.assertTrue(
                self.wait_for(
                    lambda: self.context.jobs.require(job.id).status
                    in {"cancelled", "failed", "succeeded"},
                    timeout=2.0,
                )
            )
            elapsed = time.monotonic() - started
        finally:
            worker.stop()

        finished = self.context.jobs.require(job.id)
        self.assertEqual(finished.status, "cancelled")
        self.assertLess(elapsed, 2.0)
        self.assertEqual(executor.order, [job.id])

    def test_restart_fails_running_and_keeps_queued_jobs(self) -> None:
        running = self.context.jobs.create("download")
        queued = self.context.jobs.create("check")
        claimed = self.context.jobs.claim_next()
        assert claimed is not None
        self.assertEqual(claimed.id, running.id)

        restarted = self.new_context()
        failed = restarted.jobs.require(running.id)
        self.assertEqual(failed.status, "failed")
        self.assertIn("restart", failed.message or "")
        self.assertEqual(restarted.jobs.require(queued.id).status, "queued")

        executor = RecordingExecutor(steps=1)
        worker = JobWorker(restarted, executor=executor, poll_interval=0.01)
        self.assertTrue(worker.run_once())
        self.assertEqual(executor.order, [queued.id])
        self.assertEqual(restarted.jobs.require(queued.id).status, "succeeded")

    def test_event_repository_is_monotonic_and_bounded(self) -> None:
        events = EventRepository(self.context.database, keep=3)

        appended = [events.append("probe", data={"index": index}) for index in range(5)]

        self.assertEqual([event.id for event in appended], [1, 2, 3, 4, 5])
        retained = events.events_after(0)
        self.assertEqual([event.id for event in retained], [3, 4, 5])
        self.assertEqual(events.latest_id(), 5)


class JobsApiTests(WorkerTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.app = create_app(
            self.config,
            adapter_factory=FakeFactory(),
            start_background=False,
        )
        self.api_context = self.app.state.context
        self.api_context.initialize()

    def test_job_listing_detail_cancel_and_events(self) -> None:
        novel = self.api_context.novels.create(
            source=fixture_metadata().source,
            source_novel_id=fixture_metadata().source_novel_id,
            source_url=fixture_metadata().source_url,
            slug=fixture_metadata().slug,
            title=fixture_metadata().title,
        )
        queued = api_request(
            self.app, "POST", f"/api/novels/{novel.id}/check"
        )
        self.assertEqual(queued.status_code, 202, queued.text)
        job_id = queued.json()["id"]

        listing = api_request(self.app, "GET", "/api/jobs")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["total"], 1)
        self.assertEqual(listing.json()["items"][0]["id"], job_id)

        detail = api_request(self.app, "GET", f"/api/jobs/{job_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["events"], [])

        first_poll = api_request(
            self.app, "GET", "/api/events", params={"poll": "true"}
        )
        self.assertEqual(first_poll.status_code, 200)
        self.assertEqual(first_poll.json()["events"][0]["type"], "job_queued")
        last_id = first_poll.json()["last_id"]

        cancelled = api_request(
            self.app, "POST", f"/api/jobs/{job_id}/cancel"
        )
        self.assertEqual(cancelled.status_code, 202)
        self.assertEqual(cancelled.json()["status"], "cancelled")

        second_poll = api_request(
            self.app,
            "GET",
            "/api/events",
            params={"poll": "true", "after_id": last_id},
        )
        events = second_poll.json()["events"]
        self.assertEqual([event["type"] for event in events], ["job_finished"])
        self.assertEqual(events[0]["data"]["status"], "cancelled")

        conflict = api_request(
            self.app, "POST", f"/api/jobs/{job_id}/cancel"
        )
        self.assertEqual(conflict.status_code, 409)

        missing = api_request(self.app, "GET", "/api/jobs/missing")
        self.assertEqual(missing.status_code, 404)

    def test_sse_once_stream_formats_events(self) -> None:
        job = self.api_context.jobs.create("download")
        self.api_context.events.append(
            "job_started", job_id=job.id, data={"type": job.type}
        )

        response = api_request(
            self.app, "GET", "/api/events", params={"once": "true"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response.headers["content-type"].startswith("text/event-stream")
        )
        text = response.text
        self.assertIn("retry: 1000", text)
        self.assertIn("event: job_started", text)
        self.assertIn("data: ", text)
        self.assertIn('"job_id":"' + job.id + '"', text)


if __name__ == "__main__":
    unittest.main()
