"""Offline tests for database-aware update checks and the daily scheduler."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from service.wndownloader_service.checks import (
    next_check_time,
    parse_utc,
    run_update_check,
)
from service.wndownloader_service.config import (
    DATA_DIR_ENV,
    LOG_DIR_ENV,
    TOKEN_ENV,
    ServiceConfig,
)
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.core.errors import ConflictError, SourceError
from service.wndownloader_service.core.types import ChapterRef
from service.wndownloader_service.models import NovelRow
from service.wndownloader_service.scheduler import JobScheduler
from service.wndownloader_service.sources.fenrirealm import FenrirAdapter
from service.wndownloader_service.worker import JobWorker, ServiceJobExecutor
from tests.service.api_helpers import (
    TOKEN,
    FakeAdapter,
    FakeFactory,
    fixture_chapters,
    fixture_metadata,
)


def make_ref(
    chapter_id: str, ordinal: int, *, title: str | None = None
) -> ChapterRef:
    return ChapterRef(
        source_chapter_id=chapter_id,
        ordinal=ordinal,
        volume=0,
        chapter_number=str(ordinal),
        title=title or f"Chapter {ordinal}",
        source_url=f"https://novelight.net/chapter/{chapter_id}",
    )


class FailingAdapter(FakeAdapter):
    """Fake adapter whose index fetch fails like a transient source error."""

    def fetch_index(
        self, url: str, metadata: Any
    ) -> list[ChapterRef]:
        raise SourceError(
            "the source index is unavailable.",
            details={"url": url},
        )


class CheckTestBase(unittest.TestCase):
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

    def create_novel(
        self,
        *,
        source: str = "novelight",
        source_novel_id: str | None = None,
        auto_update: bool = True,
        auto_apply_updates: bool = False,
        check_interval_minutes: int = 1440,
        next_check_at: str | None = None,
    ) -> NovelRow:
        metadata = fixture_metadata()
        return self.context.novels.create(
            source=source,
            source_novel_id=source_novel_id or metadata.source_novel_id,
            source_url=metadata.source_url,
            slug=metadata.slug,
            title=metadata.title,
            author=metadata.author,
            description=metadata.description,
            language=metadata.language,
            cover_url=metadata.cover_url,
            auto_update=auto_update,
            auto_apply_updates=auto_apply_updates,
            check_interval_minutes=check_interval_minutes,
            next_check_at=next_check_at,
            metadata=metadata.metadata,
        )

    def seed(self, novel: NovelRow, count: int = 3) -> None:
        self.context.chapters.sync_index(novel.id, fixture_chapters(count))

    def queue_check(self, novel: NovelRow) -> str:
        return self.context.jobs.enqueue("check", novel_id=novel.id).id

    def run_check_job(
        self, factory: Any, *, novel: NovelRow
    ) -> tuple[Any, Any]:
        job_id = self.queue_check(novel)
        worker = JobWorker(
            self.context,
            executor=ServiceJobExecutor(
                self.context, adapter_factory=factory
            ),
            poll_interval=0.01,
        )
        self.assertTrue(worker.run_once())
        return self.context.jobs.require(job_id), worker

    def stored_result(self, novel: NovelRow) -> dict[str, Any]:
        stored = self.context.novels.require(novel.id)
        return json.loads(stored.last_update_result_json or "{}")

    def assert_next_check_window(
        self, novel: NovelRow, *, hours: float = 24.0
    ) -> None:
        stored = self.context.novels.require(novel.id)
        assert stored.last_checked_at is not None
        assert stored.next_check_at is not None
        delta = parse_utc(stored.next_check_at) - parse_utc(
            stored.last_checked_at
        )
        self.assertGreaterEqual(delta, timedelta(hours=hours - 1))
        self.assertLessEqual(delta, timedelta(hours=hours + 1))


class UpdateCheckTests(CheckTestBase):
    def test_no_change_check_reports_up_to_date_without_chapter_fetches(
        self,
    ) -> None:
        novel = self.create_novel()
        self.seed(novel, 3)
        adapter = FakeAdapter()
        factory = FakeFactory(adapter)

        job, _ = self.run_check_job(factory, novel=novel)

        self.assertEqual(job.status, "succeeded", job.error_json)
        self.assertEqual(adapter.metadata_calls, 1)
        self.assertEqual(adapter.index_calls, 1)
        self.assertEqual(adapter.chapter_calls, 0)
        self.assertEqual(adapter.close_calls, 1)
        stored = self.context.novels.require(novel.id)
        self.assertEqual(stored.status, "up_to_date")
        self.assert_next_check_window(novel)
        result = self.stored_result(novel)
        self.assertTrue(result["up_to_date"])
        self.assertEqual(result["new"], [])
        self.assertEqual(result["removed"], [])
        self.assertEqual(result["reordered"], [])
        self.assertEqual(result["counts"]["unchanged"], 3)
        self.assertFalse(job.result_json is None)
        self.assertEqual(
            [event.message for event in self.context.jobs.events(job.id)],
            ["job_started", "index_resolved", "job_completed"],
        )

    def test_addition_reports_only_new_ids(self) -> None:
        novel = self.create_novel()
        self.seed(novel, 2)
        adapter = FakeAdapter(chapters=fixture_chapters(4))

        job, _ = self.run_check_job(FakeFactory(adapter), novel=novel)

        self.assertEqual(job.status, "succeeded")
        self.assertEqual(adapter.chapter_calls, 0)
        result = self.stored_result(novel)
        self.assertEqual(
            [entry["chapter_id"] for entry in result["new"]], ["3", "4"]
        )
        self.assertEqual(result["removed"], [])
        self.assertEqual(result["reordered"], [])
        self.assertEqual(result["counts"]["new"], 2)
        self.assertEqual(
            self.context.novels.require(novel.id).status,
            "updates_available",
        )
        self.assertEqual(
            [row.source_chapter_id for row in self.context.chapters.all_for_novel(novel.id)],
            ["1", "2", "3", "4"],
        )

    def test_reorder_is_reported_by_stable_id(self) -> None:
        novel = self.create_novel()
        self.seed(novel, 3)
        adapter = FakeAdapter(
            chapters=[
                make_ref("3", 1),
                make_ref("1", 2),
                make_ref("2", 3),
            ]
        )

        _, _ = self.run_check_job(FakeFactory(adapter), novel=novel)

        self.assertEqual(adapter.chapter_calls, 0)
        result = self.stored_result(novel)
        self.assertEqual(set(result["counts"]) >= {"reordered"}, True)
        self.assertEqual(
            {entry["chapter_id"] for entry in result["reordered"]},
            {"1", "2", "3"},
        )
        self.assertEqual(result["new"], [])
        self.assertEqual(result["removed"], [])
        self.assertEqual(
            [row.source_chapter_id for row in self.context.chapters.all_for_novel(novel.id)],
            ["3", "1", "2"],
        )

    def test_removal_is_counted_once_and_reactivation_is_not_new(self) -> None:
        novel = self.create_novel()
        self.seed(novel, 3)
        adapter = FakeAdapter(chapters=fixture_chapters(2))
        factory = FakeFactory(adapter)

        _, _ = self.run_check_job(factory, novel=novel)
        removed = self.stored_result(novel)
        self.assertEqual(
            [entry["chapter_id"] for entry in removed["removed"]], ["3"]
        )
        row = self.context.chapters.get_by_source_id(novel.id, "3")
        assert row is not None
        self.assertEqual(row.state, "removed")

        second_job_id = self.queue_check(novel)
        worker = JobWorker(
            self.context,
            executor=ServiceJobExecutor(
                self.context, adapter_factory=factory
            ),
            poll_interval=0.01,
        )
        self.assertTrue(worker.run_once())
        second = self.stored_result(novel)
        self.assertTrue(second["up_to_date"])
        self.assertEqual(second["removed"], [])
        self.assertEqual(
            self.context.jobs.require(second_job_id).status, "succeeded"
        )

        adapter.chapters = fixture_chapters(3)
        third_job_id = self.queue_check(novel)
        self.assertTrue(worker.run_once())
        third = self.stored_result(novel)
        self.assertEqual(third["reactivated"], ["3"])
        self.assertEqual(third["new"], [])
        self.assertEqual(
            self.context.jobs.require(third_job_id).status, "succeeded"
        )
        row = self.context.chapters.get_by_source_id(novel.id, "3")
        assert row is not None
        self.assertEqual(row.state, "pending")

    def test_check_survives_a_corrupt_or_missing_manifest(self) -> None:
        novel = self.create_novel()
        self.seed(novel, 3)
        novel_dir = self.context.files.ensure_novel_dir(novel.id)
        manifest = novel_dir / "manifest.json"
        manifest.write_text("{not json", encoding="utf-8")

        adapter = FakeAdapter()
        job, _ = self.run_check_job(FakeFactory(adapter), novel=novel)

        self.assertEqual(job.status, "succeeded", job.error_json)
        self.assertEqual(adapter.chapter_calls, 0)
        self.assertTrue(self.stored_result(novel)["up_to_date"])
        manifest.unlink()
        self.queue_check(novel)
        worker = JobWorker(
            self.context,
            executor=ServiceJobExecutor(
                self.context, adapter_factory=FakeFactory(adapter)
            ),
            poll_interval=0.01,
        )
        self.assertTrue(worker.run_once())

    def test_check_failure_records_check_failed_and_a_retry_time(self) -> None:
        novel = self.create_novel()
        self.seed(novel, 2)
        adapter = FailingAdapter()

        job, _ = self.run_check_job(FakeFactory(adapter), novel=novel)

        self.assertEqual(job.status, "failed")
        self.assertEqual(adapter.chapter_calls, 0)
        stored = self.context.novels.require(novel.id)
        self.assertEqual(stored.status, "check_failed")
        self.assertIsNotNone(stored.next_check_at)
        self.assert_next_check_window(novel)
        result = self.stored_result(novel)
        self.assertEqual(result["status"], "check_failed")
        self.assertEqual(result["error"]["code"], "source_error")
        self.assertEqual(
            [event.message for event in self.context.jobs.events(job.id)],
            ["job_started", "job_failed"],
        )

        scheduler = JobScheduler(
            self.context,
            uniform=lambda low, high: 0.0,
            adapter_factory=FakeFactory(),
        )
        self.assertEqual(
            scheduler.run_once("2000-01-01T00:00:00Z"), []
        )
        retry_at = stored.next_check_at or ""
        retry = scheduler.run_once(retry_at)
        self.assertEqual([entry.novel_id for entry in retry], [novel.id])
        self.assertEqual(retry[0].type, "check")

    def test_fenrir_check_is_rejected_as_unsupported(self) -> None:
        novel = self.create_novel(source="fenrirealm")

        job, _ = self.run_check_job(lambda source: FenrirAdapter(), novel=novel)

        self.assertEqual(job.status, "failed")
        error = json.loads(job.error_json or "{}")
        self.assertEqual(error["code"], "unsupported_capability")
        self.assertEqual(
            self.context.novels.require(novel.id).status, "check_failed"
        )

    def test_auto_apply_enqueues_an_update_only_when_new_chapters_exist(
        self,
    ) -> None:
        novel = self.create_novel(auto_apply_updates=True)
        self.seed(novel, 2)
        adapter = FakeAdapter(chapters=fixture_chapters(3))

        job, _ = self.run_check_job(FakeFactory(adapter), novel=novel)

        result = json.loads(job.result_json or "{}")
        self.assertTrue(result["auto_apply_queued"])
        rows, _ = self.context.jobs.list_jobs()
        self.assertIn(
            ("update", "queued"),
            {(row.type, row.status) for row in rows},
        )

    def test_auto_apply_disabled_does_not_enqueue_an_update(self) -> None:
        novel = self.create_novel(auto_apply_updates=False)
        self.seed(novel, 2)
        adapter = FakeAdapter(chapters=fixture_chapters(3))

        job, _ = self.run_check_job(FakeFactory(adapter), novel=novel)

        result = json.loads(job.result_json or "{}")
        self.assertFalse(result["auto_apply_queued"])
        rows, _ = self.context.jobs.list_jobs()
        self.assertNotIn("update", {row.type for row in rows})

    def test_scheduler_enqueues_due_novels_once_and_respects_auto_update(
        self,
    ) -> None:
        due = self.create_novel(next_check_at="2027-01-22T00:00:00Z")
        future = self.create_novel(
            source_novel_id="43", next_check_at="2027-02-01T00:00:00Z"
        )
        disabled = self.create_novel(
            source_novel_id="44",
            auto_update=False,
            next_check_at="2027-01-01T00:00:00Z",
        )
        scheduler = JobScheduler(
            self.context,
            tick_interval=0.01,
            uniform=lambda low, high: 0.0,
            adapter_factory=FakeFactory(),
        )

        first = scheduler.run_once("2027-01-23T12:00:00Z")

        self.assertEqual([job.novel_id for job in first], [due.id])
        self.assertEqual(first[0].type, "check")
        self.assertEqual(
            self.context.novels.require(due.id).next_check_at,
            "2027-01-24T12:00:00Z",
        )
        self.assertEqual(
            self.context.novels.require(future.id).next_check_at,
            "2027-02-01T00:00:00Z",
        )
        self.assertEqual(
            self.context.novels.require(disabled.id).next_check_at,
            "2027-01-01T00:00:00Z",
        )

        # Even if the due time is forced backwards, the active queued job
        # prevents a second check for the same novel.
        self.context.novels.update(
            due.id, next_check_at="2027-01-01T00:00:00Z"
        )
        self.assertEqual(
            scheduler.run_once("2027-01-23T12:00:00Z"), []
        )

    def test_scheduler_skips_sources_without_diff_support(self) -> None:
        novel = self.create_novel(
            source="fenrirealm", next_check_at="2027-01-01T00:00:00Z"
        )
        scheduler = JobScheduler(
            self.context,
            uniform=lambda low, high: 0.0,
            adapter_factory=lambda source: FenrirAdapter(),
        )

        enqueued = scheduler.run_once("2027-01-23T12:00:00Z")

        self.assertEqual(enqueued, [])
        rows, total = self.context.jobs.list_jobs()
        self.assertEqual(rows, [])
        self.assertEqual(total, 0)
        self.assertEqual(
            self.context.novels.require(novel.id).next_check_at,
            "2027-01-24T12:00:00Z",
        )

    def test_enqueue_rejects_a_second_active_job_for_one_novel(self) -> None:
        novel = self.create_novel()
        first = self.context.jobs.enqueue("check", novel_id=novel.id)

        with self.assertRaises(ConflictError):
            self.context.jobs.enqueue("update", novel_id=novel.id)

        self.assertEqual(first.status, "queued")

    def test_scheduler_tick_enqueues_and_wakes_the_worker(self) -> None:
        novel = self.create_novel(next_check_at="2027-01-01T00:00:00Z")
        worker = JobWorker(self.context)
        with patch.object(worker, "wake", wraps=worker.wake) as wake:
            scheduled = JobScheduler(
                self.context,
                worker,
                tick_interval=0.01,
                uniform=lambda low, high: 0.0,
                adapter_factory=FakeFactory(),
            )
            jobs = scheduled.run_once("2027-01-23T12:00:00Z")
            self.assertEqual([job.novel_id for job in jobs], [novel.id])
            wake.assert_called_once()

    def test_next_check_time_bounds_default_jitter(self) -> None:
        now = datetime(2027, 1, 23, 12, 0, 0)

        lowest = next_check_time(1440, now=now, uniform=lambda low, high: low)
        highest = next_check_time(1440, now=now, uniform=lambda low, high: high)
        exact = next_check_time(1440, now=now, uniform=lambda low, high: 0.0)

        self.assertEqual(exact, "2027-01-24T12:00:00Z")
        self.assertEqual(lowest, "2027-01-24T11:00:00Z")
        self.assertEqual(highest, "2027-01-24T13:00:00Z")

    def test_run_update_check_directly_does_not_fetch_pages(self) -> None:
        novel = self.create_novel()
        self.seed(novel, 3)
        adapter = FakeAdapter()

        outcome = run_update_check(
            self.context,
            novel,
            adapter_factory=FakeFactory(adapter),
        )

        self.assertTrue(outcome.up_to_date)
        self.assertEqual(adapter.chapter_calls, 0)
        self.assertEqual(outcome.unchanged, ("1", "2", "3"))


class SchedulerThreadTests(CheckTestBase):
    def test_scheduler_start_stop_is_idempotent(self) -> None:
        scheduler = JobScheduler(self.context, tick_interval=0.01)
        scheduler.start()
        self.addCleanup(scheduler.stop)
        self.assertTrue(scheduler.running)
        scheduler.start()
        scheduler.stop()
        self.assertFalse(scheduler.running)


if __name__ == "__main__":
    unittest.main()
