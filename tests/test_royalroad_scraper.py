"""Tests for Royal Road fetching, challenge classification, and pacing."""

import argparse
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests
from rich.console import Console

from royalroad import config
from royalroad.fetcher import (
    RoyalRoadChallengeError,
    RoyalRoadFetchError,
    _fetch_with_browser,
    fetch_chapter_page,
    fetch_fiction_page,
    is_royalroad_challenge_page,
    resolve_pacing,
    wait_between_chapter_requests,
)
from royalroad.parser import RoyalRoadChapterParseError
from royalroad.scraper import (
    display_royalroad_info,
    display_royalroad_info_flow,
    fetch_royalroad_details,
    filter_royalroad_chapters,
    scrape_royalroad,
)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "royalroad"


def load_fixture(name: str) -> str:
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


class TestRoyalRoadFetcherWrappers(unittest.TestCase):
    FICTION_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
    CHAPTER_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350007/chapter-1-ruin"
    )

    def test_fetches_fiction_page_with_shared_session_and_defaults(self):
        session = MagicMock()
        with (
            patch(
                "royalroad.fetcher.get_default_session", return_value=session
            ) as mock_get_session,
            patch(
                "royalroad.fetcher.fetch_page", return_value="<html>fiction</html>"
            ) as mock_fetch,
        ):
            html = fetch_fiction_page(self.FICTION_URL + "?tab=chapters#top")

        self.assertEqual(html, "<html>fiction</html>")
        mock_get_session.assert_called_once_with()
        mock_fetch.assert_called_once_with(
            url=self.FICTION_URL,
            session=session,
            timeout=config.REQUEST_TIMEOUT,
            max_retries=config.MAX_RETRIES,
            retry_backoff=config.RETRY_BACKOFF,
        )

    def test_fetches_chapter_page_with_canonical_url(self):
        session = MagicMock()
        with (
            patch("royalroad.fetcher.get_default_session", return_value=session),
            patch(
                "royalroad.fetcher.fetch_page", return_value="<html>chapter</html>"
            ) as mock_fetch,
        ):
            html = fetch_chapter_page(
                "http://royalroad.com/fiction/204902/argent-wings"
                "/chapter/4350007/chapter-1-ruin/?x=1#top"
            )

        self.assertEqual(html, "<html>chapter</html>")
        mock_fetch.assert_called_once_with(
            url=self.CHAPTER_URL,
            session=session,
            timeout=config.REQUEST_TIMEOUT,
            max_retries=config.MAX_RETRIES,
            retry_backoff=config.RETRY_BACKOFF,
        )

    def test_forwards_custom_session_and_retry_controls(self):
        session = MagicMock()
        with (
            patch("royalroad.fetcher.get_default_session") as mock_get_session,
            patch("royalroad.fetcher.fetch_page", return_value="<html/>") as mock_fetch,
        ):
            fetch_chapter_page(
                self.CHAPTER_URL,
                session=session,
                timeout=9,
                max_retries=2,
                retry_backoff=0.25,
            )

        mock_get_session.assert_not_called()
        mock_fetch.assert_called_once_with(
            url=self.CHAPTER_URL,
            session=session,
            timeout=9,
            max_retries=2,
            retry_backoff=0.25,
        )

    def test_rejects_fiction_wrapper_for_chapter_url(self):
        with self.assertRaises(ValueError):
            fetch_fiction_page(self.CHAPTER_URL)

    def test_rejects_chapter_wrapper_for_fiction_url(self):
        with self.assertRaises(ValueError):
            fetch_chapter_page(self.FICTION_URL)

    def test_rejects_non_royalroad_and_empty_urls(self):
        invalid_urls = (
            "https://novelight.net/book/ghost-story",
            "https://fenrirealm.com/series/absolute-regression",
            "",
            "   ",
        )
        for wrapper in (fetch_fiction_page, fetch_chapter_page):
            for url in invalid_urls:
                with self.subTest(wrapper=wrapper.__name__, url=url):
                    with self.assertRaises(ValueError):
                        wrapper(url)


class TestRoyalRoadChallengeDetection(unittest.TestCase):
    FICTION_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
    CHAPTER_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350007/chapter-1-ruin"
    )

    def test_detects_cloudflare_interstitial_fixture(self):
        challenge_html = load_fixture("challenge_cloudflare.html")

        self.assertTrue(is_royalroad_challenge_page(challenge_html))

    def test_detects_every_configured_challenge_signature(self):
        for signature in config.CHALLENGE_HTML_SIGNATURES:
            with self.subTest(signature=signature):
                self.assertTrue(
                    is_royalroad_challenge_page(
                        f"<html><body>{signature}</body></html>"
                    )
                )

    def test_normal_pages_are_not_challenges(self):
        for fixture_name in (
            "fiction_argent_wings.html",
            "chapter_argent_wings.html",
        ):
            with self.subTest(fixture=fixture_name):
                self.assertFalse(
                    is_royalroad_challenge_page(load_fixture(fixture_name))
                )
        self.assertFalse(is_royalroad_challenge_page(""))
        self.assertFalse(
            is_royalroad_challenge_page("<html><body>Normal prose.</body></html>")
        )

    def test_fetch_wrapper_raises_typed_error_for_challenge_html(self):
        session = MagicMock()
        with (
            patch("royalroad.fetcher.get_default_session", return_value=session),
            patch(
                "royalroad.fetcher.fetch_page",
                return_value=load_fixture("challenge_cloudflare.html"),
            ),
        ):
            with self.assertRaises(RoyalRoadChallengeError) as raised:
                fetch_fiction_page(self.FICTION_URL)

        self.assertIsInstance(raised.exception, RoyalRoadFetchError)
        self.assertEqual(raised.exception.url, self.FICTION_URL)
        self.assertIsNone(raised.exception.status_code)
        self.assertIn("challenge", str(raised.exception))

    def test_fetch_wrapper_classifies_http_403_as_challenge(self):
        response = requests.Response()
        response.status_code = 403
        response.url = self.FICTION_URL
        response._content = b"<html><body>Forbidden</body></html>"
        error = requests.exceptions.HTTPError(response=response)

        session = MagicMock()
        with (
            patch("royalroad.fetcher.get_default_session", return_value=session),
            patch("royalroad.fetcher.fetch_page", side_effect=error),
        ):
            with self.assertRaises(RoyalRoadChallengeError) as raised:
                fetch_fiction_page(self.FICTION_URL)

        self.assertEqual(raised.exception.status_code, 403)
        self.assertEqual(raised.exception.url, self.FICTION_URL)
        self.assertIn("HTTP 403", str(raised.exception))

    def test_fetch_wrapper_classifies_challenge_body_with_other_status(self):
        response = requests.Response()
        response.status_code = 503
        response.url = self.FICTION_URL
        response._content = load_fixture("challenge_cloudflare.html").encode(
            "utf-8"
        )
        error = requests.exceptions.HTTPError(response=response)

        with (
            patch("royalroad.fetcher.get_default_session", return_value=MagicMock()),
            patch("royalroad.fetcher.fetch_page", side_effect=error),
        ):
            with self.assertRaises(RoyalRoadChallengeError) as raised:
                fetch_fiction_page(self.FICTION_URL)

        self.assertEqual(raised.exception.status_code, 503)

    def test_non_challenge_http_error_propagates(self):
        response = requests.Response()
        response.status_code = 500
        response.url = self.FICTION_URL
        response._content = b"<html><body>Internal Server Error</body></html>"
        error = requests.exceptions.HTTPError(response=response)

        with (
            patch("royalroad.fetcher.get_default_session", return_value=MagicMock()),
            patch("royalroad.fetcher.fetch_page", side_effect=error),
        ):
            with self.assertRaises(requests.exceptions.HTTPError):
                fetch_chapter_page(self.CHAPTER_URL)


class TestRoyalRoadBrowserFallback(unittest.TestCase):
    FICTION_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
    CHAPTER_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350007/chapter-1-ruin"
    )

    def test_fiction_challenge_falls_back_when_enabled(self):
        with (
            patch(
                "royalroad.fetcher.get_default_session",
                return_value=MagicMock(),
            ),
            patch(
                "royalroad.fetcher.fetch_page",
                return_value=load_fixture("challenge_cloudflare.html"),
            ),
            patch(
                "royalroad.fetcher._fetch_with_browser",
                return_value="<html>rendered</html>",
            ) as mock_browser,
        ):
            html = fetch_fiction_page(self.FICTION_URL, fallback=True)

        self.assertEqual(html, "<html>rendered</html>")
        mock_browser.assert_called_once_with(
            self.FICTION_URL,
            timeout_ms=config.BROWSER_TIMEOUT_MS,
            headless=config.BROWSER_HEADLESS,
        )

    def test_http_403_falls_back_and_forwards_headless_override(self):
        response = requests.Response()
        response.status_code = 403
        response.url = self.CHAPTER_URL
        response._content = b"<html><body>Forbidden</body></html>"
        error = requests.exceptions.HTTPError(response=response)

        with (
            patch(
                "royalroad.fetcher.get_default_session",
                return_value=MagicMock(),
            ),
            patch("royalroad.fetcher.fetch_page", side_effect=error),
            patch(
                "royalroad.fetcher._fetch_with_browser",
                return_value="<html>rendered</html>",
            ) as mock_browser,
        ):
            html = fetch_chapter_page(
                self.CHAPTER_URL, fallback=True, headless=True
            )

        self.assertEqual(html, "<html>rendered</html>")
        mock_browser.assert_called_once_with(
            self.CHAPTER_URL,
            timeout_ms=config.BROWSER_TIMEOUT_MS,
            headless=True,
        )

    def test_disabled_fallback_keeps_typed_challenge_error(self):
        with (
            patch(
                "royalroad.fetcher.get_default_session",
                return_value=MagicMock(),
            ),
            patch(
                "royalroad.fetcher.fetch_page",
                return_value=load_fixture("challenge_cloudflare.html"),
            ),
            patch("royalroad.fetcher._fetch_with_browser") as mock_browser,
        ):
            with self.assertRaises(RoyalRoadChallengeError):
                fetch_fiction_page(self.FICTION_URL)

        mock_browser.assert_not_called()

    def test_enabled_fallback_propagates_browser_challenge_failure(self):
        browser_error = RoyalRoadChallengeError(
            "still blocked", url=self.CHAPTER_URL, status_code=403
        )
        with (
            patch(
                "royalroad.fetcher.get_default_session",
                return_value=MagicMock(),
            ),
            patch(
                "royalroad.fetcher.fetch_page",
                return_value=load_fixture("challenge_cloudflare.html"),
            ),
            patch(
                "royalroad.fetcher._fetch_with_browser",
                side_effect=browser_error,
            ),
        ):
            with self.assertRaises(RoyalRoadChallengeError) as raised:
                fetch_chapter_page(self.CHAPTER_URL, fallback=True)

        self.assertIs(raised.exception, browser_error)

    def test_browser_helper_returns_content_once_ready(self):
        page = MagicMock()
        page.content.return_value = load_fixture("fiction_argent_wings.html")
        context = MagicMock()
        context.new_page.return_value = page

        with (
            patch(
                "royalroad.fetcher._get_browser_context",
                return_value=context,
            ) as mock_context,
            patch(
                "royalroad.fetcher._browser_has_ready_content",
                return_value=True,
            ),
        ):
            html = _fetch_with_browser(
                self.FICTION_URL, timeout_ms=1000, headless=True
            )

        self.assertIn("Argent Wings", html)
        mock_context.assert_called_once_with(True)
        page.goto.assert_called_once_with(
            self.FICTION_URL,
            wait_until="domcontentloaded",
            timeout=1000,
        )
        page.close.assert_called_once_with()

    def test_browser_helper_raises_challenge_when_still_blocked(self):
        page = MagicMock()
        page.content.return_value = load_fixture("challenge_cloudflare.html")
        context = MagicMock()
        context.new_page.return_value = page

        with (
            patch(
                "royalroad.fetcher._get_browser_context",
                return_value=context,
            ),
            patch(
                "royalroad.fetcher._browser_has_ready_content",
                return_value=False,
            ),
        ):
            with self.assertRaises(RoyalRoadChallengeError) as raised:
                _fetch_with_browser(
                    self.FICTION_URL, timeout_ms=0, headless=False
                )

        self.assertIn("challenge", str(raised.exception))
        page.close.assert_called_once_with()

    def test_browser_helper_times_out_with_typed_error(self):
        page = MagicMock()
        page.content.return_value = load_fixture("fiction_argent_wings.html")
        context = MagicMock()
        context.new_page.return_value = page

        with (
            patch(
                "royalroad.fetcher._get_browser_context",
                return_value=context,
            ),
            patch(
                "royalroad.fetcher._browser_has_ready_content",
                return_value=False,
            ),
        ):
            with self.assertRaises(RoyalRoadFetchError) as raised:
                _fetch_with_browser(
                    self.FICTION_URL, timeout_ms=0, headless=False
                )

        self.assertIn("Timed out", str(raised.exception))
        page.close.assert_called_once_with()


class TestRoyalRoadPacing(unittest.TestCase):
    def test_resolve_pacing_uses_source_defaults(self):
        self.assertEqual(
            resolve_pacing(),
            (config.REQUEST_DELAY, config.REQUEST_JITTER),
        )

    def test_resolve_pacing_uses_fast_mode_defaults(self):
        self.assertEqual(
            resolve_pacing(fast_mode=True),
            (config.FAST_DELAY, config.FAST_JITTER),
        )

    def test_explicit_pacing_values_override_mode_defaults(self):
        self.assertEqual(resolve_pacing(delay=0.0, jitter=0.0), (0.0, 0.0))
        self.assertEqual(
            resolve_pacing(fast_mode=True, delay=2.0, jitter=0.25),
            (2.0, 0.25),
        )
        self.assertEqual(
            resolve_pacing(fast_mode=True, delay=0.0),
            (0.0, config.FAST_JITTER),
        )

    @patch("royalroad.fetcher.sleep_with_jitter", return_value=1.25)
    def test_wait_between_chapter_requests_uses_shared_jitter_sleep(
        self, mock_sleep
    ):
        duration = wait_between_chapter_requests(delay=0.4, jitter=0.1)

        self.assertEqual(duration, 1.25)
        mock_sleep.assert_called_once_with(0.4, 0.1)

    @patch("royalroad.fetcher.sleep_with_jitter", return_value=0.0)
    def test_wait_between_chapter_requests_uses_fast_defaults(self, mock_sleep):
        duration = wait_between_chapter_requests(fast_mode=True)

        self.assertEqual(duration, 0.0)
        mock_sleep.assert_called_once_with(
            config.FAST_DELAY, config.FAST_JITTER
        )


class TestRoyalRoadOrchestrator(unittest.TestCase):
    FICTION_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
    COVER_URL = (
        "https://www.royalroadcdn.com/public/covers-large/"
        "argent-wings-aaba6fmlrhk.webp?time=1792817084"
    )
    CHAPTER_1_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350007/chapter-1-ruin"
    )
    CHAPTER_2_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350190/chapter-2-beliam"
    )
    CHAPTER_20_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4437800/chapter-20-stargazing"
    )

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.test_dir, ignore_errors=True)
        self.fiction_html = load_fixture("fiction_argent_wings.html")
        self.chapter_html = load_fixture("chapter_argent_wings.html")

    @property
    def chapters_dir(self):
        return os.path.join(self.test_dir, "chapters")

    def _args(self, **overrides):
        values = {
            "url": self.FICTION_URL,
            "title": None,
            "author": None,
            "epub_filename": None,
            "output_dir": self.test_dir,
            "start_chapter": 1,
            "max_chapters": 0,
            "delay": None,
            "jitter": None,
            "fast": False,
            "force": False,
            "lang": "en",
            "cover": None,
            "no_epub": True,
            "rr_fallback": True,
            "rr_headless": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def _run(self, args, chapter_side_effect=None, cover_side_effect=None):
        chapter_kwargs = (
            {"return_value": self.chapter_html}
            if chapter_side_effect is None
            else {"side_effect": chapter_side_effect}
        )
        cover_kwargs = (
            {"side_effect": cover_side_effect}
            if cover_side_effect is not None
            else {"return_value": os.path.join(self.test_dir, "cover.jpg")}
        )
        with (
            patch("royalroad.scraper.console", Console(quiet=True)),
            patch(
                "royalroad.scraper.fetch_fiction_page",
                return_value=self.fiction_html,
            ) as mock_fiction,
            patch(
                "royalroad.scraper.fetch_chapter_page", **chapter_kwargs
            ) as mock_chapter,
            patch(
                "royalroad.scraper.wait_between_chapter_requests"
            ) as mock_wait,
            patch(
                "royalroad.scraper.download_cover_image", **cover_kwargs
            ) as mock_cover,
            patch(
                "royalroad.scraper.build_epub",
                return_value=os.path.join(
                    self.test_dir, "argent-wings.epub"
                ),
            ) as mock_build,
        ):
            scrape_royalroad(args)
        return (
            mock_fiction,
            mock_chapter,
            mock_wait,
            mock_cover,
            mock_build,
        )

    def _saved_files(self):
        if not os.path.isdir(self.chapters_dir):
            return []
        return sorted(os.listdir(self.chapters_dir))

    def _read_chapter(self, ordinal):
        path = os.path.join(self.chapters_dir, f"chapter_{ordinal:04d}.html")
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()

    def test_fetch_details_parses_metadata_and_reading_order(self):
        with patch(
            "royalroad.scraper.fetch_fiction_page",
            return_value=self.fiction_html,
        ) as mock_fetch:
            info, chapters = fetch_royalroad_details(
                self.FICTION_URL + "?tab=chapters#top"
            )

        mock_fetch.assert_called_once_with(
            self.FICTION_URL, fallback=False, headless=None
        )
        self.assertEqual(info.title, "Argent Wings")
        self.assertEqual(info.author, "GhostReaper")
        self.assertEqual(
            [chapter.ordinal for chapter in chapters], [1, 2, 3]
        )
        self.assertEqual(chapters[0].chapter_url, self.CHAPTER_1_URL)
        self.assertEqual(chapters[-1].chapter_url, self.CHAPTER_20_URL)

    def test_filter_chapters_uses_start_and_max_semantics(self):
        _, chapters = self._parse_fixture_details()

        self.assertEqual(
            [chapter.ordinal for chapter in filter_royalroad_chapters(chapters)],
            [1, 2, 3],
        )
        self.assertEqual(
            [
                chapter.ordinal
                for chapter in filter_royalroad_chapters(
                    chapters, start_chapter=2, max_chapters=1
                )
            ],
            [2],
        )
        self.assertEqual(
            filter_royalroad_chapters(chapters, start_chapter=99), []
        )

    def _parse_fixture_details(self):
        with patch(
            "royalroad.scraper.fetch_fiction_page",
            return_value=self.fiction_html,
        ):
            return fetch_royalroad_details(self.FICTION_URL)

    def test_scrape_saves_all_chapters_with_metadata_and_pacing(self):
        args = self._args()

        _, mock_chapter, mock_wait, mock_cover, mock_build = self._run(args)

        self.assertEqual(
            self._saved_files(),
            ["chapter_0001.html", "chapter_0002.html", "chapter_0003.html"],
        )
        self.assertEqual(mock_chapter.call_count, 3)
        self.assertEqual(
            [call.args[0] for call in mock_chapter.call_args_list],
            [self.CHAPTER_1_URL, self.CHAPTER_2_URL, self.CHAPTER_20_URL],
        )
        self.assertEqual(mock_wait.call_count, 2)

        chapter_one = self._read_chapter(1)
        self.assertIn("<h1>Chapter 1 - Ruin</h1>", chapter_one)
        self.assertIn("The ruined hall stretched into darkness", chapter_one)
        self.assertNotIn("Advertisement inside the chapter body", chapter_one)
        self.assertNotIn("This portlet block should not survive", chapter_one)

        self.assertEqual(args.title, "Argent Wings")
        self.assertEqual(args.author, "GhostReaper")
        self.assertEqual(args.epub_filename, "argent-wings.epub")
        self.assertEqual(args.cover, os.path.join(self.test_dir, "cover.jpg"))
        mock_cover.assert_called_once()
        self.assertEqual(mock_cover.call_args.kwargs["cover_url"], self.COVER_URL)
        mock_build.assert_not_called()

    def test_cover_download_uses_active_royalroad_browser_context(self):
        context = MagicMock()
        args = self._args(max_chapters=1)

        with patch(
            "royalroad.scraper.get_active_browser_context",
            return_value=context,
        ):
            _, _, _, mock_cover, _ = self._run(args)

        self.assertIs(
            mock_cover.call_args.kwargs["browser_context"], context
        )

    def test_cover_download_has_no_browser_context_by_default(self):
        args = self._args(max_chapters=1)

        with patch(
            "royalroad.scraper.get_active_browser_context",
            return_value=None,
        ):
            _, _, _, mock_cover, _ = self._run(args)

        self.assertIsNone(mock_cover.call_args.kwargs["browser_context"])

    def test_scrape_forwards_browser_fallback_flags_to_fetches(self):
        args = self._args(max_chapters=1, rr_fallback=True, rr_headless=True)

        mock_fiction, mock_chapter, _, _, _ = self._run(args)

        mock_fiction.assert_called_once_with(
            self.FICTION_URL, fallback=True, headless=True
        )
        mock_chapter.assert_called_once_with(
            self.CHAPTER_1_URL, fallback=True, headless=True
        )

    def test_scrape_forwards_disabled_fallback_flags(self):
        args = self._args(
            max_chapters=1, rr_fallback=False, rr_headless=False
        )

        mock_fiction, mock_chapter, _, _, _ = self._run(args)

        mock_fiction.assert_called_once_with(
            self.FICTION_URL, fallback=False, headless=False
        )
        mock_chapter.assert_called_once_with(
            self.CHAPTER_1_URL, fallback=False, headless=False
        )

    def test_scrape_resume_skips_existing_chapter_files(self):
        first_args = self._args()
        self._run(first_args)
        self.assertEqual(len(self._saved_files()), 3)

        second_args = self._args()
        _, mock_chapter, mock_wait, _, _ = self._run(second_args)

        mock_chapter.assert_not_called()
        mock_wait.assert_not_called()
        self.assertEqual(len(self._saved_files()), 3)

    def test_scrape_force_redownloads_cached_chapter(self):
        os.makedirs(self.chapters_dir)
        stale_path = os.path.join(self.chapters_dir, "chapter_0001.html")
        with open(stale_path, "w", encoding="utf-8") as handle:
            handle.write("stale content")

        args = self._args(force=True, max_chapters=1)
        _, mock_chapter, mock_wait, _, _ = self._run(args)

        mock_chapter.assert_called_once_with(
            self.CHAPTER_1_URL, fallback=True, headless=False
        )
        mock_wait.assert_not_called()
        self.assertNotIn("stale content", self._read_chapter(1))
        self.assertIn("The ruined hall", self._read_chapter(1))

    def test_scrape_respects_start_and_max_chapter_filters(self):
        args = self._args(start_chapter=2, max_chapters=1)

        _, mock_chapter, mock_wait, _, _ = self._run(args)

        mock_chapter.assert_called_once_with(
            self.CHAPTER_2_URL, fallback=True, headless=False
        )
        mock_wait.assert_not_called()
        self.assertEqual(self._saved_files(), ["chapter_0002.html"])

    def test_scrape_stops_after_challenge_and_keeps_saved_chapters(self):
        challenge = RoyalRoadChallengeError(
            "challenge page", url=self.CHAPTER_2_URL, status_code=403
        )
        args = self._args()

        _, mock_chapter, mock_wait, _, _ = self._run(
            args, chapter_side_effect=[self.chapter_html, challenge]
        )

        self.assertEqual(mock_chapter.call_count, 2)
        self.assertEqual(mock_wait.call_count, 1)
        self.assertEqual(self._saved_files(), ["chapter_0001.html"])

    def test_scrape_continues_after_chapter_parse_error(self):
        args = self._args()

        _, mock_chapter, mock_wait, _, _ = self._run(
            args,
            chapter_side_effect=[
                RoyalRoadChapterParseError("empty chapter"),
                self.chapter_html,
                self.chapter_html,
            ],
        )

        self.assertEqual(mock_chapter.call_count, 3)
        self.assertEqual(mock_wait.call_count, 2)
        self.assertEqual(
            self._saved_files(), ["chapter_0002.html", "chapter_0003.html"]
        )

    def test_scrape_preserves_explicit_metadata_and_cover(self):
        explicit_cover = os.path.join(self.test_dir, "explicit.jpg")
        args = self._args(
            title="Custom Title",
            author="Custom Author",
            epub_filename="custom.epub",
            cover=explicit_cover,
            max_chapters=1,
        )

        _, _, _, mock_cover, _ = self._run(args)

        mock_cover.assert_not_called()
        self.assertEqual(args.title, "Custom Title")
        self.assertEqual(args.author, "Custom Author")
        self.assertEqual(args.epub_filename, "custom.epub")
        self.assertEqual(args.cover, explicit_cover)

    def test_scrape_survives_cover_download_failure(self):
        args = self._args(max_chapters=1)

        _, _, _, mock_cover, _ = self._run(
            args, cover_side_effect=RuntimeError("cover unavailable")
        )

        mock_cover.assert_called_once()
        self.assertIsNone(args.cover)
        self.assertEqual(self._saved_files(), ["chapter_0001.html"])

    def test_scrape_forwards_fast_mode_pacing_controls(self):
        args = self._args(fast=True, delay=0.25, max_chapters=2)

        _, _, mock_wait, _, _ = self._run(args)

        mock_wait.assert_called_once_with(
            fast_mode=True, delay=0.25, jitter=None
        )

    def test_scrape_list_only_displays_index_without_downloading(self):
        args = self._args(
            list_only=True, start_chapter=2, max_chapters=1
        )

        with (
            patch(
                "royalroad.scraper.fetch_fiction_page",
                return_value=self.fiction_html,
            ),
            patch("royalroad.scraper.fetch_chapter_page") as mock_chapter,
            patch(
                "royalroad.scraper.wait_between_chapter_requests"
            ) as mock_wait,
            patch("royalroad.scraper.download_cover_image") as mock_cover,
            patch(
                "royalroad.scraper.display_royalroad_chapter_list"
            ) as mock_list,
        ):
            scrape_royalroad(args)

        mock_chapter.assert_not_called()
        mock_wait.assert_not_called()
        mock_cover.assert_not_called()
        mock_list.assert_called_once()
        displayed = mock_list.call_args.args[0]
        self.assertEqual([chapter.ordinal for chapter in displayed], [2])
        self.assertFalse(os.path.exists(self.chapters_dir))

    def test_display_info_flow_fetches_and_renders_metadata(self):
        info, chapters = self._parse_fixture_details()

        with (
            patch(
                "royalroad.scraper.fetch_royalroad_details",
                return_value=(info, chapters),
            ) as mock_fetch,
            patch("royalroad.scraper.display_royalroad_info") as mock_display,
            patch("royalroad.scraper.console", Console(quiet=True)),
        ):
            display_royalroad_info_flow(self.FICTION_URL)

        mock_fetch.assert_called_once_with(
            self.FICTION_URL, fallback=False, headless=None
        )
        mock_display.assert_called_once_with(info, chapters)

    def test_display_info_flow_forwards_browser_fallback(self):
        info, chapters = self._parse_fixture_details()

        with (
            patch(
                "royalroad.scraper.fetch_royalroad_details",
                return_value=(info, chapters),
            ) as mock_fetch,
            patch("royalroad.scraper.display_royalroad_info"),
            patch("royalroad.scraper.console", Console(quiet=True)),
        ):
            display_royalroad_info_flow(
                self.FICTION_URL, fallback=True, headless=True
            )

        mock_fetch.assert_called_once_with(
            self.FICTION_URL, fallback=True, headless=True
        )

    def test_display_info_renders_chapter_count_and_command_hints(self):
        info, chapters = self._parse_fixture_details()
        stream = io.StringIO()
        render_console = Console(
            file=stream, width=160, force_terminal=False, color_system=None
        )

        with patch("royalroad.scraper.console", render_console):
            display_royalroad_info(info, chapters)

        output = stream.getvalue()
        self.assertIn("Argent Wings", output)
        self.assertIn("GhostReaper", output)
        self.assertIn("Chapters", output)
        self.assertIn("3", output)
        self.assertIn("--list-only", output)
        self.assertIn("--max-chapters 5", output)

    def test_scrape_builds_epub_with_saved_files_in_order(self):
        args = self._args(no_epub=False)

        _, _, _, mock_cover, mock_build = self._run(args)

        mock_build.assert_called_once()
        kwargs = mock_build.call_args.kwargs
        self.assertEqual(
            kwargs["chapter_files"],
            [
                os.path.join(self.chapters_dir, "chapter_0001.html"),
                os.path.join(self.chapters_dir, "chapter_0002.html"),
                os.path.join(self.chapters_dir, "chapter_0003.html"),
            ],
        )
        self.assertEqual(kwargs["output_dir"], self.test_dir)
        self.assertEqual(kwargs["epub_filename"], "argent-wings.epub")
        self.assertEqual(kwargs["book_title"], "Argent Wings")
        self.assertEqual(kwargs["book_author"], "GhostReaper")
        self.assertEqual(kwargs["book_language"], "en")
        self.assertIn("Sylvara", kwargs["book_description"])
        self.assertEqual(
            kwargs["cover_image"], os.path.join(self.test_dir, "cover.jpg")
        )
        self.assertIsNone(kwargs["css_file"])
        self.assertFalse(kwargs["use_volumes"])
        mock_cover.assert_called_once()

    def test_scrape_no_epub_skips_build(self):
        args = self._args(no_epub=True, max_chapters=1)

        _, _, _, _, mock_build = self._run(args)

        mock_build.assert_not_called()
        self.assertEqual(self._saved_files(), ["chapter_0001.html"])

    def test_scrape_challenge_skips_epub_with_partial_chapters(self):
        challenge = RoyalRoadChallengeError(
            "challenge page", url=self.CHAPTER_2_URL, status_code=403
        )
        args = self._args(no_epub=False)

        _, _, _, _, mock_build = self._run(
            args, chapter_side_effect=[self.chapter_html, challenge]
        )

        mock_build.assert_not_called()
        self.assertEqual(self._saved_files(), ["chapter_0001.html"])

    def test_scrape_requires_a_url(self):
        with self.assertRaises(ValueError):
            scrape_royalroad(self._args(url=None))
