"""Tests for the Royal Road package and parser helpers."""

import unittest

import royalroad
from royalroad import config
from royalroad.parser import parse_royalroad_url


class TestRoyalRoadPackageScaffold(unittest.TestCase):
    def test_package_exposes_expected_submodules(self):
        self.assertEqual(
            sorted(royalroad.__all__),
            ["config", "fetcher", "parser", "scraper"],
        )

    def test_lazy_attribute_access_loads_submodule(self):
        self.assertIs(royalroad.config, config)

    def test_unknown_attribute_raises(self):
        with self.assertRaises(AttributeError):
            royalroad.does_not_exist

    def test_config_has_conservative_network_defaults(self):
        self.assertEqual(config.BASE_URL, "https://www.royalroad.com")
        self.assertGreater(config.REQUEST_TIMEOUT, 0)
        self.assertGreaterEqual(config.MAX_RETRIES, 1)
        self.assertGreater(config.REQUEST_DELAY, 0)
        self.assertGreaterEqual(config.REQUEST_JITTER, 0)

    def test_config_selectors_are_defined(self):
        for name in (
            "SELECTOR_FICTION_TITLE",
            "SELECTOR_FICTION_AUTHOR",
            "SELECTOR_FICTION_COVER",
            "SELECTOR_FICTION_DESCRIPTION",
            "SELECTOR_CHAPTER_ROWS",
            "SELECTOR_CHAPTER_LINK",
            "SELECTOR_CHAPTER_CONTENT",
        ):
            self.assertTrue(getattr(config, name), name)


class TestRoyalRoadUrlParsing(unittest.TestCase):
    FICTION_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
    CHAPTER_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350007/chapter-1-ruin"
    )

    def test_parses_fiction_url(self):
        ref = parse_royalroad_url(self.FICTION_URL)
        self.assertIsNotNone(ref)
        self.assertEqual(ref.fiction_id, "204902")
        self.assertEqual(ref.fiction_slug, "argent-wings")
        self.assertEqual(ref.fiction_url, self.FICTION_URL)
        self.assertEqual(ref.chapter_id, "")
        self.assertEqual(ref.chapter_slug, "")
        self.assertEqual(ref.chapter_url, "")
        self.assertFalse(ref.is_chapter)

    def test_parses_fiction_url_without_www_and_with_trailing_slash(self):
        ref = parse_royalroad_url(
            "http://royalroad.com/fiction/204902/argent-wings/"
        )
        self.assertIsNotNone(ref)
        self.assertEqual(ref.fiction_id, "204902")
        self.assertEqual(ref.fiction_slug, "argent-wings")
        self.assertEqual(ref.fiction_url, self.FICTION_URL)

    def test_parses_relative_fiction_path(self):
        ref = parse_royalroad_url("/fiction/204902/argent-wings")
        self.assertIsNotNone(ref)
        self.assertEqual(ref.fiction_url, self.FICTION_URL)

    def test_parses_protocol_relative_fiction_url(self):
        ref = parse_royalroad_url("//www.royalroad.com/fiction/204902/argent-wings")
        self.assertIsNotNone(ref)
        self.assertEqual(ref.fiction_url, self.FICTION_URL)

    def test_ignores_query_string_and_fragment(self):
        ref = parse_royalroad_url(self.FICTION_URL + "?tab=chapters#top")
        self.assertIsNotNone(ref)
        self.assertEqual(ref.fiction_url, self.FICTION_URL)

    def test_parses_chapter_url(self):
        ref = parse_royalroad_url(self.CHAPTER_URL)
        self.assertIsNotNone(ref)
        self.assertEqual(ref.fiction_id, "204902")
        self.assertEqual(ref.fiction_slug, "argent-wings")
        self.assertEqual(ref.chapter_id, "4350007")
        self.assertEqual(ref.chapter_slug, "chapter-1-ruin")
        self.assertEqual(ref.chapter_url, self.CHAPTER_URL)
        self.assertTrue(ref.is_chapter)

    def test_parses_chapter_url_without_slug(self):
        ref = parse_royalroad_url(
            "https://www.royalroad.com/fiction/204902/argent-wings/chapter/4350007"
        )
        self.assertIsNotNone(ref)
        self.assertEqual(ref.chapter_id, "4350007")
        self.assertEqual(ref.chapter_slug, "")
        self.assertEqual(
            ref.chapter_url,
            "https://www.royalroad.com/fiction/204902/argent-wings/chapter/4350007",
        )

    def test_parses_relative_chapter_path_with_trailing_slash(self):
        ref = parse_royalroad_url(
            "/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin/"
        )
        self.assertIsNotNone(ref)
        self.assertEqual(ref.chapter_id, "4350007")
        self.assertEqual(ref.chapter_slug, "chapter-1-ruin")

    def test_host_matching_is_case_insensitive(self):
        ref = parse_royalroad_url(
            "HTTPS://WWW.ROYALROAD.COM/fiction/204902/argent-wings"
        )
        self.assertIsNotNone(ref)
        self.assertEqual(ref.fiction_url, self.FICTION_URL)

    def test_rejects_other_domains(self):
        for url in (
            "https://novelight.net/book/ghost-story",
            "https://fenrirealm.com/series/absolute-regression",
            "https://evilroyalroad.com/fiction/204902/argent-wings",
            "https://royalroad.com.evil.com/fiction/204902/argent-wings",
        ):
            with self.subTest(url=url):
                self.assertIsNone(parse_royalroad_url(url))

    def test_rejects_empty_and_non_http_inputs(self):
        for url in (
            "",
            "   ",
            "javascript:alert(1)",
            "mailto:test@example.com",
        ):
            with self.subTest(url=url):
                self.assertIsNone(parse_royalroad_url(url))

    def test_rejects_malformed_paths(self):
        for path in (
            "/fiction/argent-wings/argent-wings",
            "/fiction/204902",
            "/fiction/204902/argent-wings/extra",
            "/fiction/204902/argent-wings/chapter/not-a-number/slug",
            "/fiction/204902/argent-wings/chapter/4350007/extra/slug",
            "/fiction/204902/argent-wings/chapters/4350007/slug",
        ):
            with self.subTest(path=path):
                self.assertIsNone(parse_royalroad_url(path))
