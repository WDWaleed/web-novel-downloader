"""Abort-contract tests: a mid-run fetch failure aborts with ValueError and no EPUB."""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from cli import parse_arguments
from fenrirealm import scraper as fenrir_scraper
from results import DownloadStatus


class AbortContractTests(unittest.TestCase):
    def setUp(self):
        self.output_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.output_dir, ignore_errors=True)
        self.addCleanup(fenrir_scraper.configure_flaresolverr, None)

    def make_args(self, *extra):
        argv = [
            "--source",
            "fenrirealm",
            "--output-dir",
            self.output_dir,
            "--no-epub",
            "--delay",
            "0",
            "--jitter",
            "0",
            *extra,
        ]
        return parse_arguments(argv)

    def test_fetch_failure_aborts_with_value_error_and_no_epub(self):
        args = self.make_args()
        with patch(
            "fenrirealm.scraper.fetch_chapter_html",
            side_effect=RuntimeError("backend exploded"),
        ), patch("fenrirealm.scraper.sleep_with_jitter"), patch(
            "fenrirealm.scraper.finalize_epub"
        ) as mock_finalize:
            with self.assertRaises(ValueError) as ctx:
                fenrir_scraper.scrape_fenrirealm(args)

        self.assertIn(
            "Aborting run; no partial EPUB was compiled.", str(ctx.exception)
        )
        self.assertIn("backend exploded", str(ctx.exception))
        mock_finalize.assert_not_called()
        epubs = [
            name
            for name in os.listdir(self.output_dir)
            if name.endswith(".epub")
        ]
        self.assertEqual(epubs, [])

    def test_fetch_failure_records_error_chapter_result(self):
        args = self.make_args()
        with patch(
            "fenrirealm.scraper.fetch_chapter_html",
            side_effect=RuntimeError("backend exploded"),
        ), patch("fenrirealm.scraper.sleep_with_jitter"):
            with self.assertRaises(ValueError):
                fenrir_scraper.scrape_fenrirealm(args)

        chapters = args.run_report.chapters
        self.assertEqual(len(chapters), 1)
        self.assertEqual(chapters[0].status, DownloadStatus.ERROR)
        self.assertIn("backend exploded", chapters[0].error)

    def test_configure_flaresolverr_called_with_parsed_args(self):
        args = self.make_args(
            "--flaresolverr", "http://example.com:8191",
            "--flaresolverr-session", "scraper-session",
        )
        with patch(
            "fenrirealm.scraper.fetch_chapter_html",
            side_effect=RuntimeError("stop after configure"),
        ), patch("fenrirealm.scraper.sleep_with_jitter"), patch(
            "fenrirealm.scraper.configure_flaresolverr"
        ) as mock_configure:
            with self.assertRaises(ValueError):
                fenrir_scraper.scrape_fenrirealm(args)

        mock_configure.assert_called_once_with(
            "http://example.com:8191", "scraper-session"
        )


if __name__ == "__main__":
    unittest.main()
