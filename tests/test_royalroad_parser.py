"""Tests for the Royal Road package and parser helpers."""

import unittest

import royalroad
from royalroad import config
from royalroad.parser import (
    RoyalRoadChapterMeta,
    RoyalRoadNovelInfo,
    parse_royalroad_chapter_index,
    parse_royalroad_fiction_info,
    parse_royalroad_url,
)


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


class TestRoyalRoadFictionInfoParsing(unittest.TestCase):
    FICTION_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
    CHAPTER_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350007/chapter-1-ruin"
    )
    FICTION_HTML = """
    <!DOCTYPE html>
    <html>
      <head>
        <title>Argent Wings | Royal Road</title>
        <meta name="twitter:title" content="Argent Wings">
        <meta property="og:image"
              content="https://www.royalroadcdn.com/public/covers-large/fallback.jpg">
      </head>
      <body>
        <div class="row fic-header">
          <div class="col-md-3 cover-col">
            <div class="cover-art-container lightbox-preview">
              <img class="thumbnail inline-block" data-type="cover" alt="Argent Wings"
                   src="https://www.royalroadcdn.com/public/covers-large/argent-wings-aaba6fmlrhk.webp?time=1792817084">
            </div>
          </div>
          <div class="fic-title">
            <h1 class="font-white">Argent Wings</h1>
            <h4 class="font-white">
              <span class="small font-white">by </span>
              <span><a href="/profile/62931" class="font-white">GhostReaper</a></span>
            </h4>
          </div>
        </div>
        <div class="description">
          <p>Sylvara always dreaded logging out. Now she can&#x2019;t. Ever.</p>
          <p>On Earth, she was Sophie, and her life was a cage built
             from <strong>other people&#x2019;s</strong> expectations.</p>
          <p>Vaelor intends to test both.</p>
        </div>
      </body>
    </html>
    """

    def test_parses_fiction_metadata(self):
        info = parse_royalroad_fiction_info(self.FICTION_HTML, self.FICTION_URL)

        self.assertIsInstance(info, RoyalRoadNovelInfo)
        self.assertEqual(info.url, self.FICTION_URL)
        self.assertEqual(info.title, "Argent Wings")
        self.assertEqual(info.author, "GhostReaper")
        self.assertEqual(
            info.description,
            "Sylvara always dreaded logging out. Now she can\u2019t. Ever.\n\n"
            "On Earth, she was Sophie, and her life was a cage built "
            "from other people\u2019s expectations.\n\n"
            "Vaelor intends to test both.",
        )
        self.assertEqual(
            info.cover_url,
            "https://www.royalroadcdn.com/public/covers-large/"
            "argent-wings-aaba6fmlrhk.webp?time=1792817084",
        )
        self.assertEqual(info.fiction_id, "204902")
        self.assertEqual(info.fiction_slug, "argent-wings")
        self.assertEqual(info.total_chapters, 0)
        self.assertEqual(info.first_chapter_url, "")

    def test_chapter_url_is_accepted_as_base_url(self):
        info = parse_royalroad_fiction_info(self.FICTION_HTML, self.CHAPTER_URL)

        self.assertEqual(info.url, self.FICTION_URL)
        self.assertEqual(info.fiction_id, "204902")
        self.assertEqual(info.fiction_slug, "argent-wings")

    def test_normalizes_protocol_relative_and_relative_cover_urls(self):
        for raw, expected in (
            ("//cdn.example.com/cover.jpg", "https://cdn.example.com/cover.jpg"),
            ("/covers/cover.jpg", "https://www.royalroad.com/covers/cover.jpg"),
        ):
            with self.subTest(raw=raw):
                html = self.FICTION_HTML.replace(
                    "https://www.royalroadcdn.com/public/covers-large/"
                    "argent-wings-aaba6fmlrhk.webp?time=1792817084",
                    raw,
                )
                info = parse_royalroad_fiction_info(html, self.FICTION_URL)
                self.assertEqual(info.cover_url, expected)

    def test_falls_back_to_meta_tags_when_primary_nodes_are_missing(self):
        html = """
        <html>
          <head>
            <meta property="og:title" content="Fallback Title">
            <meta property="og:image" content="//cdn.example.com/fallback.jpg">
          </head>
          <body></body>
        </html>
        """
        info = parse_royalroad_fiction_info(html, self.FICTION_URL)

        self.assertEqual(info.title, "Fallback Title")
        self.assertEqual(info.cover_url, "https://cdn.example.com/fallback.jpg")
        self.assertEqual(info.author, "")
        self.assertEqual(info.description, "")

    def test_missing_optional_fields_become_empty_strings(self):
        info = parse_royalroad_fiction_info(
            "<html><body><h1>Only Title</h1></body></html>", self.FICTION_URL
        )

        self.assertEqual(info.title, "Only Title")
        self.assertEqual(info.author, "")
        self.assertEqual(info.description, "")
        self.assertEqual(info.cover_url, "")

    def test_falls_back_to_document_title(self):
        info = parse_royalroad_fiction_info(
            "<html><head><title>Argent Wings | Royal Road</title></head></html>",
            self.FICTION_URL,
        )

        self.assertEqual(info.title, "Argent Wings")

    def test_rejects_non_royalroad_base_url(self):
        with self.assertRaises(ValueError):
            parse_royalroad_fiction_info(
                self.FICTION_HTML, "https://novelight.net/book/ghost-story"
            )


class TestRoyalRoadChapterIndexParsing(unittest.TestCase):
    FICTION_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
    TOC_HTML = """
    <html>
      <body>
        <table class="table table-striped">
          <tbody>
            <tr class="chapter-row" style="cursor: pointer;">
              <td>
                <a href="/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin">
                  Chapter 1 - Ruin
                </a>
              </td>
              <td class="text-right">
                <a href="/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin">
                  <time datetime="2026-11-13T09:47:18.000Z">18 days</time>
                  ago
                </a>
              </td>
            </tr>
            <tr class="chapter-row" style="cursor: pointer;">
              <td>
                <a href="/fiction/204902/argent-wings/chapter/4350190/chapter-2-beliam">
                  Chapter 2 - Beliam
                </a>
              </td>
              <td class="text-right">
                <a href="/fiction/204902/argent-wings/chapter/4350190/chapter-2-beliam">
                  <time datetime="2026-11-13T10:12:00.000Z">18 days</time>
                  ago
                </a>
              </td>
            </tr>
            <tr class="chapter-row" style="cursor: pointer;">
              <td>
                <a href="/fiction/204902/argent-wings/chapter/4437800/chapter-20-stargazing">
                  Chapter 20 - Stargazing
                </a>
              </td>
              <td class="text-right">
                <a href="/fiction/204902/argent-wings/chapter/4437800/chapter-20-stargazing">
                  <time datetime="2026-11-29T15:46:15.000Z">2 days</time>
                  ago
                </a>
              </td>
            </tr>
          </tbody>
        </table>
      </body>
    </html>
    """

    def test_parses_rows_in_reading_order_with_first_and_last_urls(self):
        chapters = parse_royalroad_chapter_index(self.TOC_HTML, self.FICTION_URL)

        self.assertEqual(len(chapters), 3)
        self.assertTrue(all(isinstance(c, RoyalRoadChapterMeta) for c in chapters))
        self.assertEqual([c.ordinal for c in chapters], [1, 2, 3])

        first = chapters[0]
        self.assertEqual(first.fiction_id, "204902")
        self.assertEqual(first.fiction_slug, "argent-wings")
        self.assertEqual(first.chapter_id, "4350007")
        self.assertEqual(first.chapter_slug, "chapter-1-ruin")
        self.assertEqual(first.title, "Chapter 1 - Ruin")
        self.assertEqual(
            first.chapter_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350007/chapter-1-ruin",
        )
        self.assertEqual(first.release_text, "18 days ago")

        last = chapters[-1]
        self.assertEqual(last.chapter_id, "4437800")
        self.assertEqual(last.chapter_slug, "chapter-20-stargazing")
        self.assertEqual(last.title, "Chapter 20 - Stargazing")
        self.assertEqual(
            last.chapter_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4437800/chapter-20-stargazing",
        )
        self.assertEqual(last.release_text, "2 days ago")

    def test_uses_data_url_when_title_anchor_is_missing(self):
        html = """
        <table>
          <tbody>
            <tr class="chapter-row"
                data-url="/fiction/204902/argent-wings/chapter/4350190/chapter-2-beliam">
              <td>Chapter 2 - Beliam</td>
              <td class="text-right">17 days ago</td>
            </tr>
          </tbody>
        </table>
        """
        chapters = parse_royalroad_chapter_index(html, self.FICTION_URL)

        self.assertEqual(len(chapters), 1)
        chapter = chapters[0]
        self.assertEqual(chapter.chapter_id, "4350190")
        self.assertEqual(chapter.chapter_slug, "chapter-2-beliam")
        self.assertEqual(chapter.title, "Chapter 2 - Beliam")
        self.assertEqual(chapter.release_text, "17 days ago")
        self.assertEqual(
            chapter.chapter_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350190/chapter-2-beliam",
        )

    def test_rejects_non_royalroad_fiction_url(self):
        with self.assertRaises(ValueError):
            parse_royalroad_chapter_index(
                self.TOC_HTML, "https://fenrirealm.com/series/absolute-regression"
            )
