"""Update checking and delta-download tests.

The diff tests use stable IDs only. The adapter cases run the real CLI against
mocked indexes so they can prove that a check makes zero chapter requests and
that ``--new-only`` downloads exactly the missing chapters.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from manifest import STATE_COMPLETE, ChapterRecord, NovelManifest
from parser import ChapterMeta
from royalroad.parser import RoyalRoadChapterMeta, RoyalRoadNovelInfo
from scraper import parse_arguments, scrape_novel
from updates import RemoteChapter, diff_manifest

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "royalroad"
ROYALROAD_URL = "https://www.royalroad.com/fiction/204902/argent-wings"


def unique_record(
    chapter_id: str,
    ordinal: int,
    *,
    title: str | None = None,
    state: str = STATE_COMPLETE,
) -> ChapterRecord:
    title = title or f"Chapter {ordinal}"
    return ChapterRecord(
        chapter_id=chapter_id,
        ordinal=ordinal,
        volume=0,
        chapter_number=str(ordinal),
        title=title,
        source_url=f"https://example.test/chapter/{chapter_id}",
        file_path=f"chapters/chapter_{ordinal:04d}.html",
        state=state,
        content_hash="hash" if state == STATE_COMPLETE else "",
        byte_size=10 if state == STATE_COMPLETE else 0,
    )


def unique_manifest(*records: ChapterRecord) -> NovelManifest:
    manifest = NovelManifest(source="novelight", source_novel_id="337")
    for record in records:
        manifest.chapters[record.chapter_id] = record
    return manifest


def remote(chapter_id: str, ordinal: int, title: str | None = None) -> RemoteChapter:
    return RemoteChapter(
        chapter_id=chapter_id,
        ordinal=ordinal,
        volume=0,
        title=title or f"Chapter {ordinal}",
        chapter_number=str(ordinal),
    )


class DiffTests(unittest.TestCase):
    def test_no_change_is_up_to_date(self) -> None:
        manifest = unique_manifest(
            unique_record("1", 1),
            unique_record("2", 2),
            unique_record("3", 3),
        )
        diff = diff_manifest(
            manifest,
            [remote("1", 1), remote("2", 2), remote("3", 3)],
            is_complete=lambda _chapter_id: True,
        )

        self.assertTrue(diff.up_to_date)
        self.assertEqual(diff.new, ())
        self.assertEqual(diff.removed, ())
        self.assertEqual(diff.reordered, ())
        self.assertEqual(diff.download_ids, frozenset())
        self.assertTrue(diff.to_dict()["up_to_date"])

    def test_three_additions_are_new_and_selected(self) -> None:
        manifest = unique_manifest(
            unique_record("1", 1),
            unique_record("2", 2),
            unique_record("3", 3),
        )
        diff = diff_manifest(
            manifest,
            [remote(str(number), number) for number in range(1, 7)],
            is_complete=lambda _chapter_id: True,
        )

        self.assertFalse(diff.up_to_date)
        self.assertEqual(
            [chapter.chapter_id for chapter in diff.new], ["4", "5", "6"]
        )
        self.assertEqual(diff.removed, ())
        self.assertEqual(diff.reordered, ())
        self.assertEqual(diff.download_ids, frozenset({"4", "5", "6"}))

    def test_reorder_is_not_treated_as_new(self) -> None:
        manifest = unique_manifest(
            unique_record("1", 1),
            unique_record("2", 2),
            unique_record("3", 3),
        )
        diff = diff_manifest(
            manifest,
            [remote("2", 1), remote("1", 2), remote("3", 3)],
            is_complete=lambda _chapter_id: True,
        )

        self.assertEqual(diff.new, ())
        self.assertEqual(diff.removed, ())
        self.assertEqual(
            {entry["chapter_id"] for entry in diff.reordered}, {"1", "2"}
        )
        self.assertEqual(diff.download_ids, frozenset())
        self.assertFalse(diff.up_to_date)

    def test_removal_is_reported_without_flagging_later_chapters(self) -> None:
        manifest = unique_manifest(
            unique_record("1", 1),
            unique_record("2", 2),
            unique_record("3", 3),
        )
        diff = diff_manifest(
            manifest,
            [remote("1", 1), remote("3", 2)],
            is_complete=lambda _chapter_id: True,
        )

        self.assertEqual(
            [record.chapter_id for record in diff.removed], ["2"]
        )
        self.assertEqual(diff.new, ())
        self.assertEqual(diff.reordered, ())

    def test_incomplete_record_is_reselected(self) -> None:
        manifest = unique_manifest(
            unique_record("1", 1),
            unique_record("2", 2, state="missing"),
        )
        diff = diff_manifest(
            manifest,
            [remote("1", 1), remote("2", 2)],
            is_complete=lambda chapter_id: chapter_id == "1",
        )

        self.assertEqual(
            [chapter.chapter_id for chapter in diff.incomplete], ["2"]
        )
        self.assertEqual(diff.download_ids, frozenset({"2"}))
        self.assertFalse(diff.up_to_date)

    def test_missing_manifest_marks_every_remote_chapter_new(self) -> None:
        diff = diff_manifest(
            None,
            [remote("1", 1), remote("2", 2)],
            is_complete=lambda _chapter_id: False,
        )

        self.assertEqual(
            [chapter.chapter_id for chapter in diff.new], ["1", "2"]
        )
        self.assertEqual(diff.removed, ())
        self.assertEqual(diff.reordered, ())


class NovelightUpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.chapters_dir = os.path.join(self.temp_dir, "chapters")

    def _args(self, *extra: str):
        return parse_arguments(
            [
                "--output-dir",
                self.temp_dir,
                "--epub-filename",
                "novel.epub",
                "--delay",
                "0",
                "--jitter",
                "0",
                *extra,
            ]
        )

    def _meta(
        self,
        chapter_id: int,
        ordinal: int,
        *,
        volume: int = 0,
        title: str | None = None,
    ) -> ChapterMeta:
        title = title or f"Chapter {ordinal}"
        return ChapterMeta(
            chapter_id=str(chapter_id),
            volume=volume,
            chapter_number=str(ordinal),
            title=title,
            raw_title=title,
            url=f"https://novelight.net/book/chapter/{chapter_id}",
            is_locked=False,
        )

    def _payload(self, url: str) -> dict[str, str]:
        chapter_id = url.rsplit("/", 1)[-1]
        return {
            "content": (
                '<div class="chapter-text">'
                f"<div>Body for chapter {chapter_id}</div>"
                "</div>"
            )
        }

    def _download(self, chapters, *extra: str):
        args = self._args("--no-epub", *extra)
        with (
            patch(
                "novelight.scraper.fetch_chapter_index",
                return_value=chapters,
            ),
            patch(
                "novelight.scraper.fetch_json",
                side_effect=self._payload,
            ) as fetch_json,
            patch("novelight.scraper.build_epub"),
        ):
            scrape_novel(args)
        return fetch_json

    def test_check_updates_makes_zero_chapter_requests_and_reports_up_to_date(
        self,
    ) -> None:
        chapters = [self._meta(101, 1), self._meta(102, 2)]
        self._download(chapters)

        report_path = os.path.join(self.temp_dir, "check.json")
        args = self._args("--check-updates", "--report", report_path)
        with (
            patch(
                "novelight.scraper.fetch_chapter_index",
                return_value=chapters,
            ),
            patch(
                "novelight.scraper.fetch_json",
                side_effect=AssertionError("chapter fetch during check"),
            ) as fetch_json,
        ):
            scrape_novel(args)

        fetch_json.assert_not_called()
        with open(report_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["mode"], "check_updates")
        self.assertTrue(report["updates"]["up_to_date"])
        self.assertEqual(report["updates"]["new"], [])

    def test_new_only_downloads_exactly_three_additions_and_rebuilds_library(
        self,
    ) -> None:
        self._download([self._meta(101, 1), self._meta(102, 2)])

        chapters = [self._meta(100 + number, number) for number in range(1, 6)]
        report_path = os.path.join(self.temp_dir, "delta.json")
        args = self._args("--new-only", "--report", report_path)
        with (
            patch(
                "novelight.scraper.fetch_chapter_index",
                return_value=chapters,
            ),
            patch(
                "novelight.scraper.fetch_json",
                side_effect=self._payload,
            ) as fetch_json,
            patch(
                "novelight.scraper.build_epub",
                return_value=os.path.join(self.temp_dir, "novel.epub"),
            ) as build,
        ):
            scrape_novel(args)

        self.assertEqual(fetch_json.call_count, 3)
        fetched_ids = {
            call.args[0].rsplit("/", 1)[-1] for call in fetch_json.call_args_list
        }
        self.assertEqual(fetched_ids, {"103", "104", "105"})
        build.assert_called_once()
        self.assertEqual(len(build.call_args.kwargs["chapter_files"]), 5)

        with open(report_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["mode"], "new_only")
        self.assertEqual(
            [entry["chapter_id"] for entry in report["updates"]["new"]],
            ["103", "104", "105"],
        )
        self.assertEqual(report["counts"]["saved"], 3)
        self.assertEqual(
            report["epub_path"], os.path.join(self.temp_dir, "novel.epub")
        )

        with open(
            os.path.join(self.temp_dir, "manifest.json"), encoding="utf-8"
        ) as handle:
            manifest = json.load(handle)
        self.assertEqual(len(manifest["chapters"]), 5)

    def test_new_only_keeps_previous_epub_when_a_new_chapter_fails(self) -> None:
        self._download([self._meta(101, 1), self._meta(102, 2)])
        previous_epub = os.path.join(self.temp_dir, "novel.epub")
        with open(previous_epub, "wb") as handle:
            handle.write(b"previous epub bytes")

        report_path = os.path.join(self.temp_dir, "failed.json")
        args = self._args("--new-only", "--report", report_path)
        chapters = [self._meta(101, 1), self._meta(102, 2), self._meta(103, 3)]

        def failing_payload(url: str) -> dict[str, str]:
            raise RuntimeError("chapter 103 failed")

        with (
            patch(
                "novelight.scraper.fetch_chapter_index",
                return_value=chapters,
            ),
            patch("novelight.scraper.fetch_json", side_effect=failing_payload),
            patch("novelight.scraper.build_epub") as build,
        ):
            scrape_novel(args)

        build.assert_not_called()
        with open(previous_epub, "rb") as previous_handle:
            self.assertEqual(
                previous_handle.read(), b"previous epub bytes"
            )
        with open(report_path, encoding="utf-8") as report_handle:
            report = json.load(report_handle)
        self.assertEqual(report["counts"]["error"], 1)
        self.assertEqual(report["epub_path"], previous_epub)

    def test_reorder_and_removal_are_reported_not_downloaded(self) -> None:
        self._download(
            [self._meta(101, 1), self._meta(102, 2), self._meta(103, 3)]
        )

        report_path = os.path.join(self.temp_dir, "reorder.json")
        args = self._args("--check-updates", "--report", report_path)
        with (
            patch(
                "novelight.scraper.fetch_chapter_index",
                return_value=[self._meta(102, 1), self._meta(101, 2)],
            ),
            patch(
                "novelight.scraper.fetch_json",
                side_effect=AssertionError("chapter fetch during check"),
            ) as fetch_json,
        ):
            scrape_novel(args)

        fetch_json.assert_not_called()
        with open(report_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(
            [entry["chapter_id"] for entry in report["updates"]["new"]], []
        )
        self.assertEqual(
            [entry["chapter_id"] for entry in report["updates"]["removed"]],
            ["103"],
        )
        self.assertEqual(
            {entry["chapter_id"] for entry in report["updates"]["reordered"]},
            {"101", "102"},
        )

    def test_check_updates_with_missing_manifest_reports_all_new(self) -> None:
        chapters = [self._meta(101, 1), self._meta(102, 2)]
        report_path = os.path.join(self.temp_dir, "missing.json")
        args = self._args("--check-updates", "--report", report_path)
        with patch(
            "novelight.scraper.fetch_chapter_index", return_value=chapters
        ):
            scrape_novel(args)

        with open(report_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(
            [entry["chapter_id"] for entry in report["updates"]["new"]],
            ["101", "102"],
        )
        self.assertFalse(report["updates"]["up_to_date"])

    def test_new_only_recovers_from_a_corrupt_manifest(self) -> None:
        with open(
            os.path.join(self.temp_dir, "manifest.json"),
            "w",
            encoding="utf-8",
        ) as handle:
            handle.write("{not valid json")

        chapters = [self._meta(101, 1), self._meta(102, 2)]
        args = self._args("--new-only", "--no-epub")
        with (
            patch(
                "novelight.scraper.fetch_chapter_index",
                return_value=chapters,
            ),
            patch(
                "novelight.scraper.fetch_json",
                side_effect=self._payload,
            ) as fetch_json,
            patch("novelight.scraper.build_epub"),
        ):
            scrape_novel(args)

        self.assertEqual(fetch_json.call_count, 2)
        with open(
            os.path.join(self.temp_dir, "manifest.json"), encoding="utf-8"
        ) as handle:
            manifest = json.load(handle)
        self.assertEqual(len(manifest["chapters"]), 2)


class RoyalRoadUpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.chapter_html = (
            FIXTURE_DIR / "chapter_argent_wings.html"
        ).read_text(encoding="utf-8")

    def _info(self) -> RoyalRoadNovelInfo:
        return RoyalRoadNovelInfo(
            url=ROYALROAD_URL,
            title="Contract Fiction",
            author="Contract Author",
            cover_url="",
            fiction_id="204902",
            fiction_slug="argent-wings",
        )

    def _meta(self, ordinal: int, chapter_id: str) -> RoyalRoadChapterMeta:
        return RoyalRoadChapterMeta(
            fiction_id="204902",
            fiction_slug="argent-wings",
            chapter_id=chapter_id,
            chapter_slug=f"chapter-{ordinal}",
            ordinal=ordinal,
            title=f"Chapter {ordinal}",
            chapter_url=(
                "https://www.royalroad.com/fiction/204902/argent-wings"
                f"/chapter/{chapter_id}/chapter-{ordinal}"
            ),
        )

    def _args(self, *extra: str):
        return parse_arguments(
            [
                ROYALROAD_URL,
                "--output-dir",
                self.temp_dir,
                "--epub-filename",
                "novel.epub",
                "--delay",
                "0",
                "--jitter",
                "0",
                *extra,
            ]
        )

    def _download(self, chapters):
        args = self._args("--no-epub")
        with (
            patch(
                "royalroad.scraper.fetch_royalroad_details",
                return_value=(self._info(), chapters),
            ),
            patch(
                "royalroad.scraper.fetch_chapter_page",
                return_value=self.chapter_html,
            ) as fetch_chapter,
            patch("royalroad.scraper.download_cover_image", return_value=None),
            patch("royalroad.scraper.build_epub"),
        ):
            scrape_novel(args)
        return fetch_chapter

    def test_check_updates_makes_zero_chapter_requests(self) -> None:
        chapters = [self._meta(1, "4350007"), self._meta(2, "4350190")]
        self._download(chapters)

        report_path = os.path.join(self.temp_dir, "check.json")
        args = self._args("--check-updates", "--report", report_path)
        with (
            patch(
                "royalroad.scraper.fetch_royalroad_details",
                return_value=(self._info(), chapters),
            ),
            patch(
                "royalroad.scraper.fetch_chapter_page",
                side_effect=AssertionError("chapter fetch during check"),
            ) as fetch_chapter,
        ):
            scrape_novel(args)

        fetch_chapter.assert_not_called()
        with open(report_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["source"], "royalroad")
        self.assertEqual(report["mode"], "check_updates")
        self.assertTrue(report["updates"]["up_to_date"])

    def test_new_only_downloads_one_addition_and_rebuilds_library(self) -> None:
        self._download([self._meta(1, "4350007"), self._meta(2, "4350190")])

        chapters = [
            self._meta(1, "4350007"),
            self._meta(2, "4350190"),
            self._meta(3, "4350999"),
        ]
        args = self._args("--new-only")
        with (
            patch(
                "royalroad.scraper.fetch_royalroad_details",
                return_value=(self._info(), chapters),
            ),
            patch(
                "royalroad.scraper.fetch_chapter_page",
                return_value=self.chapter_html,
            ) as fetch_chapter,
            patch("royalroad.scraper.download_cover_image", return_value=None),
            patch(
                "royalroad.scraper.build_epub",
                return_value=os.path.join(self.temp_dir, "novel.epub"),
            ) as build,
        ):
            scrape_novel(args)

        self.assertEqual(fetch_chapter.call_count, 1)
        self.assertIn("4350999", fetch_chapter.call_args.args[0])
        build.assert_called_once()
        self.assertEqual(len(build.call_args.kwargs["chapter_files"]), 3)


class UpdateValidationTests(unittest.TestCase):
    def test_fenrir_rejects_both_update_modes_with_a_capability_error(self) -> None:
        for flag in ("--check-updates", "--new-only"):
            with self.subTest(flag=flag):
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    with self.assertRaises(SystemExit) as caught:
                        parse_arguments(["--source", "fenrirealm", flag])

                self.assertEqual(caught.exception.code, 2)
                self.assertIn(
                    "unsupported_capability", stderr.getvalue()
                )

    def test_update_modes_are_mutually_exclusive(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            with self.assertRaises(SystemExit):
                parse_arguments(["--check-updates", "--new-only"])

        self.assertIn("mutually exclusive", stderr.getvalue())

    def test_new_only_rejects_selected_epub_scope(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            with self.assertRaises(SystemExit):
                parse_arguments(
                    ["--new-only", "--epub-scope", "selected", ROYALROAD_URL]
                )

        self.assertIn("--new-only", stderr.getvalue())

    def test_update_modes_reject_build_only(self) -> None:
        for flag in ("--check-updates", "--new-only"):
            with self.subTest(flag=flag):
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    with self.assertRaises(SystemExit):
                        parse_arguments([flag, "--build-only"])

                self.assertIn("--build-only", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
