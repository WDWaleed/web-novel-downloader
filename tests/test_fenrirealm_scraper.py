"""Tests for Fenrir Realm pacing, error containment, and gap handling."""

import os
import shutil
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

from fenrirealm import scraper as fenrir_scraper
from fenrirealm.fetcher import resolve_pacing
from scraper import parse_arguments


def chapter_html(number, body=None):
    body = body or f"Body for chapter {number}."
    return f"""
    <html><body>
      <div class="chapter-view">
        <div class="text-center"><h2>Chapter {number}</h2></div>
        <div class="reader-area"><p>{body}</p></div>
      </div>
    </body></html>
    """


GENERIC_404_HTML = """
<html><body>
  <h1>404 - Page Not Found</h1>
  <p>The chapter you are looking for does not exist.</p>
</body></html>
"""

UNRELATED_404_HTML = """
<html><body>
  <h1>Maintenance</h1>
  <p>Error 404: the service is temporarily unavailable.</p>
</body></html>
"""

EXPLICIT_END_HTML = """
<html><body>
  <div class="notice">You have reached the end of the series.</div>
</body></html>
"""


def series_index_html(numbers):
    links = "".join(
        f'<a class="btn-chapter" href="/series/absolute-regression/{number}">'
        f"<div><span>Ch. {number}</span></div></a>"
        for number in numbers
    )
    return (
        '<html><body><div id="list-chapter">'
        f'<div class="grid-chapter">{links}</div>'
        "</div></body></html>"
    )


class TestFenrirPacing(unittest.TestCase):
    def test_source_defaults(self):
        self.assertEqual(resolve_pacing(), (1.5, 0.5))

    def test_fast_defaults(self):
        self.assertEqual(resolve_pacing(fast_mode=True), (0.1, 0.05))

    def test_explicit_values_win_in_fast_mode(self):
        self.assertEqual(
            resolve_pacing(fast_mode=True, delay=2.5, jitter=0.25),
            (2.5, 0.25),
        )

    def test_parse_arguments_defers_fenrir_defaults_to_adapter(self):
        args = parse_arguments(["--source", "fenrirealm"])
        self.assertIsNone(args.delay)
        self.assertIsNone(args.jitter)

    def test_parse_arguments_keeps_explicit_fenrir_overrides(self):
        args = parse_arguments(
            ["--source", "fenrirealm", "--delay", "2.5", "--jitter", "0.25"]
        )
        self.assertEqual(args.delay, 2.5)
        self.assertEqual(args.jitter, 0.25)


class FenrirScrapeTestCase(unittest.TestCase):
    def setUp(self):
        self.output_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.output_dir, ignore_errors=True)

    def chapter_path(self, number):
        return os.path.join(
            self.output_dir, "chapters", f"chapter_{number:04d}.html"
        )

    def run_scrape(
        self,
        html_by_chapter,
        *extra,
        parse_wrapper=None,
        save_wrapper=None,
        default_pacing=False,
    ):
        """Run the adapter with a fake fetcher and capture rows/sleep calls."""
        argv = [
            "--source",
            "fenrirealm",
            "--output-dir",
            self.output_dir,
            "--no-epub",
        ]
        if not default_pacing:
            argv.extend(["--delay", "0", "--jitter", "0"])
        argv.extend(extra)
        args = parse_arguments(argv)

        def fake_fetch(url):
            chapter_number = int(url.rstrip("/").rsplit("/", 1)[-1])
            return html_by_chapter[chapter_number]

        captured_chapters = {}
        original_table = fenrir_scraper._build_summary_table

        def capture_table(chapters):
            captured_chapters["chapters"] = list(chapters)
            return original_table(chapters)

        with ExitStack() as stack:
            mock_fetch = stack.enter_context(
                patch(
                    "fenrirealm.scraper.fetch_chapter_html",
                    side_effect=fake_fetch,
                )
            )
            mock_sleep = stack.enter_context(
                patch("fenrirealm.scraper.sleep_with_jitter")
            )
            stack.enter_context(
                patch(
                    "fenrirealm.scraper._build_summary_table",
                    side_effect=capture_table,
                )
            )
            if parse_wrapper is not None:
                stack.enter_context(
                    patch(
                        "fenrirealm.scraper.parse_fenrirealm_chapter",
                        side_effect=parse_wrapper,
                    )
                )
            if save_wrapper is not None:
                stack.enter_context(
                    patch(
                        "fenrirealm.scraper.save_chapter_file",
                        side_effect=save_wrapper,
                    )
                )
            fenrir_scraper.scrape_fenrirealm(args)

        return captured_chapters.get("chapters", []), mock_fetch, mock_sleep


class TestFenrirGapHandling(FenrirScrapeTestCase):
    def test_gap_then_valid_chapter_is_downloaded(self):
        rows, mock_fetch, _ = self.run_scrape(
            {
                1: chapter_html(1),
                2: GENERIC_404_HTML,
                3: chapter_html(3),
            },
            "--max-chapters",
            "2",
        )

        self.assertTrue(os.path.isfile(self.chapter_path(1)))
        self.assertFalse(os.path.isfile(self.chapter_path(2)))
        self.assertTrue(os.path.isfile(self.chapter_path(3)))
        self.assertEqual(
            [(chapter.chapter_number, chapter.status.value) for chapter in rows],
            [
                ("1", "saved"),
                ("2", "gap"),
                ("3", "saved"),
            ],
        )
        self.assertEqual(mock_fetch.call_count, 3)

    def test_unrelated_404_text_does_not_end_series(self):
        rows, mock_fetch, _ = self.run_scrape(
            {
                1: UNRELATED_404_HTML,
                2: chapter_html(2),
            },
            "--max-chapters",
            "1",
        )

        self.assertFalse(os.path.isfile(self.chapter_path(1)))
        self.assertTrue(os.path.isfile(self.chapter_path(2)))
        self.assertEqual(
            [chapter.status.value for chapter in rows],
            ["gap", "saved"],
        )
        self.assertEqual(mock_fetch.call_count, 2)

    def test_explicit_end_signal_stops_the_run(self):
        with patch(
            "fenrirealm.scraper.fetch_series_page_html",
            return_value=series_index_html([1]),
        ):
            rows, mock_fetch, _ = self.run_scrape(
                {
                    1: chapter_html(1),
                    2: EXPLICIT_END_HTML,
                }
            )

        self.assertTrue(os.path.isfile(self.chapter_path(1)))
        self.assertFalse(os.path.isfile(self.chapter_path(2)))
        self.assertEqual(
            [chapter.status.value for chapter in rows],
            ["saved"],
        )
        self.assertEqual(mock_fetch.call_count, 2)


class TestFenrirErrorContainment(FenrirScrapeTestCase):
    def test_parse_exception_records_error_and_continues(self):
        real_parse = fenrir_scraper.parse_fenrirealm_chapter

        def parse_wrapper(html, chapter_number, url):
            if chapter_number == 1:
                raise RuntimeError("malformed chapter")
            return real_parse(html, chapter_number, url)

        rows, mock_fetch, _ = self.run_scrape(
            {
                1: chapter_html(1),
                2: chapter_html(2),
            },
            "--max-chapters",
            "1",
            parse_wrapper=parse_wrapper,
        )

        self.assertFalse(os.path.isfile(self.chapter_path(1)))
        self.assertTrue(os.path.isfile(self.chapter_path(2)))
        self.assertEqual(
            [chapter.status.value for chapter in rows],
            ["error", "saved"],
        )
        self.assertEqual(mock_fetch.call_count, 2)

    def test_save_exception_records_error_and_continues(self):
        real_save = fenrir_scraper.save_chapter_file

        def save_wrapper(chapter, **kwargs):
            if chapter.ordinal == 1:
                raise OSError("disk full")
            return real_save(chapter, **kwargs)

        rows, mock_fetch, _ = self.run_scrape(
            {
                1: chapter_html(1),
                2: chapter_html(2),
            },
            "--max-chapters",
            "1",
            save_wrapper=save_wrapper,
        )

        self.assertFalse(os.path.isfile(self.chapter_path(1)))
        self.assertTrue(os.path.isfile(self.chapter_path(2)))
        self.assertEqual(
            [chapter.status.value for chapter in rows],
            ["error", "saved"],
        )
        self.assertEqual(mock_fetch.call_count, 2)


class TestFenrirPacingInLoop(FenrirScrapeTestCase):
    def _run_two_chapters(self, *extra, default_pacing=False):
        _, _, mock_sleep = self.run_scrape(
            {
                1: chapter_html(1),
                2: chapter_html(2),
            },
            "--max-chapters",
            "2",
            *extra,
            default_pacing=default_pacing,
        )
        return mock_sleep

    def test_normal_run_uses_fenrir_defaults(self):
        mock_sleep = self._run_two_chapters(default_pacing=True)
        mock_sleep.assert_called_once_with(1.5, 0.5)

    def test_fast_mode_uses_fenrir_fast_defaults(self):
        mock_sleep = self._run_two_chapters(
            "--fast", default_pacing=True
        )
        mock_sleep.assert_called_once_with(0.1, 0.05)

    def test_explicit_overrides_win(self):
        mock_sleep = self._run_two_chapters("--delay", "2", "--jitter", "0.25")
        mock_sleep.assert_called_once_with(2.0, 0.25)


if __name__ == "__main__":
    unittest.main()
