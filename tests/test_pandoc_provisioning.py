"""Offline tests for the pinned Pandoc provisioning script."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

from pandoc_runtime import PANDOC_ARCHIVE, PANDOC_SHA256, PANDOC_URL, PANDOC_VERSION
from scripts import provision_pandoc

ROOT = Path(__file__).resolve().parents[1]
STAGED_PANDOC = ROOT / "desktop" / "src-tauri" / "resources" / "pandoc" / "pandoc.exe"


def fake_version(version: str = PANDOC_VERSION) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["pandoc.exe", "--version"],
        returncode=0,
        stdout=f"pandoc {version}\nFeatures: +server\n",
        stderr="",
    )


def make_archive(
    path: Path,
    *,
    entries: dict[str, bytes] | None = None,
    prefix: str = f"pandoc-{PANDOC_VERSION}",
) -> Path:
    contents = entries or {
        f"{prefix}/pandoc.exe": b"fake-pandoc-binary",
        f"{prefix}/COPYRIGHT.txt": b"GPL notice",
        f"{prefix}/COPYING.rtf": b"license rtf",
        f"{prefix}/MANUAL.html": b"<html>manual</html>",
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, payload in contents.items():
            archive.writestr(name, payload)
    return path


class PandocPinTests(unittest.TestCase):
    def test_pinned_constants_are_consistent(self) -> None:
        self.assertTrue(PANDOC_VERSION.startswith("3."))
        self.assertEqual(len(PANDOC_SHA256), 64)
        int(PANDOC_SHA256, 16)
        self.assertIn(PANDOC_VERSION, PANDOC_ARCHIVE)
        self.assertTrue(PANDOC_ARCHIVE.endswith(".zip"))
        self.assertTrue(PANDOC_URL.endswith(f"/{PANDOC_VERSION}/{PANDOC_ARCHIVE}"))
        self.assertEqual(provision_pandoc.PANDOC_SHA256, PANDOC_SHA256)

    def test_spec_and_gitignore_stage_the_bundle(self) -> None:
        spec = (ROOT / "service" / "pyinstaller.spec").read_text(encoding="utf-8")
        self.assertIn('"pandoc_runtime"', spec)
        self.assertIn('"browser_runtime"', spec)
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("desktop/src-tauri/resources/pandoc/", ignore)


class ArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)

    def test_verify_archive_accepts_the_matching_hash_and_rejects_mismatch(self) -> None:
        archive = make_archive(self.temp_dir / PANDOC_ARCHIVE)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()

        self.assertEqual(provision_pandoc.verify_archive(archive, digest), digest)
        with self.assertRaises(ValueError) as raised:
            provision_pandoc.verify_archive(archive, "0" * 64)
        self.assertIn("SHA-256 mismatch", str(raised.exception))

    def test_extract_bundle_keeps_only_the_executable_and_license(self) -> None:
        archive = make_archive(self.temp_dir / PANDOC_ARCHIVE)
        destination = self.temp_dir / "out"

        files = provision_pandoc.extract_bundle(archive, destination)

        self.assertEqual(files, ["pandoc.exe", "COPYRIGHT.txt", "COPYING.rtf"])
        self.assertEqual((destination / "pandoc.exe").read_bytes(), b"fake-pandoc-binary")
        self.assertEqual((destination / "COPYRIGHT.txt").read_bytes(), b"GPL notice")
        self.assertFalse((destination / "MANUAL.html").exists())

    def test_extract_bundle_requires_the_license_and_executable(self) -> None:
        archive = make_archive(
            self.temp_dir / PANDOC_ARCHIVE,
            entries={
                f"pandoc-{PANDOC_VERSION}/pandoc.exe": b"fake",
                f"pandoc-{PANDOC_VERSION}/COPYRIGHT.txt": b"notice",
            },
        )

        with self.assertRaises(ValueError) as raised:
            provision_pandoc.extract_bundle(archive, self.temp_dir / "out")

        self.assertIn("COPYING.rtf", str(raised.exception))

    def test_stage_pandoc_writes_metadata_and_replaces_an_existing_bundle(self) -> None:
        archive = make_archive(self.temp_dir / PANDOC_ARCHIVE)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        destination = self.temp_dir / "staged"
        destination.mkdir()
        (destination / "old.txt").write_text("stale", encoding="utf-8")

        metadata = provision_pandoc.stage_pandoc(
            archive,
            destination,
            expected_sha256=digest,
            clock=lambda: "2027-03-03T12:00:00Z",
        )

        self.assertEqual(metadata["version"], PANDOC_VERSION)
        self.assertEqual(metadata["sha256"], digest)
        self.assertEqual(metadata["archive"], PANDOC_ARCHIVE)
        self.assertEqual(metadata["url"], PANDOC_URL)
        self.assertEqual(metadata["provisioned_at"], "2027-03-03T12:00:00Z")
        self.assertEqual(
            metadata["files"], ["pandoc.exe", "COPYRIGHT.txt", "COPYING.rtf"]
        )
        saved = json.loads((destination / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, metadata)
        self.assertFalse((destination / "old.txt").exists())
        self.assertEqual(list(self.temp_dir.glob(".pandoc-staging-*")), [])

    def test_stage_rejects_a_bad_hash_without_touching_the_destination(self) -> None:
        archive = make_archive(self.temp_dir / PANDOC_ARCHIVE)
        destination = self.temp_dir / "staged"
        destination.mkdir()
        marker = destination / "keep.txt"
        marker.write_text("keep", encoding="utf-8")

        with self.assertRaises(ValueError):
            provision_pandoc.stage_pandoc(
                archive, destination, expected_sha256="0" * 64
            )

        self.assertTrue(marker.is_file())
        self.assertFalse((destination / "pandoc.exe").exists())

    def test_check_installed_reports_missing_files(self) -> None:
        problems = provision_pandoc.check_installed(self.temp_dir / "empty")

        self.assertTrue(any("missing pandoc.exe" in item for item in problems))
        self.assertTrue(any("missing version.json" in item for item in problems))

    def test_check_installed_validates_version_json_and_binary_version(self) -> None:
        archive = make_archive(self.temp_dir / PANDOC_ARCHIVE)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        destination = self.temp_dir / "staged"
        provision_pandoc.stage_pandoc(
            archive,
            destination,
            expected_sha256=digest,
            clock=lambda: "2027-03-03T12:00:00Z",
        )

        with patch.object(provision_pandoc, "PANDOC_SHA256", digest):
            self.assertEqual(
                provision_pandoc.check_installed(
                    destination, run=lambda command: fake_version()
                ),
                [],
            )
            wrong_version = provision_pandoc.check_installed(
                destination, run=lambda command: fake_version("2.19.2")
            )
            self.assertTrue(
                any("reports '2.19.2'" in item for item in wrong_version)
            )
            failed = provision_pandoc.check_installed(
                destination,
                run=lambda command: subprocess.CompletedProcess(
                    args=command, returncode=1, stdout="", stderr="boom"
                ),
            )
            self.assertTrue(any("failed with exit 1" in item for item in failed))

        metadata_path = destination / "version.json"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata["version"] = "3.0.0"
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
        problems = provision_pandoc.check_installed(
            destination, run=lambda command: fake_version()
        )
        self.assertTrue(any("version.json records" in item for item in problems))

    def test_download_archive_verifies_hash_and_cleans_up_on_mismatch(self) -> None:
        source = make_archive(self.temp_dir / "source.zip")
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        target = self.temp_dir / "cache" / PANDOC_ARCHIVE

        downloaded = provision_pandoc.download_archive(
            source.as_uri(),
            target,
            opener=urllib.request.urlopen,
            expected_sha256=digest,
        )

        self.assertEqual(downloaded, target)
        self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), digest)

        bad_target = self.temp_dir / "bad" / PANDOC_ARCHIVE
        with self.assertRaises(ValueError):
            provision_pandoc.download_archive(
                source.as_uri(),
                bad_target,
                opener=urllib.request.urlopen,
                expected_sha256="0" * 64,
            )
        self.assertFalse(bad_target.exists())
        self.assertFalse(bad_target.with_name(bad_target.name + ".part").exists())


class MainCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)

    def test_check_returns_nonzero_when_nothing_is_staged(self) -> None:
        code = provision_pandoc.main(
            ["--check", "--dest", str(self.temp_dir / "missing")]
        )

        self.assertEqual(code, 1)

    def test_missing_zip_path_fails(self) -> None:
        code = provision_pandoc.main(
            [
                "--zip",
                str(self.temp_dir / "missing.zip"),
                "--dest",
                str(self.temp_dir / "staged"),
            ]
        )

        self.assertEqual(code, 1)

    def test_stages_from_a_local_archive_and_checks_it(self) -> None:
        archive = make_archive(self.temp_dir / PANDOC_ARCHIVE)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        destination = self.temp_dir / "staged"

        with (
            patch.object(provision_pandoc, "PANDOC_SHA256", digest),
            patch.object(
                provision_pandoc, "_run_version", lambda command: fake_version()
            ),
        ):
            code = provision_pandoc.main(
                ["--zip", str(archive), "--dest", str(destination)]
            )
            self.assertEqual(code, 0)
            self.assertTrue((destination / "pandoc.exe").is_file())
            self.assertTrue((destination / "version.json").is_file())
            self.assertEqual(
                provision_pandoc.main(["--check", "--dest", str(destination)]), 0
            )

    @unittest.skipUnless(STAGED_PANDOC.is_file(), "Pandoc bundle is not staged")
    def test_the_staged_bundle_in_this_checkout_is_valid(self) -> None:
        self.assertEqual(
            provision_pandoc.check_installed(provision_pandoc.DEFAULT_DEST), []
        )


if __name__ == "__main__":
    unittest.main()
