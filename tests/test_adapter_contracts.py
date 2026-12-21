"""Cross-adapter contract matrix for the three source adapters.

Every case runs offline: source fetchers, cover downloads, and EPUB builds are
replaced with mocks, or the CLI is exercised in a subprocess only for paths
that fail before dispatch.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import config
import fenrirealm.scraper as fenrir_scraper
import royalroad.scraper as royalroad_scraper
import ui as novelight_ui
from epub_builder import save_chapter_file
from manifest import ManifestStore
from parser import Chapter, ChapterMeta
from results import DownloadStatus
from royalroad.parser import RoyalRoadChapterMeta, RoyalRoadNovelInfo
from scraper import parse_arguments, scrape_novel
from source_config import resolve_pacing

ROYALROAD_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
FIXTURE_DIR = Path(__file__).parent / "fixtures" / "royalroad"

ADAPTERS = ("novelight", "fenrirealm", "royalroad")

# Manifest identity each adapter constructs in normal (non-build-only) runs.
ADAPTER_MANIFESTS = {
    "novelight": {
        "novel_id": str(config.BOOK_ID),
        "chapter_ids": ("1001", "1002"),
    },
    "fenrirealm": {
        "novel_id": "absolute-regression",
        "chapter_ids": ("1", "2"),
    },
    "royalroad": {
        "novel_id": "204902",
        "chapter_ids": ("4350007", "4350190"),
    },
}

PACING_EXPECTATIONS = {
    "novelight": (0.5, 0.2, 0.1, 0.05),
    "fenrirealm": (1.5, 0.5, 0.1, 0.05),
    "royalroad": (1.5, 0.5, 0.1, 0.05),
}


def make_meta(chapter_id, ordinal, title=None):
    """Build a shared Novelight-style chapter index entry."""
    title = title or f"Chapter {ordinal}"
    return ChapterMeta(
        chapter_id=str(chapter_id),
        volume=0,
        chapter_number=str(ordinal),
        title=title,
        raw_title=title,
        url=f"https://example.test/chapter/{chapter_id}",
        is_locked=False,
    )


def make_chapter(chapter_id, ordinal, title=None):
    """Build a shared chapter ready for the save pipeline."""
    title = title or f"Chapter {ordinal}"
    meta = make_meta(chapter_id, ordinal, title=title)
    body = f"<p>Body for {title}.</p>" + (
        "<p>Filler paragraph keeping saved files above the cache byte floor.</p>"
        * 20
    )
    return Chapter(
        meta=meta,
        body_html=body,
        display_title=title,
        ordinal=ordinal,
    )


def fenrir_chapter_html(number):
    return f"""
    <html><body>
      <div class="chapter-view">
        <div class="text-center"><h2>Chapter {number}</h2></div>
        <div class="reader-area"><p>Fenrir body {number}.</p></div>
      </div>
    </body></html>
    """


FENRIR_END_HTML = """
<html><body><p>You have reached the end of the series.</p></body></html>
"""


def royalroad_meta(ordinal, chapter_id):
    return RoyalRoadChapterMeta(
        fiction_id="204902",
        fiction_slug="argent-wings",
        chapter_id=str(chapter_id),
        chapter_slug=f"chapter-{ordinal}",
        ordinal=ordinal,
        title=f"Chapter {ordinal}",
        chapter_url=(
            "https://www.royalroad.com/fiction/204902/argent-wings"
            f"/chapter/{chapter_id}/chapter-{ordinal}"
        ),
    )


def royalroad_info(cover_url=""):
    return RoyalRoadNovelInfo(
        url=ROYALROAD_URL,
        title="Contract Fiction",
        author="Contract Author",
        cover_url=cover_url,
        fiction_id="204902",
        fiction_slug="argent-wings",
    )


class AdapterContractCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)

    def novel_dir(self, source):
        path = os.path.join(self.temp_dir, source)
        os.makedirs(path, exist_ok=True)
        return path

    def seed_library(self, source, novel_dir):
        spec = ADAPTER_MANIFESTS[source]
        chapters_dir = os.path.join(novel_dir, "chapters")
        store = ManifestStore(
            novel_dir,
            source=source,
            source_novel_id=spec["novel_id"],
            source_url=f"https://example.test/{source}",
            title="Contract Novel",
            author="Contract Author",
        )
        for ordinal, chapter_id in enumerate(spec["chapter_ids"], start=1):
            save_chapter_file(
                make_chapter(chapter_id, ordinal),
                output_dir=chapters_dir,
                use_volumes=False,
                manifest=store,
            )

    def chapter_path(self, novel_dir, ordinal):
        return os.path.join(
            novel_dir, "chapters", f"chapter_{ordinal:04d}.html"
        )

    def assert_no_network(self, mocks):
        for name, mock in mocks.items():
            if name not in {"build", "rows"}:
                mock.assert_not_called()


class TestBuildOnlyContract(AdapterContractCase):
    PATCH_TARGETS = {
        "novelight": {
            "details": "novelight.scraper.fetch_novel_details",
            "index": "novelight.scraper.fetch_chapter_index",
            "chapter": "novelight.scraper.fetch_json",
            "cover": "novelight.scraper.download_cover_image",
            "build": "novelight.scraper.build_epub",
        },
        "fenrirealm": {
            "chapter": "fenrirealm.scraper.fetch_chapter_html",
            "cover": "fenrirealm.scraper.download_cover_image",
            "build": "fenrirealm.scraper.build_epub",
        },
        "royalroad": {
            "details": "royalroad.scraper.fetch_royalroad_details",
            "chapter": "royalroad.scraper.fetch_chapter_page",
            "cover": "royalroad.scraper.download_cover_image",
            "build": "royalroad.scraper.build_epub",
        },
    }

    def _run(self, source, novel_dir):
        args = parse_arguments(
            [
                "--source",
                source,
                "--output-dir",
                novel_dir,
                "--build-only",
            ]
        )
        with ExitStack() as stack:
            mocks = {
                name: stack.enter_context(patch(target))
                for name, target in self.PATCH_TARGETS[source].items()
            }
            if source == "novelight":
                scrape_novel(args)
            elif source == "fenrirealm":
                fenrir_scraper.scrape_fenrirealm(args)
            else:
                royalroad_scraper.scrape_royalroad(args)
        return mocks

    def test_matrix_compiles_the_saved_library_without_fetches(self):
        for source in ADAPTERS:
            with self.subTest(source=source):
                novel_dir = self.novel_dir(source)
                self.seed_library(source, novel_dir)

                mocks = self._run(source, novel_dir)

                self.assert_no_network(mocks)
                mocks["build"].assert_called_once()
                chapter_files = mocks["build"].call_args.kwargs[
                    "chapter_files"
                ]
                self.assertEqual(
                    [os.path.basename(path) for path in chapter_files],
                    ["chapter_0001.html", "chapter_0002.html"],
                )


class TestListOnlyContract(AdapterContractCase):
    BEHAVIOR = {
        "novelight": "supported",
        "fenrirealm": "rejected",
        "royalroad": "supported",
    }

    def _run_novelight(self, novel_dir):
        args = parse_arguments(
            [
                "--source",
                "novelight",
                "--output-dir",
                novel_dir,
                "--list-only",
                "--delay",
                "0",
                "--jitter",
                "0",
            ]
        )
        with ExitStack() as stack:
            mocks = {
                "index": stack.enter_context(
                    patch(
                        "novelight.scraper.fetch_chapter_index",
                        return_value=[make_meta("1001", 1), make_meta("1002", 2)],
                    )
                ),
                "chapter": stack.enter_context(
                    patch("novelight.scraper.fetch_json")
                ),
                "cover": stack.enter_context(
                    patch("novelight.scraper.download_cover_image")
                ),
                "build": stack.enter_context(patch("novelight.scraper.build_epub")),
            }
            scrape_novel(args)
        return mocks

    def _run_royalroad(self, novel_dir):
        args = parse_arguments(
            [ROYALROAD_URL, "--output-dir", novel_dir, "--list-only"]
        )
        with ExitStack() as stack:
            details = stack.enter_context(
                patch(
                    "royalroad.scraper.fetch_royalroad_details",
                    return_value=(
                        royalroad_info(),
                        [royalroad_meta(1, "4350007"), royalroad_meta(2, "4350190")],
                    ),
                )
            )
            chapter = stack.enter_context(
                patch("royalroad.scraper.fetch_chapter_page")
            )
            cover = stack.enter_context(
                patch("royalroad.scraper.download_cover_image")
            )
            build = stack.enter_context(
                patch("royalroad.scraper.build_epub")
            )
            royalroad_scraper.scrape_royalroad(args)
        return {
            "index": details,
            "chapter": chapter,
            "cover": cover,
            "build": build,
        }

    def _assert_no_side_effects(self, novel_dir, mocks):
        self.assertFalse(os.path.exists(os.path.join(novel_dir, "chapters")))
        self.assertFalse(
            os.path.exists(os.path.join(novel_dir, "manifest.json"))
        )
        self.assert_no_network(
            {name: mock for name, mock in mocks.items() if name != "index"}
        )
        mocks["build"].assert_not_called()

    def test_matrix_lists_without_downloads_or_writes(self):
        runners = {
            "novelight": self._run_novelight,
            "royalroad": self._run_royalroad,
        }
        for source in ADAPTERS:
            with self.subTest(source=source):
                novel_dir = self.novel_dir(source)
                behavior = self.BEHAVIOR[source]
                if behavior == "rejected":
                    args = argparse.Namespace(
                        url=None,
                        title=None,
                        author=None,
                        epub_filename=None,
                        output_dir=novel_dir,
                        list_only=True,
                        build_only=False,
                    )
                    with patch(
                        "fenrirealm.scraper.fetch_chapter_html"
                    ) as mock_fetch:
                        with self.assertRaises(ValueError):
                            fenrir_scraper.scrape_fenrirealm(args)
                    mock_fetch.assert_not_called()
                    self.assertFalse(
                        os.path.exists(os.path.join(novel_dir, "chapters"))
                    )
                    continue

                mocks = runners[source](novel_dir)
                self.assertEqual(mocks["index"].call_count, 1)
                self._assert_no_side_effects(novel_dir, mocks)


class TestErrorContinuationContract(AdapterContractCase):
    def _run_novelight(self, novel_dir):
        args = parse_arguments(
            [
                "--source",
                "novelight",
                "--output-dir",
                novel_dir,
                "--no-epub",
                "--delay",
                "0",
                "--jitter",
                "0",
            ]
        )
        with ExitStack() as stack:
            stack.enter_context(
                patch(
                    "novelight.scraper.fetch_chapter_index",
                    return_value=[make_meta("1001", 1), make_meta("1002", 2)],
                )
            )
            stack.enter_context(
                patch(
                    "novelight.scraper.fetch_json",
                    side_effect=[
                        RuntimeError("malformed chapter"),
                        {"content": "<p>Second chapter prose.</p>"},
                    ],
                )
            )
            stack.enter_context(patch("novelight.scraper.download_cover_image"))
            stack.enter_context(patch("novelight.scraper.build_epub"))
            table = stack.enter_context(
                patch(
                    "ui._build_chapter_table",
                    wraps=novelight_ui._build_chapter_table,
                )
            )
            scrape_novel(args)
        return table.call_args.args[0]

    def _run_fenrirealm(self, novel_dir):
        args = parse_arguments(
            [
                "--source",
                "fenrirealm",
                "--output-dir",
                novel_dir,
                "--no-epub",
                "--max-chapters",
                "1",
                "--delay",
                "0",
                "--jitter",
                "0",
            ]
        )
        with ExitStack() as stack:
            stack.enter_context(
                patch(
                    "fenrirealm.scraper.fetch_chapter_html",
                    side_effect=[
                        RuntimeError("malformed chapter"),
                        fenrir_chapter_html(2),
                    ],
                )
            )
            stack.enter_context(patch("fenrirealm.scraper.sleep_with_jitter"))
            build = stack.enter_context(patch("fenrirealm.scraper.build_epub"))
            with self.assertRaises(ValueError) as ctx:
                fenrir_scraper.scrape_fenrirealm(args)
        return args, ctx.exception, build

    def _run_royalroad(self, novel_dir):
        chapter_html = (
            FIXTURE_DIR / "chapter_argent_wings.html"
        ).read_text(encoding="utf-8")
        args = parse_arguments(
            [ROYALROAD_URL, "--output-dir", novel_dir, "--no-epub"]
        )
        with ExitStack() as stack:
            stack.enter_context(
                patch(
                    "royalroad.scraper.fetch_royalroad_details",
                    return_value=(
                        royalroad_info(),
                        [royalroad_meta(1, "4350007"), royalroad_meta(2, "4350190")],
                    ),
                )
            )
            stack.enter_context(
                patch(
                    "royalroad.scraper.fetch_chapter_page",
                    side_effect=[
                        RuntimeError("malformed chapter"),
                        chapter_html,
                    ],
                )
            )
            stack.enter_context(
                patch("royalroad.scraper.download_cover_image", return_value=None)
            )
            stack.enter_context(patch("royalroad.scraper.build_epub"))
            table = stack.enter_context(
                patch(
                    "royalroad.scraper._build_summary_table",
                    wraps=royalroad_scraper._build_summary_table,
                )
            )
            royalroad_scraper.scrape_royalroad(args)
        return table.call_args.args[0]

    def test_matrix_records_error_and_downloads_the_next_chapter(self):
        runners = {
            "novelight": self._run_novelight,
            "royalroad": self._run_royalroad,
        }
        expected_statuses = [DownloadStatus.ERROR, DownloadStatus.SAVED]

        for source in runners:
            with self.subTest(source=source):
                novel_dir = self.novel_dir(source)
                results = runners[source](novel_dir)

                self.assertEqual(
                    [chapter.status for chapter in results],
                    expected_statuses,
                )
                self.assertEqual(
                    [chapter.status.value for chapter in results],
                    ["error", "saved"],
                )
                self.assertFalse(
                    os.path.exists(self.chapter_path(novel_dir, 1))
                )
                self.assertTrue(
                    os.path.exists(self.chapter_path(novel_dir, 2))
                )

    def test_fenrirealm_fetch_error_aborts_run_without_partial_epub(self):
        novel_dir = self.novel_dir("fenrirealm")
        args, error, build = self._run_fenrirealm(novel_dir)

        self.assertIn("malformed chapter", str(error))
        self.assertIn("Aborting run; no partial EPUB was compiled.", str(error))
        self.assertEqual(
            [chapter.status for chapter in args.run_report.chapters],
            [DownloadStatus.ERROR],
        )
        self.assertIn("malformed chapter", args.run_report.chapters[0].error)
        self.assertFalse(os.path.exists(self.chapter_path(novel_dir, 1)))
        self.assertFalse(os.path.exists(self.chapter_path(novel_dir, 2)))
        build.assert_not_called()


class TestPacingContract(unittest.TestCase):
    def test_matrix_resolves_source_local_defaults_and_fast_mode(self):
        for source in ADAPTERS:
            with self.subTest(source=source):
                normal_delay, normal_jitter, fast_delay, fast_jitter = (
                    PACING_EXPECTATIONS[source]
                )
                self.assertEqual(
                    resolve_pacing(source),
                    (normal_delay, normal_jitter),
                )
                self.assertEqual(
                    resolve_pacing(source, fast_mode=True),
                    (fast_delay, fast_jitter),
                )

    def test_explicit_overrides_win_for_every_source(self):
        for source in ADAPTERS:
            with self.subTest(source=source):
                self.assertEqual(
                    resolve_pacing(
                        source,
                        fast_mode=True,
                        delay=0.0,
                        jitter=0.25,
                    ),
                    (0.0, 0.25),
                )


class TestEmptySelectionContract(AdapterContractCase):
    def _run_novelight(self, novel_dir):
        args = parse_arguments(
            [
                "--source",
                "novelight",
                "--output-dir",
                novel_dir,
                "--start-chapter",
                "99",
                "--no-epub",
                "--delay",
                "0",
                "--jitter",
                "0",
            ]
        )
        with ExitStack() as stack:
            stack.enter_context(
                patch(
                    "novelight.scraper.fetch_chapter_index",
                    return_value=[make_meta("1001", 1), make_meta("1002", 2)],
                )
            )
            chapter = stack.enter_context(patch("novelight.scraper.fetch_json"))
            cover = stack.enter_context(
                patch("novelight.scraper.download_cover_image")
            )
            build = stack.enter_context(patch("novelight.scraper.build_epub"))
            scrape_novel(args)
        return chapter, cover, build

    def _run_fenrirealm(self, novel_dir):
        args = parse_arguments(
            [
                "--source",
                "fenrirealm",
                "--output-dir",
                novel_dir,
                "--start-chapter",
                "10",
                "--max-chapters",
                "1",
                "--no-epub",
                "--delay",
                "0",
                "--jitter",
                "0",
            ]
        )
        with ExitStack() as stack:
            chapter = stack.enter_context(
                patch(
                    "fenrirealm.scraper.fetch_chapter_html",
                    return_value=FENRIR_END_HTML,
                )
            )
            cover = stack.enter_context(
                patch("fenrirealm.scraper.download_cover_image")
            )
            build = stack.enter_context(patch("fenrirealm.scraper.build_epub"))
            fenrir_scraper.scrape_fenrirealm(args)
        return chapter, cover, build

    def _run_royalroad(self, novel_dir):
        args = parse_arguments(
            [
                ROYALROAD_URL,
                "--output-dir",
                novel_dir,
                "--start-chapter",
                "99",
                "--no-epub",
            ]
        )
        with ExitStack() as stack:
            stack.enter_context(
                patch(
                    "royalroad.scraper.fetch_royalroad_details",
                    return_value=(
                        royalroad_info(),
                        [royalroad_meta(1, "4350007"), royalroad_meta(2, "4350190")],
                    ),
                )
            )
            chapter = stack.enter_context(
                patch("royalroad.scraper.fetch_chapter_page")
            )
            cover = stack.enter_context(
                patch("royalroad.scraper.download_cover_image")
            )
            build = stack.enter_context(
                patch("royalroad.scraper.build_epub")
            )
            royalroad_scraper.scrape_royalroad(args)
        return chapter, cover, build

    def test_matrix_empty_selection_downloads_nothing_and_builds_nothing(self):
        runners = {
            "novelight": self._run_novelight,
            "fenrirealm": self._run_fenrirealm,
            "royalroad": self._run_royalroad,
        }
        creates_chapters_dir = {
            "novelight": False,
            "fenrirealm": True,
            "royalroad": False,
        }
        # Fenrir has no index selection: it must fetch its start URL once to
        # discover the explicit end-of-series marker before stopping.
        chapter_fetches = {
            "novelight": 0,
            "fenrirealm": 1,
            "royalroad": 0,
        }

        for source in ADAPTERS:
            with self.subTest(source=source):
                novel_dir = self.novel_dir(source)
                chapter, cover, build = runners[source](novel_dir)

                self.assertEqual(
                    chapter.call_count, chapter_fetches[source]
                )
                cover.assert_not_called()
                build.assert_not_called()
                existing = (
                    os.listdir(os.path.join(novel_dir, "chapters"))
                    if os.path.isdir(os.path.join(novel_dir, "chapters"))
                    else []
                )
                self.assertEqual(existing, [])
                self.assertEqual(
                    os.path.isdir(os.path.join(novel_dir, "chapters")),
                    creates_chapters_dir[source],
                )


class TestCacheIdentityContract(AdapterContractCase):
    def test_matrix_reuses_manifest_records_without_fetching(self):
        for source in ADAPTERS:
            with self.subTest(source=source):
                novel_dir = self.novel_dir(source)
                self.seed_library(source, novel_dir)
                spec = ADAPTER_MANIFESTS[source]

                if source == "novelight":
                    args = parse_arguments(
                        [
                            "--source",
                            "novelight",
                            "--output-dir",
                            novel_dir,
                            "--no-epub",
                            "--max-chapters",
                            "2",
                            "--delay",
                            "0",
                            "--jitter",
                            "0",
                        ]
                    )
                    with ExitStack() as stack:
                        stack.enter_context(
                            patch(
                                "novelight.scraper.fetch_chapter_index",
                                return_value=[
                                    make_meta(
                                        chapter_id, ordinal
                                    )
                                    for ordinal, chapter_id in enumerate(
                                        spec["chapter_ids"], start=1
                                    )
                                ],
                            )
                        )
                        chapter = stack.enter_context(
                            patch(
                                "novelight.scraper.fetch_json",
                                side_effect=AssertionError("cache miss"),
                            )
                        )
                        stack.enter_context(
                            patch("novelight.scraper.download_cover_image")
                        )
                        stack.enter_context(patch("novelight.scraper.build_epub"))
                        scrape_novel(args)
                elif source == "fenrirealm":
                    args = parse_arguments(
                        [
                            "--source",
                            "fenrirealm",
                            "--output-dir",
                            novel_dir,
                            "--no-epub",
                            "--max-chapters",
                            "2",
                            "--delay",
                            "0",
                            "--jitter",
                            "0",
                        ]
                    )
                    with ExitStack() as stack:
                        chapter = stack.enter_context(
                            patch(
                                "fenrirealm.scraper.fetch_chapter_html",
                                side_effect=AssertionError("cache miss"),
                            )
                        )
                        stack.enter_context(
                            patch("fenrirealm.scraper.download_cover_image")
                        )
                        stack.enter_context(
                            patch("fenrirealm.scraper.build_epub")
                        )
                        fenrir_scraper.scrape_fenrirealm(args)
                else:
                    args = parse_arguments(
                        [ROYALROAD_URL, "--output-dir", novel_dir, "--no-epub"]
                    )
                    with ExitStack() as stack:
                        stack.enter_context(
                            patch(
                                "royalroad.scraper.fetch_royalroad_details",
                                return_value=(
                                    royalroad_info(),
                                    [
                                        royalroad_meta(
                                            ordinal, chapter_id
                                        )
                                        for ordinal, chapter_id in enumerate(
                                            spec["chapter_ids"], start=1
                                        )
                                    ],
                                ),
                            )
                        )
                        chapter = stack.enter_context(
                            patch(
                                "royalroad.scraper.fetch_chapter_page",
                                side_effect=AssertionError("cache miss"),
                            )
                        )
                        stack.enter_context(
                            patch(
                                "royalroad.scraper.download_cover_image",
                                return_value=None,
                            )
                        )
                        stack.enter_context(
                            patch("royalroad.scraper.build_epub")
                        )
                        royalroad_scraper.scrape_royalroad(args)

                chapter.assert_not_called()
                self.assertTrue(
                    os.path.exists(self.chapter_path(novel_dir, 1))
                )
                self.assertTrue(
                    os.path.exists(self.chapter_path(novel_dir, 2))
                )


class TestCliContractSubprocess(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[1]

    def _run(self, *args):
        return subprocess.run(
            [sys.executable, "scraper.py", *args],
            cwd=self.ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )

    def test_help_exits_zero_and_documents_the_workflow_contract(self):
        result = self._run("--help")

        self.assertEqual(result.returncode, 0)
        self.assertIn("--epub-scope", result.stdout)
        self.assertIn("Workflow capabilities", result.stdout)

    def test_invalid_combinations_exit_two_without_a_traceback(self):
        cases = (
            ("--source", "fenrirealm", "--list-only"),
            (ROYALROAD_URL, "--volumes", "1"),
            ("--build-only", "--epub-scope", "selected"),
            ("--book-id", "999"),
            ("--start-chapter", "0"),
            ("--volumes", "1,x"),
        )

        for case in cases:
            with self.subTest(args=case):
                result = self._run(*case)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
