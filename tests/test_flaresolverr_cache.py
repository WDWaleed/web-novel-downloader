"""Cache-content re-validation tests for the fenrirealm resume path.

Drives the real ManifestStore, save_chapter_file, and _is_chapter_cached seams
with temp dirs; only fetch/series/finalize are mocked.
"""

import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from cli import parse_arguments
from fenrirealm import scraper as fenrir_scraper
from fenrirealm.config import SERIES_SLUG
from manifest import ManifestStore, sha256_file
from results import DownloadStatus

GAP_HTML = """
<html><body>
  <h1>404 - Page Not Found</h1>
  <p>The chapter you are looking for does not exist.</p>
</body></html>
"""

FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures", "flaresolverr")


def load_fixture(name):
    with open(os.path.join(FIXTURE_DIR, name), encoding="utf-8") as handle:
        return handle.read()


def large_chapter_html(number):
    paragraph = "<p>" + ("The rain hammers the rooftop and the lantern flickers. " * 40) + "</p>"
    return f"""
    <html><body>
      <div class="chapter-view">
        <div class="text-center"><h2>Chapter {number}</h2></div>
        <div class="reader-area">{paragraph}</div>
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


def chapter_number_of(url):
    return int(url.rstrip("/").rsplit("/", 1)[-1])


class CacheContentValidationTests(unittest.TestCase):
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

    def manifest_store(self):
        return ManifestStore(
            self.output_dir,
            source="fenrirealm",
            source_novel_id=SERIES_SLUG,
            source_url=f"https://example.com/series/{SERIES_SLUG}",
        )

    def seed_chapter(self, number):
        args = self.make_args("--max-chapters", str(number))

        def fake_fetch(url):
            return large_chapter_html(chapter_number_of(url))

        with patch(
            "fenrirealm.scraper.fetch_chapter_html", side_effect=fake_fetch
        ), patch("fenrirealm.scraper.sleep_with_jitter"), patch(
            "fenrirealm.scraper.finalize_epub"
        ):
            fenrir_scraper.scrape_fenrirealm(args)

    def run_resume(self, fetch):
        args = self.make_args()
        with patch(
            "fenrirealm.scraper.fetch_chapter_html", side_effect=fetch
        ), patch("fenrirealm.scraper.sleep_with_jitter"), patch(
            "fenrirealm.scraper.fetch_series_page_html",
            return_value=series_html([1]),
        ), patch(
            "fenrirealm.scraper.finalize_epub"
        ) as mock_finalize:
            fenrir_scraper.scrape_fenrirealm(args)
        return args, mock_finalize

    def test_valid_cached_chapter_is_cached_and_counts_toward_coverage(self):
        self.seed_chapter(1)
        requested = []

        def fake_fetch(url):
            requested.append(chapter_number_of(url))
            return GAP_HTML

        args, mock_finalize = self.run_resume(fake_fetch)

        self.assertNotIn(1, requested)
        mock_finalize.assert_called_once()
        statuses = [chapter.status for chapter in args.run_report.chapters]
        self.assertEqual(statuses[0], DownloadStatus.CACHED)

    def test_poisoned_cached_chapter_is_refetched_and_overwritten(self):
        self.seed_chapter(1)
        store = self.manifest_store()
        path = store.cached_path("1")
        self.assertTrue(path and os.path.isfile(path))

        with open(path, "wb") as handle:
            handle.write(load_fixture("challenge_page.html").encode("utf-8"))
        record = store.manifest.get_chapter("1")
        record.content_hash = sha256_file(path)
        record.byte_size = os.path.getsize(path)
        store.manifest.upsert(record)
        store.save()

        requested = []

        def fake_fetch(url):
            number = chapter_number_of(url)
            requested.append(number)
            return large_chapter_html(number) if number == 1 else GAP_HTML

        args, mock_finalize = self.run_resume(fake_fetch)

        self.assertIn(1, requested)
        mock_finalize.assert_called_once()
        with open(path, "rb") as handle:
            data = handle.read()
        self.assertGreaterEqual(len(data), 1000)
        self.assertIn(b'<meta charset="UTF-8">', data)
        statuses = [chapter.status for chapter in args.run_report.chapters]
        self.assertEqual(statuses[0], DownloadStatus.SAVED)


if __name__ == "__main__":
    unittest.main()
