"""Backend-switch tests for fenrirealm.fetcher (client class and browser session mocked)."""

import unittest
from unittest.mock import patch

from fenrirealm import fetcher
from flaresolverr import FlareSolverrError

BASE_URL = "http://example.com:8191"
CHAPTER_URL = "https://example.com/series/some-novel/1"
SERIES_URL = "https://example.com/series/some-novel"


class BackendSwitchTests(unittest.TestCase):
    def setUp(self):
        fetcher.configure_flaresolverr(None)
        self.addCleanup(fetcher.configure_flaresolverr, None)

    def test_configure_defaults_session_name(self):
        with patch("fenrirealm.fetcher.FlareSolverrClient") as client_cls:
            fetcher.configure_flaresolverr(BASE_URL)
        client_cls.assert_called_once_with(BASE_URL, "wndownloader")

    def test_configure_none_clears_module_client(self):
        fetcher.configure_flaresolverr(BASE_URL)
        self.assertIsNotNone(fetcher._flaresolverr)
        fetcher.configure_flaresolverr(None)
        self.assertIsNone(fetcher._flaresolverr)

    def test_chapter_fetch_routes_to_configured_client(self):
        with patch("fenrirealm.fetcher.FlareSolverrClient") as client_cls, patch(
            "fenrirealm.fetcher._session"
        ) as browser:
            client = client_cls.return_value
            client.fetch.return_value = "<html>reader-area content</html>"
            fetcher.configure_flaresolverr(BASE_URL, "named-session")

            html = fetcher.fetch_chapter_html(CHAPTER_URL)

        self.assertEqual(html, "<html>reader-area content</html>")
        client_cls.assert_called_once_with(BASE_URL, "named-session")
        client.fetch.assert_called_once_with(CHAPTER_URL, timeout_ms=60000)
        browser.fetch_html.assert_not_called()

    def test_chapter_fetch_falls_back_to_browser_session_on_client_error(self):
        with patch("fenrirealm.fetcher.FlareSolverrClient") as client_cls, patch(
            "fenrirealm.fetcher._session"
        ) as browser:
            client_cls.return_value.fetch.side_effect = FlareSolverrError(
                "all attempts failed"
            )
            browser.fetch_html.return_value = "<html>browser fallback</html>"
            fetcher.configure_flaresolverr(BASE_URL)

            with self.assertLogs("fenrirealm.fetcher", level="WARNING") as logs:
                html = fetcher.fetch_chapter_html(CHAPTER_URL)

        self.assertEqual(html, "<html>browser fallback</html>")
        browser.fetch_html.assert_called_once()
        self.assertTrue(any("Falling back" in line for line in logs.output))

    def test_series_fetch_uses_series_validation_markers(self):
        with patch("fenrirealm.fetcher.FlareSolverrClient") as client_cls, patch(
            "fenrirealm.fetcher._session"
        ) as browser:
            client = client_cls.return_value
            client.fetch.return_value = "<html>/series/ chapter links</html>"
            fetcher.configure_flaresolverr(BASE_URL)

            html = fetcher.fetch_series_page_html(SERIES_URL, timeout=30000)

        self.assertEqual(html, "<html>/series/ chapter links</html>")
        client.fetch.assert_called_once_with(
            SERIES_URL,
            timeout_ms=30000,
            expect_marker="/series/",
            min_bytes=10_000,
        )
        browser.fetch_html.assert_not_called()

    def test_series_fetch_falls_back_to_browser_session_on_client_error(self):
        with patch("fenrirealm.fetcher.FlareSolverrClient") as client_cls, patch(
            "fenrirealm.fetcher._session"
        ) as browser:
            client_cls.return_value.fetch.side_effect = FlareSolverrError(
                "series fetch failed"
            )
            browser.fetch_html.return_value = "<html>browser series page</html>"
            fetcher.configure_flaresolverr(BASE_URL)

            with self.assertLogs("fenrirealm.fetcher", level="WARNING"):
                html = fetcher.fetch_series_page_html(SERIES_URL)

        self.assertEqual(html, "<html>browser series page</html>")
        browser.fetch_html.assert_called_once()

    def test_no_backend_configured_uses_browser_session(self):
        with patch("fenrirealm.fetcher.FlareSolverrClient") as client_cls, patch(
            "fenrirealm.fetcher._session"
        ) as browser:
            browser.fetch_html.return_value = "<html>browser chapter</html>"
            fetcher.configure_flaresolverr(None)

            html = fetcher.fetch_chapter_html(CHAPTER_URL)

        self.assertEqual(html, "<html>browser chapter</html>")
        client_cls.assert_not_called()
        browser.fetch_html.assert_called_once()


if __name__ == "__main__":
    unittest.main()
