"""Offline tests for Pandoc resolution, browser detection, and provisioning."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from browser_runtime import (
    CHROME_ENV,
    EDGE_ENV,
    detect_browser_channels,
    detect_browsers,
)
from pandoc_runtime import (
    PANDOC_DIR_ENV,
    PANDOC_EXE_ENV,
    PANDOC_MAJOR,
    PANDOC_VERSION,
    PandocUnavailableError,
    parse_pandoc_version,
    resolve_pandoc_executable,
)
from service.wndownloader_service import provisioning
from service.wndownloader_service.config import (
    DATA_DIR_ENV,
    LOG_DIR_ENV,
    TOKEN_ENV,
    ServiceConfig,
)
from service.wndownloader_service.core.engine import Engine
from service.wndownloader_service.core.errors import EpubUnavailable
from service.wndownloader_service.main import create_app, log_runtime_diagnostics
from service.wndownloader_service.provisioning import (
    RuntimeProvisioner,
    chromium_status,
    expected_chromium_revision,
    pandoc_status,
)
from tests.service.api_helpers import (
    TOKEN,
    FakeAdapter,
    api_request,
    fixture_metadata,
)


def completed(
    stdout: str = "", stderr: str = "", returncode: int = 0
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["pandoc"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def version_output(version: str = "3.8.3") -> subprocess.CompletedProcess[str]:
    return completed(f"pandoc {version}\nFeatures: +server +lua\n")


class PandocResolutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.bundled_dir = self.temp_dir / "bundled"
        self.bundled_dir.mkdir()
        self.bundled_exe = self.bundled_dir / "pandoc.exe"
        self.bundled_exe.write_bytes(b"fake")

    def test_explicit_override_wins_over_bundled_and_path(self) -> None:
        explicit = self.temp_dir / "custom" / "pandoc.exe"
        explicit.parent.mkdir()
        explicit.write_bytes(b"fake")
        env = {
            PANDOC_EXE_ENV: str(explicit),
            PANDOC_DIR_ENV: str(self.bundled_dir),
        }

        resolution = resolve_pandoc_executable(
            env=env,
            exists=lambda path: True,
            which=lambda name: r"C:\PATH\pandoc.exe",
        )

        self.assertEqual(resolution.path, str(explicit))
        self.assertEqual(resolution.source, "explicit")

    def test_bundled_pandoc_wins_over_path(self) -> None:
        resolution = resolve_pandoc_executable(
            env={PANDOC_DIR_ENV: str(self.bundled_dir)},
            exists=lambda path: path == str(self.bundled_exe) or path == r"C:\PATH\pandoc.exe",
            which=lambda name: r"C:\PATH\pandoc.exe",
        )

        self.assertEqual(resolution.path, str(self.bundled_exe))
        self.assertEqual(resolution.source, "bundled")

    def test_source_tree_bundle_is_found_without_env_overrides(self) -> None:
        root = self.temp_dir / "repo"
        staged = root / "desktop" / "src-tauri" / "resources" / "pandoc" / "pandoc.exe"
        staged.parent.mkdir(parents=True)
        staged.write_bytes(b"fake")

        resolution = resolve_pandoc_executable(
            env={},
            exists=lambda path: Path(path).exists(),
            which=lambda name: r"C:\PATH\pandoc.exe",
            bundle_root=root,
        )

        self.assertEqual(resolution.path, str(staged))
        self.assertEqual(resolution.source, "bundled")

    def test_path_pandoc_used_when_no_bundle_exists(self) -> None:
        resolution = resolve_pandoc_executable(
            env={},
            exists=lambda path: path == r"C:\Tools\pandoc.exe",
            which=lambda name: r"C:\Tools\pandoc.exe",
            bundle_root=self.temp_dir / "empty",
        )

        self.assertEqual(resolution.path, r"C:\Tools\pandoc.exe")
        self.assertEqual(resolution.source, "path")

    def test_missing_pandoc_returns_a_clear_error(self) -> None:
        resolution = resolve_pandoc_executable(
            env={},
            exists=lambda path: False,
            which=lambda name: None,
            bundle_root=self.temp_dir / "empty",
        )

        self.assertIsNone(resolution.path)
        self.assertIsNone(resolution.source)
        self.assertIn("Pandoc 3.x was not found", resolution.error or "")

    def test_missing_explicit_override_is_reported(self) -> None:
        missing = str(self.temp_dir / "nope" / "pandoc.exe")
        resolution = resolve_pandoc_executable(
            env={PANDOC_EXE_ENV: missing},
            exists=lambda path: False,
            which=lambda name: r"C:\PATH\pandoc.exe",
        )

        self.assertIsNone(resolution.path)
        self.assertIn(PANDOC_EXE_ENV, resolution.error or "")
        self.assertIn(missing, resolution.error or "")

    def test_parse_pandoc_version(self) -> None:
        self.assertEqual(parse_pandoc_version("pandoc 3.8.3\nFeatures: x"), "3.8.3")
        self.assertEqual(parse_pandoc_version("pandoc.exe 3.1\n"), "3.1")
        self.assertIsNone(parse_pandoc_version("not pandoc"))


class PandocStatusTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.bundled_dir = self.temp_dir / "bundled"
        self.bundled_dir.mkdir()
        self.bundled_exe = self.bundled_dir / "pandoc.exe"
        self.bundled_exe.write_bytes(b"fake")

    def status(self, run: Any, **env: str) -> dict[str, Any]:
        return pandoc_status(
            env={PANDOC_DIR_ENV: str(self.bundled_dir), **env},
            exists=lambda path: Path(path).is_file(),
            which=lambda name: r"C:\PATH\pandoc.exe",
            run=run,
        )

    def test_reports_bundled_pandoc_version_and_source(self) -> None:
        calls: list[list[str]] = []

        def run(command: list[str]) -> subprocess.CompletedProcess[str]:
            calls.append(command)
            return version_output()

        status = self.status(run)

        self.assertTrue(status["available"])
        self.assertEqual(status["version"], PANDOC_VERSION)
        self.assertEqual(status["source"], "bundled")
        self.assertEqual(status["path"], str(self.bundled_exe))
        self.assertEqual(status["expected_major"], PANDOC_MAJOR)
        self.assertEqual(status["bundled_version"], PANDOC_VERSION)
        self.assertIsNone(status["error"])
        self.assertEqual(calls, [[str(self.bundled_exe), "--version"]])

    def test_missing_pandoc_is_unavailable_with_a_clear_error(self) -> None:
        status = pandoc_status(
            env={},
            exists=lambda path: False,
            which=lambda name: None,
            bundle_root=self.temp_dir / "empty",
        )

        self.assertFalse(status["available"])
        self.assertIsNone(status["version"])
        self.assertIsNone(status["path"])
        self.assertIn("Pandoc 3.x was not found", status["error"] or "")

    def test_non_3x_pandoc_is_rejected(self) -> None:
        status = self.status(lambda command: version_output("2.19.2"))

        self.assertFalse(status["available"])
        self.assertEqual(status["version"], "2.19.2")
        self.assertIn("Pandoc 3.x is required", status["error"] or "")
        self.assertIn("2.19.2", status["error"] or "")

    def test_pandoc_version_failure_is_reported(self) -> None:
        status = self.status(
            lambda command: completed(stderr="boom", returncode=1)
        )

        self.assertFalse(status["available"])
        self.assertIn("Pandoc --version failed", status["error"] or "")
        self.assertIn("boom", status["error"] or "")

    def test_unparseable_version_output_is_reported(self) -> None:
        status = self.status(lambda command: completed("garbage"))

        self.assertFalse(status["available"])
        self.assertIn("did not report a version", status["error"] or "")


class BrowserDetectionTests(unittest.TestCase):
    def test_edge_is_used_when_chrome_is_absent(self) -> None:
        browsers = detect_browsers(
            env={"ProgramFiles": r"C:\PF", "ProgramFiles(x86)": r"C:\PF86"},
            exists=lambda path: path == r"C:\PF86\Microsoft\Edge\Application\msedge.exe",
        )

        self.assertFalse(browsers["chrome"]["available"])
        self.assertTrue(browsers["edge"]["available"])
        self.assertEqual(browsers["channels"], ["msedge"])
        self.assertEqual(browsers["selected_channel"], "msedge")

    def test_chrome_is_preferred_when_both_are_installed(self) -> None:
        installed = {
            r"C:\PF\Google\Chrome\Application\chrome.exe",
            r"C:\PF86\Microsoft\Edge\Application\msedge.exe",
        }
        browsers = detect_browsers(
            env={
                "ProgramFiles": r"C:\PF",
                "ProgramFiles(x86)": r"C:\PF86",
                "LOCALAPPDATA": r"C:\Local",
            },
            exists=lambda path: path in installed,
        )

        self.assertEqual(browsers["channels"], ["chrome", "msedge"])
        self.assertEqual(browsers["selected_channel"], "chrome")
        self.assertEqual(
            browsers["chrome"]["path"],
            r"C:\PF\Google\Chrome\Application\chrome.exe",
        )
        self.assertEqual(
            browsers["edge"]["path"],
            r"C:\PF86\Microsoft\Edge\Application\msedge.exe",
        )

    def test_no_browser_means_no_channels(self) -> None:
        browsers = detect_browsers(env={}, exists=lambda path: False)

        self.assertEqual(browsers["channels"], [])
        self.assertIsNone(browsers["selected_channel"])
        self.assertEqual(
            detect_browser_channels(env={}, exists=lambda path: False), []
        )

    def test_explicit_browser_overrides_are_honored(self) -> None:
        custom = r"C:\Custom\chrome.exe"
        browsers = detect_browsers(
            env={CHROME_ENV: custom, EDGE_ENV: r"C:\Missing\msedge.exe"},
            exists=lambda path: path == custom,
        )

        self.assertEqual(browsers["chrome"]["path"], custom)
        self.assertFalse(browsers["edge"]["available"])
        self.assertEqual(browsers["channels"], ["chrome"])

    def test_windows_env_lookup_is_case_insensitive(self) -> None:
        browsers = detect_browsers(
            env={"PROGRAMFILES": r"C:\PF"},
            exists=lambda path: path == r"C:\PF\Google\Chrome\Application\chrome.exe",
        )

        self.assertTrue(browsers["chrome"]["available"])


class ChromiumRevisionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)

    def test_expected_revision_comes_from_playwright_browsers_json(self) -> None:
        revision = expected_chromium_revision()

        self.assertIsNotNone(revision)
        self.assertTrue((revision or "").isdigit())

    def test_expected_revision_reads_a_custom_browsers_json(self) -> None:
        path = self.temp_dir / "browsers.json"
        path.write_text(
            json.dumps(
                {"browsers": [{"name": "firefox", "revision": "1"}, {"name": "chromium", "revision": "9001"}]}
            ),
            encoding="utf-8",
        )

        self.assertEqual(expected_chromium_revision(path), "9001")

    def test_matching_revision_is_installed(self) -> None:
        browsers_dir = self.temp_dir / "ms-playwright"
        (browsers_dir / "chromium-1248").mkdir(parents=True)

        status = chromium_status(
            expected_revision="1248", browsers_dir=browsers_dir
        )

        self.assertTrue(status["installed"])
        self.assertEqual(status["installed_revision"], "1248")
        self.assertFalse(status["mismatch"])
        self.assertEqual(status["path"], str(browsers_dir / "chromium-1248"))

    def test_other_revision_is_reported_as_a_mismatch(self) -> None:
        browsers_dir = self.temp_dir / "ms-playwright"
        (browsers_dir / "chromium-1259").mkdir(parents=True)
        (browsers_dir / "chromium_headless_shell-1259").mkdir()

        status = chromium_status(
            expected_revision="1248", browsers_dir=browsers_dir
        )

        self.assertFalse(status["installed"])
        self.assertTrue(status["mismatch"])
        self.assertEqual(status["installed_revision"], "1259")
        self.assertIsNone(status["path"])

    def test_missing_browsers_dir_is_not_an_error(self) -> None:
        status = chromium_status(
            expected_revision="1248",
            browsers_dir=self.temp_dir / "missing",
        )

        self.assertFalse(status["installed"])
        self.assertFalse(status["mismatch"])
        self.assertIsNone(status["installed_revision"])

    def test_browsers_dir_honors_playwright_env(self) -> None:
        from service.wndownloader_service.provisioning import playwright_browsers_dir

        self.assertEqual(
            playwright_browsers_dir({"PLAYWRIGHT_BROWSERS_PATH": r"D:\PW"}),
            Path(r"D:\PW"),
        )


class RuntimeProvisionerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.browsers_dir = self.temp_dir / "ms-playwright"
        self.browsers_dir.mkdir()

    def make_provisioner(
        self,
        *,
        installer: Any = None,
        expected: str = "1248",
        channels: list[str] | None = None,
        pandoc_available: bool = True,
    ) -> RuntimeProvisioner:
        return RuntimeProvisioner(
            pandoc_resolver=lambda: {
                "available": pandoc_available,
                "version": "3.8.3" if pandoc_available else None,
                "path": r"C:\bundle\pandoc.exe" if pandoc_available else None,
                "source": "bundled" if pandoc_available else None,
                "expected_major": 3,
                "bundled_version": "3.8.3",
                "error": None if pandoc_available else "Pandoc 3.x was not found.",
            },
            browser_detector=lambda: {
                "chrome": {"available": "chrome" in (channels or []), "path": None},
                "edge": {"available": "msedge" in (channels or []), "path": None},
                "channels": list(channels or []),
                "selected_channel": channels[0] if channels else None,
            },
            chromium_status_reader=lambda: chromium_status(
                expected_revision=expected, browsers_dir=self.browsers_dir
            ),
            chromium_installer=installer or (lambda: None),
            clock=lambda: "2027-03-03T12:00:00Z",
        )

    def test_diagnostics_needs_chromium_only_without_any_browser(self) -> None:
        none_available = self.make_provisioner(channels=[]).diagnostics()
        self.assertFalse(none_available["browser"]["ready"])
        self.assertTrue(none_available["browser"]["needs_chromium"])
        self.assertTrue(none_available["epub_available"])

        edge_only = self.make_provisioner(channels=["msedge"]).diagnostics()
        self.assertTrue(edge_only["browser"]["ready"])
        self.assertFalse(edge_only["browser"]["needs_chromium"])
        self.assertEqual(edge_only["browser"]["selected_channel"], "msedge")

        (self.browsers_dir / "chromium-1248").mkdir()
        with_chromium = self.make_provisioner(channels=[]).diagnostics()
        self.assertTrue(with_chromium["browser"]["ready"])
        self.assertFalse(with_chromium["browser"]["needs_chromium"])

    def test_diagnostics_reports_unavailable_pandoc(self) -> None:
        diagnostics = self.make_provisioner(pandoc_available=False).diagnostics()

        self.assertFalse(diagnostics["epub_available"])
        self.assertFalse(diagnostics["pandoc"]["available"])
        self.assertIn("Pandoc 3.x was not found", diagnostics["pandoc"]["error"])

    def test_fake_install_creates_the_pinned_revision_and_succeeds(self) -> None:
        calls: list[str] = []

        def installer() -> None:
            calls.append("install")
            (self.browsers_dir / "chromium-1248").mkdir()

        provisioner = self.make_provisioner(installer=installer, channels=[])

        started = provisioner.start_chromium_install()
        self.assertEqual(started["state"], "installing")
        self.assertEqual(started["expected_revision"], "1248")

        finished = provisioner.wait_for_install()
        self.assertEqual(calls, ["install"])
        self.assertEqual(finished["state"], "succeeded")
        self.assertEqual(finished["installed_revision"], "1248")
        self.assertEqual(
            finished["message"], "Chromium revision 1248 installed and verified."
        )
        self.assertIsNone(finished["error"])
        self.assertEqual(finished["finished_at"], "2027-03-03T12:00:00Z")

        diagnostics = provisioner.diagnostics()
        self.assertTrue(diagnostics["browser"]["chromium"]["installed"])
        self.assertTrue(diagnostics["browser"]["ready"])
        self.assertFalse(diagnostics["browser"]["needs_chromium"])
        self.assertEqual(
            diagnostics["browser"]["chromium"]["install"]["state"], "succeeded"
        )

    def test_install_with_wrong_revision_fails_verification(self) -> None:
        def installer() -> None:
            (self.browsers_dir / "chromium-1259").mkdir()

        provisioner = self.make_provisioner(installer=installer)

        provisioner.start_chromium_install()
        finished = provisioner.wait_for_install()

        self.assertEqual(finished["state"], "failed")
        self.assertEqual(finished["installed_revision"], "1259")
        self.assertIn("does not match", finished["message"] or "")
        self.assertIn("1259", finished["message"] or "")
        self.assertIn("1248", finished["message"] or "")

    def test_install_that_leaves_nothing_fails_verification(self) -> None:
        provisioner = self.make_provisioner(installer=lambda: None)

        provisioner.start_chromium_install()
        finished = provisioner.wait_for_install()

        self.assertEqual(finished["state"], "failed")
        self.assertIn("was not found after the install finished", finished["message"] or "")

    def test_install_error_is_reported(self) -> None:
        def installer() -> None:
            raise RuntimeError("network unreachable")

        provisioner = self.make_provisioner(installer=installer)

        provisioner.start_chromium_install()
        finished = provisioner.wait_for_install()

        self.assertEqual(finished["state"], "failed")
        self.assertEqual(finished["error"], "network unreachable")
        self.assertIn("Chromium install failed: network unreachable", finished["message"] or "")

    def test_start_while_installing_does_not_start_a_second_download(self) -> None:
        gate = threading.Event()
        calls: list[str] = []

        def installer() -> None:
            calls.append("install")
            gate.wait(5)
            (self.browsers_dir / "chromium-1248").mkdir()

        provisioner = self.make_provisioner(installer=installer, channels=[])
        provisioner.start_chromium_install()
        second = provisioner.start_chromium_install()

        self.assertEqual(second["state"], "installing")
        self.assertEqual(calls, ["install"])
        gate.set()
        finished = provisioner.wait_for_install()
        self.assertEqual(finished["state"], "succeeded")
        self.assertEqual(calls, ["install"])


class ProvisioningApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.browsers_dir = self.temp_dir / "ms-playwright"
        self.browsers_dir.mkdir()

    def config(self) -> ServiceConfig:
        return ServiceConfig.from_env(
            {
                DATA_DIR_ENV: str(self.temp_dir / "data"),
                LOG_DIR_ENV: str(self.temp_dir / "logs"),
                TOKEN_ENV: TOKEN,
            }
        )

    def app(self, provisioner: RuntimeProvisioner) -> Any:
        return create_app(
            self.config(),
            adapter_factory=lambda source: FakeAdapter(),
            provisioner=provisioner,
        )

    def make_provisioner(self, **kwargs: Any) -> RuntimeProvisioner:
        defaults: dict[str, Any] = {
            "pandoc_resolver": lambda: {
                "available": True,
                "version": "3.8.3",
                "path": r"C:\bundle\pandoc.exe",
                "source": "bundled",
                "expected_major": 3,
                "bundled_version": "3.8.3",
                "error": None,
            },
            "browser_detector": lambda: {
                "chrome": {"available": True, "path": r"C:\Chrome\chrome.exe"},
                "edge": {"available": False, "path": None},
                "channels": ["chrome"],
                "selected_channel": "chrome",
            },
            "chromium_status_reader": lambda: chromium_status(
                expected_revision="1248", browsers_dir=self.browsers_dir
            ),
            "chromium_installer": lambda: None,
        }
        defaults.update(kwargs)
        return RuntimeProvisioner(**defaults)

    def test_diagnostics_endpoint_reports_runtime(self) -> None:
        app = self.app(self.make_provisioner())

        response = api_request(app, "GET", "/api/system/diagnostics")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["epub_available"])
        self.assertEqual(payload["pandoc"]["version"], "3.8.3")
        self.assertEqual(payload["pandoc"]["source"], "bundled")
        self.assertEqual(payload["browser"]["channels"], ["chrome"])
        self.assertEqual(payload["browser"]["selected_channel"], "chrome")
        self.assertTrue(payload["browser"]["ready"])
        self.assertFalse(payload["browser"]["needs_chromium"])
        self.assertEqual(
            payload["browser"]["chromium"]["expected_revision"], "1248"
        )
        self.assertEqual(payload["browser"]["chromium"]["install"]["state"], "idle")

    def test_diagnostics_requires_authentication(self) -> None:
        app = self.app(self.make_provisioner())

        response = api_request(
            app, "GET", "/api/system/diagnostics", token=None
        )

        self.assertEqual(response.status_code, 401)

    def test_install_endpoint_runs_and_verifies_the_pinned_chromium(self) -> None:
        def installer() -> None:
            (self.browsers_dir / "chromium-1248").mkdir()

        provisioner = self.make_provisioner(
            browser_detector=lambda: {
                "chrome": {"available": False, "path": None},
                "edge": {"available": False, "path": None},
                "channels": [],
                "selected_channel": None,
            },
            chromium_installer=installer,
        )
        app = self.app(provisioner)

        response = api_request(
            app, "POST", "/api/system/browsers/chromium/install"
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["state"], "installing")

        provisioner.wait_for_install()
        diagnostics = api_request(app, "GET", "/api/system/diagnostics").json()

        self.assertTrue(diagnostics["browser"]["chromium"]["installed"])
        self.assertEqual(
            diagnostics["browser"]["chromium"]["install"]["state"], "succeeded"
        )
        self.assertEqual(
            diagnostics["browser"]["chromium"]["install"]["installed_revision"],
            "1248",
        )
        self.assertFalse(diagnostics["browser"]["needs_chromium"])

    def test_rebuild_returns_503_when_pandoc_is_unavailable(self) -> None:
        provisioner = self.make_provisioner(
            pandoc_resolver=lambda: {
                "available": False,
                "version": None,
                "path": None,
                "source": None,
                "expected_major": 3,
                "bundled_version": "3.8.3",
                "error": "Pandoc 3.x was not found.",
            }
        )
        app = self.app(provisioner)

        response = api_request(
            app, "POST", "/api/novels/any-novel/rebuild", json={}
        )

        self.assertEqual(response.status_code, 503)
        payload = response.json()
        self.assertEqual(payload["code"], "epub_unavailable")
        self.assertIn("EPUB generation is unavailable", payload["message"])
        self.assertIn("Pandoc 3.x was not found.", payload["message"])
        self.assertEqual(payload["details"]["engine"], "pandoc")

    def test_startup_diagnostics_log_versions_and_warn_when_unavailable(self) -> None:
        provisioner = self.make_provisioner()

        with self.assertLogs(
            "service.wndownloader_service.main", level="INFO"
        ) as logs:
            log_runtime_diagnostics(provisioner)
        output = "\n".join(logs.output)
        self.assertIn("pandoc=3.8.3 (bundled)", output)
        self.assertIn("browsers=chrome", output)
        self.assertIn("chromium=1248", output)
        self.assertIn("epub=available", output)

        unavailable = self.make_provisioner(
            pandoc_resolver=lambda: {
                "available": False,
                "version": None,
                "path": None,
                "source": None,
                "expected_major": 3,
                "bundled_version": "3.8.3",
                "error": "Pandoc 3.x was not found.",
            },
            browser_detector=lambda: {
                "chrome": {"available": False, "path": None},
                "edge": {"available": False, "path": None},
                "channels": [],
                "selected_channel": None,
            },
        )
        with self.assertLogs(
            "service.wndownloader_service.main", level="INFO"
        ) as logs:
            log_runtime_diagnostics(unavailable)
        output = "\n".join(logs.output)
        self.assertIn("WARNING", output)
        self.assertIn("EPUB generation is unavailable", output)
        self.assertIn("No Chrome or Edge installation was detected", output)


class EngineEpubUnavailableTests(unittest.TestCase):
    def test_missing_pandoc_surfaces_as_epub_unavailable(self) -> None:
        temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, temp_dir, ignore_errors=True)
        library = Path(temp_dir) / "library"

        def write_epub(**kwargs: Any) -> str:
            path = Path(str(kwargs["output_dir"])) / str(kwargs["epub_filename"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("epub", encoding="utf-8")
            return str(path)

        def missing_pandoc(**kwargs: Any) -> str:
            raise PandocUnavailableError("Pandoc 3.x was not found.")

        adapter = FakeAdapter()
        seeded = Engine(
            library_root=library,
            job_id="job-seed",
            adapter_factory=lambda source: adapter,
            epub_builder=write_epub,
            css_file="",
            delay=0,
            sleep=lambda seconds: None,
        ).download_selection("https://novelight.net/novel/42")

        broken = Engine(
            library_root=library,
            job_id="job-rebuild",
            adapter_factory=lambda source: adapter,
            epub_builder=missing_pandoc,
            css_file="",
            delay=0,
            sleep=lambda seconds: None,
        )

        with self.assertRaises(EpubUnavailable) as raised:
            broken.rebuild(fixture_metadata())

        self.assertEqual(raised.exception.code, "epub_unavailable")
        self.assertIn("EPUB generation is unavailable", raised.exception.message)
        self.assertEqual(raised.exception.details["engine"], "pandoc")
        self.assertEqual(seeded.status, "complete")

    def test_provisioning_module_exports_expected_helpers(self) -> None:
        self.assertIs(provisioning.RuntimeProvisioner, RuntimeProvisioner)
        self.assertTrue(hasattr(provisioning, "install_playwright_chromium"))


if __name__ == "__main__":
    unittest.main()
