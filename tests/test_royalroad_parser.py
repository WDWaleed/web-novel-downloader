"""Tests for the Royal Road package and parser helpers."""

import unittest

import royalroad
from royalroad import config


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
