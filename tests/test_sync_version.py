"""Tests for the cross-manifest version check."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import sync_version


class SyncVersionTests(unittest.TestCase):
    def _write_tree(self, root: Path, version: str = "2.0.0-alpha.2") -> None:
        (root / "service" / "wndownloader_service").mkdir(parents=True)
        (root / "desktop" / "src-tauri").mkdir(parents=True)
        (root / "pyproject.toml").write_text(
            f'[project]\nname = "wndownloader"\nversion = "{version}"\n',
            encoding="utf-8",
        )
        (root / "desktop" / "package.json").write_text(
            json.dumps({"name": "wndownloader-desktop", "version": version}),
            encoding="utf-8",
        )
        (root / "desktop" / "src-tauri" / "Cargo.toml").write_text(
            f'[package]\nname = "wndownloader-desktop"\nversion = "{version}"\n',
            encoding="utf-8",
        )
        (root / "desktop" / "src-tauri" / "tauri.conf.json").write_text(
            json.dumps({"productName": "WNDownloader", "version": version}),
            encoding="utf-8",
        )
        (root / sync_version.SERVICE_INIT).write_text(
            f'__version__ = "{version}"\n',
            encoding="utf-8",
        )

    def test_repository_versions_align(self) -> None:
        self.assertEqual(sync_version.find_mismatches(), [])

    def test_reports_each_mismatched_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_tree(root)
            (root / "desktop" / "src-tauri" / "tauri.conf.json").write_text(
                json.dumps({"version": "2.0.0-alpha.1"}),
                encoding="utf-8",
            )
            (root / sync_version.SERVICE_INIT).write_text(
                '__version__ = "2.0.0-beta.1"\n',
                encoding="utf-8",
            )

            errors = sync_version.find_mismatches(root)

        self.assertEqual(len(errors), 2)
        self.assertTrue(any("tauri.conf.json" in error for error in errors))
        self.assertTrue(any("__init__.py" in error for error in errors))

    def test_missing_manifest_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._write_tree(root)
            (root / "desktop" / "package.json").unlink()

            errors = sync_version.find_mismatches(root)

        self.assertEqual(len(errors), 1)
        self.assertIn("could not read version metadata", errors[0])


if __name__ == "__main__":
    unittest.main()
