"""Regression tests for stable chapter identity across filter changes and TOC reorders."""

import argparse
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from parser import ChapterMeta
from royalroad.parser import (
    RoyalRoadChapter,
    RoyalRoadChapterMeta,
    RoyalRoadNovelInfo,
)
from royalroad.scraper import scrape_royalroad
from scraper import parse_arguments, scrape_novel


def novelight_meta(chapter_id, volume, chapter_number, title, *, locked=False):
    return ChapterMeta(
        chapter_id=str(chapter_id),
        volume=volume,
        chapter_number=str(chapter_number),
        title=title,
        raw_title=f"{volume} vol. {chapter_number} chapter - {title}",
        url=f"https://novelight.net/book/chapter/{chapter_id}",
        is_locked=locked,
    )


def chapter_payload(url):
    chapter_id = url.rsplit("/", 1)[-1]
    return {
        "content": (
            '<div class="chapter-text">'
            f"<div>Body for chapter {chapter_id}</div>"
            "</div>"
        )
    }


class TestNovelightStableIdentity(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.test_dir, ignore_errors=True)
        self.chapters_dir = os.path.join(self.test_dir, "chapters")

    def _args(self, *extra):
        return parse_arguments(
            [
                "--output-dir",
                self.test_dir,
                "--delay",
                "0.0",
                "--jitter",
                "0.0",
                "--no-epub",
                *extra,
            ]
        )

    def _manifest_records(self):
        with open(
            os.path.join(self.test_dir, "manifest.json"), encoding="utf-8"
        ) as handle:
            data = json.load(handle)
        return {record["chapter_id"]: record for record in data["chapters"]}

    @patch("novelight.scraper.build_epub")
    @patch("novelight.scraper.fetch_json")
    @patch("novelight.scraper.fetch_chapter_index")
    def test_include_locked_does_not_shift_cached_chapters(
        self, mock_index, mock_fetch_json, mock_build
    ):
        chapters = [
            novelight_meta(101, 1, 1, "One"),
            novelight_meta(102, 1, 2, "Two", locked=True),
            novelight_meta(103, 2, 1, "Three"),
        ]
        mock_index.return_value = chapters
        mock_fetch_json.side_effect = lambda url: chapter_payload(url)

        scrape_novel(self._args())

        self.assertEqual(mock_fetch_json.call_count, 2)
        self.assertTrue(
            os.path.exists(
                os.path.join(self.chapters_dir, "vol_01", "chapter_0001.html")
            )
        )
        self.assertTrue(
            os.path.exists(
                os.path.join(self.chapters_dir, "vol_02", "chapter_0003.html")
            )
        )

        mock_fetch_json.reset_mock()
        scrape_novel(self._args("--include-locked"))

        self.assertEqual(mock_fetch_json.call_count, 1)
        self.assertIn("/102", mock_fetch_json.call_args.args[0])
        self.assertTrue(
            os.path.exists(
                os.path.join(self.chapters_dir, "vol_01", "chapter_0002.html")
            )
        )

        records = self._manifest_records()
        self.assertEqual(
            records["101"]["file_path"], "chapters/vol_01/chapter_0001.html"
        )
        self.assertEqual(
            records["102"]["file_path"], "chapters/vol_01/chapter_0002.html"
        )
        self.assertEqual(
            records["103"]["file_path"], "chapters/vol_02/chapter_0003.html"
        )
        self.assertEqual(records["101"]["ordinal"], 1)
        self.assertEqual(records["102"]["ordinal"], 2)
        self.assertEqual(records["103"]["ordinal"], 3)

    @patch("novelight.scraper.build_epub")
    @patch("novelight.scraper.fetch_json")
    @patch("novelight.scraper.fetch_chapter_index")
    def test_volume_filter_keeps_full_index_ordinals(
        self, mock_index, mock_fetch_json, mock_build
    ):
        mock_index.return_value = [
            novelight_meta(201, 1, 1, "One"),
            novelight_meta(202, 2, 1, "Two"),
            novelight_meta(203, 1, 2, "Three"),
        ]
        mock_fetch_json.side_effect = lambda url: chapter_payload(url)

        scrape_novel(self._args("--volumes", "1,2"))
        self.assertEqual(mock_fetch_json.call_count, 3)

        mock_fetch_json.reset_mock()
        scrape_novel(self._args("--volumes", "2"))

        self.assertEqual(mock_fetch_json.call_count, 0)
        self.assertTrue(
            os.path.exists(
                os.path.join(self.chapters_dir, "vol_02", "chapter_0002.html")
            )
        )


class TestRoyalRoadReorder(unittest.TestCase):
    FICTION_URL = "https://www.royalroad.com/fiction/1/test-fiction"

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.test_dir, ignore_errors=True)
        self.chapters_dir = os.path.join(self.test_dir, "chapters")

    def _args(self):
        return argparse.Namespace(
            url=self.FICTION_URL,
            title=None,
            author=None,
            epub_filename=None,
            output_dir=self.test_dir,
            start_chapter=1,
            max_chapters=0,
            delay=0.0,
            jitter=0.0,
            fast=False,
            force=False,
            lang="en",
            cover=None,
            no_epub=True,
            rr_fallback=False,
            rr_headless=False,
            list_only=False,
        )

    def _meta(self, chapter_id, ordinal):
        return RoyalRoadChapterMeta(
            fiction_id="1",
            fiction_slug="test-fiction",
            chapter_id=str(chapter_id),
            chapter_slug=f"chapter-{chapter_id}",
            ordinal=ordinal,
            title=f"Chapter {chapter_id}",
            chapter_url=f"{self.FICTION_URL}/chapter/{chapter_id}/chapter-{chapter_id}",
        )

    def _info(self):
        return RoyalRoadNovelInfo(
            url=self.FICTION_URL,
            title="Test Fiction",
            author="Author",
            fiction_id="1",
            fiction_slug="test-fiction",
        )

    def _fake_parse(self, html, meta):
        return RoyalRoadChapter(
            meta=meta,
            title=meta.title,
            body_html=f"<p>Body for chapter {meta.chapter_id}</p>",
        )

    def _read(self, ordinal):
        with open(
            os.path.join(self.chapters_dir, f"chapter_{ordinal:04d}.html"),
            encoding="utf-8",
        ) as handle:
            return handle.read()

    def test_toc_reorder_reuses_cached_files_and_restores_order(self):
        first = [self._meta(11, 1), self._meta(12, 2), self._meta(13, 3)]
        second = [self._meta(13, 1), self._meta(11, 2), self._meta(12, 3)]
        info = self._info()

        with (
            patch(
                "royalroad.scraper.fetch_royalroad_details",
                side_effect=[(info, first), (info, second)],
            ),
            patch(
                "royalroad.scraper.fetch_chapter_page",
                return_value="",
            ) as chapter_fetch,
            patch(
                "royalroad.scraper.parse_royalroad_chapter",
                side_effect=self._fake_parse,
            ),
            patch(
                "royalroad.scraper.parse_royalroad_chapter_navigation",
                return_value=None,
            ),
            patch("royalroad.scraper.download_cover_image"),
            patch("royalroad.scraper.build_epub"),
        ):
            scrape_royalroad(self._args())
            self.assertEqual(chapter_fetch.call_count, 3)
            chapter_fetch.reset_mock()

            scrape_royalroad(self._args())

        chapter_fetch.assert_not_called()
        self.assertIn("chapter 13", self._read(1))
        self.assertIn("chapter 11", self._read(2))
        self.assertIn("chapter 12", self._read(3))

        with open(
            os.path.join(self.test_dir, "manifest.json"), encoding="utf-8"
        ) as handle:
            data = json.load(handle)
        records = {record["chapter_id"]: record for record in data["chapters"]}
        self.assertEqual(records["13"]["ordinal"], 1)
        self.assertEqual(records["13"]["file_path"], "chapters/chapter_0001.html")
        self.assertEqual(records["11"]["ordinal"], 2)
        self.assertEqual(records["12"]["ordinal"], 3)

    def test_stale_file_without_a_record_is_not_cache(self):
        os.makedirs(self.chapters_dir)
        stale = os.path.join(self.chapters_dir, "chapter_0001.html")
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write("stale content")

        order = [self._meta(11, 1), self._meta(12, 2)]
        info = self._info()
        with (
            patch(
                "royalroad.scraper.fetch_royalroad_details",
                return_value=(info, order),
            ),
            patch(
                "royalroad.scraper.fetch_chapter_page",
                return_value="",
            ) as chapter_fetch,
            patch(
                "royalroad.scraper.parse_royalroad_chapter",
                side_effect=self._fake_parse,
            ),
            patch(
                "royalroad.scraper.parse_royalroad_chapter_navigation",
                return_value=None,
            ),
            patch("royalroad.scraper.download_cover_image"),
            patch("royalroad.scraper.build_epub"),
        ):
            scrape_royalroad(self._args())

        self.assertEqual(chapter_fetch.call_count, 2)
        self.assertNotIn("stale content", self._read(1))
        self.assertIn("chapter 11", self._read(1))

    def test_truncated_cached_file_is_redownloaded_once(self):
        order = [self._meta(11, 1), self._meta(12, 2)]
        info = self._info()

        with (
            patch(
                "royalroad.scraper.fetch_royalroad_details",
                return_value=(info, order),
            ),
            patch(
                "royalroad.scraper.fetch_chapter_page",
                return_value="",
            ) as chapter_fetch,
            patch(
                "royalroad.scraper.parse_royalroad_chapter",
                side_effect=self._fake_parse,
            ),
            patch(
                "royalroad.scraper.parse_royalroad_chapter_navigation",
                return_value=None,
            ),
            patch("royalroad.scraper.download_cover_image"),
            patch("royalroad.scraper.build_epub"),
        ):
            scrape_royalroad(self._args())
            chapter_fetch.reset_mock()

            path = os.path.join(self.chapters_dir, "chapter_0002.html")
            with open(path, "r+b") as handle:
                handle.truncate(max(1, os.path.getsize(path) // 2))

            scrape_royalroad(self._args())

        self.assertEqual(chapter_fetch.call_count, 1)
        self.assertIn(
            self.FICTION_URL + "/chapter/12/", chapter_fetch.call_args.args[0]
        )


if __name__ == "__main__":
    unittest.main()
