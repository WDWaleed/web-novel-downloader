"""M2.4 matrix tests for the source registry and shared workflow helpers.

Each case mirrors the metadata shape one adapter produces, so a drift in
defaults, cover precedence, or EPUB finalization is caught without network or
browser work.
"""

import argparse
import os
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock

from rich.console import Console

import config
import fenrirealm.config as fenrir_config
import fenrirealm.scraper as fenrir_scraper
import novelight.scraper as novelight_scraper
import royalroad.config as royalroad_config
import royalroad.scraper as royalroad_scraper
from source_config import (
    SOURCE_CONFIGS,
    SourceConfig,
    get_source_config,
    resolve_pacing,
)
from utils import slugify
from workflow import (
    SOURCE_CAPABILITIES,
    EpubMetadata,
    finalize_epub,
    resolve_cover,
    resolve_run_context,
)

ROYALROAD_URL = "https://www.royalroad.com/fiction/204902/argent-wings"

SOURCE_DEFAULTS = {
    "novelight": {
        "base_url": config.BASE_URL,
        "title": config.BOOK_TITLE,
        "author": config.BOOK_AUTHOR or "Unknown",
        "slug": config.BOOK_SLUG,
        "normal": (config.REQUEST_DELAY, config.REQUEST_JITTER),
        "fast": (config.FAST_DELAY, config.FAST_JITTER),
        "profile": None,
        "capabilities": {
            "build_only": True,
            "list_only": True,
            "volumes": True,
            "free_only": True,
            "updates": True,
            "start": True,
            "max": True,
        },
    },
    "fenrirealm": {
        "base_url": fenrir_config.BASE_URL,
        "title": fenrir_config.SERIES_TITLE,
        "author": fenrir_config.SERIES_AUTHOR,
        "slug": fenrir_config.SERIES_SLUG,
        "normal": (fenrir_config.REQUEST_DELAY, fenrir_config.REQUEST_JITTER),
        "fast": (fenrir_config.FAST_DELAY, fenrir_config.FAST_JITTER),
        "profile": fenrir_config.USER_DATA_DIR,
        "capabilities": {
            "build_only": True,
            "list_only": False,
            "volumes": False,
            "free_only": False,
            "updates": False,
            "start": True,
            "max": True,
        },
    },
    "royalroad": {
        "base_url": royalroad_config.BASE_URL,
        "title": "",
        "author": "",
        "slug": "royalroad",
        "normal": (royalroad_config.REQUEST_DELAY, royalroad_config.REQUEST_JITTER),
        "fast": (royalroad_config.FAST_DELAY, royalroad_config.FAST_JITTER),
        "profile": royalroad_config.BROWSER_PROFILE_DIR,
        "capabilities": {
            "build_only": True,
            "list_only": True,
            "volumes": False,
            "free_only": False,
            "updates": True,
            "start": True,
            "max": True,
        },
    },
}


class TestSourceRegistry(unittest.TestCase):
    def test_registry_matches_each_source_config_module(self):
        self.assertEqual(set(SOURCE_CONFIGS), set(SOURCE_DEFAULTS))
        for source, expected in SOURCE_DEFAULTS.items():
            with self.subTest(source=source):
                entry = get_source_config(source)
                self.assertIsInstance(entry, SourceConfig)
                self.assertEqual(entry.name, source)
                self.assertTrue(entry.display_name)
                self.assertEqual(entry.base_url, expected["base_url"])
                self.assertEqual(entry.default_title, expected["title"])
                self.assertEqual(entry.default_author, expected["author"])
                self.assertEqual(entry.default_slug, expected["slug"])
                self.assertEqual(
                    (entry.request_delay, entry.request_jitter),
                    expected["normal"],
                )
                self.assertEqual(
                    (entry.fast_delay, entry.fast_jitter),
                    expected["fast"],
                )
                self.assertEqual(entry.browser_profile, expected["profile"])
                self.assertEqual(
                    entry.capabilities.as_dict(), expected["capabilities"]
                )

    def test_capability_compatibility_table_is_generated_from_registry(self):
        for source, entry in SOURCE_CONFIGS.items():
            with self.subTest(source=source):
                self.assertEqual(
                    SOURCE_CAPABILITIES[source],
                    entry.capabilities.as_dict(),
                )

    def test_pacing_matrix_matches_adapter_wrappers(self):
        from fenrirealm.fetcher import resolve_pacing as fenrir_resolve_pacing
        from royalroad.fetcher import resolve_pacing as royalroad_resolve_pacing

        wrappers = {
            "fenrirealm": fenrir_resolve_pacing,
            "royalroad": royalroad_resolve_pacing,
        }
        for source in SOURCE_CONFIGS:
            normal, fast = (
                SOURCE_DEFAULTS[source]["normal"],
                SOURCE_DEFAULTS[source]["fast"],
            )
            with self.subTest(source=source):
                self.assertEqual(resolve_pacing(source), normal)
                self.assertEqual(resolve_pacing(source, fast_mode=True), fast)
                self.assertEqual(
                    resolve_pacing(
                        source,
                        fast_mode=True,
                        delay=0.0,
                        jitter=0.25,
                    ),
                    (0.0, 0.25),
                )
                if source in wrappers:
                    self.assertEqual(
                        wrappers[source](
                            fast_mode=True, delay=2.5, jitter=0.25
                        ),
                        resolve_pacing(
                            source,
                            fast_mode=True,
                            delay=2.5,
                            jitter=0.25,
                        ),
                    )

    def test_unknown_source_is_rejected(self):
        with self.assertRaises(ValueError):
            get_source_config("unknown")
        with self.assertRaises(ValueError):
            resolve_pacing("unknown")

    def test_all_adapters_call_the_same_epub_finalizer(self):
        self.assertIs(novelight_scraper.finalize_epub, finalize_epub)
        self.assertIs(fenrir_scraper.finalize_epub, finalize_epub)
        self.assertIs(royalroad_scraper.finalize_epub, finalize_epub)


class WorkflowHelperTestCase(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.test_dir, ignore_errors=True)
        self.chapters_dir = os.path.join(self.test_dir, "chapters")

    def make_args(self, **overrides):
        values = {
            "title": None,
            "author": None,
            "epub_filename": None,
            "output_dir": self.test_dir,
            "cover": None,
            "cover_url": None,
            "url": None,
            "lang": "en",
            "css": None,
            "force": False,
            "fast": False,
            "no_epub": False,
            "build_only": False,
            "epub_scope": None,
            "rr_fallback": True,
            "rr_headless": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def write_chapter(self, name="chapter_0001.html", body="<p>One</p>"):
        os.makedirs(self.chapters_dir, exist_ok=True)
        path = os.path.join(self.chapters_dir, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(body)
        return path


class TestRunContextMatrix(WorkflowHelperTestCase):
    def test_novelight_defaults_are_unchanged(self):
        args = self.make_args()
        context = resolve_run_context(
            args,
            source="novelight",
            default_slug=config.BOOK_SLUG,
            default_title=config.BOOK_TITLE,
            default_author=config.BOOK_AUTHOR or "Unknown",
        )

        self.assertEqual(context.slug, config.BOOK_SLUG)
        self.assertEqual(args.title, config.BOOK_TITLE)
        self.assertEqual(args.author, config.BOOK_AUTHOR or "Unknown")
        self.assertEqual(args.output_dir, self.test_dir)
        self.assertEqual(context.chapters_dir, self.chapters_dir)
        self.assertEqual(
            args.epub_filename, f"{slugify(config.BOOK_TITLE)}.epub"
        )

    def test_fenrir_defaults_are_unchanged(self):
        url = f"{fenrir_config.BASE_URL}/series/{fenrir_config.SERIES_SLUG}"
        args = self.make_args(url=url)
        context = resolve_run_context(
            args,
            source="fenrirealm",
            default_slug=fenrir_config.SERIES_SLUG,
            default_title=fenrir_config.SERIES_TITLE,
            default_author=fenrir_config.SERIES_AUTHOR,
            url=url,
        )

        self.assertEqual(context.slug, fenrir_config.SERIES_SLUG)
        self.assertEqual(args.title, fenrir_config.SERIES_TITLE)
        self.assertEqual(args.author, fenrir_config.SERIES_AUTHOR)
        self.assertEqual(
            args.epub_filename,
            f"{slugify(fenrir_config.SERIES_TITLE)}.epub",
        )

    def test_royalroad_discovered_metadata_wins_over_defaults(self):
        args = self.make_args(url=ROYALROAD_URL)
        context = resolve_run_context(
            args,
            source="royalroad",
            discovered_title="Argent Wings",
            discovered_author="GhostReaper",
            default_title="argent-wings",
            url=ROYALROAD_URL,
        )

        self.assertEqual(context.slug, "argent-wings")
        self.assertEqual(args.title, "Argent Wings")
        self.assertEqual(args.author, "GhostReaper")
        self.assertEqual(args.epub_filename, "argent-wings.epub")

    def test_royalroad_title_fallback_matches_previous_behavior(self):
        args = self.make_args(url="https://example.test/fiction-page")
        context = resolve_run_context(
            args,
            source="royalroad",
            discovered_title="",
            discovered_author="",
            default_title="Royal Road Fiction",
            url=args.url,
        )

        self.assertEqual(context.slug, "royal-road-fiction")
        self.assertEqual(args.title, "Royal Road Fiction")
        self.assertEqual(args.author, "Unknown")
        self.assertEqual(args.epub_filename, "royal-road-fiction.epub")

    def test_explicit_metadata_is_never_overwritten(self):
        for source in SOURCE_CONFIGS:
            with self.subTest(source=source):
                args = self.make_args(
                    title="Custom Title",
                    author="Custom Author",
                    epub_filename="custom.epub",
                    url=ROYALROAD_URL if source == "royalroad" else None,
                )
                context = resolve_run_context(
                    args,
                    source=source,
                    default_slug=SOURCE_DEFAULTS[source]["slug"],
                    default_title=SOURCE_DEFAULTS[source]["title"],
                    default_author=SOURCE_DEFAULTS[source]["author"],
                    url=args.url,
                )

                self.assertEqual(args.title, "Custom Title")
                self.assertEqual(args.author, "Custom Author")
                self.assertEqual(args.epub_filename, "custom.epub")
                self.assertEqual(context.epub_filename, "custom.epub")


class TestCoverMatrix(WorkflowHelperTestCase):
    def test_explicit_cover_short_circuits_download_for_every_source(self):
        for source in SOURCE_CONFIGS:
            with self.subTest(source=source):
                args = self.make_args(cover="explicit.png")
                download = MagicMock()
                result = resolve_cover(
                    args,
                    source=source,
                    cover_url="https://example.test/cover.jpg",
                    download=download,
                )

                self.assertEqual(result, "explicit.png")
                self.assertEqual(args.cover, "explicit.png")
                download.assert_not_called()

    def test_download_forwards_context_and_sets_cover_for_every_source(self):
        for source in SOURCE_CONFIGS:
            with self.subTest(source=source):
                args = self.make_args(force=True)
                context = object()
                download = MagicMock(
                    return_value=os.path.join(self.test_dir, "cover.jpg")
                )
                result = resolve_cover(
                    args,
                    source=source,
                    cover_url="https://example.test/cover.jpg",
                    download=download,
                    browser_context=context,
                )

                self.assertEqual(
                    result, os.path.join(self.test_dir, "cover.jpg")
                )
                self.assertEqual(args.cover, result)
                download.assert_called_once_with(
                    cover_url="https://example.test/cover.jpg",
                    dest_dir=self.test_dir,
                    force=True,
                    browser_context=context,
                )

    def test_failed_download_falls_back_to_existing_cover(self):
        cover_path = os.path.join(self.test_dir, "cover.png")
        with open(cover_path, "wb") as handle:
            handle.write(b"image")
        args = self.make_args()
        download = MagicMock(side_effect=RuntimeError("blocked"))

        result = resolve_cover(
            args,
            source="Novelight",
            cover_url="https://example.test/cover.jpg",
            download=download,
        )

        self.assertEqual(result, cover_path)
        self.assertEqual(args.cover, cover_path)

    def test_no_existing_cover_fallback_returns_none(self):
        args = self.make_args()
        download = MagicMock(side_effect=RuntimeError("blocked"))

        result = resolve_cover(
            args,
            source="Royal Road",
            cover_url="https://example.test/cover.jpg",
            download=download,
            fallback_to_existing=False,
        )

        self.assertIsNone(result)
        self.assertIsNone(args.cover)

    def test_missing_cover_url_uses_existing_cover_only_when_asked(self):
        cover_path = os.path.join(self.test_dir, "cover.jpg")
        with open(cover_path, "wb") as handle:
            handle.write(b"image")

        args = self.make_args()
        download = MagicMock()
        self.assertEqual(
            resolve_cover(
                args,
                source="Fenrir Realm",
                cover_url="",
                download=download,
            ),
            cover_path,
        )
        download.assert_not_called()

        args = self.make_args()
        self.assertIsNone(
            resolve_cover(
                args,
                source="Royal Road",
                cover_url="",
                download=download,
                fallback_to_existing=False,
            )
        )


class TestEpubFinalizerMatrix(WorkflowHelperTestCase):
    def test_each_adapter_metadata_shape_reaches_build_unchanged(self):
        chapter_path = self.write_chapter()
        metadata_cases = {
            "novelight": EpubMetadata(
                title=config.BOOK_TITLE,
                author="Novelight Author",
                filename="novelight.epub",
                language="en",
                description="Novelight description",
                cover_image=os.path.join(self.test_dir, "cover.jpg"),
                css_file=os.path.join(self.test_dir, "style.css"),
                use_volumes=True,
            ),
            "fenrirealm": EpubMetadata(
                title=fenrir_config.SERIES_TITLE,
                author=fenrir_config.SERIES_AUTHOR,
                filename="fenrirealm.epub",
                language="en",
                cover_image=os.path.join(self.test_dir, "cover.jpg"),
            ),
            "royalroad": EpubMetadata(
                title="Argent Wings",
                author="GhostReaper",
                filename="royalroad.epub",
                language="en",
                description="Royal Road description",
                cover_image=os.path.join(self.test_dir, "cover.jpg"),
            ),
        }

        for source, metadata in metadata_cases.items():
            with self.subTest(source=source):
                args = self.make_args()
                build = MagicMock(return_value=f"{source}.epub")

                result = finalize_epub(
                    args,
                    self.chapters_dir,
                    selected_files=[chapter_path],
                    metadata=metadata,
                    build=build,
                    console=Console(quiet=True),
                )

                self.assertEqual(result, f"{source}.epub")
                build.assert_called_once_with(
                    chapter_files=[chapter_path],
                    output_dir=self.test_dir,
                    epub_filename=metadata.filename,
                    book_title=metadata.title,
                    book_author=metadata.author,
                    book_language=metadata.language,
                    book_description=metadata.description,
                    cover_image=metadata.cover_image,
                    css_file=metadata.css_file,
                    use_volumes=metadata.use_volumes,
                )

    def test_library_scope_compiles_every_saved_chapter(self):
        first = self.write_chapter("chapter_0001.html")
        second = self.write_chapter("chapter_0002.html")

        args = self.make_args(build_only=True)
        build = MagicMock(return_value="library.epub")
        result = finalize_epub(
            args,
            self.chapters_dir,
            selected_files=[],
            metadata=EpubMetadata(
                title="Library Novel",
                author="Library Author",
                filename="library.epub",
            ),
            build=build,
            console=Console(quiet=True),
        )

        self.assertEqual(result, "library.epub")
        self.assertEqual(
            build.call_args.kwargs["chapter_files"], [first, second]
        )

    def test_selected_scope_drops_missing_and_empty_files(self):
        existing = self.write_chapter()
        empty = self.write_chapter("chapter_0002.html", body="")
        missing = os.path.join(self.chapters_dir, "chapter_0003.html")

        args = self.make_args()
        build = MagicMock(return_value="selected.epub")
        finalize_epub(
            args,
            self.chapters_dir,
            selected_files=[existing, empty, missing],
            metadata=EpubMetadata(
                title="Selected Novel",
                author="Selected Author",
                filename="selected.epub",
            ),
            build=build,
            console=Console(quiet=True),
        )

        self.assertEqual(build.call_args.kwargs["chapter_files"], [existing])

    def test_no_epub_and_empty_selection_skip_build(self):
        args = self.make_args(no_epub=True)
        build = MagicMock()
        self.assertIsNone(
            finalize_epub(
                args,
                self.chapters_dir,
                selected_files=[self.write_chapter()],
                metadata=EpubMetadata("Title", "Author", "book.epub"),
                build=build,
                console=Console(quiet=True),
            )
        )
        build.assert_not_called()

        args = self.make_args()
        self.assertIsNone(
            finalize_epub(
                args,
                self.chapters_dir,
                selected_files=[],
                metadata=EpubMetadata("Title", "Author", "book.epub"),
                build=build,
                console=Console(quiet=True),
            )
        )
        build.assert_not_called()

    def test_build_failure_propagates(self):
        args = self.make_args()
        build = MagicMock(side_effect=RuntimeError("pandoc failed"))

        with self.assertRaises(RuntimeError):
            finalize_epub(
                args,
                self.chapters_dir,
                selected_files=[self.write_chapter()],
                metadata=EpubMetadata("Title", "Author", "book.epub"),
                build=build,
                console=Console(quiet=True),
            )


if __name__ == "__main__":
    unittest.main()
