"""Tests for the per-novel manifest and atomic chapter writes."""

import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from epub_builder import get_chapter_write_path, save_chapter_file
from manifest import (
    MANIFEST_VERSION,
    STATE_MISSING,
    ChapterLocation,
    ManifestStore,
    atomic_write_text,
    load_manifest,
    manifest_path,
    sha256_file,
)
from parser import Chapter, ChapterMeta


def make_chapter(chapter_id, ordinal, title=None, *, volume=0, body=None):
    """Build a shared Chapter suitable for save_chapter_file()."""
    title = title or f"Chapter {ordinal}"
    raw_title = f"{volume} vol. {ordinal} chapter - {title}" if volume else title
    meta = ChapterMeta(
        chapter_id=str(chapter_id),
        volume=volume,
        chapter_number=str(ordinal),
        title=title,
        raw_title=raw_title,
        url=f"https://example.test/chapter/{chapter_id}",
        is_locked=False,
    )
    return Chapter(
        meta=meta,
        body_html=body or f"<p>Body for chapter {chapter_id}</p>",
        display_title=title,
        ordinal=ordinal,
    )


class ManifestTestCase(unittest.TestCase):
    def setUp(self):
        self.novel_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.novel_dir, ignore_errors=True)
        self.chapters_dir = os.path.join(self.novel_dir, "chapters")
        os.makedirs(self.chapters_dir)

    def make_store(self, source="novelight", novel_id="42"):
        return ManifestStore(
            self.novel_dir,
            source=source,
            source_novel_id=novel_id,
            source_url=f"https://example.test/{source}/{novel_id}",
            title="Test Novel",
            author="Test Author",
        )

    def save(self, store, chapter):
        return save_chapter_file(
            chapter,
            output_dir=self.chapters_dir,
            use_volumes=False,
            manifest=store,
        )


class TestManifestFile(ManifestTestCase):
    def test_round_trip_records_identity_hash_and_size(self):
        store = self.make_store()
        chapter = make_chapter("101", 1, "One")
        path = self.save(store, chapter)

        manifest_data = json.loads(
            open(manifest_path(self.novel_dir), encoding="utf-8").read()
        )
        self.assertEqual(manifest_data["version"], MANIFEST_VERSION)
        self.assertEqual(manifest_data["source"], "novelight")
        self.assertEqual(manifest_data["source_novel_id"], "42")
        self.assertEqual(manifest_data["title"], "Test Novel")
        self.assertEqual(len(manifest_data["chapters"]), 1)

        record = manifest_data["chapters"][0]
        self.assertEqual(record["chapter_id"], "101")
        self.assertEqual(record["ordinal"], 1)
        self.assertEqual(record["chapter_number"], "1")
        self.assertEqual(record["source_url"], "https://example.test/chapter/101")
        self.assertEqual(record["file_path"], "chapters/chapter_0001.html")
        self.assertEqual(record["state"], "complete")
        self.assertEqual(record["content_hash"], sha256_file(path))
        self.assertEqual(record["byte_size"], os.path.getsize(path))
        self.assertTrue(record["created_at"])
        self.assertTrue(record["updated_at"])
        self.assertFalse(
            [name for name in os.listdir(self.novel_dir) if name.endswith(".tmp")]
        )

    def test_load_manifest_round_trips(self):
        store = self.make_store()
        self.save(store, make_chapter("101", 1))

        loaded = load_manifest(self.novel_dir)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.source, "novelight")
        self.assertEqual(loaded.source_novel_id, "42")
        self.assertTrue(loaded.get_chapter("101").file_path.endswith("chapter_0001.html"))

    def test_corrupt_manifest_is_ignored(self):
        with open(manifest_path(self.novel_dir), "w", encoding="utf-8") as handle:
            handle.write("{not valid json")

        self.assertIsNone(load_manifest(self.novel_dir))

        store = self.make_store()
        self.save(store, make_chapter("101", 1))
        loaded = load_manifest(self.novel_dir)
        self.assertIsNotNone(loaded)
        self.assertEqual(len(loaded.chapters), 1)

    def test_atomic_write_preserves_target_when_replace_fails(self):
        target = os.path.join(self.novel_dir, "atomic.txt")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("original")

        with patch("manifest.os.replace", side_effect=OSError("replace failed")):
            with self.assertRaises(OSError):
                atomic_write_text(target, "replacement")

        with open(target, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "original")
        self.assertFalse(
            [name for name in os.listdir(self.novel_dir) if name.endswith(".tmp")]
        )


class TestManifestValidation(ManifestTestCase):
    def test_missing_record_is_not_cache(self):
        store = self.make_store()
        stale = os.path.join(self.chapters_dir, "chapter_0001.html")
        with open(stale, "w", encoding="utf-8") as handle:
            handle.write("<html>untrusted</html>")

        self.assertFalse(store.is_complete("101"))

    def test_truncated_file_is_invalidated_and_marked_missing(self):
        store = self.make_store()
        path = self.save(store, make_chapter("101", 1))

        with open(path, "r+b") as handle:
            handle.truncate(max(1, os.path.getsize(path) // 2))

        self.assertFalse(store.is_complete("101"))
        record = load_manifest(self.novel_dir).get_chapter("101")
        self.assertEqual(record.state, STATE_MISSING)

    def test_same_size_hash_mismatch_is_invalidated(self):
        store = self.make_store()
        path = self.save(store, make_chapter("101", 1))
        size = os.path.getsize(path)

        with open(path, "wb") as handle:
            handle.write(b"x" * size)

        self.assertFalse(store.is_complete("101"))
        record = load_manifest(self.novel_dir).get_chapter("101")
        self.assertEqual(record.state, STATE_MISSING)

    def test_changed_source_resets_manifest(self):
        store = self.make_store(source="novelight", novel_id="42")
        self.save(store, make_chapter("101", 1))

        different = self.make_store(source="royalroad", novel_id="99")
        self.assertEqual(different.manifest.source, "royalroad")
        self.assertEqual(different.manifest.source_novel_id, "99")
        self.assertEqual(different.manifest.chapters, {})


class TestSyncIndex(ManifestTestCase):
    def _locations(self, order):
        locations = []
        for ordinal, chapter_id in enumerate(order, start=1):
            locations.append(
                ChapterLocation(
                    chapter_id=str(chapter_id),
                    ordinal=ordinal,
                    volume=0,
                    chapter_number=str(ordinal),
                    title=f"Chapter {chapter_id}",
                    source_url=f"https://example.test/chapter/{chapter_id}",
                    file_path=f"chapters/chapter_{ordinal:04d}.html",
                )
            )
        return locations

    def _contents(self):
        result = {}
        for name in sorted(os.listdir(self.chapters_dir)):
            if not name.endswith(".html"):
                continue
            with open(
                os.path.join(self.chapters_dir, name), encoding="utf-8"
            ) as handle:
                result[name] = handle.read()
        return result

    def test_reorder_moves_cached_files_without_clobbering(self):
        store = self.make_store()
        for chapter_id in ("101", "102", "103"):
            self.save(store, make_chapter(chapter_id, int(chapter_id) - 100))

        store.sync_index(self._locations(["103", "101", "102"]))

        contents = self._contents()
        self.assertIn("chapter 103", contents["chapter_0001.html"])
        self.assertIn("chapter 101", contents["chapter_0002.html"])
        self.assertIn("chapter 102", contents["chapter_0003.html"])

        records = load_manifest(self.novel_dir).chapters
        self.assertEqual(records["103"].ordinal, 1)
        self.assertEqual(records["103"].file_path, "chapters/chapter_0001.html")
        self.assertEqual(records["101"].ordinal, 2)
        self.assertEqual(records["101"].file_path, "chapters/chapter_0002.html")
        self.assertEqual(records["102"].ordinal, 3)

    def test_reorder_overwrites_a_file_that_no_longer_matches_its_hash(self):
        store = self.make_store()
        for chapter_id in ("101", "102", "103"):
            self.save(store, make_chapter(chapter_id, int(chapter_id) - 100))

        tampered = os.path.join(self.chapters_dir, "chapter_0002.html")
        with open(tampered, "wb") as handle:
            handle.write(b"tampered")

        store.sync_index(self._locations(["103", "101", "102"]))

        # Intact files move into their new positions; the tampered file is not
        # trusted as cache and its old position is reused by chapter 101.
        contents = self._contents()
        self.assertIn("chapter 103", contents["chapter_0001.html"])
        self.assertIn("chapter 101", contents["chapter_0002.html"])
        self.assertNotIn("chapter_0003.html", contents)
        self.assertFalse(store.is_complete("102"))


class TestChapterWritePath(ManifestTestCase):
    def test_volume_layout_matches_writer_path(self):
        meta_chapter = make_chapter("101", 7, "Seven", volume=2)
        expected = get_chapter_write_path(
            7,
            volume=2,
            raw_title=meta_chapter.raw_title,
            display_title=meta_chapter.display_title,
            output_dir=self.chapters_dir,
            use_volumes=True,
        )
        saved = save_chapter_file(
            meta_chapter,
            output_dir=self.chapters_dir,
            use_volumes=True,
            manifest=self.make_store(),
        )
        self.assertEqual(os.path.abspath(saved), os.path.abspath(expected))
        self.assertIn("vol_02", saved)

    def test_flat_layout_ignores_volume_when_disabled(self):
        chapter = make_chapter("101", 7, "Seven", volume=2)
        saved = save_chapter_file(
            chapter,
            output_dir=self.chapters_dir,
            use_volumes=False,
            manifest=self.make_store(),
        )
        self.assertNotIn("vol_", saved)


class TestHashHelper(unittest.TestCase):
    def test_sha256_file_matches_hashlib(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        path = os.path.join(tmp, "data.bin")
        payload = b"manifest hash check"
        with open(path, "wb") as handle:
            handle.write(payload)

        self.assertEqual(sha256_file(path), hashlib.sha256(payload).hexdigest())


if __name__ == "__main__":
    unittest.main()
