"""End-to-end update/rebuild tests with a fake source and the real worker."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any

from service.wndownloader_service.config import (
    DATA_DIR_ENV,
    LOG_DIR_ENV,
    TOKEN_ENV,
    ServiceConfig,
)
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.worker import JobWorker, ServiceJobExecutor
from tests.service.api_helpers import (
    TOKEN,
    FakeAdapter,
    FakeFactory,
    fixture_chapters,
    fixture_metadata,
)


class RecordingEpubBuilder:
    """Write a deterministic EPUB placeholder and record build inputs."""

    def __init__(self, payload: bytes = b"old-good-epub") -> None:
        self.payload = payload
        self.calls: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> str:
        self.calls.append(kwargs)
        path = Path(str(kwargs["output_dir"])) / str(kwargs["epub_filename"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.payload)
        return str(path)


class UpdateIntegrationTests(unittest.TestCase):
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
        metadata = fixture_metadata()
        self.novel = self.context.novels.create(
            source=metadata.source,
            source_novel_id=metadata.source_novel_id,
            source_url=metadata.source_url,
            slug=metadata.slug,
            title=metadata.title,
            author=metadata.author,
            description=metadata.description,
            language=metadata.language,
        )
        self.novel_dir = self.context.files.novel_dir(self.novel.id)

    def run_job(
        self,
        job_type: str,
        adapter: FakeAdapter,
        *,
        builder: RecordingEpubBuilder | None = None,
        payload: dict[str, Any] | None = None,
    ) -> str:
        executor = ServiceJobExecutor(
            self.context,
            adapter_factory=FakeFactory(adapter),
            epub_builder=builder,
        )
        worker = JobWorker(self.context, executor=executor, poll_interval=0.01)
        job = self.context.jobs.create(
            job_type, novel_id=self.novel.id, payload=payload or {}
        )
        self.assertTrue(worker.run_once())
        return job.id

    def seed(self, count: int = 3, payload: bytes = b"old-good-epub") -> RecordingEpubBuilder:
        builder = RecordingEpubBuilder(payload)
        job_id = self.run_job(
            "download",
            FakeAdapter(chapters=fixture_chapters(count)),
            builder=builder,
        )
        self.assertEqual(self.context.jobs.require(job_id).status, "succeeded")
        return builder

    def stored_epub_path(self) -> Path:
        novel = self.context.novels.require(self.novel.id)
        self.assertIsNotNone(novel.epub_path)
        return self.context.files.resolve(novel.epub_path or "")

    def test_update_downloads_only_three_new_and_builds_ordered_six_chapter_epub(self) -> None:
        self.seed(3)
        adapter = FakeAdapter(chapters=fixture_chapters(6), fail_ids=set())

        job_id = self.run_job("update", adapter, builder=None)

        finished = self.context.jobs.require(job_id)
        self.assertEqual(finished.status, "succeeded")
        result = json.loads(finished.result_json or "{}")
        self.assertEqual(result["mode"], "update_new")
        self.assertEqual(result["status"], "complete")
        self.assertEqual((result["saved"], result["cached"], result["failed"]), (3, 0, 0))
        self.assertEqual(adapter.fetched, ["4", "5", "6"])
        self.assertEqual(adapter.chapter_calls, 3)

        rows = self.context.chapters.all_for_novel(self.novel.id)
        self.assertEqual(
            [row.source_chapter_id for row in rows if row.state == "complete"],
            ["1", "2", "3", "4", "5", "6"],
        )

        epub_path = self.stored_epub_path()
        self.assertTrue(epub_path.is_file())
        with zipfile.ZipFile(epub_path) as archive:
            names = sorted(
                name
                for name in archive.namelist()
                if name.startswith("EPUB/text/ch") and name.endswith(".xhtml")
            )
            self.assertEqual(
                [Path(name).name for name in names],
                [f"ch{index:03d}.xhtml" for index in range(1, 7)],
            )
            for ordinal, name in enumerate(names, start=1):
                text = archive.read(name).decode("utf-8")
                self.assertIn(f"Chapter {ordinal}", text)

    def test_update_failure_keeps_previous_epub_and_marks_partial(self) -> None:
        self.seed(3, b"old-good-epub")
        before = self.stored_epub_path().read_bytes()
        self.assertEqual(before, b"old-good-epub")
        adapter = FakeAdapter(
            chapters=fixture_chapters(6), fail_ids={"5"}
        )
        unused_builder = RecordingEpubBuilder(b"replacement")

        job_id = self.run_job("update", adapter, builder=unused_builder)

        finished = self.context.jobs.require(job_id)
        self.assertEqual(finished.status, "partial")
        result = json.loads(finished.result_json or "{}")
        self.assertEqual(result["status"], "partial")
        self.assertEqual((result["saved"], result["failed"]), (2, 1))
        self.assertIsNone(result["epub_path"])
        self.assertTrue(str(result["retained_epub"]).endswith("fixture-novel.epub"))
        self.assertEqual(
            [entry["chapter_id"] for entry in result["failed_chapters"]], ["5"]
        )
        self.assertEqual(adapter.fetched, ["4", "5", "6"])
        self.assertEqual(unused_builder.calls, [])
        self.assertEqual(self.stored_epub_path().read_bytes(), before)

    def test_retry_after_partial_downloads_only_failed_and_builds_six_chapters(self) -> None:
        self.seed(3)
        failed_update = FakeAdapter(
            chapters=fixture_chapters(6), fail_ids={"5"}
        )
        first_id = self.run_job("update", failed_update, builder=None)
        self.assertEqual(self.context.jobs.require(first_id).status, "partial")
        self.assertEqual(failed_update.fetched, ["4", "5", "6"])
        old_epub = self.stored_epub_path().read_bytes()

        retry_adapter = FakeAdapter(chapters=fixture_chapters(6), fail_ids=set())
        retry_id = self.run_job("update", retry_adapter, builder=None)

        finished = self.context.jobs.require(retry_id)
        self.assertEqual(finished.status, "succeeded")
        result = json.loads(finished.result_json or "{}")
        self.assertEqual(result["status"], "complete")
        self.assertEqual((result["saved"], result["failed"]), (1, 0))
        self.assertEqual(retry_adapter.fetched, ["5"])
        self.assertEqual(retry_adapter.chapter_calls, 1)
        self.assertNotEqual(self.stored_epub_path().read_bytes(), old_epub)

        completed_ids = [
            row.source_chapter_id
            for row in self.context.chapters.all_for_novel(self.novel.id)
            if row.state == "complete"
        ]
        self.assertEqual(completed_ids, ["1", "2", "3", "4", "5", "6"])
        with zipfile.ZipFile(self.stored_epub_path()) as archive:
            names = sorted(
                name
                for name in archive.namelist()
                if name.startswith("EPUB/text/ch") and name.endswith(".xhtml")
            )
            self.assertEqual(
                [Path(name).name for name in names],
                [f"ch{index:03d}.xhtml" for index in range(1, 7)],
            )
            for ordinal, name in enumerate(names, start=1):
                self.assertIn(
                    f"Chapter {ordinal}",
                    archive.read(name).decode("utf-8"),
                )

    def test_rebuild_anyway_after_partial_includes_newly_saved_chapters(self) -> None:
        self.seed(3)
        failed_update = FakeAdapter(
            chapters=fixture_chapters(6), fail_ids={"5"}
        )
        first_id = self.run_job("update", failed_update, builder=None)
        self.assertEqual(self.context.jobs.require(first_id).status, "partial")
        self.assertEqual(self.stored_epub_path().read_bytes(), b"old-good-epub")

        builder = RecordingEpubBuilder(b"explicit-rebuild")
        rebuild_id = self.run_job("rebuild", FakeAdapter(), builder=builder)

        finished = self.context.jobs.require(rebuild_id)
        self.assertEqual(finished.status, "succeeded")
        self.assertEqual(len(builder.calls), 1)
        self.assertEqual(
            [Path(path).name for path in builder.calls[0]["chapter_files"]],
            [
                "chapter_0001.html",
                "chapter_0002.html",
                "chapter_0003.html",
                "chapter_0004.html",
                "chapter_0006.html",
            ],
        )
        self.assertEqual(
            self.stored_epub_path().read_bytes(), b"explicit-rebuild"
        )

    def test_rebuild_includes_removed_rows_in_ordinal_order(self) -> None:
        self.seed(3)
        check_id = self.run_job(
            "check",
            FakeAdapter(chapters=fixture_chapters(6)[:2] + fixture_chapters(6)[3:]),
        )
        self.assertEqual(self.context.jobs.require(check_id).status, "succeeded")
        removed = self.context.chapters.get_by_source_id(self.novel.id, "3")
        assert removed is not None
        self.assertEqual(removed.state, "removed")
        self.assertIsNotNone(removed.file_path)

        builder = RecordingEpubBuilder(b"rebuilt")
        job_id = self.run_job("rebuild", FakeAdapter(), builder=builder)

        finished = self.context.jobs.require(job_id)
        self.assertEqual(finished.status, "succeeded")
        self.assertEqual(len(builder.calls), 1)
        self.assertEqual(
            [Path(path).name for path in builder.calls[0]["chapter_files"]],
            [
                "chapter_0001.html",
                "chapter_0002.html",
                "chapter_0003.html",
            ],
        )
        self.assertEqual(self.stored_epub_path().read_bytes(), b"rebuilt")

    def test_rebuild_without_chapters_reports_no_chapters(self) -> None:
        builder = RecordingEpubBuilder(b"never")
        job_id = self.run_job("rebuild", FakeAdapter(), builder=builder)

        finished = self.context.jobs.require(job_id)
        self.assertEqual(finished.status, "succeeded")
        result = json.loads(finished.result_json or "{}")
        self.assertEqual(result["status"], "no_chapters")
        self.assertEqual(result["reason"], "no_chapters")
        self.assertEqual(builder.calls, [])

    def test_rebuild_selection_filters_and_persists_epub_metadata(self) -> None:
        self.seed(5)
        all_chapters = fixture_chapters(5)
        self.run_job("check", FakeAdapter(chapters=all_chapters[:2] + all_chapters[3:]))
        removed = self.context.chapters.get_by_source_id(self.novel.id, "3")
        assert removed is not None
        self.assertEqual(removed.state, "removed")
        self.assertIsNotNone(removed.file_path)

        ranged = RecordingEpubBuilder(b"range-payload")
        job_id = self.run_job(
            "rebuild",
            FakeAdapter(),
            builder=ranged,
            payload={"start": 2, "end": 4},
        )
        finished = self.context.jobs.require(job_id)
        self.assertEqual(finished.status, "succeeded")
        self.assertEqual(
            [Path(path).name for path in ranged.calls[0]["chapter_files"]],
            ["chapter_0002.html", "chapter_0003.html", "chapter_0004.html"],
        )
        novel = self.context.novels.require(self.novel.id)
        self.assertEqual(novel.epub_size_bytes, len(b"range-payload"))
        self.assertEqual(novel.epub_chapter_count, 3)
        self.assertIsNotNone(novel.epub_updated_at)

        for options in ({"state": "complete"}, {"current_remote_only": True}):
            builder = RecordingEpubBuilder(b"filtered")
            filtered_id = self.run_job(
                "rebuild", FakeAdapter(), builder=builder, payload=options
            )
            self.assertEqual(self.context.jobs.require(filtered_id).status, "succeeded")
            self.assertEqual(
                [Path(path).name for path in builder.calls[0]["chapter_files"]],
                [
                    "chapter_0001.html",
                    "chapter_0002.html",
                    "chapter_0004.html",
                    "chapter_0005.html",
                ],
                options,
            )

        removed_only = RecordingEpubBuilder(b"removed-only")
        removed_id = self.run_job(
            "rebuild",
            FakeAdapter(),
            builder=removed_only,
            payload={"state": "removed", "start": 3, "end": 3},
        )
        self.assertEqual(self.context.jobs.require(removed_id).status, "succeeded")
        self.assertEqual(
            [Path(path).name for path in removed_only.calls[0]["chapter_files"]],
            ["chapter_0003.html"],
        )
        novel = self.context.novels.require(self.novel.id)
        self.assertEqual(novel.epub_size_bytes, len(b"removed-only"))
        self.assertEqual(novel.epub_chapter_count, 1)

        empty_builder = RecordingEpubBuilder(b"never")
        previous = self.stored_epub_path().read_bytes()
        empty_id = self.run_job(
            "rebuild",
            FakeAdapter(),
            builder=empty_builder,
            payload={"state": "removed", "start": 1, "end": 2},
        )
        empty = self.context.jobs.require(empty_id)
        self.assertEqual(empty.status, "succeeded")
        empty_result = json.loads(empty.result_json or "{}")
        self.assertEqual(empty_result["status"], "no_chapters")
        self.assertEqual(empty_result["reason"], "no_chapters")
        self.assertEqual(empty_builder.calls, [])
        self.assertEqual(self.stored_epub_path().read_bytes(), previous)

    def test_rebuild_succeeds_for_thousand_chapter_fixture(self) -> None:
        chapters = fixture_chapters(1000)
        seed_builder = RecordingEpubBuilder(b"seed-epub")
        seed_id = self.run_job(
            "download", FakeAdapter(chapters=chapters), builder=seed_builder
        )
        self.assertEqual(self.context.jobs.require(seed_id).status, "succeeded")
        self.assertEqual(len(seed_builder.calls), 1)
        self.assertEqual(len(seed_builder.calls[0]["chapter_files"]), 1000)

        rebuild_id = self.run_job(
            "rebuild", FakeAdapter(chapters=chapters), builder=None
        )

        finished = self.context.jobs.require(rebuild_id)
        self.assertEqual(finished.status, "succeeded")
        result = json.loads(finished.result_json or "{}")
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["epub_chapter_count"], 1000)
        novel = self.context.novels.require(self.novel.id)
        self.assertEqual(novel.epub_chapter_count, 1000)
        self.assertIsNotNone(novel.epub_size_bytes)
        self.assertGreater(novel.epub_size_bytes or 0, 0)
        epub = self.stored_epub_path()
        self.assertEqual(epub.stat().st_size, novel.epub_size_bytes)
        with zipfile.ZipFile(epub) as archive:
            chapter_names = [
                name
                for name in archive.namelist()
                if name.startswith("EPUB/text/ch") and name.endswith(".xhtml")
            ]
            self.assertEqual(len(chapter_names), 1000)
            self.assertIn("Chapter 1000", archive.read(chapter_names[-1]).decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
