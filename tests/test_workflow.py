"""Tests for workflow capabilities, build-only, and EPUB scope."""

import argparse
import contextlib
import io
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from epub_builder import save_chapter_file
from manifest import ManifestStore
from parser import Chapter, ChapterMeta
from scraper import parse_arguments, scrape_novel

ROYALROAD_URL = "https://www.royalroad.com/fiction/1/test-fiction"


def make_chapter(chapter_id, ordinal, title=None, *, source_url=""):
    title = title or f"Chapter {ordinal}"
    meta = ChapterMeta(
        chapter_id=str(chapter_id),
        volume=0,
        chapter_number=str(ordinal),
        title=title,
        raw_title=title,
        url=source_url or f"https://example.test/chapter/{chapter_id}",
        is_locked=False,
    )
    return Chapter(
        meta=meta,
        body_html=f"<p>Body for chapter {chapter_id}</p>",
        display_title=title,
        ordinal=ordinal,
    )


class WorkflowTestCase(unittest.TestCase):
    def setUp(self):
        self.novel_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.novel_dir, ignore_errors=True)
        self.chapters_dir = os.path.join(self.novel_dir, "chapters")

    def seed_library(self, source, novel_id, chapter_ids, *, title="Library Novel"):
        store = ManifestStore(
            self.novel_dir,
            source=source,
            source_novel_id=novel_id,
            source_url=f"https://example.test/{source}/{novel_id}",
            title=title,
            author="Library Author",
        )
        for ordinal, chapter_id in enumerate(chapter_ids, start=1):
            save_chapter_file(
                make_chapter(chapter_id, ordinal),
                output_dir=self.chapters_dir,
                use_volumes=False,
                manifest=store,
            )
        return store


class TestCapabilityValidation(WorkflowTestCase):
    def test_fenrirealm_list_only_is_rejected(self):
        with self.assertRaises(SystemExit):
            parse_arguments(["--source", "fenrirealm", "--list-only"])

    def test_non_novelight_volumes_are_rejected(self):
        with self.assertRaises(SystemExit):
            parse_arguments([ROYALROAD_URL, "--volumes", "1"])
        with self.assertRaises(SystemExit):
            parse_arguments(["--source", "fenrirealm", "--volumes", "1"])

    def test_non_novelight_include_locked_is_rejected(self):
        with self.assertRaises(SystemExit):
            parse_arguments([ROYALROAD_URL, "--include-locked"])

    def test_start_and_volume_tokens_are_validated(self):
        with self.assertRaises(SystemExit):
            parse_arguments(["--start-chapter", "0"])
        with self.assertRaises(SystemExit):
            parse_arguments(["--max-chapters", "-1"])
        with self.assertRaises(SystemExit):
            parse_arguments(["--volumes", "1,x"])
        with self.assertRaises(SystemExit):
            parse_arguments(["--volumes", "1,0"])

    def test_build_only_rejects_explicit_selected_scope(self):
        with self.assertRaises(SystemExit):
            parse_arguments(["--build-only", "--epub-scope", "selected"])

    def test_help_documents_the_scope_contract(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            with self.assertRaises(SystemExit):
                parse_arguments(["--help"])
        output = stream.getvalue()
        self.assertIn("EPUB scope defaults to 'selected'", output)
        self.assertIn("--epub-scope", output)

    def test_custom_book_id_requires_explicit_metadata(self):
        with self.assertRaises(SystemExit):
            parse_arguments(["--book-id", "999"])

        args = parse_arguments(
            [
                "--book-id",
                "999",
                "--title",
                "Custom Novel",
                "--first-chapter-id",
                "12345",
            ]
        )
        self.assertEqual(args.book_id, "999")

    def test_custom_book_id_info_uses_the_requested_book(self):
        args = parse_arguments(["--info", "--book-id", "999"])
        with patch("cli.display_novel_info_flow") as mock_display:
            scrape_novel(args)
        mock_display.assert_called_once_with(
            "https://novelight.net/book/999",
            rr_fallback=True,
            rr_headless=False,
        )


class TestBuildOnly(WorkflowTestCase):
    def test_novelight_build_only_makes_no_network_calls(self):
        self.seed_library("novelight", "42", ["101", "102"])
        args = parse_arguments(
            ["--output-dir", self.novel_dir, "--build-only"]
        )

        with (
            patch("novelight.scraper.fetch_novel_details") as mock_details,
            patch("novelight.scraper.fetch_chapter_index") as mock_index,
            patch("novelight.scraper.fetch_json") as mock_json,
            patch("novelight.scraper.download_cover_image") as mock_cover,
            patch("novelight.scraper.build_epub") as mock_build,
        ):
            scrape_novel(args)

        mock_details.assert_not_called()
        mock_index.assert_not_called()
        mock_json.assert_not_called()
        mock_cover.assert_not_called()
        mock_build.assert_called_once()
        chapter_files = mock_build.call_args.kwargs["chapter_files"]
        self.assertEqual(len(chapter_files), 2)
        self.assertEqual(args.title, "Library Novel")

    def test_fenrirealm_build_only_makes_no_network_calls(self):
        self.seed_library("fenrirealm", "absolute-regression", ["1", "2"])
        args = parse_arguments(
            [
                "--source",
                "fenrirealm",
                "--output-dir",
                self.novel_dir,
                "--build-only",
            ]
        )

        with (
            patch("fenrirealm.scraper.fetch_chapter_html") as mock_fetch,
            patch("fenrirealm.parser.fetch_fenrirealm_info") as mock_info,
            patch("fenrirealm.scraper.download_cover_image") as mock_cover,
            patch("fenrirealm.scraper.build_epub") as mock_build,
        ):
            from fenrirealm.scraper import scrape_fenrirealm

            scrape_fenrirealm(args)

        mock_fetch.assert_not_called()
        mock_info.assert_not_called()
        mock_cover.assert_not_called()
        mock_build.assert_called_once()
        self.assertEqual(
            len(mock_build.call_args.kwargs["chapter_files"]), 2
        )

    def test_royalroad_build_only_makes_no_network_calls(self):
        self.seed_library("royalroad", "1", ["11", "12"])
        args = parse_arguments(
            [
                ROYALROAD_URL,
                "--output-dir",
                self.novel_dir,
                "--build-only",
            ]
        )

        with (
            patch("royalroad.scraper.fetch_royalroad_details") as mock_details,
            patch("royalroad.scraper.fetch_chapter_page") as mock_chapter,
            patch("royalroad.scraper.download_cover_image") as mock_cover,
            patch("royalroad.scraper.build_epub") as mock_build,
        ):
            from royalroad.scraper import scrape_royalroad

            scrape_royalroad(args)

        mock_details.assert_not_called()
        mock_chapter.assert_not_called()
        mock_cover.assert_not_called()
        mock_build.assert_called_once()
        self.assertEqual(
            len(mock_build.call_args.kwargs["chapter_files"]), 2
        )

    def test_build_only_requires_metadata_without_a_manifest(self):
        args = parse_arguments(
            [
                "--output-dir",
                os.path.join(self.novel_dir, "empty"),
                "--build-only",
                "--book-id",
                "999",
            ]
        )
        with self.assertRaises(ValueError):
            scrape_novel(args)


class TestEpubScope(WorkflowTestCase):
    def _novelight_args(self, *extra):
        return parse_arguments(
            [
                "--output-dir",
                self.novel_dir,
                "--delay",
                "0.0",
                "--jitter",
                "0.0",
                *extra,
            ]
        )

    def _index(self):
        return [
            ChapterMeta(
                "101",
                0,
                "1",
                "One",
                "One",
                "https://example.test/chapter/101",
                is_locked=False,
            ),
            ChapterMeta(
                "102",
                0,
                "2",
                "Two",
                "Two",
                "https://example.test/chapter/102",
                is_locked=False,
            ),
        ]

    def _run(self, args, mock_index):
        mock_index.return_value = self._index()
        with (
            patch("novelight.scraper.fetch_chapter_index", mock_index),
            patch("novelight.scraper.fetch_json") as mock_json,
            patch("novelight.scraper.build_epub") as mock_build,
        ):
            scrape_novel(args)
        mock_json.assert_not_called()
        mock_build.assert_called_once()
        return mock_build.call_args.kwargs["chapter_files"]

    def test_normal_run_defaults_to_selected_chapters(self):
        self.seed_library("novelight", "337", ["101", "102"])
        args = self._novelight_args("--max-chapters", "1")

        with patch("novelight.scraper.fetch_chapter_index") as mock_index:
            files = self._run(args, mock_index)

        self.assertEqual([os.path.basename(path) for path in files], ["chapter_0001.html"])

    def test_library_scope_includes_all_saved_chapters(self):
        self.seed_library("novelight", "337", ["101", "102"])
        args = self._novelight_args(
            "--max-chapters", "1", "--epub-scope", "library"
        )

        with patch("novelight.scraper.fetch_chapter_index") as mock_index:
            files = self._run(args, mock_index)

        self.assertEqual(
            [os.path.basename(path) for path in files],
            ["chapter_0001.html", "chapter_0002.html"],
        )


class TestListOnly(WorkflowTestCase):
    def test_novelight_list_only_makes_no_downloads_or_writes(self):
        chapter = ChapterMeta(
            "101",
            0,
            "1",
            "One",
            "One",
            "https://example.test/chapter/101",
            is_locked=False,
        )
        args = parse_arguments(
            ["--output-dir", self.novel_dir, "--list-only"]
        )

        with (
            patch("novelight.scraper.fetch_novel_details") as mock_details,
            patch(
                "novelight.scraper.fetch_chapter_index", return_value=[chapter]
            ) as mock_index,
            patch("novelight.scraper.fetch_json") as mock_json,
            patch("novelight.scraper.download_cover_image") as mock_cover,
            patch("novelight.scraper.build_epub") as mock_build,
        ):
            scrape_novel(args)

        mock_details.assert_not_called()
        mock_index.assert_called_once()
        mock_json.assert_not_called()
        mock_cover.assert_not_called()
        mock_build.assert_not_called()
        self.assertFalse(os.path.exists(self.chapters_dir))


class TestFenrirListOnly(unittest.TestCase):
    def test_direct_fenrir_call_rejects_list_only_before_network(self):
        args = argparse.Namespace(
            url=None,
            title=None,
            author=None,
            epub_filename=None,
            output_dir=tempfile.gettempdir(),
            list_only=True,
            build_only=False,
        )
        with patch("fenrirealm.scraper.fetch_chapter_html") as mock_fetch:
            from fenrirealm.scraper import scrape_fenrirealm

            with self.assertRaises(ValueError):
                scrape_fenrirealm(args)
        mock_fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
