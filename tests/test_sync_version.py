"""Tests for the cross-manifest version check."""

from __future__ import annotations

import contextlib
import io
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


class LatestJsonTests(unittest.TestCase):
    def _manifest(self, **overrides: object) -> dict[str, object]:
        manifest: dict[str, object] = {
            "version": "2.0.0-beta.1",
            "notes": "Release notes",
            "pub_date": "2027-03-03T12:00:00Z",
            "platforms": {
                "windows-x86_64": {
                    "signature": "c2lnbmF0dXJl",
                    "url": (
                        "https://github.com/WDWaleed/web-novel-downloader/"
                        "releases/download/v2.0.0-beta.1/"
                        "WNDownloader_2.0.0-beta.1_x64-setup.exe"
                    ),
                }
            },
        }
        manifest.update(overrides)
        return manifest

    def _write(self, root: Path, manifest: dict[str, object]) -> Path:
        path = root / "latest.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        return path

    def test_matching_manifest_has_no_errors(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(Path(directory), self._manifest())

            errors = sync_version.check_latest_json(path, "2.0.0-beta.1")

        self.assertEqual(errors, [])

    def test_accepts_a_leading_v_in_the_expected_version(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(Path(directory), self._manifest())

            errors = sync_version.check_latest_json(path, "v2.0.0-beta.1")

        self.assertEqual(errors, [])

    def test_detects_version_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(
                Path(directory), self._manifest(version="2.0.0-beta.2")
            )

            errors = sync_version.check_latest_json(path, "2.0.0-beta.1")

        self.assertEqual(len(errors), 1)
        self.assertIn("declares version '2.0.0-beta.2'", errors[0])

    def test_detects_missing_signature(self) -> None:
        manifest = self._manifest()
        manifest["platforms"] = {
            "windows-x86_64": {
                "signature": "",
                "url": "https://github.com/WDWaleed/web-novel-downloader/releases/download/v2.0.0-beta.1/app.exe",
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(Path(directory), manifest)

            errors = sync_version.check_latest_json(path, "2.0.0-beta.1")

        self.assertTrue(any("no signature" in error for error in errors))

    def test_detects_url_for_a_different_release_tag(self) -> None:
        manifest = self._manifest()
        manifest["platforms"] = {
            "windows-x86_64": {
                "signature": "c2ln",
                "url": "https://github.com/WDWaleed/web-novel-downloader/releases/download/v2.0.0-rc.1/app.exe",
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            path = self._write(Path(directory), manifest)

            errors = sync_version.check_latest_json(path, "2.0.0-beta.1")

        self.assertTrue(any("release tag v2.0.0-beta.1" in error for error in errors))

    def test_detects_missing_platform_and_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = self._write(root, self._manifest(platforms={}))
            errors = sync_version.check_latest_json(missing, "2.0.0-beta.1")
            self.assertTrue(any("windows-x86_64" in error for error in errors))

            invalid = root / "invalid.json"
            invalid.write_text("not json", encoding="utf-8")
            errors = sync_version.check_latest_json(invalid, "2.0.0-beta.1")
            self.assertTrue(any("could not be read" in error for error in errors))


class ReleaseWorkflowCheckTests(unittest.TestCase):
    def test_absent_workflow_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            errors = sync_version.check_release_workflow(
                Path(directory), "2.0.0-beta.1"
            )

        self.assertEqual(errors, [])

    def test_valid_workflow_passes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflow = root / sync_version.RELEASE_WORKFLOW
            workflow.parent.mkdir(parents=True)
            workflow.write_text(
                "on:/n  push:/n    tags: ['v*']\n"
                "steps:/n"
                "  - run: python scripts/sync_version.py --check --latest-json latest.json\n"
                "  - run: python scripts/generate_latest_json.py --version ${{ github.ref_name }}\n",
                encoding="utf-8",
            )

            errors = sync_version.check_release_workflow(root, "2.0.0-beta.1")

        self.assertEqual(errors, [])

    def test_reports_missing_version_enforcement(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflow = root / sync_version.RELEASE_WORKFLOW
            workflow.parent.mkdir(parents=True)
            workflow.write_text(
                "steps:/n  - run: python scripts/sync_version.py --check\n",
                encoding="utf-8",
            )

            errors = sync_version.check_release_workflow(root, "2.0.0-beta.1")

        self.assertEqual(len(errors), 3)
        self.assertTrue(any("--latest-json" in error for error in errors))
        self.assertTrue(any("generate_latest_json.py" in error for error in errors))
        self.assertTrue(any("release tag" in error for error in errors))

    def test_reports_a_hardcoded_different_tag(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            workflow = root / sync_version.RELEASE_WORKFLOW
            workflow.parent.mkdir(parents=True)
            workflow.write_text(
                "steps:/n"
                "  - run: python scripts/sync_version.py --check --latest-json latest.json\n"
                "  - run: python scripts/generate_latest_json.py --version v2.0.0-rc.1\n",
                encoding="utf-8",
            )

            errors = sync_version.check_release_workflow(root, "2.0.0-beta.1")

        self.assertEqual(len(errors), 1)
        self.assertIn("release tag", errors[0])


class SyncVersionCliTests(unittest.TestCase):
    def test_cli_validates_a_latest_json_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "latest.json"
            path.write_text(
                json.dumps(
                    {
                        "version": "9.9.9",
                        "notes": "n",
                        "pub_date": "2027-03-03T12:00:00Z",
                        "platforms": {
                            "windows-x86_64": {
                                "signature": "sig",
                                "url": "https://example.test/v9.9.9/app.exe",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = sync_version.main(["--latest-json", str(path)])

        self.assertEqual(code, 1)
        self.assertIn("latest.json", stderr.getvalue())
