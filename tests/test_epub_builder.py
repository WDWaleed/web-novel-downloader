"""
Unit tests for the epub_builder module.
"""

import os
import re
import shutil
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

from bs4 import BeautifulSoup

from epub_builder import (
    build_epub,
    extract_next_url_from_file,
    get_saved_chapter_files,
    sanitize_saved_chapter_file,
    save_chapter_file,
    write_pandoc_defaults,
)
from parser import Chapter


class TestEpubBuilder(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_save_chapter_file(self):
        chapter = Chapter(
            number=1,
            raw_title="1 Intro",
            display_title="Chapter 1: Intro",
            body_html="<p>Story begins here.</p>",
            next_url="https://www.lolobun.com/n/5320155/7173976",
        )
        saved_path = save_chapter_file(chapter, output_dir=self.test_dir)
        self.assertTrue(os.path.exists(saved_path))
        with open(saved_path, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("<h1>Chapter 1: Intro</h1>", content)
        self.assertIn("<p>Story begins here.</p>", content)
        self.assertIn('name="next-chapter-url"', content)

        # Test extract_next_url_from_file
        extracted_url = extract_next_url_from_file(saved_path)
        self.assertEqual(extracted_url, "https://www.lolobun.com/n/5320155/7173976")

    def test_save_chapter_file_escapes_title_and_next_url(self):
        """Titles and next-chapter URLs are escaped so markup cannot be corrupted."""
        chapter = Chapter(
            number=1,
            raw_title="1 A & B",
            display_title='Ch. 1 - A & B <C> "D"',
            body_html="<p>Body text.</p>",
            next_url='https://example.com/chapter?x=1&y="2"',
        )
        saved_path = save_chapter_file(chapter, output_dir=self.test_dir)
        with open(saved_path, encoding="utf-8") as f:
            content = f.read()

        escaped_title = 'Ch. 1 - A &amp; B &lt;C&gt; &quot;D&quot;'
        self.assertIn(f"<title>{escaped_title}</title>", content)
        self.assertIn(f"<h1>{escaped_title}</h1>", content)
        self.assertNotIn("<C>", content)

        # The extractor must return the original URL, not its escaped form.
        self.assertEqual(
            extract_next_url_from_file(saved_path),
            'https://example.com/chapter?x=1&y="2"',
        )

        soup = BeautifulSoup(content, "html.parser")
        self.assertEqual(soup.title.get_text(), 'Ch. 1 - A & B <C> "D"')
        self.assertEqual(soup.find("h1").get_text(), 'Ch. 1 - A & B <C> "D"')

    def test_save_chapter_file_escapes_volume_nested_title(self):
        """Volume-nested chapter headings are escaped as well."""
        from parser import ChapterMeta

        meta = ChapterMeta(
            chapter_id="301",
            volume=1,
            chapter_number="1",
            title="A & B <C>",
            raw_title="1 vol. 1 chapter - A & B <C>",
            url="",
            is_locked=False,
        )
        chapter = Chapter(
            meta=meta,
            body_html="<p>Volume body.</p>",
            display_title="Vol. 1 Ch. 1 - A & B <C>",
            ordinal=1,
        )
        saved_path = save_chapter_file(chapter, output_dir=self.test_dir)

        self.assertIn("vol_01", saved_path)
        with open(saved_path, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("<h2>Vol. 1 Ch. 1 - A &amp; B &lt;C&gt;</h2>", content)
        self.assertNotIn("<C>", content)

    def test_get_saved_chapter_files_sorting(self):
        for num in [10, 2, 1, 20]:
            ch = Chapter(
                number=num,
                raw_title=f"Ch {num}",
                display_title=f"Chapter {num}",
                body_html=f"<p>Chapter {num} text</p>",
            )
            save_chapter_file(ch, output_dir=self.test_dir)

        files = get_saved_chapter_files(self.test_dir)
        expected_order = [
            f"chapter_{num:04d}.html" for num in [1, 2, 10, 20]
        ]
        actual_order = [os.path.basename(f) for f in files]
        self.assertEqual(actual_order, expected_order)

    def test_build_epub_creation(self):
        ch1 = Chapter(1, "1 Start", "Chapter 1: Start", "<p>Paragraph one.</p>")
        ch2 = Chapter(2, "2 Climax", "Chapter 2: Climax", "<p>Paragraph two.</p>")

        epub_path = build_epub(
            chapters=[ch1, ch2],
            output_dir=self.test_dir,
            epub_filename="test_novel.epub",
            book_title="Test Title",
            book_author="Test Author",
            book_language="en",
            css_file=None,
        )

        self.assertTrue(os.path.exists(epub_path))
        self.assertGreater(os.path.getsize(epub_path), 0)

        # EPUB is a ZIP archive containing mimetype and META-INF
        with zipfile.ZipFile(epub_path, "r") as z:
            namelist = z.namelist()
            self.assertIn("mimetype", namelist)
            self.assertIn("META-INF/container.xml", namelist)

    def test_build_epub_empty_raises(self):
        empty_dir = os.path.join(self.test_dir, "empty")
        os.makedirs(empty_dir, exist_ok=True)
        with self.assertRaises(ValueError):
            build_epub(
                chapters=[],
                chapter_files=[],
                output_dir=empty_dir,
            )

    def test_volume_hierarchy_saving_and_compilation(self):
        from parser import ChapterMeta

        meta1 = ChapterMeta(
            chapter_id="101",
            volume=1,
            chapter_number="1",
            title="Beginning",
            raw_title="1 vol. 1 chapter - Beginning",
            url="",
            is_locked=False,
        )
        meta2 = ChapterMeta(
            chapter_id="102",
            volume=2,
            chapter_number="1",
            title="New World",
            raw_title="2 vol. 1 chapter - New World",
            url="",
            is_locked=False,
        )

        ch1 = Chapter(meta=meta1, body_html="<p>Vol 1 Ch 1</p>", display_title="Vol. 1 Ch. 1 - Beginning", ordinal=1)
        ch2 = Chapter(meta=meta2, body_html="<p>Vol 2 Ch 1</p>", display_title="Vol. 2 Ch. 1 - New World", ordinal=2)

        p1 = save_chapter_file(ch1, output_dir=self.test_dir)
        p2 = save_chapter_file(ch2, output_dir=self.test_dir)

        self.assertIn("vol_01", p1)
        self.assertIn("vol_02", p2)
        with open(p1, encoding="utf-8") as f:
            self.assertIn("<h2>Vol. 1 Ch. 1 - Beginning</h2>", f.read())

        files = get_saved_chapter_files(self.test_dir)
        self.assertEqual(len(files), 2)
        self.assertEqual(files[0], p1)
        self.assertEqual(files[1], p2)

        # Build EPUB with volume hierarchy
        epub_path = build_epub(
            chapters=[ch1, ch2],
            output_dir=self.test_dir,
            epub_filename="volume_test.epub",
            book_title="Volume Test Novel",
            css_file=None,
        )
        self.assertTrue(os.path.exists(epub_path))
        self.assertGreater(os.path.getsize(epub_path), 0)

        # Verify pandoc_defaults.yaml was written in output directory
        defaults_file = os.path.join(self.test_dir, "pandoc_defaults.yaml")
        self.assertTrue(os.path.exists(defaults_file))
        with open(defaults_file, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("toc-depth: 2", content)
        self.assertIn("split-level: 2", content)
        self.assertIn("vol_01_title.html", content)

    def test_flat_chapters_saving_and_compilation(self):
        """Issue 6: Flat chapters without volume hierarchy produce 1-level TOC and no volume title pages."""
        from parser import ChapterMeta

        meta1 = ChapterMeta(
            chapter_id="201",
            volume=0,
            chapter_number="1",
            title="Flat Start",
            raw_title="Ch. 1",
            url="",
            is_locked=False,
        )
        meta2 = ChapterMeta(
            chapter_id="202",
            volume=0,
            chapter_number="2",
            title="Flat Middle",
            raw_title="Ch. 2",
            url="",
            is_locked=False,
        )

        ch1 = Chapter(meta=meta1, body_html="<p>Ch 1 Content</p>", display_title="Ch. 1 - Flat Start", ordinal=1)
        ch2 = Chapter(meta=meta2, body_html="<p>Ch 2 Content</p>", display_title="Ch. 2 - Flat Middle", ordinal=2)

        flat_dir = os.path.join(self.test_dir, "flat-novel")
        p1 = save_chapter_file(ch1, output_dir=flat_dir, use_volumes=False)
        p2 = save_chapter_file(ch2, output_dir=flat_dir, use_volumes=False)

        # Ensure no vol_XX subdirectories were created
        self.assertNotIn("vol_", p1)
        self.assertNotIn("vol_", p2)
        with open(p1, encoding="utf-8") as f:
            f_content = f.read()
            self.assertIn("<h1>Ch. 1 - Flat Start</h1>", f_content)
            self.assertNotIn("<h2>", f_content)
            self.assertNotIn("Vol.", f_content)

        # Build EPUB with flat chapters
        epub_path = build_epub(
            chapters=[ch1, ch2],
            output_dir=flat_dir,
            epub_filename="flat_test.epub",
            book_title="Flat Novel",
            css_file=None,
            use_volumes=False,
        )
        self.assertTrue(os.path.exists(epub_path))

        defaults_file = os.path.join(flat_dir, "pandoc_defaults.yaml")
        self.assertTrue(os.path.exists(defaults_file))
        with open(defaults_file, encoding="utf-8") as f:
            defaults_content = f.read()
        self.assertIn("toc-depth: 1", defaults_content)
        self.assertIn("split-level: 1", defaults_content)
        self.assertNotIn("vol_", defaults_content)

    def test_write_pandoc_defaults(self):
        defaults_path = os.path.join(self.test_dir, "test_defaults.yaml")
        out_epub = os.path.join(self.test_dir, "test.epub")
        files = ["ch1.html", "ch2.html"]
        written = write_pandoc_defaults(
            filepath=defaults_path,
            output_file=out_epub,
            input_files=files,
            toc_depth=2,
            split_level=2,
            book_title="Test Book",
            book_author="Author X",
            book_language="en",
        )
        self.assertTrue(os.path.exists(written))
        with open(written, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("to: epub3", content)
        self.assertIn("toc-depth: 2", content)
        self.assertIn("title: \"Test Book\"", content)
        self.assertIn("input-files:", content)
        self.assertIn("ch1.html", content)

    def test_write_pandoc_defaults_with_description(self):
        defaults_path = os.path.join(self.test_dir, "test_defaults_desc.yaml")
        out_epub = os.path.join(self.test_dir, "test.epub")
        written = write_pandoc_defaults(
            filepath=defaults_path,
            output_file=out_epub,
            input_files=["ch1.html"],
            book_title="Test Book",
            book_author="Author X",
            book_description="A thrilling tale of adventure\nand danger.",
        )
        with open(written, encoding="utf-8") as f:
            content = f.read()
        self.assertIn('description: "A thrilling tale of adventure and danger."', content)

    def test_unique_pandoc_defaults_per_novel(self):
        """Verify each novel receives its own isolated pandoc_defaults.yaml with strictly its metadata."""
        novel_a_dir = os.path.join(self.test_dir, "novel-a")
        novel_b_dir = os.path.join(self.test_dir, "novel-b")
        os.makedirs(novel_a_dir, exist_ok=True)
        os.makedirs(novel_b_dir, exist_ok=True)

        defaults_a = os.path.join(novel_a_dir, "pandoc_defaults.yaml")
        defaults_b = os.path.join(novel_b_dir, "pandoc_defaults.yaml")

        cover_a = os.path.join(novel_a_dir, "cover.jpg")
        with open(cover_a, "wb") as f:
            f.write(b"fake image a")

        write_pandoc_defaults(
            filepath=defaults_a,
            output_file=os.path.join(novel_a_dir, "novel-a.epub"),
            input_files=[os.path.join(novel_a_dir, "ch1.html"), os.path.join(novel_a_dir, "ch2.html")],
            book_title="Novel Alpha",
            book_author="Author Alpha",
            book_language="en",
            cover_image=cover_a,
            book_description="Description for Novel Alpha",
        )

        write_pandoc_defaults(
            filepath=defaults_b,
            output_file=os.path.join(novel_b_dir, "novel-b.epub"),
            input_files=[os.path.join(novel_b_dir, "ch1.html")],
            book_title="Novel Beta",
            book_author="Author Beta",
            book_language="ko",
            book_description="Description for Novel Beta",
        )

        # Both configuration files must exist independently
        self.assertTrue(os.path.exists(defaults_a))
        self.assertTrue(os.path.exists(defaults_b))

        with open(defaults_a, encoding="utf-8") as f:
            content_a = f.read()
        with open(defaults_b, encoding="utf-8") as f:
            content_b = f.read()

        # Novel A checks
        self.assertIn('title: "Novel Alpha"', content_a)
        self.assertIn('author: "Author Alpha"', content_a)
        self.assertIn('lang: "en"', content_a)
        self.assertIn('description: "Description for Novel Alpha"', content_a)
        self.assertIn("novel-a.epub", content_a)
        self.assertIn("cover.jpg", content_a)
        self.assertNotIn("Novel Beta", content_a)

        # Novel B checks
        self.assertIn('title: "Novel Beta"', content_b)
        self.assertIn('author: "Author Beta"', content_b)
        self.assertIn('lang: "ko"', content_b)
        self.assertIn('description: "Description for Novel Beta"', content_b)
        self.assertIn("novel-b.epub", content_b)
        self.assertNotIn("cover.jpg", content_b)
        self.assertNotIn("Novel Alpha", content_b)

    def test_build_epub_auto_nests_defaults_when_output_dir_is_default(self):
        """When output_dir is default or None, build_epub auto-nests under output/<slug>/pandoc_defaults.yaml."""
        ch1 = Chapter(1, "1 Start", "Chapter 1", "<p>Content</p>")

        def write_pandoc_output(cmd, **kwargs):
            with open(cmd[2], encoding="utf-8") as handle:
                defaults = handle.read()
            output_file = re.search(
                r'^output-file: "(.+)"$', defaults, re.MULTILINE
            )
            assert output_file is not None
            with open(output_file.group(1), "w", encoding="utf-8") as handle:
                handle.write("epub")
            return SimpleNamespace(returncode=0, stderr="")

        with patch("config.OUTPUT_DIR", self.test_dir):
            with patch("subprocess.run", side_effect=write_pandoc_output):
                epub_path = build_epub(
                    chapters=[ch1],
                    output_dir=self.test_dir,  # base default root
                    book_title="My Great Novel",
                    css_file=None,
                )

        expected_defaults = os.path.join(
            self.test_dir, "my-great-novel", "pandoc_defaults.yaml"
        )
        self.assertTrue(os.path.exists(expected_defaults))
        self.assertTrue(os.path.exists(epub_path))
        with open(expected_defaults, encoding="utf-8") as f:
            content = f.read()
        self.assertIn('title: "My Great Novel"', content)
        self.assertIn("my-great-novel.epub", content)

    def test_build_epub_replaces_existing_epub_atomically(self):
        novel_dir = os.path.join(self.test_dir, "atomic")
        os.makedirs(novel_dir, exist_ok=True)
        epub_path = os.path.join(novel_dir, "atomic.epub")
        with open(epub_path, "wb") as f:
            f.write(b"old-good-epub")

        ch1 = Chapter(1, "1 Start", "Chapter 1", "<p>Fresh content.</p>")
        result = build_epub(
            chapters=[ch1],
            output_dir=novel_dir,
            epub_filename="atomic.epub",
            book_title="Atomic Novel",
            css_file=None,
        )

        self.assertEqual(result, os.path.abspath(epub_path))
        with open(epub_path, "rb") as f:
            self.assertNotEqual(f.read(), b"old-good-epub")
        leftovers = [
            name
            for name in os.listdir(novel_dir)
            if name.endswith(".tmp.epub")
        ]
        self.assertEqual(leftovers, [])

    def test_build_epub_failure_keeps_previous_epub_and_removes_temp(self):
        novel_dir = os.path.join(self.test_dir, "failed")
        os.makedirs(novel_dir, exist_ok=True)
        epub_path = os.path.join(novel_dir, "failed.epub")
        with open(epub_path, "wb") as f:
            f.write(b"old-good-epub")

        ch1 = Chapter(1, "1 Start", "Chapter 1", "<p>Fresh content.</p>")
        with patch(
            "subprocess.run",
            return_value=SimpleNamespace(returncode=1, stderr="boom"),
        ):
            with self.assertRaises(RuntimeError):
                build_epub(
                    chapters=[ch1],
                    output_dir=novel_dir,
                    epub_filename="failed.epub",
                    book_title="Failed Novel",
                    css_file=None,
                )

        with open(epub_path, "rb") as f:
            self.assertEqual(f.read(), b"old-good-epub")
        leftovers = [
            name
            for name in os.listdir(novel_dir)
            if name.endswith(".tmp.epub")
        ]
        self.assertEqual(leftovers, [])


    def test_sanitize_saved_chapter_file(self):
        ch_path = os.path.join(self.test_dir, "chapter_0003.html")
        html = """<!DOCTYPE html>
<html>
<head><title>Vol. 1 Ch. 3 - Now, I’m going to retaliate in kind.</title></head>
<body>
<h2>Vol. 1 Ch. 3 - Now, I’m going to retaliate in kind.</h2>
<p><strong>Chapter 3: Now, I’m going to retaliate in kind.</strong></p>
<p>Leon was unsure what expression to use.</p>
</body>
</html>"""
        with open(ch_path, "w", encoding="utf-8") as f:
            f.write(html)

        # First run: should modify and remove redundant header
        modified = sanitize_saved_chapter_file(ch_path)
        self.assertTrue(modified)

        with open(ch_path, encoding="utf-8") as f:
            cleaned = f.read()

        self.assertNotIn("Chapter 3: Now, I’m going to retaliate in kind.", cleaned)
        self.assertIn("Leon was unsure what expression to use.", cleaned)

        # Second run: file is already clean, should return False without modifying
        self.assertFalse(sanitize_saved_chapter_file(ch_path))


if __name__ == "__main__":
    unittest.main()

