"""M2.5 split parity tests.

Covers the thin compatibility entry point, canonical module identities,
documented CLI routing, and the no-Rich boundary around ``novelight``.
"""

import ast
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import cli
import novelight.fetcher as novelight_fetcher
import novelight.scraper as novelight_scraper
import scraper
import ui
from scraper import parse_arguments

ROOT = Path(__file__).resolve().parents[1]

NOVELIGHT_URL = (
    "https://novelight.net/book/"
    "shut-up-malevolent-dragon-i-dont-want-to-have-any-more-children-with-you"
)
FENRIR_URL = "https://fenrirealm.com/series/absolute-regression"
ROYALROAD_URL = "https://www.royalroad.com/fiction/204902/argent-wings"

DOCUMENTED_EXAMPLES: tuple[
    tuple[list[str], str, dict[str, object]], ...
] = (
    (["--info", NOVELIGHT_URL], "novelight", {"fetch_info": NOVELIGHT_URL}),
    (["--info", FENRIR_URL], "fenrirealm", {"fetch_info": FENRIR_URL}),
    (["--info", ROYALROAD_URL], "royalroad", {"fetch_info": ROYALROAD_URL}),
    ([NOVELIGHT_URL], "novelight", {}),
    ([FENRIR_URL], "fenrirealm", {}),
    ([ROYALROAD_URL], "royalroad", {}),
    ([ROYALROAD_URL, "--list-only"], "royalroad", {"list_only": True}),
    ([NOVELIGHT_URL, "--fast"], "novelight", {"fast": True}),
    (
        [FENRIR_URL, "--start", "10", "--max-chapters", "50"],
        "fenrirealm",
        {"start_chapter": 10, "max_chapters": 50},
    ),
    (
        [ROYALROAD_URL, "--max-chapters", "5"],
        "royalroad",
        {"max_chapters": 5},
    ),
    (
        [ROYALROAD_URL, "--no-rr-fallback"],
        "royalroad",
        {"rr_fallback": False},
    ),
    (
        [NOVELIGHT_URL, "--volumes", "1,2"],
        "novelight",
        {"volume_set": {1, 2}},
    ),
    (
        [NOVELIGHT_URL, "--build-only"],
        "novelight",
        {"build_only": True},
    ),
    (
        [NOVELIGHT_URL, "--max-chapters", "10", "--epub-scope", "library"],
        "novelight",
        {"epub_scope": "library", "max_chapters": 10},
    ),
    (
        [
            FENRIR_URL,
            "--title",
            "Absolute Regression: Definitive Edition",
            "--author",
            "Custom Author",
            "--cover",
            "my_custom_cover.jpg",
            "--epub-filename",
            "absolute_regression_v1.epub",
        ],
        "fenrirealm",
        {
            "title": "Absolute Regression: Definitive Edition",
            "author": "Custom Author",
            "cover": "my_custom_cover.jpg",
            "epub_filename": "absolute_regression_v1.epub",
        },
    ),
)


def rich_imports(path):
    """Return the Rich import statements found in a Python source file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(
                alias.name
                for alias in node.names
                if alias.name == "rich" or alias.name.startswith("rich.")
            )
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == "rich" or module.startswith("rich."):
                found.append(module)
    return found


class TestEntryPointSplit(unittest.TestCase):
    def test_scraper_entry_point_is_thin(self):
        lines = (ROOT / "scraper.py").read_text(encoding="utf-8").splitlines()
        self.assertLess(len(lines), 100)

    def test_scraper_keeps_the_compatibility_surface(self):
        self.assertIs(scraper.parse_arguments, cli.parse_arguments)
        self.assertIs(scraper.scrape_novel, cli.scrape_novel)
        self.assertIs(scraper.main, cli.main)
        self.assertIs(
            scraper.scrape_novelight, novelight_scraper.scrape_novelight
        )
        self.assertIs(
            scraper.fetch_chapter_index, novelight_fetcher.fetch_chapter_index
        )
        self.assertIs(
            scraper.display_novel_info_flow, ui.display_novel_info_flow
        )

    def test_direct_adapter_entry_points_remain_available(self):
        self.assertTrue(callable(novelight_scraper.scrape_novelight))
        self.assertTrue(callable(ui.display_novel_info_flow))

    def test_novelight_package_has_no_rich_imports(self):
        offenders = {}
        for path in sorted((ROOT / "novelight").glob("*.py")):
            imports = rich_imports(path)
            if imports:
                offenders[path.name] = imports
        self.assertEqual(offenders, {})

    def test_both_entry_points_serve_help(self):
        for entry_point in ("scraper.py", "cli.py"):
            with self.subTest(entry_point=entry_point):
                result = subprocess.run(
                    [sys.executable, entry_point, "--help"],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("--epub-scope", result.stdout)
                self.assertIn("Workflow capabilities", result.stdout)


class TestDocumentedExampleRouting(unittest.TestCase):
    def test_documented_examples_parse_and_route(self):
        for argv, source, expected in DOCUMENTED_EXAMPLES:
            with self.subTest(argv=argv):
                args = parse_arguments(list(argv))
                self.assertEqual(args.source, source)
                for attribute, value in expected.items():
                    self.assertEqual(getattr(args, attribute), value)

    def test_download_examples_dispatch_to_the_selected_adapter(self):
        cases = (
            (
                [NOVELIGHT_URL],
                "novelight.scraper.scrape_novelight",
            ),
            (
                [FENRIR_URL],
                "fenrirealm.scraper.scrape_fenrirealm",
            ),
            (
                [ROYALROAD_URL],
                "royalroad.scraper.scrape_royalroad",
            ),
        )
        for argv, target in cases:
            with self.subTest(argv=argv):
                args = parse_arguments(list(argv))
                with patch(target) as adapter:
                    cli.scrape_novel(args)
                adapter.assert_called_once_with(args)

    def test_info_examples_dispatch_to_the_shared_display_flow(self):
        for url in (NOVELIGHT_URL, FENRIR_URL, ROYALROAD_URL):
            with self.subTest(url=url):
                args = parse_arguments(["--info", url])
                with patch("cli.display_novel_info_flow") as display:
                    cli.scrape_novel(args)
                display.assert_called_once()


if __name__ == "__main__":
    unittest.main()
