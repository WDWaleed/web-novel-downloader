"""Offline tests for the updater latest.json generator."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts import generate_latest_json, sync_version


class ManifestBuilderTests(unittest.TestCase):
    def test_builds_the_tauri_updater_manifest(self) -> None:
        manifest = generate_latest_json.build_manifest(
            version="v2.0.0-beta.1",
            notes="## Changes\n- Faster rebuilds\n",
            signature="  c2lnbmF0dXJl\n",
            artifact_name="WNDownloader_2.0.0-beta.1_x64-setup.exe",
            pub_date="2027-03-03T12:00:00Z",
        )

        self.assertEqual(manifest["version"], "2.0.0-beta.1")
        self.assertEqual(manifest["notes"], "## Changes\n- Faster rebuilds")
        self.assertEqual(manifest["pub_date"], "2027-03-03T12:00:00Z")
        entry = manifest["platforms"]["windows-x86_64"]
        self.assertEqual(entry["signature"], "c2lnbmF0dXJl")
        self.assertEqual(
            entry["url"],
            "https://github.com/WDWaleed/web-novel-downloader/releases/download/"
            "v2.0.0-beta.1/WNDownloader_2.0.0-beta.1_x64-setup.exe",
        )

    def test_rejects_missing_inputs(self) -> None:
        valid = {
            "version": "2.0.0-beta.1",
            "notes": "notes",
            "signature": "sig",
            "artifact_name": "app.exe",
            "pub_date": "2027-03-03T12:00:00Z",
        }
        for field in ("version", "notes", "signature", "artifact_name", "pub_date"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                generate_latest_json.build_manifest(
                    **{**valid, field: "   "}
                )

    def test_artifact_url_uses_the_release_tag(self) -> None:
        self.assertEqual(
            generate_latest_json.release_artifact_url(
                "owner/repo", "v2.0.0-rc.1", "app.exe"
            ),
            "https://github.com/owner/repo/releases/download/v2.0.0-rc.1/app.exe",
        )

    def test_utc_timestamp_is_rfc3339(self) -> None:
        value = generate_latest_json.utc_now_rfc3339()

        self.assertTrue(value.endswith("Z"))
        self.assertRegex(value, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class GenerateCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.project_version = sync_version.read_pyproject_version(
            generate_latest_json.ROOT
        )
        self.notes = self.temp_dir / "notes.md"
        self.notes.write_text("## Highlights\n- Signed updates\n", encoding="utf-8")
        self.artifact = self.temp_dir / f"WNDownloader_{self.project_version}_x64-setup.exe"
        self.artifact.write_bytes(b"installer")
        self.signature = self.temp_dir / f"{self.artifact.name}.sig"
        self.signature.write_text("c2lnbmF0dXJl\n", encoding="utf-8")
        self.output = self.temp_dir / "latest.json"

    def run_cli(self, *extra: str, version: str | None = None) -> tuple[int, str]:
        argv = [
            "--version",
            version if version is not None else f"v{self.project_version}",
            "--notes-file",
            str(self.notes),
            "--signature",
            str(self.signature),
            "--artifact",
            str(self.artifact),
            "--output",
            str(self.output),
            "--pub-date",
            "2027-03-03T12:00:00Z",
            *extra,
        ]
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = generate_latest_json.main(argv)
        return code, stderr.getvalue()

    def test_writes_a_valid_latest_json(self) -> None:
        code, stderr = self.run_cli()

        self.assertEqual(code, 0, stderr)
        payload = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(payload["version"], self.project_version)
        self.assertEqual(payload["pub_date"], "2027-03-03T12:00:00Z")
        entry = payload["platforms"]["windows-x86_64"]
        self.assertEqual(entry["signature"], "c2lnbmF0dXJl")
        self.assertIn(f"/v{self.project_version}/{self.artifact.name}", entry["url"])
        self.assertEqual(
            sync_version.check_latest_json(self.output, self.project_version), []
        )

    def test_rejects_a_version_that_does_not_match_the_project(self) -> None:
        code, stderr = self.run_cli(version="v9.9.9")

        self.assertEqual(code, 1)
        self.assertIn("does not match the project version", stderr)
        self.assertFalse(self.output.exists())

    def test_rejects_an_empty_signature(self) -> None:
        self.signature.write_text("   \n", encoding="utf-8")

        code, stderr = self.run_cli()

        self.assertEqual(code, 1)
        self.assertIn("signature is empty", stderr)
        self.assertFalse(self.output.exists())

    def test_rejects_a_missing_artifact(self) -> None:
        self.artifact.unlink()

        code, stderr = self.run_cli()

        self.assertEqual(code, 1)
        self.assertIn("artifact not found", stderr)
        self.assertFalse(self.output.exists())

    def test_rejects_empty_notes(self) -> None:
        self.notes.write_text("  \n", encoding="utf-8")

        code, stderr = self.run_cli()

        self.assertEqual(code, 1)
        self.assertIn("release notes are empty", stderr)
        self.assertFalse(self.output.exists())

    def test_defaults_to_the_project_version(self) -> None:
        stderr = io.StringIO()
        argv = [
            "--notes-file",
            str(self.notes),
            "--signature",
            str(self.signature),
            "--artifact",
            str(self.artifact),
            "--output",
            str(self.output),
            "--pub-date",
            "2027-03-03T12:00:00Z",
        ]
        with contextlib.redirect_stderr(stderr):
            code = generate_latest_json.main(argv)

        self.assertEqual(code, 0, stderr.getvalue())
        payload = json.loads(self.output.read_text(encoding="utf-8"))
        self.assertEqual(payload["version"], self.project_version)


if __name__ == "__main__":
    unittest.main()
