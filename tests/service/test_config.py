"""Service configuration and bundle-safe resource tests."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import platformdirs

from service.wndownloader_service import __version__
from service.wndownloader_service import config as service_config


class ConfigDefaultsTests(unittest.TestCase):
    def test_version_matches_package_metadata(self) -> None:
        settings = service_config.ServiceConfig.from_env({})

        self.assertEqual(settings.version, __version__)
        self.assertTrue(settings.version)

    def test_default_data_dir_uses_platformdirs_and_logs_live_below_it(self) -> None:
        settings = service_config.ServiceConfig.from_env({})

        self.assertEqual(
            settings.data_dir,
            Path(os.path.abspath(platformdirs.user_data_dir("WNDownloader"))),
        )
        self.assertEqual(settings.data_dir, settings.log_dir.parent)
        self.assertEqual(settings.log_dir.name, "logs")
        self.assertEqual(settings.host, "127.0.0.1")
        self.assertEqual(settings.port, 0)

    def test_feature_flags_have_safe_defaults(self) -> None:
        flags = service_config.ServiceConfig.from_env({}).feature_flags

        self.assertFalse(flags.scheduler)
        self.assertTrue(flags.browser_fallback)
        self.assertFalse(flags.raw_cache)


class ConfigOverrideTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)

    def test_data_and_log_directories_can_be_overridden(self) -> None:
        data_dir = os.path.join(self.temp_dir, "data")
        log_dir = os.path.join(self.temp_dir, "logs")

        settings = service_config.ServiceConfig.from_env(
            {
                "WNDOWNLOADER_DATA_DIR": data_dir,
                "WNDOWNLOADER_LOG_DIR": log_dir,
            }
        )

        self.assertEqual(settings.data_dir, Path(os.path.abspath(data_dir)))
        self.assertEqual(settings.log_dir, Path(os.path.abspath(log_dir)))

    def test_host_port_and_feature_flags_can_be_overridden(self) -> None:
        settings = service_config.ServiceConfig.from_env(
            {
                "WNDOWNLOADER_SERVICE_HOST": "127.0.0.2",
                "WNDOWNLOADER_SERVICE_PORT": "8765",
                "WNDOWNLOADER_FEATURE_SCHEDULER": "yes",
                "WNDOWNLOADER_FEATURE_BROWSER_FALLBACK": "off",
                "WNDOWNLOADER_FEATURE_RAW_CACHE": "true",
            }
        )

        self.assertEqual(settings.host, "127.0.0.2")
        self.assertEqual(settings.port, 8765)
        self.assertTrue(settings.feature_flags.scheduler)
        self.assertFalse(settings.feature_flags.browser_fallback)
        self.assertTrue(settings.feature_flags.raw_cache)

    def test_invalid_port_and_boolean_values_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            service_config.ServiceConfig.from_env(
                {"WNDOWNLOADER_SERVICE_PORT": "not-a-port"}
            )
        with self.assertRaises(ValueError):
            service_config.ServiceConfig.from_env(
                {"WNDOWNLOADER_SERVICE_PORT": "70000"}
            )
        with self.assertRaises(ValueError):
            service_config.ServiceConfig.from_env(
                {"WNDOWNLOADER_FEATURE_SCHEDULER": "sometimes"}
            )

    def test_ensure_directories_creates_both_roots(self) -> None:
        settings = service_config.ServiceConfig.from_env(
            {
                "WNDOWNLOADER_DATA_DIR": os.path.join(self.temp_dir, "data"),
                "WNDOWNLOADER_LOG_DIR": os.path.join(self.temp_dir, "logs"),
            }
        )

        settings.ensure_directories()

        self.assertTrue(settings.data_dir.is_dir())
        self.assertTrue(settings.log_dir.is_dir())


class ResourcePathTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)

    def test_stylesheet_resolves_without_using_the_working_directory(self) -> None:
        original = os.getcwd()
        os.chdir(self.temp_dir)
        self.addCleanup(os.chdir, original)

        style_path = service_config.resolve_style_path()

        self.assertEqual(style_path.name, "styles.css")
        self.assertTrue(style_path.is_file())
        self.assertTrue(style_path.is_absolute())

    def test_frozen_bundle_root_wins_for_resources(self) -> None:
        bundle = Path(self.temp_dir) / "bundle"
        resources = bundle / "service" / "resources"
        resources.mkdir(parents=True)
        (bundle / "styles.css").write_text("body {}", encoding="utf-8")

        with patch.object(sys, "_MEIPASS", str(bundle), create=True):
            self.assertEqual(service_config.bundle_root(), bundle)
            self.assertEqual(
                service_config.resolve_style_path(), bundle / "styles.css"
            )
            self.assertEqual(service_config.resolve_resources_dir(), resources)

    def test_source_tree_resources_dir_is_the_service_directory(self) -> None:
        resources = service_config.resolve_resources_dir()

        self.assertEqual(resources.name, "resources")
        self.assertTrue(resources.is_dir())


if __name__ == "__main__":
    unittest.main()
