"""Source-aware browser profile command tests with fake browsers."""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

import fenrirealm.config as fenrir_config
import fenrirealm.fetcher as fenrir_fetcher
import royalroad.config as royalroad_config
import royalroad.fetcher as royalroad_fetcher
from profiles import (
    ProfileStatus,
    apply_profile_override,
    login_url,
    open_login,
    reset_profile,
    resolve_profile_dir,
)
from scraper import parse_arguments, scrape_novel


class FakePage:
    """Records navigation calls from the open-login flow."""

    def __init__(self) -> None:
        self.goto_calls: list[tuple[str, str, int]] = []

    def goto(self, url: str, *, wait_until: str, timeout: int) -> None:
        self.goto_calls.append((url, wait_until, timeout))


class FakeSession:
    """Minimal stand-in for PersistentBrowserSession."""

    last: FakeSession | None = None

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.page = FakePage()
        self.closed = False
        FakeSession.last = self

    def get_page(self) -> FakePage:
        return self.page

    def close(self) -> None:
        self.closed = True


class ProfileResolutionTests(unittest.TestCase):
    def test_each_source_has_a_distinct_default_profile(self) -> None:
        royalroad = resolve_profile_dir("royalroad")
        fenrir = resolve_profile_dir("fenrirealm")

        self.assertEqual(
            royalroad.path,
            os.path.abspath(royalroad_config.BROWSER_PROFILE_DIR),
        )
        self.assertEqual(
            fenrir.path,
            os.path.abspath(fenrir_config.USER_DATA_DIR),
        )
        self.assertNotEqual(royalroad.path, fenrir.path)

    def test_explicit_override_wins(self) -> None:
        status = resolve_profile_dir("royalroad", "custom-profile")

        self.assertEqual(status.path, os.path.abspath("custom-profile"))

    def test_login_urls_are_source_aware(self) -> None:
        self.assertIn("fenrirealm.com", login_url("fenrirealm"))
        self.assertIn("royalroad.com", login_url("royalroad"))
        self.assertEqual(
            login_url("royalroad", "https://example.test/page"),
            "https://example.test/page",
        )

    def test_override_only_retargets_the_selected_source_session(self) -> None:
        original_fenrir = fenrir_fetcher._session.profile_dir
        original_royalroad = royalroad_fetcher._session.profile_dir
        self.addCleanup(
            setattr, fenrir_fetcher._session, "profile_dir", original_fenrir
        )
        self.addCleanup(
            setattr,
            royalroad_fetcher._session,
            "profile_dir",
            original_royalroad,
        )

        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "royalroad-profile")
            status = apply_profile_override("royalroad", target)

        self.assertIsNotNone(status)
        self.assertEqual(
            royalroad_fetcher._session.profile_dir, os.path.abspath(target)
        )
        self.assertEqual(
            fenrir_fetcher._session.profile_dir, original_fenrir
        )


class ProfileResetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)

    def _status(self, name: str, source: str = "royalroad") -> ProfileStatus:
        path = os.path.join(self.temp_dir, name)
        os.makedirs(path)
        with open(os.path.join(path, "marker"), "w", encoding="utf-8") as handle:
            handle.write(name)
        return ProfileStatus(source=source, path=path, exists=True)

    def test_reset_refuses_without_confirmation(self) -> None:
        status = self._status("royalroad")

        removed = reset_profile(status, confirm=lambda _prompt: False)

        self.assertFalse(removed)
        self.assertTrue(os.path.isdir(status.path))

    def test_reset_removes_after_confirmation(self) -> None:
        status = self._status("royalroad")

        removed = reset_profile(status, confirm=lambda _prompt: True)

        self.assertTrue(removed)
        self.assertFalse(os.path.exists(status.path))

    def test_assume_yes_skips_the_prompt(self) -> None:
        status = self._status("royalroad")

        def fail(_prompt: str) -> bool:
            raise AssertionError("confirmation should not be requested")

        removed = reset_profile(
            status, assume_yes=True, confirm=fail
        )

        self.assertTrue(removed)
        self.assertFalse(os.path.exists(status.path))

    def test_missing_profile_is_a_noop(self) -> None:
        status = ProfileStatus(
            source="royalroad",
            path=os.path.join(self.temp_dir, "absent"),
            exists=False,
        )

        self.assertFalse(reset_profile(status, assume_yes=True))

    def test_reset_never_touches_the_other_source(self) -> None:
        royalroad = self._status("royalroad", source="royalroad")
        fenrir = self._status("fenrirealm", source="fenrirealm")

        self.assertTrue(reset_profile(royalroad, assume_yes=True))

        self.assertFalse(os.path.exists(royalroad.path))
        self.assertTrue(os.path.isdir(fenrir.path))


class OpenLoginTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        FakeSession.last = None

    def test_open_login_navigates_waits_and_closes_cleanly(self) -> None:
        status = ProfileStatus(
            source="royalroad",
            path=os.path.join(self.temp_dir, "profile"),
            exists=False,
        )
        waits: list[bool] = []

        open_login(
            status,
            url="https://example.test/fiction",
            timeout_ms=1234,
            wait_for_user=lambda: waits.append(True),
            session_factory=FakeSession,
        )

        session = FakeSession.last
        assert session is not None
        self.assertEqual(session.kwargs["profile_dir"], status.path)
        self.assertFalse(session.kwargs["headless"])
        self.assertEqual(session.kwargs["timeout_ms"], 1234)
        self.assertEqual(
            session.page.goto_calls,
            [("https://example.test/fiction", "domcontentloaded", 1234)],
        )
        self.assertEqual(waits, [True])
        self.assertTrue(session.closed)

    def test_open_login_closes_when_the_wait_is_interrupted(self) -> None:
        status = ProfileStatus(
            source="fenrirealm",
            path=os.path.join(self.temp_dir, "profile"),
            exists=False,
        )

        def interrupt() -> None:
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            open_login(
                status,
                url="https://example.test/series",
                timeout_ms=500,
                wait_for_user=interrupt,
                session_factory=FakeSession,
            )

        session = FakeSession.last
        assert session is not None
        self.assertTrue(session.closed)


class ProfileCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        FakeSession.last = None

    def _profile(self, name: str) -> str:
        path = os.path.join(self.temp_dir, name)
        os.makedirs(path)
        with open(os.path.join(path, "marker"), "w", encoding="utf-8") as handle:
            handle.write(name)
        return path

    def test_reset_cancels_without_confirmation(self) -> None:
        profile = self._profile("royalroad")
        args = parse_arguments(
            [
                "--source",
                "royalroad",
                "--profile-dir",
                profile,
                "--reset-profile",
            ]
        )

        with patch("builtins.input", return_value="n"):
            with redirect_stdout(io.StringIO()) as output:
                scrape_novel(args)

        self.assertTrue(os.path.isdir(profile))
        self.assertIn("cancelled", output.getvalue().casefold())
        self.assertIn("exists", output.getvalue().casefold())

    def test_reset_with_yes_removes_only_the_selected_profile(self) -> None:
        royalroad = self._profile("royalroad")
        fenrir = self._profile("fenrirealm")
        report_path = os.path.join(self.temp_dir, "reset.json")
        args = parse_arguments(
            [
                "--source",
                "royalroad",
                "--profile-dir",
                royalroad,
                "--reset-profile",
                "--yes",
                "--report",
                report_path,
            ]
        )

        with redirect_stdout(io.StringIO()):
            scrape_novel(args)

        self.assertFalse(os.path.exists(royalroad))
        self.assertTrue(os.path.isdir(fenrir))
        with open(report_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["mode"], "reset_profile")

    def test_open_login_launches_one_fake_browser_and_exits(self) -> None:
        profile = os.path.join(self.temp_dir, "royalroad")
        report_path = os.path.join(self.temp_dir, "login.json")
        args = parse_arguments(
            [
                "--source",
                "royalroad",
                "--profile-dir",
                profile,
                "--open-login",
                "--report",
                report_path,
            ]
        )

        with (
            patch("profiles.PersistentBrowserSession", FakeSession),
            patch("builtins.input", return_value=""),
            redirect_stdout(io.StringIO()) as output,
        ):
            scrape_novel(args)

        session = FakeSession.last
        assert session is not None
        self.assertFalse(session.kwargs["headless"])
        self.assertEqual(session.kwargs["profile_dir"], profile)
        self.assertEqual(
            session.page.goto_calls[0][0],
            royalroad_config.SAMPLE_FICTION_URL,
        )
        self.assertTrue(session.closed)
        self.assertIn("not created yet", output.getvalue())
        with open(report_path, encoding="utf-8") as handle:
            report = json.load(handle)
        self.assertEqual(report["mode"], "open_login")
        self.assertEqual(report["chapters"], [])

    def test_novelight_rejects_profile_commands(self) -> None:
        for flag in ("--reset-profile", "--open-login", "--profile-dir"):
            with self.subTest(flag=flag):
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    with self.assertRaises(SystemExit):
                        parse_arguments(["--source", "novelight", flag, "x"])

                self.assertIn(
                    "unsupported_capability", stderr.getvalue()
                )

    def test_profile_commands_are_mutually_exclusive(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            with self.assertRaises(SystemExit):
                parse_arguments(
                    [
                        "--source",
                        "royalroad",
                        "--reset-profile",
                        "--open-login",
                    ]
                )

        self.assertIn("mutually exclusive", stderr.getvalue())

    def test_profile_commands_reject_download_modes(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            with self.assertRaises(SystemExit):
                parse_arguments(
                    [
                        "--source",
                        "royalroad",
                        "--reset-profile",
                        "--list-only",
                    ]
                )

        self.assertIn("--list-only", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
