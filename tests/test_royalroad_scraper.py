"""Tests for Royal Road fetching, challenge classification, and pacing."""

import unittest
from unittest.mock import MagicMock, patch

from royalroad import config
from royalroad.fetcher import fetch_chapter_page, fetch_fiction_page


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
