"""Offline tests for per-source browser profiles and the challenge handoff."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

from profiles import ProfileStatus
from service.wndownloader_service.browser_profiles import BrowserProfileManager
from service.wndownloader_service.config import (
    DATA_DIR_ENV,
    LOG_DIR_ENV,
    TOKEN_ENV,
    ServiceConfig,
)
from service.wndownloader_service.context import AppContext
from service.wndownloader_service.main import create_app
from service.wndownloader_service.recovery import enqueue_job_retry
from service.wndownloader_service.worker import JobWorker, ServiceJobExecutor
from tests.service.api_helpers import (
    TOKEN,
    FakeAdapter,
    FakeFactory,
    api_request,
    fixture_chapters,
    fixture_metadata,
)


class FakePage:
    """Minimal page: records navigation and mirrors the browser's closed state."""

    def __init__(self, browser: FakeBrowser) -> None:
        self.browser = browser

    def goto(self, url: str, **kwargs: Any) -> None:
        self.browser.visited.append((url, kwargs))

    def is_closed(self) -> bool:
        return self.browser.closed


class FakeBrowser:
    """Fake persistent Playwright context for profile browser sessions."""

    def __init__(self, profile_dir: str, headless: bool, timeout_ms: int) -> None:
        self.profile_dir = profile_dir
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.visited: list[tuple[str, dict[str, Any]]] = []
        self.pages: list[FakePage] = []
        self.closed = False
        self.close_calls = 0

    def get_page(self) -> FakePage:
        page = FakePage(self)
        self.pages.append(page)
        return page

    def close(self) -> None:
        self.closed = True
        self.close_calls += 1


class FakeBrowserFactory:
    """Callable session factory that records every launched fake browser."""

    def __init__(self) -> None:
        self.created: list[FakeBrowser] = []
        self.error: Exception | None = None

    def __call__(
        self, *, profile_dir: str, headless: bool, timeout_ms: int
    ) -> FakeBrowser:
        if self.error is not None:
            raise self.error
        browser = FakeBrowser(
            profile_dir=profile_dir, headless=headless, timeout_ms=timeout_ms
        )
        self.created.append(browser)
        return browser


class ProfileApiTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.paths = {
            "fenrirealm": self.temp_dir / "fenrir-profile",
            "royalroad": self.temp_dir / "royalroad-profile",
        }
        self.factory = FakeBrowserFactory()
        self.probe_result: dict[str, Any] = {
            "ok": True,
            "status": "ok",
            "message": "The source page loaded without a browser challenge.",
        }
        self.probe_error: Exception | None = None
        self.probe_calls: list[tuple[str, str, str, int]] = []

        def probe(
            source: str, path: str, url: str, timeout_ms: int
        ) -> dict[str, Any]:
            self.probe_calls.append((source, path, url, timeout_ms))
            if self.probe_error is not None:
                raise self.probe_error
            return dict(self.probe_result)

        def dir_resolver(source: str) -> ProfileStatus:
            path = self.paths[source]
            return ProfileStatus(
                source=source, path=str(path), exists=path.exists()
            )

        self.manager = BrowserProfileManager(
            dir_resolver=dir_resolver,
            session_factory=self.factory,
            probe=probe,
            clock=lambda: "2027-02-24T12:00:00Z",
        )
        self.app = create_app(
            self.config(),
            adapter_factory=FakeFactory(),
            profile_manager=self.manager,
        )
        self.context = self.app.state.context

    def config(self) -> ServiceConfig:
        return ServiceConfig.from_env(
            {
                DATA_DIR_ENV: str(self.temp_dir / "data"),
                LOG_DIR_ENV: str(self.temp_dir / "logs"),
                TOKEN_ENV: TOKEN,
            }
        )

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        return api_request(self.app, method, path, **kwargs)


class ProfileApiTests(ProfileApiTestBase):
    def test_profiles_list_paths_and_states_without_creating_directories(
        self,
    ) -> None:
        response = self.request("GET", "/api/profiles")

        self.assertEqual(response.status_code, 200)
        items = response.json()["profiles"]
        self.assertEqual(
            [item["source"] for item in items],
            ["novelight", "fenrirealm", "royalroad"],
        )
        profiles = {item["source"]: item for item in items}
        self.assertFalse(profiles["novelight"]["supports_profile"])
        self.assertIsNone(profiles["novelight"]["path"])
        self.assertIsNone(profiles["novelight"]["login_url"])
        self.assertTrue(profiles["fenrirealm"]["supports_profile"])
        self.assertTrue(profiles["royalroad"]["supports_profile"])
        self.assertEqual(
            profiles["fenrirealm"]["path"], str(self.paths["fenrirealm"])
        )
        self.assertEqual(
            profiles["royalroad"]["path"], str(self.paths["royalroad"])
        )
        self.assertNotEqual(
            profiles["fenrirealm"]["path"], profiles["royalroad"]["path"]
        )
        self.assertFalse(profiles["royalroad"]["exists"])
        self.assertFalse(profiles["royalroad"]["browser_open"])
        self.assertIsNone(profiles["royalroad"]["browser_state"])
        self.assertIn("royalroad.com", profiles["royalroad"]["login_url"])
        self.assertIn("fenrirealm.com", profiles["fenrirealm"]["login_url"])
        self.assertFalse(self.paths["royalroad"].exists())
        self.assertFalse(self.paths["fenrirealm"].exists())

    def test_open_browser_uses_the_sources_own_profile_and_closes(self) -> None:
        response = self.request("POST", "/api/profiles/royalroad/open")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["browser_open"])
        self.assertEqual(payload["browser_state"], "open")
        self.assertEqual(payload["opened_at"], "2027-02-24T12:00:00Z")
        self.assertEqual(payload["browser_url"], payload["login_url"])
        self.assertEqual(len(self.factory.created), 1)
        browser = self.factory.created[0]
        self.assertEqual(browser.profile_dir, str(self.paths["royalroad"]))
        self.assertFalse(browser.headless)
        self.assertEqual(len(browser.pages), 1)
        self.assertEqual(browser.visited[0][0], payload["login_url"])
        self.assertEqual(browser.visited[0][1]["wait_until"], "domcontentloaded")

        again = self.request("POST", "/api/profiles/royalroad/open")
        self.assertEqual(again.status_code, 200)
        self.assertEqual(len(self.factory.created), 1)

        closed = self.request("POST", "/api/profiles/royalroad/close")
        self.assertEqual(closed.status_code, 200)
        self.assertFalse(closed.json()["browser_open"])
        self.assertIsNone(closed.json()["browser_state"])
        self.assertTrue(browser.closed)

    def test_profiles_never_mix_between_sources(self) -> None:
        self.request("POST", "/api/profiles/fenrirealm/open")
        self.request("POST", "/api/profiles/royalroad/open")

        self.assertEqual(len(self.factory.created), 2)
        fenrir, royal = self.factory.created
        self.assertEqual(fenrir.profile_dir, str(self.paths["fenrirealm"]))
        self.assertEqual(royal.profile_dir, str(self.paths["royalroad"]))
        self.assertNotEqual(fenrir.profile_dir, royal.profile_dir)

        self.request("POST", "/api/profiles/fenrirealm/close")
        self.assertTrue(fenrir.closed)
        self.assertFalse(royal.closed)
        statuses = {
            item["source"]: item
            for item in self.request("GET", "/api/profiles").json()["profiles"]
        }
        self.assertFalse(statuses["fenrirealm"]["browser_open"])
        self.assertTrue(statuses["royalroad"]["browser_open"])

    def test_sources_without_profiles_and_unknown_sources_are_rejected(
        self,
    ) -> None:
        for path, body in [
            ("/api/profiles/novelight/open", None),
            ("/api/profiles/novelight/close", None),
            ("/api/profiles/novelight/test", None),
            ("/api/profiles/novelight/reset", {"confirm": True}),
        ]:
            response = self.request("POST", path, json=body)
            self.assertEqual(response.status_code, 409, path)
            self.assertEqual(response.json()["code"], "unsupported_capability")

        self.assertEqual(self.request("GET", "/api/profiles/unknown").status_code, 404)
        unknown = self.request("POST", "/api/profiles/unknown/open")
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(unknown.json()["code"], "not_found")

    def test_reset_requires_confirmation_and_removes_only_that_profile(
        self,
    ) -> None:
        for path in self.paths.values():
            path.mkdir()
            (path / "Cookies").write_text("marker", encoding="utf-8")

        refused = self.request("POST", "/api/profiles/royalroad/reset", json={})
        self.assertEqual(refused.status_code, 422)
        self.assertEqual(refused.json()["code"], "validation_error")
        self.assertTrue(self.paths["royalroad"].exists())
        self.assertTrue(self.paths["fenrirealm"].exists())

        response = self.request(
            "POST", "/api/profiles/royalroad/reset", json={"confirm": True}
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["source"], "royalroad")
        self.assertEqual(payload["path"], str(self.paths["royalroad"]))
        self.assertTrue(payload["removed"])
        self.assertFalse(payload["exists"])
        self.assertFalse(self.paths["royalroad"].exists())
        self.assertTrue(self.paths["fenrirealm"].exists())
        self.assertTrue((self.paths["fenrirealm"] / "Cookies").exists())

    def test_reset_rejects_an_open_browser_and_missing_profiles(self) -> None:
        path = self.paths["royalroad"]
        path.mkdir()
        self.request("POST", "/api/profiles/royalroad/open")

        blocked = self.request(
            "POST", "/api/profiles/royalroad/reset", json={"confirm": True}
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["code"], "conflict")
        self.assertTrue(path.exists())

        self.request("POST", "/api/profiles/royalroad/close")
        removed = self.request(
            "POST", "/api/profiles/royalroad/reset", json={"confirm": True}
        )
        self.assertEqual(removed.status_code, 200)
        self.assertTrue(removed.json()["removed"])
        self.assertFalse(path.exists())

        missing = self.request(
            "POST", "/api/profiles/fenrirealm/reset", json={"confirm": True}
        )
        self.assertEqual(missing.status_code, 200)
        self.assertFalse(missing.json()["removed"])
        self.assertFalse(missing.json()["exists"])

    def test_profile_test_reports_ok_challenge_and_error(self) -> None:
        ok = self.request("POST", "/api/profiles/royalroad/test")
        self.assertEqual(ok.status_code, 200)
        payload = ok.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["path"], str(self.paths["royalroad"]))
        self.assertEqual(payload["checked_at"], "2027-02-24T12:00:00Z")
        self.assertEqual(self.probe_calls[0][0], "royalroad")
        self.assertEqual(self.probe_calls[0][1], str(self.paths["royalroad"]))
        self.assertIn("royalroad.com", self.probe_calls[0][2])

        self.probe_result = {
            "ok": False,
            "status": "challenge_required",
            "message": "The source still shows a browser challenge.",
        }
        challenge = self.request("POST", "/api/profiles/fenrirealm/test")
        self.assertEqual(challenge.status_code, 200)
        self.assertFalse(challenge.json()["ok"])
        self.assertEqual(challenge.json()["status"], "challenge_required")
        self.assertEqual(self.probe_calls[1][0], "fenrirealm")

        self.probe_error = RuntimeError("playwright browser missing")
        failed = self.request("POST", "/api/profiles/royalroad/test")
        self.assertEqual(failed.status_code, 200)
        self.assertFalse(failed.json()["ok"])
        self.assertEqual(failed.json()["status"], "error")
        self.assertIn("playwright browser missing", failed.json()["message"])

    def test_profile_test_is_rejected_while_the_browser_is_open(self) -> None:
        self.request("POST", "/api/profiles/royalroad/open")
        blocked = self.request("POST", "/api/profiles/royalroad/test")
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["code"], "conflict")
        self.assertEqual(self.probe_calls, [])

    def test_open_reports_a_browser_launch_failure(self) -> None:
        self.factory.error = RuntimeError("playwright browser missing")
        response = self.request("POST", "/api/profiles/royalroad/open")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "browser_error")
        self.assertTrue(response.json()["retryable"])
        self.assertIn("playwright browser missing", response.json()["message"])
        status = self.request("GET", "/api/profiles/royalroad")
        self.assertFalse(status.json()["browser_open"])

    def test_shutdown_closes_open_profile_browsers(self) -> None:
        self.request("POST", "/api/profiles/royalroad/open")
        browser = self.factory.created[0]
        self.manager.shutdown()
        self.assertTrue(browser.closed)
        self.assertFalse(self.request("GET", "/api/profiles/royalroad").json()["browser_open"])

    def test_profile_routes_require_the_bearer_token(self) -> None:
        response = self.request("GET", "/api/profiles", token=None)
        self.assertEqual(response.status_code, 401)


class FakeEpubBuilder:
    def __call__(self, **kwargs: Any) -> str:
        path = Path(str(kwargs["output_dir"])) / str(kwargs["epub_filename"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake-epub")
        return str(path)


class ChallengeHandoffFlowTests(ProfileApiTestBase):
    """Fake-browser flow: challenge -> wait -> retry -> success."""

    def setUp(self) -> None:
        super().setUp()
        metadata = replace(
            fixture_metadata(),
            source="royalroad",
            source_novel_id="204902",
            source_url="https://www.royalroad.com/fiction/204902/argent-wings",
            slug="argent-wings",
            title="Argent Wings",
        )
        self.adapter = FakeAdapter(
            metadata=metadata,
            chapters=fixture_chapters(2),
            name="royalroad",
            challenge_ids={"2"},
        )
        self.context = AppContext.create(self.config())
        self.context.initialize()
        self.addCleanup(self.context.close)
        self.novel = self.context.novels.create(
            source=metadata.source,
            source_novel_id=metadata.source_novel_id,
            source_url=metadata.source_url,
            slug=metadata.slug,
            title=metadata.title,
            author=metadata.author,
            description=metadata.description,
            language=metadata.language,
        )
        self.worker = JobWorker(
            self.context,
            executor=ServiceJobExecutor(
                self.context,
                adapter_factory=FakeFactory(self.adapter),
                epub_builder=FakeEpubBuilder(),
            ),
            poll_interval=0.01,
        )

    def test_challenge_wait_retry_and_success_with_a_fake_browser(self) -> None:
        job = self.context.jobs.create(
            "download", novel_id=self.novel.id, payload={"build": True}
        )
        self.assertTrue(self.worker.run_once())

        failed = self.context.jobs.require(job.id)
        self.assertEqual(failed.status, "failed")
        error = json.loads(failed.error_json or "{}")
        self.assertEqual(error["code"], "challenge_required")
        diagnostics = error["details"]["diagnostics"]
        self.assertEqual(diagnostics["source"], "royalroad")
        self.assertEqual(diagnostics["job_id"], job.id)
        self.assertIn("/chapter/2", diagnostics["url"])
        self.assertEqual(self.adapter.fetched, ["1", "2"])

        opened = self.request("POST", "/api/profiles/royalroad/open")
        self.assertEqual(opened.status_code, 200)
        self.assertTrue(opened.json()["browser_open"])
        browser = self.factory.created[0]
        self.assertEqual(browser.profile_dir, str(self.paths["royalroad"]))
        self.assertIn("royalroad.com", browser.visited[0][0])

        # The user completes the challenge in the visible browser window.
        self.adapter.challenge_ids.clear()
        closed = self.request("POST", "/api/profiles/royalroad/close")
        self.assertEqual(closed.status_code, 200)
        self.assertTrue(browser.closed)

        resumed = enqueue_job_retry(self.context, job.id)
        self.assertEqual(resumed.type, "download")
        self.assertNotEqual(resumed.id, job.id)
        self.assertTrue(self.worker.run_once())

        finished = self.context.jobs.require(resumed.id)
        self.assertEqual(finished.status, "succeeded")
        chapters = self.context.chapters.all_for_novel(self.novel.id)
        self.assertEqual(
            sorted(chapter.state for chapter in chapters), ["complete", "complete"]
        )
        novel = self.context.novels.require(self.novel.id)
        self.assertIsNotNone(novel.epub_path)
        self.assertTrue(
            (self.context.files.library_root / str(novel.epub_path)).exists()
        )
