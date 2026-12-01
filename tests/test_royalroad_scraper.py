"""Tests for Royal Road fetching, challenge classification, and pacing."""

import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from royalroad import config
from royalroad.fetcher import (
    RoyalRoadChallengeError,
    RoyalRoadFetchError,
    fetch_chapter_page,
    fetch_fiction_page,
    is_royalroad_challenge_page,
    resolve_pacing,
    wait_between_chapter_requests,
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
