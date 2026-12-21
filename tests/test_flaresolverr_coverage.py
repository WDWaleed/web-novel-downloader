"""Post-loop chapter-coverage check tests for the fenrirealm scraper (fetch seams mocked)."""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

import requests

from cli import parse_arguments
from fenrirealm import scraper as fenrir_scraper

FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "flaresolverr")


def load_fixture(name):
    with open(os.path.join(FIXTURE_DIR, name), encoding="utf-8") as handle:
        return handle.read()

GAP_HTML = """
<html><body>
  <h1>404 - Page Not Found</h1>
  <p>The chapter you are looking for does not exist.</p>
</body></html>
"""

END_OF_SERIES_HTML = """
<html><body>
  <div class="notice">You have reached the end of the series.</div>
</body></html>
"""

UNPARSEABLE_SERIES_HTML = "<html><body><p>No chapter grid on this page.</p></body></html>"


def chapter_html(number):
    return f"""
    <html><body>
      <div class="chapter-view">
        <div class="text-center"><h2>Chapter {number}</h2></div>
        <div class="reader-area"><p>Body for chapter {number}.</p></div>
      </div>
    </body></html>
    """


def series_html(numbers):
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


class CoverageCheckTests(unittest.TestCase):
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

    def run_scrape(self, args, chapters, series_page):
        def fake_fetch(url):
            number = int(url.rstrip("/").rsplit("/", 1)[-1])
            outcome = chapters[number]
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        with patch(
            "fenrirealm.scraper.fetch_chapter_html", side_effect=fake_fetch
        ), patch("fenrirealm.scraper.sleep_with_jitter"), patch(
            "fenrirealm.scraper.fetch_series_page_html", return_value=series_page
        ), patch(
            "fenrirealm.scraper.finalize_epub"
        ) as mock_finalize, patch(
            "fenrirealm.scraper.build_epub"
        ) as mock_build:
            fenrir_scraper.scrape_fenrirealm(args)
        return mock_finalize, mock_build

    def test_complete_coverage_proceeds_to_finalize(self):
        args = self.make_args()
        chapters = {1: chapter_html(1), 2: chapter_html(2), 3: chapter_html(3)}
        chapters.update({4: GAP_HTML, 5: GAP_HTML, 6: GAP_HTML})

        with self.assertLogs("fenrirealm.scraper", level="INFO") as logs:
            mock_finalize, _ = self.run_scrape(args, chapters, series_html([1, 2, 3]))

        mock_finalize.assert_called_once()
        self.assertTrue(
            any("Coverage check passed" in line for line in logs.output)
        )

    def test_incomplete_coverage_raises_before_finalize(self):
        args = self.make_args()
        chapters = {1: chapter_html(1), 2: chapter_html(2)}
        chapters.update({3: GAP_HTML, 4: GAP_HTML, 5: GAP_HTML})

        with patch(
            "fenrirealm.scraper.fetch_chapter_html",
            side_effect=lambda url: chapters[
                int(url.rstrip("/").rsplit("/", 1)[-1])
            ],
        ), patch("fenrirealm.scraper.sleep_with_jitter"), patch(
            "fenrirealm.scraper.fetch_series_page_html",
            return_value=series_html([1, 2, 3, 4, 5]),
        ), patch(
            "fenrirealm.scraper.finalize_epub"
        ) as mock_finalize, patch(
            "fenrirealm.scraper.build_epub"
        ) as mock_build:
            with self.assertRaises(ValueError) as ctx:
                fenrir_scraper.scrape_fenrirealm(args)

        message = str(ctx.exception)
        self.assertIn("series page lists 5 chapters", message)
        self.assertIn("2 downloaded", message)
        self.assertIn("missing 3", message)
        mock_finalize.assert_not_called()
        mock_build.assert_not_called()

    def test_max_chapters_bounded_run_skips_check(self):
        args = self.make_args("--max-chapters", "2")
        chapters = {1: chapter_html(1), 2: chapter_html(2)}

        with self.assertLogs("fenrirealm.scraper", level="INFO") as logs:
            mock_finalize, _ = self.run_scrape(
                args, chapters, series_html(range(1, 11))
            )

        mock_finalize.assert_called_once()
        self.assertTrue(
            any("max-chapters" in line for line in logs.output)
        )

    def test_ctrl_c_interrupted_run_skips_check_and_compiles_partial(self):
        args = self.make_args()
        chapters = {1: chapter_html(1), 2: KeyboardInterrupt()}

        with self.assertLogs("fenrirealm.scraper", level="INFO") as logs:
            mock_finalize, _ = self.run_scrape(
                args, chapters, series_html([1, 2, 3])
            )

        mock_finalize.assert_called_once()
        self.assertTrue(
            any("interrupted" in line for line in logs.output)
        )

    def test_unparseable_series_page_skips_check_with_warning(self):
        args = self.make_args()
        chapters = {1: chapter_html(1), 2: chapter_html(2)}
        chapters.update({3: GAP_HTML, 4: GAP_HTML, 5: GAP_HTML})

        with self.assertLogs("fenrirealm.scraper", level="WARNING") as logs:
            mock_finalize, _ = self.run_scrape(
                args, chapters, UNPARSEABLE_SERIES_HTML
            )

        mock_finalize.assert_called_once()
        self.assertTrue(
            any("Coverage check skipped" in line for line in logs.output)
        )

    def test_series_page_fetch_failure_skips_check_with_warning(self):
        args = self.make_args()
        chapters = {1: chapter_html(1), 2: chapter_html(2)}
        chapters.update({3: GAP_HTML, 4: GAP_HTML, 5: GAP_HTML})

        def fake_fetch(url):
            number = int(url.rstrip("/").rsplit("/", 1)[-1])
            return chapters[number]

        with patch(
            "fenrirealm.scraper.fetch_chapter_html", side_effect=fake_fetch
        ), patch("fenrirealm.scraper.sleep_with_jitter"), patch(
            "fenrirealm.scraper.fetch_series_page_html",
            side_effect=RuntimeError("series page unavailable"),
        ), patch(
            "fenrirealm.scraper.finalize_epub"
        ) as mock_finalize, self.assertLogs(
            "fenrirealm.scraper", level="WARNING"
        ) as logs:
            fenrir_scraper.scrape_fenrirealm(args)

        mock_finalize.assert_called_once()
        self.assertTrue(
            any("Coverage check skipped" in line for line in logs.output)
        )

    def test_end_of_series_stop_with_full_coverage_proceeds(self):
        args = self.make_args()
        chapters = {
            1: chapter_html(1),
            2: chapter_html(2),
            3: END_OF_SERIES_HTML,
        }

        with self.assertLogs("fenrirealm.scraper", level="INFO") as logs:
            mock_finalize, _ = self.run_scrape(args, chapters, series_html([1, 2]))

        mock_finalize.assert_called_once()
        self.assertTrue(
            any("Coverage check passed" in line for line in logs.output)
        )

    def test_end_of_series_stop_with_short_coverage_raises(self):
        args = self.make_args()
        chapters = {
            1: chapter_html(1),
            2: chapter_html(2),
            3: END_OF_SERIES_HTML,
        }

        def fake_fetch(url):
            return chapters[int(url.rstrip("/").rsplit("/", 1)[-1])]

        with patch(
            "fenrirealm.scraper.fetch_chapter_html", side_effect=fake_fetch
        ), patch("fenrirealm.scraper.sleep_with_jitter"), patch(
            "fenrirealm.scraper.fetch_series_page_html",
            return_value=series_html([1, 2, 3, 4, 5]),
        ), patch(
            "fenrirealm.scraper.finalize_epub"
        ) as mock_finalize, patch(
            "fenrirealm.scraper.build_epub"
        ) as mock_build:
            with self.assertRaises(ValueError) as ctx:
                fenrir_scraper.scrape_fenrirealm(args)

        message = str(ctx.exception)
        self.assertIn("series page lists 5 chapters", message)
        self.assertIn("2 downloaded", message)
        mock_finalize.assert_not_called()
        mock_build.assert_not_called()


class IntegratedFallbackChainTests(unittest.TestCase):
    def test_solver_failure_browser_challenge_html_then_coverage_aborts(self):
        output_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, output_dir, ignore_errors=True)
        self.addCleanup(fenrir_scraper.configure_flaresolverr, None)
        args = parse_arguments(
            [
                "--source",
                "fenrirealm",
                "--output-dir",
                output_dir,
                "--no-epub",
                "--delay",
                "0",
                "--jitter",
                "0",
                "--flaresolverr",
                "http://example.com:8191",
            ]
        )

        with patch(
            "flaresolverr.requests.post",
            side_effect=requests.exceptions.ConnectionError("solver unreachable"),
        ) as mock_post, patch("flaresolverr.time.sleep"), patch(
            "fenrirealm.fetcher._session"
        ) as browser, patch(
            "fenrirealm.scraper.sleep_with_jitter"
        ), patch(
            "fenrirealm.scraper.fetch_series_page_html",
            return_value=series_html([1, 2, 3, 4, 5]),
        ), patch(
            "fenrirealm.scraper.finalize_epub"
        ) as mock_finalize, patch(
            "fenrirealm.scraper.build_epub"
        ) as mock_build:
            browser.fetch_html.return_value = load_fixture("challenge_page.html")
            with self.assertLogs("fenrirealm.fetcher", level="WARNING") as logs:
                with self.assertRaises(ValueError) as ctx:
                    fenrir_scraper.scrape_fenrirealm(args)

        message = str(ctx.exception)
        self.assertIn("series page lists 5 chapters", message)
        self.assertIn("0 downloaded", message)
        mock_finalize.assert_not_called()
        mock_build.assert_not_called()
        self.assertEqual(browser.fetch_html.call_count, 3)
        self.assertEqual(mock_post.call_count, 21)
        self.assertTrue(any("Falling back" in line for line in logs.output))


if __name__ == "__main__":
    unittest.main()
