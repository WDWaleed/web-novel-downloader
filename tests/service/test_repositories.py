"""Offline tests for repositories, queue persistence, and the file store."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from manifest import STATE_COMPLETE, ChapterRecord, NovelManifest
from service.wndownloader_service.core.errors import (
    ConflictError,
    FilesystemError,
    NotFoundError,
)
from service.wndownloader_service.core.types import ChapterRef
from service.wndownloader_service.db import Database, transaction, utc_now
from service.wndownloader_service.file_store import FileStore
from service.wndownloader_service.models import ChapterRow, JobRow, NovelRow
from service.wndownloader_service.repositories import (
    ChapterRepository,
    JobRepository,
    NovelRepository,
    SettingsRepository,
)


def make_ref(
    chapter_id: str,
    ordinal: int,
    *,
    volume: int = 0,
    title: str | None = None,
) -> ChapterRef:
    return ChapterRef(
        source_chapter_id=chapter_id,
        ordinal=ordinal,
        volume=volume,
        chapter_number=str(ordinal),
        title=title or f"Chapter {ordinal}",
        source_url=f"https://example.test/chapter/{chapter_id}",
    )


class RepositoryTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.database = Database(self.temp_dir / "library.db")
        self.database.initialize()
        self.novels = NovelRepository(self.database)
        self.chapters = ChapterRepository(self.database)
        self.jobs = JobRepository(self.database)
        self.settings = SettingsRepository(self.database)
        self.files = FileStore(self.temp_dir / "library")

    def create_novel(
        self,
        *,
        source: str = "novelight",
        source_novel_id: str = "1",
        title: str = "Novel One",
        slug: str | None = None,
        **kwargs: Any,
    ) -> NovelRow:
        return self.novels.create(
            source=source,
            source_novel_id=source_novel_id,
            source_url=f"https://example.test/{source_novel_id}",
            slug=slug or f"novel-{source_novel_id}",
            title=title,
            **kwargs,
        )

    def chapter_row(self, novel_id: str, chapter_id: str) -> ChapterRow:
        row = self.chapters.get_by_source_id(novel_id, chapter_id)
        assert row is not None
        return row

    def active_job(self, novel_id: str) -> JobRow:
        row = self.jobs.active_for_novel(novel_id)
        assert row is not None
        return row


class NovelRepositoryTests(RepositoryTestBase):
    def test_create_get_and_duplicate_source_identity(self) -> None:
        novel = self.create_novel()

        self.assertEqual(self.novels.get(novel.id), novel)
        self.assertEqual(
            self.novels.get_by_source("novelight", "1"), novel
        )
        with self.assertRaises(ConflictError):
            self.create_novel()
        other_source = self.create_novel(source="royalroad", source_novel_id="1")
        self.assertNotEqual(other_source.id, novel.id)

    def test_list_filters_sorts_pages_and_counts(self) -> None:
        alpha = self.create_novel(
            source_novel_id="a", title="Alpha", slug="alpha"
        )
        beta = self.create_novel(
            source_novel_id="b", title="Beta", slug="beta"
        )
        self.create_novel(source_novel_id="c", title="Gamma", slug="gamma")
        # Update Beta before Alpha so the default updated_at DESC order is
        # deterministic even if the two writes cross a one-second boundary.
        self.novels.update(beta.id, status="updates_available")
        self.novels.update(alpha.id, status="up_to_date")

        items, total = self.novels.list_library(query="a", limit=10)
        self.assertEqual(total, 3)  # Alpha, Beta and Gamma all contain "a"
        self.assertEqual(
            [item.title for item in items], ["Alpha", "Beta", "Gamma"]
        )

        filtered, filtered_total = self.novels.list_library(
            status="updates_available"
        )
        self.assertEqual(filtered_total, 1)
        self.assertEqual(filtered[0].id, beta.id)

        first_page, page_total = self.novels.list_library(
            sort="title", limit=2, offset=0
        )
        second_page, _ = self.novels.list_library(sort="title", limit=2, offset=2)
        self.assertEqual(page_total, 3)
        self.assertEqual([item.title for item in first_page], ["Alpha", "Beta"])
        self.assertEqual([item.title for item in second_page], ["Gamma"])

        counts = self.novels.counts_by_status()
        self.assertEqual(counts["up_to_date"], 1)
        self.assertEqual(counts["updates_available"], 1)
        self.assertEqual(counts["unknown"], 1)

    def test_list_by_source_and_source_counts(self) -> None:
        self.create_novel(source_novel_id="n1", title="Novelight One")
        royal = self.create_novel(
            source="royalroad",
            source_novel_id="r1",
            title="Royal One",
            slug="royal-one",
        )

        items, total = self.novels.list_library(source="royalroad")
        self.assertEqual(total, 1)
        self.assertEqual(items[0].id, royal.id)

        no_match, no_match_total = self.novels.list_library(source="fenrirealm")
        self.assertEqual(no_match_total, 0)
        self.assertEqual(no_match, [])

        counts = self.novels.counts_by_source()
        self.assertEqual(counts["novelight"], 1)
        self.assertEqual(counts["royalroad"], 1)
        self.assertEqual(counts["fenrirealm"], 0)

    def test_update_allowlist_and_delete(self) -> None:
        novel = self.create_novel()

        updated = self.novels.update(
            novel.id,
            title="Renamed",
            auto_apply_updates=True,
            last_update_result_json={"new": 2},
        )

        assert updated is not None
        self.assertEqual(updated.title, "Renamed")
        self.assertTrue(updated.auto_apply_updates)
        self.assertEqual(
            json.loads(updated.last_update_result_json or "{}"), {"new": 2}
        )
        with self.assertRaises(ValueError):
            self.novels.update(novel.id, metadata_json="{}", unknown="x")

        self.assertTrue(self.novels.delete(novel.id))
        self.assertIsNone(self.novels.get(novel.id))
        self.assertFalse(self.novels.delete(novel.id))

    def test_next_due_orders_never_checked_first(self) -> None:
        never = self.create_novel(source_novel_id="never")
        due = self.create_novel(source_novel_id="due")
        later = self.create_novel(source_novel_id="later")
        disabled = self.create_novel(source_novel_id="disabled")
        self.novels.update(due.id, next_check_at="2027-01-22T12:00:00Z")
        self.novels.update(later.id, next_check_at="2027-01-24T12:00:00Z")
        self.novels.update(disabled.id, auto_update=False)

        rows = self.novels.next_due("2027-01-23T00:00:00Z")

        self.assertEqual([row.id for row in rows], [never.id, due.id])

    def test_record_check_and_set_epub(self) -> None:
        novel = self.create_novel()

        checked = self.novels.record_check(
            novel.id,
            status="updates_available",
            checked_at="2027-01-23T12:00:00Z",
            next_check_at="2027-01-24T12:00:00Z",
            result={"new": 1},
        )
        assert checked is not None
        self.assertEqual(checked.status, "updates_available")
        self.assertEqual(checked.last_checked_at, "2027-01-23T12:00:00Z")
        self.assertEqual(
            json.loads(checked.last_update_result_json or "{}"), {"new": 1}
        )

        epub = self.novels.set_epub(
            novel.id,
            "novels/1/novel.epub",
            size_bytes=12_345,
            chapter_count=42,
        )
        assert epub is not None
        self.assertEqual(epub.epub_path, "novels/1/novel.epub")
        self.assertEqual(epub.epub_size_bytes, 12_345)
        self.assertEqual(epub.epub_chapter_count, 42)
        self.assertIsNotNone(epub.epub_updated_at)

        cleared = self.novels.set_epub(novel.id, None)
        assert cleared is not None
        self.assertIsNone(cleared.epub_path)
        self.assertIsNone(cleared.epub_size_bytes)
        self.assertIsNone(cleared.epub_chapter_count)
        self.assertIsNone(cleared.epub_updated_at)


class ChapterRepositoryTests(RepositoryTestBase):
    def test_sync_index_adds_reorders_removes_and_reactivates(self) -> None:
        novel = self.create_novel()

        first = self.chapters.sync_index(
            novel.id, [make_ref("1", 1), make_ref("2", 2), make_ref("3", 3)]
        )
        self.assertEqual(first.added, ("1", "2", "3"))
        self.assertEqual(
            [row.source_chapter_id for row in self.chapters.all_for_novel(novel.id)],
            ["1", "2", "3"],
        )

        reordered = self.chapters.sync_index(
            novel.id,
            [make_ref("3", 1), make_ref("1", 2, title="Renamed"), make_ref("2", 3)],
        )
        self.assertEqual(set(reordered.reordered), {"1", "2", "3"})
        rows = self.chapters.all_for_novel(novel.id)
        self.assertEqual(
            [row.source_chapter_id for row in rows], ["3", "1", "2"]
        )
        self.assertEqual(rows[1].title, "Renamed")

        removed = self.chapters.sync_index(
            novel.id, [make_ref("1", 1), make_ref("2", 2)]
        )
        self.assertEqual(removed.removed, ("3",))
        self.assertEqual(
            self.chapter_row(novel.id, "3").state, "removed"
        )

        reactivated = self.chapters.sync_index(
            novel.id,
            [make_ref("1", 1), make_ref("2", 2), make_ref("3", 3)],
        )
        self.assertEqual(reactivated.reactivated, ("3",))
        self.assertEqual(
            self.chapter_row(novel.id, "3").state, "pending"
        )

    def test_duplicate_source_chapter_updates_one_row(self) -> None:
        novel = self.create_novel()

        self.chapters.sync_index(novel.id, [make_ref("1", 1)])
        self.chapters.sync_index(novel.id, [make_ref("1", 1, title="New title")])

        rows = self.chapters.all_for_novel(novel.id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].title, "New title")

    def test_mark_downloaded_and_project_a_manifest(self) -> None:
        novel = self.create_novel()
        self.chapters.sync_index(novel.id, [make_ref("1", 1), make_ref("2", 2)])
        relative = f"novels/{novel.id}/chapters/chapter_0001.html"

        row = self.chapters.mark_downloaded(
            novel.id,
            "1",
            file_path=relative,
            content_hash="abc",
            byte_size=12,
        )
        assert row is not None
        self.assertEqual(row.state, "complete")
        self.assertEqual(row.file_path, relative)

        manifest = self.chapters.manifest_for(novel)
        self.assertEqual(manifest.source, "novelight")
        self.assertEqual(
            manifest.chapters["1"].file_path, "chapters/chapter_0001.html"
        )
        self.assertEqual(manifest.chapters["1"].state, STATE_COMPLETE)
        self.assertEqual(manifest.chapters["1"].content_hash, "abc")

    def test_sync_from_manifest_preserves_downloaded_at_and_marks_removed(self) -> None:
        novel = self.create_novel()
        self.chapters.sync_index(novel.id, [make_ref("1", 1), make_ref("2", 2)])
        self.chapters.mark_downloaded(
            novel.id,
            "1",
            file_path=f"novels/{novel.id}/chapters/chapter_0001.html",
            content_hash="abc",
            byte_size=12,
            downloaded_at="2027-01-22T12:00:00Z",
        )
        first = self.chapters.get_by_source_id(novel.id, "1")
        assert first is not None

        manifest = NovelManifest(
            source=novel.source,
            source_novel_id=novel.source_novel_id,
            source_url=novel.source_url,
            title=novel.title,
            author=novel.author,
        )
        manifest.chapters["1"] = ChapterRecord(
            chapter_id="1",
            ordinal=1,
            volume=0,
            chapter_number="1",
            title="Chapter 1 updated",
            source_url="https://example.test/chapter/1",
            file_path="chapters/chapter_0001.html",
            state=STATE_COMPLETE,
            content_hash="abc",
            byte_size=12,
            updated_at="2027-01-23T12:00:00Z",
        )

        result = self.chapters.sync_from_manifest(
            novel, manifest, mark_removed=True
        )

        self.assertEqual(result.removed, ("2",))
        kept = self.chapters.get_by_source_id(novel.id, "1")
        assert kept is not None
        self.assertEqual(kept.downloaded_at, "2027-01-22T12:00:00Z")
        self.assertEqual(kept.title, "Chapter 1 updated")
        self.assertEqual(
            self.chapter_row(novel.id, "2").state, "removed"
        )

    def test_list_filters_and_multi_novel_counts(self) -> None:
        first = self.create_novel(source_novel_id="1")
        second = self.create_novel(source_novel_id="2")
        self.chapters.sync_index(first.id, [make_ref("1", 1), make_ref("2", 2)])
        self.chapters.sync_index(second.id, [make_ref("3", 1)])
        self.chapters.mark_downloaded(
            first.id,
            "1",
            file_path=f"novels/{first.id}/chapters/chapter_0001.html",
            content_hash="abc",
            byte_size=12,
        )
        self.chapters.mark_failed(first.id, "2", "boom")

        rows, total = self.chapters.list_chapters(
            first.id, states=["complete"], limit=10
        )
        self.assertEqual(total, 1)
        self.assertEqual(rows[0].source_chapter_id, "1")
        self.assertEqual(
            self.chapters.counts(first.id)["failed"], 1
        )
        counts = self.chapters.counts_for_novels([first.id, second.id])
        self.assertEqual(counts[first.id]["complete"], 1)
        self.assertEqual(counts[second.id]["pending"], 1)

    def test_missing_and_removed_helpers(self) -> None:
        novel = self.create_novel()
        self.chapters.sync_index(novel.id, [make_ref("1", 1)])

        missing = self.chapters.mark_missing(novel.id, "1", "file gone")
        assert missing is not None
        self.assertEqual(missing.state, "missing")
        self.assertEqual(missing.error, "file gone")

        removed = self.chapters.mark_removed(novel.id, "1")
        assert removed is not None
        self.assertEqual(removed.state, "removed")

    def test_repository_delete_cascades_chapters(self) -> None:
        novel = self.create_novel()
        self.chapters.sync_index(novel.id, [make_ref("1", 1)])

        self.assertTrue(self.novels.delete(novel.id))

        self.assertEqual(self.chapters.all_for_novel(novel.id), [])


class JobRepositoryTests(RepositoryTestBase):
    def test_create_claim_fifo_priority_and_listing(self) -> None:
        novel = self.create_novel()
        first = self.jobs.create("download", novel_id=novel.id)
        low = self.jobs.create("check", novel_id=novel.id)
        high = self.jobs.create("rebuild", novel_id=novel.id, priority=1)

        claimed = self.jobs.claim_next()
        assert claimed is not None
        self.assertEqual(claimed.id, high.id)
        self.jobs.finish(high.id, "succeeded")

        claimed = self.jobs.claim_next()
        assert claimed is not None
        self.assertEqual(claimed.id, first.id)
        self.jobs.finish(first.id, "succeeded")

        claimed = self.jobs.claim_next()
        assert claimed is not None
        self.assertEqual(claimed.id, low.id)
        self.jobs.finish(low.id, "succeeded")
        self.assertIsNone(self.jobs.claim_next())

        rows, total = self.jobs.list_jobs(novel_id=novel.id, limit=10)
        self.assertEqual(total, 3)
        self.assertEqual(len(rows), 3)
        succeeded, succeeded_total = self.jobs.list_jobs(status="succeeded")
        self.assertEqual(succeeded_total, 3)
        self.assertEqual(len(succeeded), 3)

    def test_recovery_fails_running_and_keeps_queued(self) -> None:
        novel = self.create_novel()
        running = self.jobs.create("download", novel_id=novel.id)
        queued = self.jobs.create("check")
        claimed = self.jobs.claim_next()
        assert claimed is not None
        self.assertEqual(claimed.id, running.id)

        interrupted = self.jobs.recover_running_jobs(
            log_path="C:\\logs\\service.log"
        )

        self.assertEqual(len(interrupted), 1)
        failed = self.jobs.require(running.id)
        self.assertEqual(failed.status, "failed")
        self.assertIn("restart", failed.message or "")
        error = json.loads(failed.error_json or "{}")
        self.assertEqual(error["code"], "job_interrupted")
        self.assertEqual(error["retryable"], True)
        diagnostics = error["details"]["diagnostics"]
        self.assertEqual(diagnostics["job_id"], running.id)
        self.assertEqual(diagnostics["source"], "novelight")
        self.assertEqual(diagnostics["url"], novel.source_url)
        self.assertEqual(diagnostics["code"], "job_interrupted")
        self.assertEqual(diagnostics["log_path"], "C:\\logs\\service.log")
        self.assertEqual(self.jobs.require(queued.id).status, "queued")
        next_job = self.jobs.claim_next()
        assert next_job is not None
        self.assertEqual(next_job.id, queued.id)

    def test_failed_chapters_are_persisted_without_downgrading_complete(
        self,
    ) -> None:
        novel = self.create_novel()
        self.chapters.sync_index(novel.id, [make_ref("1", 1)])
        completed = self.chapters.mark_downloaded(
            novel.id,
            "1",
            file_path="novels/1/chapters/1.html",
            content_hash="hash-1",
            byte_size=10,
        )
        assert completed is not None
        recorded = self.chapters.record_failed_chapters(
            novel.id,
            [
                {
                    "chapter_id": "2",
                    "ordinal": 2,
                    "title": "Chapter Two",
                    "error": {
                        "code": "source_error",
                        "message": "chapter failed",
                    },
                },
                {
                    "chapter_id": "99",
                    "ordinal": 99,
                    "title": "Challenge",
                    "error": {
                        "code": "challenge_required",
                        "message": "verification required",
                    },
                },
                {
                    "chapter_id": "1",
                    "ordinal": 1,
                    "error": {"message": "should not overwrite complete"},
                },
            ],
        )

        self.assertEqual(recorded, ["2", "99", "1"])
        failed = self.chapters.get_by_source_id(novel.id, "2")
        assert failed is not None
        self.assertEqual(failed.state, "failed")
        self.assertEqual(failed.error, "chapter failed")
        self.assertEqual(failed.ordinal, 2)
        self.assertEqual(failed.title, "Chapter Two")
        completed = self.chapters.get_by_source_id(novel.id, "1")
        assert completed is not None
        self.assertEqual(completed.state, "complete")
        self.assertIsNone(completed.error)
        challenge = self.chapters.get_by_source_id(novel.id, "99")
        assert challenge is not None
        self.assertEqual(challenge.state, "failed")
        self.assertEqual(challenge.error, "verification required")

    def test_cancel_queued_and_running(self) -> None:
        queued = self.jobs.create("check")
        cancelled = self.jobs.request_cancel(queued.id)
        self.assertEqual(cancelled.status, "cancelled")

        running = self.jobs.create("download")
        claimed = self.jobs.claim_next()
        assert claimed is not None
        self.assertFalse(self.jobs.is_cancel_requested(running.id))
        self.jobs.request_cancel(running.id)
        self.assertTrue(self.jobs.is_cancel_requested(running.id))

        self.jobs.finish(running.id, "cancelled")
        with self.assertRaises(ConflictError):
            self.jobs.request_cancel(running.id)

    def test_progress_finish_and_event_replay(self) -> None:
        novel = self.create_novel()
        job = self.jobs.create("download", novel_id=novel.id)
        claimed = self.jobs.claim_next()
        assert claimed is not None

        self.jobs.update_progress(
            job.id, completed=3, total=10, message="chapter 3"
        )
        first = self.jobs.append_event(
            job.id, level="info", message="chapter_saved", data={"ordinal": 3}
        )
        second = self.jobs.append_event(
            job.id, level="info", message="job_progress", data={"completed": 3}
        )
        finished = self.jobs.finish(
            job.id, "succeeded", result={"saved": 3}
        )

        self.assertEqual(finished.progress, 100.0)
        self.assertEqual(finished.completed, 3)
        self.assertEqual(finished.total, 10)
        self.assertEqual(json.loads(finished.result_json or "{}"), {"saved": 3})
        replay = self.jobs.events(job.id, after_id=first)
        self.assertEqual([event.id for event in replay], [second])
        self.assertEqual(
            json.loads(replay[0].data_json), {"completed": 3}
        )
        self.assertEqual(self.jobs.active_for_novel(novel.id), None)

    def test_active_job_for_novel(self) -> None:
        novel = self.create_novel()
        job = self.jobs.create("download", novel_id=novel.id)

        self.assertEqual(self.active_job(novel.id).id, job.id)
        self.jobs.finish(job.id, "failed", error={"code": "internal_error"})
        self.assertIsNone(self.jobs.active_for_novel(novel.id))

    def test_require_missing_job_raises(self) -> None:
        with self.assertRaises(NotFoundError):
            self.jobs.require("missing")


class SettingsRepositoryTests(RepositoryTestBase):
    def test_settings_round_trip_json_values(self) -> None:
        self.settings.set("scheduler_enabled", True)
        self.settings.set_many(
            {"library_sort": "title", "nested": {"limit": 50}}
        )

        self.assertIs(self.settings.get("scheduler_enabled"), True)
        self.assertEqual(self.settings.get("library_sort"), "title")
        self.assertEqual(
            self.settings.get("nested"), {"limit": 50}
        )
        self.assertEqual(
            self.settings.get_all(),
            {
                "library_sort": "title",
                "nested": {"limit": 50},
                "scheduler_enabled": True,
            },
        )
        self.assertIsNone(self.settings.get("missing"))
        self.assertEqual(self.settings.get("missing", "fallback"), "fallback")
        self.assertTrue(self.settings.delete("library_sort"))
        self.assertFalse(self.settings.delete("library_sort"))


class FileStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.root = self.temp_dir / "library"
        self.files = FileStore(self.root)

    def test_atomic_writes_cover_every_library_file_kind(self) -> None:
        novel_id = "0f6b5e7e-1111-4222-8333-444455556666"
        self.files.ensure_library()
        text = self.files.atomic_write_text(
            f"novels/{novel_id}/notes.txt", "hello"
        )
        chapter = self.files.write_chapter(
            novel_id, 1, "chapter/1", "<p>Body</p>"
        )
        epub = self.files.write_epub(novel_id, "Novel One.epub", b"EPUB")
        cover = self.files.write_cover(novel_id, b"JPEG")

        self.assertEqual(text.read_text(encoding="utf-8"), "hello")
        self.assertEqual(chapter.read_text(encoding="utf-8"), "<p>Body</p>")
        self.assertEqual(epub.read_bytes(), b"EPUB")
        self.assertEqual(cover.read_bytes(), b"JPEG")
        self.assertTrue(chapter.name.endswith("chapter_1.html"))
        self.assertEqual(
            self.files.relative(chapter),
            f"novels/{novel_id}/chapters/0001-chapter_1.html",
        )
        self.assertFalse(
            list(chapter.parent.glob("*.tmp"))
        )

    def test_path_traversal_absolute_paths_and_bad_ids_are_rejected(self) -> None:
        with self.assertRaises(FilesystemError):
            self.files.resolve("../outside.txt")
        with self.assertRaises(FilesystemError):
            self.files.resolve(self.temp_dir / "outside.txt")
        with self.assertRaises(FilesystemError):
            self.files.novel_dir("../outside")
        with self.assertRaises(FilesystemError):
            self.files.novel_dir("nested/novel")
        with self.assertRaises(FilesystemError):
            self.files.relative(self.temp_dir / "outside.txt")

    def test_delete_novel_removes_only_its_directory(self) -> None:
        first = "11111111-1111-4111-8111-111111111111"
        second = "22222222-2222-4222-8222-222222222222"
        self.files.write_chapter(first, 1, "1", "<p>one</p>")
        self.files.write_chapter(second, 1, "1", "<p>two</p>")

        self.assertTrue(self.files.delete_novel(first))

        self.assertFalse(self.files.novel_dir(first).exists())
        self.assertTrue(self.files.novel_dir(second).is_dir())
        self.assertFalse(self.files.delete_novel(first))

    def test_symlink_escape_is_rejected_when_supported(self) -> None:
        outside = self.temp_dir / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("secret", encoding="utf-8")
        self.files.ensure_library()
        link = self.root / "escape"
        try:
            os.symlink(outside, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available for this user")

        with self.assertRaises(FilesystemError):
            self.files.resolve("escape/secret.txt")


class PerformanceBudgetTests(RepositoryTestBase):
    def test_500_novel_library_list_stays_within_budget(self) -> None:
        now = utc_now()
        with self.database.connect() as connection:
            with transaction(connection):
                connection.executemany(
                    """
                    INSERT INTO novels(
                        id, source, source_novel_id, source_url, slug, title,
                        created_at, updated_at
                    ) VALUES (?, 'novelight', ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            f"novel-{index}",
                            str(index),
                            f"https://example.test/{index}",
                            f"novel-{index}",
                            f"Novel {index:03d}",
                            now,
                            now,
                        )
                        for index in range(500)
                    ],
                )

        self.novels.list_library(limit=500, sort="title")
        started = time.perf_counter()
        rows, total = self.novels.list_library(limit=500, sort="title")
        elapsed_ms = (time.perf_counter() - started) * 1000

        self.assertEqual(total, 500)
        self.assertEqual(len(rows), 500)
        self.assertLess(elapsed_ms, 250.0)

    def test_2000_chapter_detail_stays_within_budget(self) -> None:
        novel = self.create_novel()
        now = utc_now()
        with self.database.connect() as connection:
            with transaction(connection):
                connection.executemany(
                    """
                    INSERT INTO chapters(
                        novel_id, source_chapter_id, ordinal, chapter_number,
                        title, source_url, state, remote_seen_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    [
                        (
                            novel.id,
                            str(index),
                            index,
                            str(index),
                            f"Chapter {index}",
                            f"https://example.test/chapter/{index}",
                            now,
                        )
                        for index in range(1, 2001)
                    ],
                )

        self.chapters.all_for_novel(novel.id)
        self.chapters.counts(novel.id)
        started = time.perf_counter()
        rows = self.chapters.all_for_novel(novel.id)
        counts = self.chapters.counts(novel.id)
        elapsed_ms = (time.perf_counter() - started) * 1000

        self.assertEqual(len(rows), 2000)
        self.assertEqual(counts["pending"], 2000)
        self.assertLess(elapsed_ms, 500.0)


if __name__ == "__main__":
    unittest.main()
