"""Offline checks for the PyInstaller sidecar packaging assets."""

from __future__ import annotations

import ast
import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import smoke_service

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "service" / "pyinstaller.spec"
BUILD_SCRIPT = ROOT / "scripts" / "build_service.ps1"
SMOKE_SCRIPT = ROOT / "scripts" / "smoke_service.py"
STAGED_EXE = (
    ROOT
    / "desktop"
    / "src-tauri"
    / "resources"
    / "service"
    / "wndownloader-service.exe"
)


class PackagingAssetTests(unittest.TestCase):
    def test_spec_declares_onedir_bundle_resources_and_hidden_imports(self) -> None:
        spec = SPEC.read_text(encoding="utf-8")

        self.assertIn("__main__.py", spec)
        for module in (
            "browser",
            "config",
            "epub_builder",
            "fetcher",
            "manifest",
            "parser",
            "profiles",
            "source_config",
            "utils",
            "workflow",
        ):
            self.assertIn(f'"{module}"', spec, module)
        for package in ("novelight", "fenrirealm", "royalroad"):
            self.assertIn(f'"{package}"', spec, package)
        self.assertIn('collect_all("playwright")', spec)
        self.assertIn("styles.css", spec)
        self.assertIn('"migrations"', spec)
        self.assertIn("COLLECT(", spec)
        self.assertIn("wndownloader-service", spec)
        self.assertIn("version=VERSION_FILE", spec)
        self.assertIn("pyinstaller_hooks", spec)

    def test_workflow_hook_override_is_a_noop(self) -> None:
        hook = ROOT / "service" / "pyinstaller_hooks" / "hook-workflow.py"
        self.assertTrue(hook.is_file())
        tree = ast.parse(hook.read_text(encoding="utf-8"))
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
        self.assertEqual(calls, [])

    def test_build_script_cleans_builds_smokes_and_stages(self) -> None:
        script = BUILD_SCRIPT.read_text(encoding="utf-8")

        self.assertIn("pyinstaller.spec", script)
        self.assertIn("smoke_service.py", script)
        self.assertIn(r"desktop\src-tauri\resources\service", script)
        self.assertIn("wndownloader-service.exe", script)
        self.assertIn("$StartupLimitSeconds = 10.0", script)
        self.assertIn("Remove-Item", script)
        self.assertIn("Copy-Item", script)
        self.assertIn("--noconfirm", script)

    def test_staged_service_and_build_dirs_are_gitignored(self) -> None:
        ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("desktop/src-tauri/resources/service/", ignore)
        self.assertIn("desktop/src-tauri/resources/pandoc/", ignore)


class SmokeHelperTests(unittest.TestCase):
    def test_parse_handshake_accepts_the_contract(self) -> None:
        line = json.dumps(
            {
                "event": "ready",
                "host": "127.0.0.1",
                "port": 51234,
                "version": "2.0.0-beta.1",
            }
        )
        payload = smoke_service.parse_handshake(line)
        self.assertEqual(payload["port"], 51234)

    def test_parse_handshake_rejects_invalid_lines(self) -> None:
        bad_lines = [
            "not json",
            json.dumps(
                {"event": "starting", "host": "127.0.0.1", "port": 1, "version": "1"}
            ),
            json.dumps(
                {"event": "ready", "host": "0.0.0.0", "port": 1, "version": "1"}
            ),
            json.dumps(
                {"event": "ready", "host": "127.0.0.1", "port": 0, "version": "1"}
            ),
            json.dumps({"event": "ready", "host": "127.0.0.1", "port": 1}),
        ]
        for line in bad_lines:
            with self.subTest(line=line), self.assertRaises(ValueError):
                smoke_service.parse_handshake(line)

    def test_directory_size_sums_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a.bin").write_bytes(b"x" * 10)
            (root / "nested").mkdir()
            (root / "nested" / "b.bin").write_bytes(b"y" * 5)

            self.assertEqual(smoke_service.directory_size(root), (15, 2))
            self.assertEqual(smoke_service.directory_size(root / "a.bin"), (10, 1))

    def test_missing_executable_fails_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.exe"
            with self.assertRaises(FileNotFoundError):
                smoke_service.run_smoke(missing)
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                exit_code = smoke_service.main(["--exe", str(missing)])
        self.assertEqual(exit_code, 1)
        self.assertIn("smoke test failed", stderr.getvalue())


class StagedSidecarSmokeTests(unittest.TestCase):
    """Runs the real staged executable when it has been built (M10.1)."""

    @unittest.skipUnless(
        STAGED_EXE.is_file(),
        "staged sidecar not built; run scripts/build_service.ps1",
    )
    def test_staged_sidecar_handshakes_serves_health_and_shuts_down(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(SMOKE_SCRIPT),
                "--exe",
                str(STAGED_EXE),
                "--startup-limit",
                "10",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertIn("smoke test passed", result.stdout)
        self.assertIn('"health_ok": true', result.stdout)
        self.assertIn('"shutdown_ok": true', result.stdout)


if __name__ == "__main__":
    unittest.main()
