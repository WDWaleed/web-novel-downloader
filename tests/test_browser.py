"""Offline tests for the shared persistent browser session."""

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

import fenrirealm.fetcher as fenrir_fetcher
from browser import BrowserTimeoutError, PersistentBrowserSession
from fenrirealm.config import SELECTOR_CONTENT

LIVE_TESTS_ENABLED = os.environ.get("WNDOWNLOADER_LIVE_TESTS") == "1"
FENRIR_FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "fenrirealm"


class FakeLocator:
    def __init__(self, count: int) -> None:
        self._count = count

    def count(self) -> int:
        return self._count


class FakePage:
    def __init__(self, html: str = "<html>ready</html>", counts=None) -> None:
        self.html = html
        self.counts = counts or {}
        self.goto_calls: list[tuple[str, dict[str, Any]]] = []
        self.goto_error = None
        self.evaluated: list[str] = []
        self.closed = 0

    def goto(self, url: str, **kwargs) -> None:
        self.goto_calls.append((url, kwargs))
        if self.goto_error is not None:
            raise self.goto_error

    def content(self) -> str:
        return self.html

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(self.counts.get(selector, 0))

    def evaluate(self, script: str) -> None:
        self.evaluated.append(script)

    def close(self) -> None:
        self.closed += 1


class FakeResponse:
    def __init__(
        self,
        body: bytes = b"bytes",
        content_type: str = "image/jpeg",
        ok: bool = True,
    ) -> None:
        self._body = body
        self.headers = {"content-type": content_type}
        self.ok = ok

    def body(self) -> bytes:
        return self._body


class FakeRequest:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.calls: list[tuple[str, int | None]] = []

    def get(self, url: str, timeout=None) -> FakeResponse:
        self.calls.append((url, timeout))
        return self.response


class FakeContext:
    def __init__(self, page=None, request=None) -> None:
        self.page = page or FakePage()
        self.request = request or FakeRequest(FakeResponse())
        self.closed = 0
        self.new_pages: list[FakePage] = []

    def new_page(self):
        self.new_pages.append(self.page)
        return self.page

    def close(self) -> None:
        self.closed += 1


class FakeChromium:
    def __init__(self, context_factory=None, failures=()) -> None:
        self._factory = context_factory or FakeContext
        self.failures = set(failures)
        self.calls: list[dict[str, Any]] = []

    def launch_persistent_context(self, **kwargs):
        self.calls.append(dict(kwargs))
        channel = kwargs.get("channel")
        if channel in self.failures:
            raise RuntimeError(f"{channel} is unavailable")
        return self._factory()


class FakePlaywright:
    def __init__(self, context_factory=None, failures=()) -> None:
        self.chromium = FakeChromium(context_factory, failures)
        self.stopped = 0

    def stop(self) -> None:
        self.stopped += 1


class BrowserSessionTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

    def profile(self, name: str) -> str:
        return os.path.join(self.temp_dir.name, name)

    def make_session(
        self,
        name: str = "profile",
        *,
        playwright=None,
        headless: bool = False,
        ready_selectors=("div.ready",),
        timeout_ms: int = 1000,
    ) -> PersistentBrowserSession:
        if playwright is None:
            playwright = FakePlaywright()
        return PersistentBrowserSession(
            profile_dir=self.profile(name),
            headless=headless,
            timeout_ms=timeout_ms,
            ready_selectors=ready_selectors,
            poll_seconds=0,
            playwright_factory=lambda: playwright,
        )


class TestLaunchAndFallback(BrowserSessionTestCase):
    def test_launch_prefers_chrome_then_edge_then_bundled(self):
        context = FakeContext()
        playwright = FakePlaywright(
            lambda: context, failures={"chrome", "msedge"}
        )
        session = self.make_session(playwright=playwright)

        with patch(
            "browser.detect_browser_channels", return_value=["chrome", "msedge"]
        ):
            self.assertIs(session.get_context(), context)
        self.assertEqual(
            [call.get("channel") for call in playwright.chromium.calls],
            ["chrome", "msedge", None],
        )
        self.assertTrue(os.path.isdir(session.profile_dir))
        for call in playwright.chromium.calls:
            self.assertEqual(call["user_data_dir"], session.profile_dir)

    def test_sessions_keep_profiles_and_contexts_isolated(self):
        context_a = FakeContext()
        context_b = FakeContext()
        playwright_a = FakePlaywright(lambda: context_a)
        playwright_b = FakePlaywright(lambda: context_b)
        session_a = self.make_session("fenrir", playwright=playwright_a)
        session_b = self.make_session("royalroad", playwright=playwright_b)

        self.assertIs(session_a.get_context(), context_a)
        self.assertIs(session_b.get_context(), context_b)
        self.assertEqual(
            playwright_a.chromium.calls[0]["user_data_dir"],
            self.profile("fenrir"),
        )
        self.assertEqual(
            playwright_b.chromium.calls[0]["user_data_dir"],
            self.profile("royalroad"),
        )

    def test_headless_change_relaunches_the_context(self):
        contexts = [FakeContext(), FakeContext()]
        playwright = FakePlaywright(lambda: contexts.pop(0))
        session = self.make_session(playwright=playwright, headless=False)

        first = session.get_context()
        session.headless = True
        second = session.get_context()

        self.assertIsNot(first, second)
        self.assertEqual(first.closed, 1)
        self.assertEqual(playwright.stopped, 1)
        self.assertEqual(
            [call["headless"] for call in playwright.chromium.calls],
            [False, True],
        )

    def test_close_is_idempotent_and_close_all_contains_failures(self):
        context = FakeContext()
        playwright = FakePlaywright(lambda: context)
        session = self.make_session(playwright=playwright)
        session.get_context()

        session.close()
        session.close()

        self.assertEqual(context.closed, 1)
        self.assertEqual(playwright.stopped, 1)

        other_context = FakeContext()
        other_playwright = FakePlaywright(lambda: other_context)
        other = self.make_session("other", playwright=other_playwright)
        other.get_context()

        PersistentBrowserSession.close_all()
        PersistentBrowserSession.close_all()

        self.assertEqual(other_context.closed, 1)
        self.assertEqual(other_playwright.stopped, 1)


class TestFetchHtml(BrowserSessionTestCase):
    def test_returns_ready_html_and_closes_the_page(self):
        page = FakePage(counts={"div.ready": 1})
        playwright = FakePlaywright(lambda: FakeContext(page))
        session = self.make_session(playwright=playwright)

        html = session.fetch_html("https://example.test/page", timeout_ms=250)

        self.assertEqual(html, page.html)
        self.assertEqual(
            page.goto_calls,
            [
                (
                    "https://example.test/page",
                    {"wait_until": "domcontentloaded", "timeout": 250},
                )
            ],
        )
        self.assertEqual(page.closed, 1)

    def test_navigation_hooks_run_once(self):
        page = FakePage()
        playwright = FakePlaywright(lambda: FakeContext(page))
        session = self.make_session(playwright=playwright)

        html = session.fetch_html(
            "https://example.test/page",
            is_ready=lambda _page, _html: True,
            after_navigation=lambda ready_page: ready_page.evaluate("scroll"),
        )

        self.assertEqual(html, page.html)
        self.assertEqual(page.evaluated, ["scroll"])

    def test_timeout_carries_the_last_html(self):
        page = FakePage(html="<html>still loading</html>")
        playwright = FakePlaywright(lambda: FakeContext(page))
        session = self.make_session(playwright=playwright)

        with self.assertRaises(BrowserTimeoutError) as raised:
            session.fetch_html(
                "https://example.test/page",
                timeout_ms=0,
                is_ready=lambda _page, _html: False,
                raise_on_timeout=True,
            )

        self.assertEqual(raised.exception.html, page.html)
        self.assertEqual(page.closed, 1)

    def test_navigation_errors_can_be_tolerated(self):
        page = FakePage()
        page.goto_error = RuntimeError("challenge kept loading")
        playwright = FakePlaywright(lambda: FakeContext(page))
        session = self.make_session(playwright=playwright)

        with self.assertRaises(RuntimeError):
            session.fetch_html(
                "https://example.test/page",
                is_ready=lambda _page, _html: True,
            )

        html = session.fetch_html(
            "https://example.test/page",
            is_ready=lambda _page, _html: True,
            tolerate_navigation_errors=True,
        )

        self.assertEqual(html, page.html)


class TestRequestBytes(BrowserSessionTestCase):
    def test_returns_binary_body_and_content_type(self):
        request = FakeRequest(FakeResponse(b"image-bytes", "image/png"))
        context = FakeContext(request=request)
        playwright = FakePlaywright(lambda: context)
        session = self.make_session(playwright=playwright)

        result = session.request_bytes("https://example.test/cover.png")

        self.assertEqual(result, (b"image-bytes", "image/png"))
        self.assertEqual(
            request.calls, [("https://example.test/cover.png", 1000)]
        )

    def test_rejects_html_errors_and_empty_bodies(self):
        cases = (
            FakeResponse(b"<html>challenge</html>", "text/html"),
            FakeResponse(b"", "image/png"),
            FakeResponse(b"body", "image/png", ok=False),
        )

        for response in cases:
            with self.subTest(response=response):
                context = FakeContext(request=FakeRequest(response))
                playwright = FakePlaywright(lambda context=context: context)
                session = self.make_session(playwright=playwright)

                self.assertIsNone(
                    session.request_bytes("https://example.test/cover.png")
                )


class TestInjectedSourceSessions(BrowserSessionTestCase):
    def test_fenrir_chapter_fetch_uses_the_injected_session(self):
        calls = {}

        class RecordingSession:
            def fetch_html(self, url, **kwargs):
                calls["url"] = url
                calls["kwargs"] = kwargs
                return "<html>fenrir</html>"

        html = fenrir_fetcher.fetch_chapter_html(
            "https://fenrirealm.com/series/demo/1",
            timeout=4321,
            session=RecordingSession(),
        )

        self.assertEqual(html, "<html>fenrir</html>")
        self.assertEqual(calls["url"], "https://fenrirealm.com/series/demo/1")
        self.assertEqual(calls["kwargs"]["timeout_ms"], 4321)

        ready_page = FakePage(
            counts={SELECTOR_CONTENT: 1, f"{SELECTOR_CONTENT} p": 1}
        )
        self.assertTrue(calls["kwargs"]["is_ready"](ready_page, ready_page.html))
        self.assertFalse(
            calls["kwargs"]["is_ready"](
                FakePage(
                    counts={
                        SELECTOR_CONTENT: 1,
                        f"{SELECTOR_CONTENT} p": 1,
                        "[data-testid='unlock-visible-challenge']": 1,
                    }
                ),
                "",
            )
        )

        after_navigation = calls["kwargs"]["after_navigation"]
        after_navigation(ready_page)
        self.assertEqual(len(ready_page.evaluated), 1)

    def test_fenrir_series_page_fetch_waits_for_rendered_grid_or_empty_state(self):
        calls = {}

        class RecordingSession:
            def fetch_html(self, url, **kwargs):
                calls["url"] = url
                calls["kwargs"] = kwargs
                return "<html>series</html>"

        url = "https://fenrirealm.com/series/absolute-regression"
        html = fenrir_fetcher.fetch_series_page_html(
            url, timeout=2468, session=RecordingSession()
        )

        self.assertEqual(html, "<html>series</html>")
        self.assertEqual(calls["url"], url)
        self.assertEqual(calls["kwargs"]["timeout_ms"], 2468)
        is_ready = calls["kwargs"]["is_ready"]
        page = FakePage()

        rendered = (
            FENRIR_FIXTURE_DIR / "series_absolute_regression_rendered.html"
        ).read_text(encoding="utf-8")
        self.assertTrue(is_ready(page, rendered))

        loaded_empty = (
            FENRIR_FIXTURE_DIR / "series_loaded_empty.html"
        ).read_text(encoding="utf-8")
        self.assertTrue(is_ready(page, loaded_empty))

        legacy_links = (
            '<div class="chapter-list">'
            '<a href="/series/absolute-regression/1">1</a></div>'
        )
        self.assertTrue(is_ready(page, legacy_links))

        skeleton = (
            FENRIR_FIXTURE_DIR / "series_loading_skeleton.html"
        ).read_text(encoding="utf-8")
        self.assertFalse(is_ready(page, skeleton))
        self.assertFalse(is_ready(page, "<html><h1>No grid yet</h1></html>"))
        captured_legacy = (
            FENRIR_FIXTURE_DIR / "series_absolute_regression.html"
        ).read_text(encoding="utf-8")
        self.assertFalse(is_ready(page, captured_legacy))

        challenge = FakePage(
            counts={"[data-testid='unlock-visible-challenge']": 1}
        )
        self.assertFalse(is_ready(challenge, rendered))

    def test_fenrir_series_page_fetch_times_out_to_final_html_for_probe_fallback(self):
        skeleton = (
            FENRIR_FIXTURE_DIR / "series_loading_skeleton.html"
        ).read_text(encoding="utf-8")
        page = FakePage(html=skeleton)
        playwright = FakePlaywright(lambda: FakeContext(page))
        session = self.make_session(playwright=playwright)
        url = "https://fenrirealm.com/series/absolute-regression"

        html = fenrir_fetcher.fetch_series_page_html(
            url, timeout=0, session=session
        )

        self.assertEqual(html, skeleton)
        self.assertEqual(
            page.goto_calls,
            [
                (
                    url,
                    {"wait_until": "domcontentloaded", "timeout": 0},
                )
            ],
        )
        self.assertEqual(page.closed, 1)

        rendered = (
            FENRIR_FIXTURE_DIR / "series_absolute_regression_rendered.html"
        ).read_text(encoding="utf-8")
        ready_page = FakePage(html=rendered)
        ready_session = self.make_session(
            playwright=FakePlaywright(lambda: FakeContext(ready_page))
        )
        self.assertEqual(
            fenrir_fetcher.fetch_series_page_html(
                url, timeout=0, session=ready_session
            ),
            rendered,
        )
        self.assertEqual(ready_page.closed, 1)


@unittest.skipUnless(
    LIVE_TESTS_ENABLED,
    "set WNDOWNLOADER_LIVE_TESTS=1 to run the live browser smoke",
)
class TestPersistentBrowserLive(unittest.TestCase):
    def test_launch_and_fetch_example_page(self):
        with tempfile.TemporaryDirectory() as profile_dir:
            session = PersistentBrowserSession(
                profile_dir=profile_dir,
                headless=True,
                timeout_ms=30_000,
                ready_selectors=("h1",),
            )
            try:
                html = session.fetch_html(
                    "https://example.com",
                    timeout_ms=30_000,
                    raise_on_timeout=True,
                )
            finally:
                session.close()

        self.assertIn("Example Domain", html)
