"""Offline checks for the NSIS bundle and signed-updater configuration."""

from __future__ import annotations

import base64
import json
import unittest
from pathlib import Path

from scripts import sync_version

ROOT = Path(__file__).resolve().parents[1]
TAURI_CONF = ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
TAURI_DIR = TAURI_CONF.parent
EXPECTED_ENDPOINT = (
    "https://github.com/WDWaleed/web-novel-downloader/releases/"
    "latest/download/latest.json"
)


class TauriBundleConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.config = json.loads(TAURI_CONF.read_text(encoding="utf-8"))
        self.bundle = self.config["bundle"]
        self.windows = self.bundle["windows"]
        self.nsis = self.windows["nsis"]
        self.updater = self.config["plugins"]["updater"]

    def test_nsis_per_user_installer_configuration(self) -> None:
        self.assertEqual(self.bundle["targets"], ["nsis"])
        self.assertTrue(self.bundle["active"])
        self.assertEqual(self.bundle["publisher"], "WNDownloader")
        self.assertEqual(self.nsis["installMode"], "currentUser")
        self.assertEqual(self.nsis["startMenuFolder"], "WNDownloader")
        self.assertEqual(self.nsis["languages"], ["English"])
        self.assertFalse(self.nsis["displayLanguageSelector"])
        self.assertTrue((TAURI_DIR / self.nsis["installerIcon"]).is_file())
        self.assertTrue((TAURI_DIR / self.nsis["uninstallerIcon"]).is_file())
        self.assertEqual(
            self.windows["webviewInstallMode"],
            {"type": "downloadBootstrapper", "silent": True},
        )

    def test_license_file_is_bundled(self) -> None:
        license_path = (TAURI_DIR / self.bundle["licenseFile"]).resolve()
        self.assertEqual(license_path, (ROOT / "LICENSE").resolve())
        self.assertTrue(license_path.is_file())
        self.assertTrue(
            license_path.read_text(encoding="utf-8").startswith("MIT License")
        )

    def test_service_and_pandoc_resources_are_bundled(self) -> None:
        resources = self.bundle["resources"]
        # Directory sources (no glob) keep the PyInstaller ``_internal`` tree.
        self.assertEqual(resources["resources/service"], "service")
        self.assertEqual(resources["resources/pandoc"], "pandoc")
        self.assertEqual(
            resources["../../service/resources/migrations/"],
            "service/migrations/",
        )

    def test_updater_artifacts_and_endpoint_are_configured(self) -> None:
        self.assertTrue(self.bundle["createUpdaterArtifacts"])
        self.assertEqual(self.updater["endpoints"], [EXPECTED_ENDPOINT])
        self.assertEqual(self.updater["windows"]["installMode"], "passive")
        self.assertTrue(self.updater["requireSignedVersion"])

    def test_updater_public_key_is_a_real_minisign_key(self) -> None:
        pubkey = self.updater["pubkey"]
        self.assertTrue(pubkey)
        decoded = base64.b64decode(pubkey).decode("utf-8")
        self.assertIn("minisign public key", decoded)
        self.assertIn("RW", decoded)

    def test_private_key_directory_is_gitignored(self) -> None:
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("desktop/src-tauri/.tauri/", ignore)
        self.assertNotIn("wndownloader.key", json.dumps(self.config))

    def test_release_workflow_is_absent_or_valid(self) -> None:
        self.assertEqual(
            sync_version.check_release_workflow(
                ROOT, sync_version.read_pyproject_version(ROOT)
            ),
            [],
        )


class UpdaterHarnessAssetTests(unittest.TestCase):
    def test_signature_fixture_carries_the_signed_version(self) -> None:
        fixtures = TAURI_DIR / "tests" / "fixtures" / "updater"
        artifact = fixtures / "artifact.txt"
        signature_file = fixtures / "artifact.txt.sig"
        self.assertTrue(artifact.is_file())
        self.assertTrue(signature_file.is_file())

        decoded = base64.b64decode(
            signature_file.read_text(encoding="utf-8").strip()
        ).decode("utf-8")
        self.assertIn("trusted comment:", decoded)
        self.assertIn("version:2.0.0-beta.1", decoded)

    def test_updater_module_verifies_signatures_in_tests(self) -> None:
        source = (TAURI_DIR / "src" / "updater.rs").read_text(encoding="utf-8")
        self.assertIn("verify_update_signature", source)
        self.assertIn("tampered_artifact_is_rejected", source)
        self.assertIn("tampered_signature_is_rejected", source)
        self.assertIn("launch_check_due", source)
        self.assertIn("UPDATE_CHECK_INTERVAL_SECS", source)
        self.assertIn("UPDATE_PROGRESS_EVENT", source)


if __name__ == "__main__":
    unittest.main()
