"""Offline tests for the durable worker, cancellation, and event APIs."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
import time
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from service.wndownloader_service.config import (
    DATA_DIR_ENV,
    LOG_DIR_ENV,
    TOKEN_ENV,
    ServiceConfig,
)
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.core.engine import JobResult
from service.wndownloader_service.core.events import EventSink, JobEvent
from service.wndownloader_service.core.types import NovelMetadata
from service.wndownloader_service.db import Database
from service.wndownloader_service.main import create_app
from service.wndownloader_service.models import JobRow
from service.wndownloader_service.presentation import (
    store_css,
    store_local_cover,
)
from service.wndownloader_service.repositories import EventRepository
from service.wndownloader_service.worker import (
    JobExecution,
    JobWorker,
    ServiceJobExecutor,
)
from tests.service.api_helpers import (
    TOKEN,
    FakeAdapter,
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


class MetadataRefreshTests(WorkerTestBase):
    def test_metadata_job_updates_fields_and_fetches_source_cover(self) -> None:
        novel = self.context.novels.create(
            source="novelight",
            source_novel_id="42",
            source_url="https://novelight.net/novel/42",
            slug="fixture-novel",
            title="Old Title",
            author="Old Author",
        )
        metadata = replace(
            fixture_metadata(),
            title="Fresh Title",
            author="Fresh Author",
            description="Fresh description.",
            language="fr",
        )
        adapter = FakeAdapter(metadata=metadata)
        fetched: list[str] = []

        def cover_fetcher(url: str) -> tuple[bytes, str] | None:
            fetched.append(url)
            return b"\x89PNG\r\n\x1a\nworker-cover", ".png"

        executor = ServiceJobExecutor(
            self.context,
            adapter_factory=FakeFactory(adapter),
            cover_fetcher=cover_fetcher,
        )
        worker = JobWorker(self.context, executor=executor)
        job = self.context.jobs.create("metadata", novel_id=novel.id)

        self.assertTrue(worker.run_once())

        updated = self.context.novels.require(novel.id)
        self.assertEqual(updated.title, "Fresh Title")
        self.assertEqual(updated.author, "Fresh Author")
        self.assertEqual(updated.description, "Fresh description.")
        self.assertEqual(updated.language, "fr")
        self.assertIn("cover-source.png", updated.cover_source_path or "")
        self.assertEqual(updated.cover_path, updated.cover_source_path)
        self.assertEqual(fetched, [metadata.cover_url])
        finished = self.context.jobs.require(job.id)
        self.assertEqual(finished.status, "succeeded")
        self.assertTrue(finished.result_json and '"cover_saved":true' in finished.result_json)

    def test_metadata_refresh_preserves_a_local_cover_override(self) -> None:
        novel = self.context.novels.create(
            source="novelight",
            source_novel_id="42",
            source_url="https://novelight.net/novel/42",
            slug="fixture-novel",
            title="Fixture Novel",
        )
        local = store_local_cover(
            self.context,
            novel,
            b"\xff\xd8\xfflocal-cover",
            suffix=".jpg",
        )
        self.assertIn("cover-local.jpg", local.cover_path or "")

        executor = ServiceJobExecutor(
            self.context,
            adapter_factory=FakeFactory(FakeAdapter()),
            cover_fetcher=lambda url: (
                b"\x89PNG\r\n\x1a\nsource-cover",
                ".png",
            ),
        )
        worker = JobWorker(self.context, executor=executor)
        self.context.jobs.create("metadata", novel_id=novel.id)

        self.assertTrue(worker.run_once())

        updated = self.context.novels.require(novel.id)
        self.assertIn("cover-source.png", updated.cover_source_path or "")
        self.assertEqual(updated.cover_path, updated.cover_local_path)
        self.assertIn("cover-local.jpg", updated.cover_path or "")


class RebuildPresentationTests(WorkerTestBase):
    def test_rebuild_engine_receives_edited_metadata_cover_and_css(self) -> None:
        novel = self.context.novels.create(
            source="novelight",
            source_novel_id="42",
            source_url="https://novelight.net/novel/42",
            slug="fixture-novel",
            title="Old Title",
            author="Old Author",
        )
        updated = self.context.novels.update(
            novel.id,
            title="Edited Title",
            author="Edited Author",
            epub_filename="Custom Book.epub",
        )
        self.assertIsNotNone(updated)
        assert updated is not None
        with_cover = store_local_cover(
            self.context, updated, b"\xff\xd8\xfflocal", suffix=".jpg"
        )
        store_css(self.context, with_cover, "body { color: red; }")
        recorded: dict[str, Any] = {}

        class RecordingEngine:
            def __init__(self, **kwargs: Any) -> None:
                recorded.update(kwargs)

            def rebuild(
                self, metadata: NovelMetadata, *, build: bool = True
            ) -> JobResult:
                recorded["metadata"] = metadata
                recorded["build"] = build
                return JobResult(
                    mode="rebuild",
                    job_id=str(recorded["job_id"]),
                    metadata=metadata,
                    status="complete",
                )

        executor = ServiceJobExecutor(
            self.context, adapter_factory=FakeFactory(FakeAdapter())
        )
        job = self.context.jobs.create("rebuild", novel_id=novel.id)
        with (
            patch("service.wndownloader_service.worker.Engine", RecordingEngine),
            patch.object(
                ServiceJobExecutor, "_sync_chapters", return_value=None
            ),
            patch.object(ServiceJobExecutor, "_store_epub", return_value=None),
        ):
            execution = executor.run(
                job, sink=lambda event: None, cancel=lambda: False
            )

        self.assertEqual(execution.status, "succeeded")
        self.assertEqual(recorded["epub_filename"], "Custom Book.epub")
        self.assertTrue(str(recorded["cover_path"]).endswith("cover-local.jpg"))
        self.assertTrue(str(recorded["css_file"]).endswith("override.css"))
        metadata = recorded["metadata"]
        self.assertEqual(metadata.title, "Edited Title")
        self.assertEqual(metadata.author, "Edited Author")
        self.assertTrue(recorded["build"])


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

    def test_retry_endpoints_validate_and_route_failed_chapters(self) -> None:
        metadata = fixture_metadata()
        novel = self.api_context.novels.create(
            source=metadata.source,
            source_novel_id=metadata.source_novel_id,
            source_url=metadata.source_url,
            slug=metadata.slug,
            title=metadata.title,
        )
        failed_job = self.api_context.jobs.create(
            "update", novel_id=novel.id, payload={"build": True}
        )
        self.api_context.jobs.finish(
            failed_job.id,
            "partial",
            result={
                "failed_chapters": [
                    {"chapter_id": "2"},
                    {"chapter_id": "9"},
                    {"chapter_id": "2"},
                ]
            },
        )
        last_id = self.api_context.events.latest_id()
        retry = api_request(
            self.app, "POST", f"/api/jobs/{failed_job.id}/retry"
        )
        self.assertEqual(retry.status_code, 202, retry.text)
        retry_body = retry.json()
        self.assertEqual(retry_body["type"], "retry")
        self.assertEqual(retry_body["status"], "queued")
        self.assertEqual(
            retry_body["payload"],
            {"chapter_ids": ["2", "9"], "build": True},
        )
        queued = api_request(
            self.app,
            "GET",
            "/api/events",
            params={"poll": "true", "after_id": last_id},
        ).json()["events"]
        self.assertEqual(queued[0]["type"], "job_queued")
        self.assertEqual(queued[0]["data"]["mode"], "retry_failed")
        self.assertEqual(queued[0]["data"]["retry_of"], failed_job.id)

        conflict = api_request(
            self.app, "POST", f"/api/jobs/{failed_job.id}/retry"
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(
            conflict.json()["details"]["job_id"], retry_body["id"]
        )
        self.api_context.jobs.finish(retry_body["id"], "succeeded", result={})

        explicit = api_request(
            self.app,
            "POST",
            f"/api/novels/{novel.id}/retry",
            json={"chapter_ids": [" 5 ", "5", ""], "build": False},
        )
        self.assertEqual(explicit.status_code, 202, explicit.text)
        self.assertEqual(
            explicit.json()["payload"],
            {"chapter_ids": ["5"], "build": False},
        )
        self.api_context.jobs.finish(explicit.json()["id"], "succeeded", result={})

        fallback = api_request(
            self.app, "POST", f"/api/novels/{novel.id}/retry"
        )
        self.assertEqual(fallback.status_code, 202, fallback.text)
        self.assertEqual(
            fallback.json()["payload"],
            {"chapter_ids": ["2", "9"], "build": True},
        )
        self.api_context.jobs.finish(fallback.json()["id"], "succeeded", result={})

        active = self.api_context.jobs.create(
            "update", novel_id=novel.id, payload={}
        )
        active_retry = api_request(
            self.app, "POST", f"/api/jobs/{active.id}/retry"
        )
        self.assertEqual(active_retry.status_code, 409, active_retry.text)
        self.assertIn("still active", active_retry.json()["message"])
        self.api_context.jobs.finish(active.id, "succeeded", result={})

        unlinked = self.api_context.jobs.create("download")
        self.api_context.jobs.finish(unlinked.id, "failed")
        unlinked_retry = api_request(
            self.app, "POST", f"/api/jobs/{unlinked.id}/retry"
        )
        self.assertEqual(unlinked_retry.status_code, 409, unlinked_retry.text)
        self.assertIn("not linked", unlinked_retry.json()["message"])

        invalid_payloads: tuple[dict[str, Any], ...] = (
            {"chapter_ids": []},
            {"chapter_ids": [""]},
            {"chapter_ids": ["1"], "unknown": True},
        )
        for invalid in invalid_payloads:
            response = api_request(
                self.app,
                "POST",
                f"/api/novels/{novel.id}/retry",
                json=invalid,
            )
            self.assertEqual(response.status_code, 422, invalid)

        empty_novel = self.api_context.novels.create(
            source=metadata.source,
            source_novel_id="empty",
            source_url="https://novelight.net/novel/empty",
            slug="empty-novel",
            title="Empty",
        )
        no_failures = api_request(
            self.app, "POST", f"/api/novels/{empty_novel.id}/retry"
        )
        self.assertEqual(no_failures.status_code, 422, no_failures.text)
        self.assertEqual(no_failures.json()["code"], "validation_error")

        missing = api_request(self.app, "POST", "/api/jobs/missing/retry")
        self.assertEqual(missing.status_code, 404)
        missing_novel = api_request(
            self.app, "POST", "/api/novels/missing/retry"
        )
        self.assertEqual(missing_novel.status_code, 404)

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
