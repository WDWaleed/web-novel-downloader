"""Tests for the one-off Royal Road watermark cleanup script."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.clean_royalroad_watermarks import (
    _highest_chapter_ordinal,
    clean_chapter_file,
    find_fiction_url,
    main,
)

WATERMARK = (
    "Royal Road carries the author's chapter, while this page presents it "
    "without permission. Reading the author's posting helps support their "
    "writing."
)
FICTION_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
CHAPTER_URL = f"{FICTION_URL}/chapter/4350190/chapter-2-beliam"

CHAPTER_HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="next-chapter-url" content="{CHAPTER_URL}">
    <title>Chapter 2 - The Notice</title>
</head>
<body>
<h1>Chapter 2 - The Notice</h1>
<p>Before the notice.</p>
<span class="crandom"><br/>{WATERMARK}<br/></span>
<p>After the notice.</p>
</body>
</html>
"""


class TestCleanRoyalRoadWatermarksScript(unittest.TestCase):
    def make_novel_dir(self, root: Path) -> Path:
        chapters = root / "chapters"
        chapters.mkdir()
        (chapters / "chapter_0001.html").write_text(
            CHAPTER_HTML, encoding="utf-8"
        )
        return root

    def test_cleans_one_file_and_preserves_prose(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            novel_dir = self.make_novel_dir(Path(temp_dir))
            chapter = novel_dir / "chapters" / "chapter_0001.html"

            self.assertEqual(clean_chapter_file(chapter), 1)

            cleaned = chapter.read_text(encoding="utf-8")
            self.assertNotIn(WATERMARK, cleaned)
            self.assertIn("Before the notice.", cleaned)
            self.assertIn("After the notice.", cleaned)
            self.assertFalse((chapter.parent / (chapter.name + ".tmp")).exists())

    def test_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            novel_dir = self.make_novel_dir(Path(temp_dir))
            chapter = novel_dir / "chapters" / "chapter_0001.html"
            original = chapter.read_text(encoding="utf-8")

            self.assertEqual(clean_chapter_file(chapter, dry_run=True), 1)
            self.assertEqual(chapter.read_text(encoding="utf-8"), original)

    def test_finds_fiction_url_from_next_chapter_metadata(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            novel_dir = self.make_novel_dir(Path(temp_dir))
            chapter = novel_dir / "chapters" / "chapter_0001.html"

            self.assertEqual(find_fiction_url([chapter]), FICTION_URL)

    def test_highest_chapter_ordinal_ignores_other_files(self):
        paths = [
            Path("chapters/chapter_0001.html"),
            Path("chapters/chapter_0022.html"),
            Path("chapters/notes.html"),
        ]
        self.assertEqual(_highest_chapter_ordinal(paths), 22)
        self.assertEqual(_highest_chapter_ordinal([]), 0)

    @patch("scripts.clean_royalroad_watermarks.rebuild_epub")
    def test_main_cleans_and_rebuilds_only_saved_chapters(self, rebuild_epub):
        with tempfile.TemporaryDirectory() as temp_dir:
            novel_dir = self.make_novel_dir(Path(temp_dir))

            self.assertEqual(main([str(novel_dir)]), 0)

            chapter = novel_dir / "chapters" / "chapter_0001.html"
            self.assertNotIn(WATERMARK, chapter.read_text(encoding="utf-8"))
            rebuild_epub.assert_called_once()
            self.assertEqual(
                rebuild_epub.call_args.kwargs["max_chapters"], 1
            )

    @patch("scripts.clean_royalroad_watermarks.rebuild_epub")
    def test_main_update_allows_new_chapters(self, rebuild_epub):
        with tempfile.TemporaryDirectory() as temp_dir:
            novel_dir = self.make_novel_dir(Path(temp_dir))

            self.assertEqual(main([str(novel_dir), "--update"]), 0)

            self.assertEqual(
                rebuild_epub.call_args.kwargs["max_chapters"], 0
            )

    @patch("scripts.clean_royalroad_watermarks.rebuild_epub")
    def test_main_no_rebuild_skips_epub(self, rebuild_epub):
        with tempfile.TemporaryDirectory() as temp_dir:
            novel_dir = self.make_novel_dir(Path(temp_dir))

            self.assertEqual(main([str(novel_dir), "--no-rebuild"]), 0)

            rebuild_epub.assert_not_called()


if __name__ == "__main__":
    unittest.main()
