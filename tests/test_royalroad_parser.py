"""Tests for the Royal Road package and parser helpers."""

import json
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

import royalroad
from royalroad import config
from royalroad.parser import (
    RoyalRoadChapter,
    RoyalRoadChapterMeta,
    RoyalRoadChapterNavigation,
    RoyalRoadChapterParseError,
    RoyalRoadNovelInfo,
    RoyalRoadParseError,
    parse_royalroad_chapter,
    parse_royalroad_chapter_index,
    parse_royalroad_chapter_navigation,
    parse_royalroad_fiction_info,
    parse_royalroad_url,
    strip_royalroad_watermarks,
)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "royalroad"


def load_fixture(name: str) -> str:
    return (FIXTURE_DIR / name).read_text(encoding="utf-8")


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
            _ = royalroad.does_not_exist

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
    FICTION_HTML = load_fixture("fiction_argent_wings.html")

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
            load_fixture("fiction_minimal.html"), self.FICTION_URL
        )

        self.assertEqual(info.title, "Untitled Fiction")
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
    TOC_HTML = load_fixture("fiction_argent_wings.html")
    EDGE_TOC_HTML = load_fixture("fiction_toc_edge_cases.html")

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
        chapters = parse_royalroad_chapter_index(
            self.EDGE_TOC_HTML, self.FICTION_URL
        )
        chapter = next(c for c in chapters if c.chapter_id == "4350412")

        self.assertEqual(chapter.chapter_slug, "chapter-3-on-the-road")
        self.assertEqual(chapter.title, "Chapter 3 - On the Road")
        self.assertEqual(chapter.release_text, "")
        self.assertEqual(
            chapter.chapter_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350412/chapter-3-on-the-road",
        )

    def test_skips_rows_without_any_chapter_url(self):
        html = """
        <table>
          <tbody>
            <tr>
              <td data-order="1">
                <a href="/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin">
                  Chapter 1 - Ruin
                </a>
              </td>
            </tr>
            <tr>
              <td data-order="2"><span>Chapter 2 - Missing Link</span></td>
            </tr>
            <tr>
              <td data-order="3">
                <a href="/fiction/204902/argent-wings/chapter/4350412/chapter-3-on-the-road">
                  Chapter 3 - On the Road
                </a>
              </td>
            </tr>
          </tbody>
        </table>
        """
        chapters = parse_royalroad_chapter_index(html, self.FICTION_URL)

        self.assertEqual(
            [chapter.chapter_id for chapter in chapters],
            ["4350007", "4350412"],
        )
        self.assertEqual([chapter.ordinal for chapter in chapters], [1, 2])

    def test_deduplicates_duplicate_chapter_links_and_rows(self):
        chapters = parse_royalroad_chapter_index(
            self.EDGE_TOC_HTML, self.FICTION_URL
        )
        chapter_ids = [chapter.chapter_id for chapter in chapters]

        self.assertEqual(len(chapters), 4)
        self.assertEqual(chapter_ids.count("4350007"), 1)
        self.assertEqual(chapters[0].title, "Chapter 1 - Ruin")
        self.assertEqual([c.ordinal for c in chapters], [1, 2, 3, 4])

    def test_skips_foreign_malformed_and_non_chapter_rows(self):
        chapters = parse_royalroad_chapter_index(
            self.EDGE_TOC_HTML, self.FICTION_URL
        )

        self.assertEqual(
            [chapter.chapter_id for chapter in chapters],
            ["4350007", "4350190", "4350412", "4437800"],
        )

    def test_normalizes_chapter_urls_from_edge_fixture(self):
        chapters = parse_royalroad_chapter_index(
            self.EDGE_TOC_HTML, self.FICTION_URL
        )
        by_id = {chapter.chapter_id: chapter for chapter in chapters}

        self.assertEqual(
            by_id["4350190"].chapter_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350190/chapter-2-beliam",
        )
        self.assertEqual(
            by_id["4350412"].chapter_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350412/chapter-3-on-the-road",
        )
        self.assertEqual(
            by_id["4437800"].chapter_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4437800/chapter-20-stargazing",
        )

    def test_uses_embedded_chapter_json_when_table_is_truncated(self):
        embedded = [
            {
                "id": 4350007,
                "title": "Chapter 1 - Ruin",
                "order": 0,
                "url": "/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin",
            },
            {
                "id": 4350190,
                "title": "Chapter 2 - Beliam",
                "order": 1,
                "url": "/fiction/204902/argent-wings/chapter/4350190/chapter-2-beliam",
            },
            {
                "id": 4350412,
                "title": "Chapter 3 - [On] the Road",
                "order": 2,
                "url": "/fiction/204902/argent-wings/chapter/4350412/chapter-3-on-the-road",
            },
            {
                "id": 4437800,
                "title": "Chapter 20 - Stargazing",
                "order": 3,
                "url": "/fiction/204902/argent-wings/chapter/4437800/chapter-20-stargazing",
            },
        ]
        html = f"""
        <table>
          <tbody>
            <tr>
              <td>
                <a href="/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin">
                  Chapter 1 - Ruin
                </a>
              </td>
              <td>18 days ago</td>
            </tr>
            <tr>
              <td>
                <a href="/fiction/204902/argent-wings/chapter/4350190/chapter-2-beliam">
                  Chapter 2 - Beliam
                </a>
              </td>
              <td>17 days ago</td>
            </tr>
          </tbody>
        </table>
        <script>window.chapters = {json.dumps(embedded)};</script>
        """
        chapters = parse_royalroad_chapter_index(html, self.FICTION_URL)

        self.assertEqual(len(chapters), 4)
        self.assertEqual(
            [chapter.chapter_id for chapter in chapters],
            ["4350007", "4350190", "4350412", "4437800"],
        )
        self.assertEqual([chapter.ordinal for chapter in chapters], [1, 2, 3, 4])
        self.assertEqual(chapters[0].title, "Chapter 1 - Ruin")
        self.assertEqual(chapters[0].release_text, "18 days ago")
        self.assertEqual(chapters[1].title, "Chapter 2 - Beliam")
        self.assertEqual(chapters[1].release_text, "17 days ago")
        self.assertEqual(chapters[2].title, "Chapter 3 - [On] the Road")
        self.assertEqual(chapters[2].release_text, "")

    def test_parses_embedded_chapter_json_without_table_rows(self):
        embedded = [
            {
                "id": 4350007,
                "title": "Chapter 1 - Ruin",
                "url": "/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin",
            },
            {
                "id": 4350190,
                "title": "Chapter 2 - Beliam",
                "url": "/fiction/204902/argent-wings/chapter/4350190/chapter-2-beliam",
            },
        ]
        html = f"<script>window.chapters = {json.dumps(embedded)};</script>"
        chapters = parse_royalroad_chapter_index(html, self.FICTION_URL)

        self.assertEqual(
            [chapter.chapter_id for chapter in chapters],
            ["4350007", "4350190"],
        )
        self.assertEqual([chapter.ordinal for chapter in chapters], [1, 2])
        self.assertEqual(
            chapters[0].chapter_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350007/chapter-1-ruin",
        )

    def test_ignores_invalid_embedded_chapter_entries(self):
        embedded = [
            {
                "id": 4350007,
                "title": "Chapter 1 - Ruin",
                "url": "/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin",
            },
            {
                "id": 4350007,
                "title": "Duplicate",
                "url": "/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin",
            },
            {
                "id": 999999,
                "title": "Foreign Fiction",
                "url": "/fiction/999999/other-fiction/chapter/1/one",
            },
            {"id": 4350190, "title": "Missing URL"},
            {
                "id": 4350412,
                "title": "Chapter 3 - On the Road",
                "url": "/fiction/204902/argent-wings/chapter/4350412/chapter-3-on-the-road",
            },
            {
                "id": 4437800,
                "title": 12345,
                "url": "/fiction/204902/argent-wings/chapter/4437800/chapter-20-stargazing",
            },
            "not a chapter entry",
        ]
        html = f"<script>window.chapters = {json.dumps(embedded)};</script>"
        chapters = parse_royalroad_chapter_index(html, self.FICTION_URL)

        self.assertEqual(
            [chapter.chapter_id for chapter in chapters],
            ["4350007", "4350412", "4437800"],
        )
        self.assertEqual([chapter.ordinal for chapter in chapters], [1, 2, 3])
        self.assertEqual(chapters[-1].title, "")

    def test_returns_empty_list_when_toc_is_absent(self):
        for html in ("", load_fixture("fiction_minimal.html")):
            with self.subTest(html_length=len(html)):
                self.assertEqual(
                    parse_royalroad_chapter_index(html, self.FICTION_URL), []
                )

    def test_rejects_non_royalroad_fiction_url(self):
        with self.assertRaises(ValueError):
            parse_royalroad_chapter_index(
                self.TOC_HTML, "https://fenrirealm.com/series/absolute-regression"
            )


class TestRoyalRoadChapterParsing(unittest.TestCase):
    CHAPTER_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350007/chapter-1-ruin"
    )
    META = RoyalRoadChapterMeta(
        fiction_id="204902",
        fiction_slug="argent-wings",
        chapter_id="4350007",
        chapter_slug="chapter-1-ruin",
        ordinal=1,
        title="Chapter 1 - Ruin",
        chapter_url=CHAPTER_URL,
        release_text="18 days ago",
    )

    def test_parses_title_and_chapter_body(self):
        html = """
        <html>
          <body>
            <h1>Chapter 1 - Ruin</h1>
            <div class="nav-buttons"><a href="/next">Next Chapter</a></div>
            <div class="chapter-content">
              <p>The ruined hall stretched into darkness.</p>
              <p>She stepped through the broken arch.</p>
            </div>
          </body>
        </html>
        """
        chapter = parse_royalroad_chapter(html, self.META)

        self.assertIsInstance(chapter, RoyalRoadChapter)
        self.assertIs(chapter.meta, self.META)
        self.assertEqual(chapter.title, "Chapter 1 - Ruin")
        self.assertIn("<p>The ruined hall stretched into darkness.</p>", chapter.body_html)
        self.assertIn("<p>She stepped through the broken arch.</p>", chapter.body_html)
        self.assertNotIn("Next Chapter", chapter.body_html)

    def test_falls_back_to_chapter_inner_content_container(self):
        html = """
        <html>
          <body>
            <h1>Chapter 1 - Ruin</h1>
            <div class="chapter-inner"><p>Fallback container prose.</p></div>
          </body>
        </html>
        """
        chapter = parse_royalroad_chapter(html, self.META)

        self.assertEqual(chapter.body_html, "<p>Fallback container prose.</p>")

    def test_falls_back_to_meta_title_when_h1_is_missing(self):
        html = '<div class="chapter-content"><p>Body without a heading.</p></div>'
        chapter = parse_royalroad_chapter(html, self.META)

        self.assertEqual(chapter.title, "Chapter 1 - Ruin")

    def test_falls_back_to_document_metadata_title(self):
        meta = RoyalRoadChapterMeta(
            fiction_id="204902",
            fiction_slug="argent-wings",
            chapter_id="4350007",
            chapter_slug="chapter-1-ruin",
            ordinal=1,
            title="",
            chapter_url=self.CHAPTER_URL,
        )
        html = """
        <html>
          <head><meta property="og:title" content="Chapter 1 - Ruin"></head>
          <body><div class="chapter-content"><p>Body only.</p></div></body>
        </html>
        """
        chapter = parse_royalroad_chapter(html, meta)

        self.assertEqual(chapter.title, "Chapter 1 - Ruin")

    def test_wraps_non_paragraph_content_as_paragraphs(self):
        html = """
        <div class="chapter-content">
          First line.<br>
          Second line.
        </div>
        """
        chapter = parse_royalroad_chapter(html, self.META)

        self.assertEqual(
            chapter.body_html,
            "<p>First line.</p>\n<p>Second line.</p>",
        )

    def test_rejects_missing_or_empty_content_with_explicit_error(self):
        cases = (
            '<html><body><h1>Chapter 1 - Ruin</h1></body></html>',
            '<div class="chapter-content"></div>',
            '<div class="chapter-content"><p>&nbsp;</p></div>',
            (
                '<div class="chapter-content">'
                "<script>window.ads.push(1);</script>"
                '<div class="advertisment">Advertisement</div>'
                "</div>"
            ),
        )
        for html in cases:
            with self.subTest(html=html):
                with self.assertRaises(RoyalRoadChapterParseError) as raised:
                    parse_royalroad_chapter(html, self.META)
                self.assertIsInstance(raised.exception, RoyalRoadParseError)

    def test_requires_royalroad_chapter_meta(self):
        with self.assertRaises(TypeError):
            parse_royalroad_chapter(
                '<div class="chapter-content"><p>Body.</p></div>', None
            )


class TestRoyalRoadChapterNavigationParsing(unittest.TestCase):
    CHAPTER_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350007/chapter-1-ruin"
    )
    NEXT_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350190/chapter-2-beliam"
    )

    def test_first_chapter_has_disabled_previous_and_next_link(self):
        html = """
        <div class="row nav-buttons">
          <button class="btn btn-primary" disabled="disabled">
            Previous <br class="visible-xs-block">Chapter
          </button>
          <a href="/fiction/204902/argent-wings/chapter/4350190/chapter-2-beliam">
            Next <br class="visible-xs-block">Chapter
          </a>
        </div>
        """
        nav = parse_royalroad_chapter_navigation(html, self.CHAPTER_URL)

        self.assertIsInstance(nav, RoyalRoadChapterNavigation)
        self.assertEqual(nav.chapter_url, self.CHAPTER_URL)
        self.assertEqual(nav.previous_url, "")
        self.assertFalse(nav.has_previous)
        self.assertEqual(nav.next_url, self.NEXT_URL)
        self.assertTrue(nav.has_next)

    def test_parses_both_navigation_directions(self):
        html = """
        <div class="row nav-buttons">
          <a href="/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin">
            Previous Chapter
          </a>
          <a href="/fiction/204902/argent-wings/chapter/4350412/chapter-3-on-the-road">
            Next Chapter
          </a>
        </div>
        """
        nav = parse_royalroad_chapter_navigation(
            html,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350190/chapter-2-beliam",
        )

        self.assertEqual(
            nav.previous_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350007/chapter-1-ruin",
        )
        self.assertEqual(
            nav.next_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350412/chapter-3-on-the-road",
        )

    def test_normalizes_navigation_urls_and_ignores_noise(self):
        html = """
        <a href="/fiction/204902/argent-wings/chapter/4350412/chapter-3-on-the-road?x=1#top">
          Next Chapter
        </a>
        <a href="//www.royalroad.com/fiction/204902/argent-wings/chapter/4350007/chapter-1-ruin">
          Previous Chapter
        </a>
        <a href="https://fenrirealm.com/series/absolute-regression">Next Chapter</a>
        <a href="/report/chapter/4350007">Report Chapter</a>
        <a href="/fiction/204902/argent-wings">Fiction Index</a>
        """
        nav = parse_royalroad_chapter_navigation(html, self.NEXT_URL)

        self.assertEqual(
            nav.next_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350412/chapter-3-on-the-road",
        )
        self.assertEqual(
            nav.previous_url,
            "https://www.royalroad.com/fiction/204902/argent-wings"
            "/chapter/4350007/chapter-1-ruin",
        )

    def test_returns_empty_navigation_when_links_are_absent(self):
        nav = parse_royalroad_chapter_navigation("", self.CHAPTER_URL)

        self.assertEqual(nav.previous_url, "")
        self.assertEqual(nav.next_url, "")
        self.assertFalse(nav.has_previous)
        self.assertFalse(nav.has_next)

    def test_rejects_non_chapter_url(self):
        for url in (
            "https://www.royalroad.com/fiction/204902/argent-wings",
            "https://novelight.net/book/ghost-story",
            "",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    parse_royalroad_chapter_navigation("", url)


class TestRoyalRoadChapterCleaningInvariants(unittest.TestCase):
    CHAPTER_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350007/chapter-1-ruin"
    )
    META = RoyalRoadChapterMeta(
        fiction_id="204902",
        fiction_slug="argent-wings",
        chapter_id="4350007",
        chapter_slug="chapter-1-ruin",
        ordinal=1,
        title="Chapter 1 - Ruin",
        chapter_url=CHAPTER_URL,
        release_text="18 days ago",
    )
    CHAPTER_HTML = load_fixture("chapter_argent_wings.html")

    def parse_body(self) -> BeautifulSoup:
        chapter = parse_royalroad_chapter(self.CHAPTER_HTML, self.META)
        return BeautifulSoup(chapter.body_html, "html.parser")

    def test_preserves_paragraph_count_and_reading_order(self):
        soup = self.parse_body()
        paragraphs = [
            " ".join(paragraph.get_text().split())
            for paragraph in soup.find_all("p")
        ]

        self.assertEqual(len(paragraphs), 7)
        self.assertEqual(
            paragraphs[0],
            "The ruined hall stretched into darkness, its broken arches open "
            "to the storm.",
        )
        self.assertEqual(
            paragraphs[2],
            "She had come here for answers, not for another grave, and yet "
            "the air smelled of old ash.",
        )
        self.assertEqual(
            paragraphs[4],
            "Do not look back, she told herself. The words felt thinner than "
            "the shadows around her.",
        )
        self.assertEqual(paragraphs[-1], "The door closed behind her with a sound like a held breath.")

    def test_preserves_inline_formatting_and_scene_separator(self):
        soup = self.parse_body()

        self.assertEqual(
            " ".join(soup.find("em").get_text().split()),
            "not for another grave",
        )
        self.assertEqual(
            " ".join(soup.find("strong").get_text().split()),
            "Do not look back",
        )
        self.assertEqual(len(soup.find_all("hr")), 1)
        self.assertEqual(
            [tag.name for tag in soup.find_all(["p", "hr"])],
            ["p", "p", "p", "p", "hr", "p", "p", "p"],
        )

    def test_removes_non_prose_containers_from_the_chapter_body(self):
        body_html = parse_royalroad_chapter(
            self.CHAPTER_HTML, self.META
        ).body_html

        for junk_text in (
            "Advertisement",
            "window.ads",
            "This portlet block should not survive.",
            "This author note is inside the body and should not survive.",
        ):
            with self.subTest(junk_text=junk_text):
                self.assertNotIn(junk_text, body_html)

    def test_excludes_content_outside_the_chapter_container(self):
        body_html = parse_royalroad_chapter(
            self.CHAPTER_HTML, self.META
        ).body_html

        for outside_text in (
            "A note from GhostReaper",
            "A trailing author note",
            "Next Chapter",
            "Fiction Index",
        ):
            with self.subTest(outside_text=outside_text):
                self.assertNotIn(outside_text, body_html)


class TestRoyalRoadWatermarkCleaning(unittest.TestCase):
    """Royal Road injects paraphrased anti-piracy notices into chapter DOM."""

    CHAPTER_URL = (
        "https://www.royalroad.com/fiction/204902/argent-wings"
        "/chapter/4350190/chapter-2-beliam"
    )
    META = RoyalRoadChapterMeta(
        fiction_id="204902",
        fiction_slug="argent-wings",
        chapter_id="4350190",
        chapter_slug="chapter-2-beliam",
        ordinal=2,
        title="Chapter 2 - The Notice",
        chapter_url=CHAPTER_URL,
        release_text="17 days ago",
    )
    WATERMARK_TEXTS = tuple(
        line.strip()
        for line in """
        Royal Road carries the author's chapter, while this page presents it without permission. Reading the author's posting helps support their writing.
        A copy made without the author's permission appears here; the author's official page has the chapter. Reading it there supports them.
        On the Royal Road site, the author publishes this chapter; this copy was made without approval. Reading that version supports their work.
        Copied without the author's consent, this chapter comes from Royal Road. Reading the author's posting there supports the story's creator.
        Copied from the author's publication page without permission, this chapter is best read where they post it. That supports the creator.
        RoyalRoad has the author's chapter, while this copy was made without their consent. Reading the posted version supports the creator.
        RoyalRoad carries the author's own chapter, while this copy was made without approval. Reading the posted version supports their writing.
        A chapter from royalroad.com appears here without permission. The author's version on that site supports the person who wrote it.
        The author's own posting was copied for this page without consent. Reading the chapter where they share it supports continued creation.
        The author's chapter on www.royalroad.com was copied here without consent. Reading the version they publish supports continued work.
        RoyalRoad provides the author's posting; this page reproduced it without approval. Reading the author's version supports the creator.
        RoyalRoad is the author's publication home for this chapter, which appears here without permission. Reading it there helps support them.
        Where the story is published by its author, this copy appeared without consent. Reading that official page supports their work.
        An unapproved copy came from the author's publication page. Reading the version they posted supports the story and its creator.
        This page copied text from royalroad.com without permission. The author's posting remains the place where reading supports their work.
        This unapproved copy came from the author's chapter on the Royal Road site. Reading the official posting supports their continued work.
        The author publishes this chapter on royalroad.com, but did not permit this copy. Reading it at the source supports their writing.
        No consent was given for copying this chapter from the author's official page. Reading it there supports continued writing.
        This text was taken from royalroad.com without permission from its author. Reading the chapter where they publish supports them.
        The page where the author publishes supplied this text, but not permission to copy it. Reading their chapter there supports them.
        """.splitlines()
        if line.strip()
    )

    def _watermarked_html(self, text: str) -> str:
        return (
            "<html><body><h1>Chapter 2 - The Notice</h1>"
            '<div class="chapter-content"><p>Before.</p>'
            f'<span class="crandom"><br/>{text}<br/></span>'
            "<p>After.</p></div></body></html>"
        )

    def test_removes_all_observed_watermark_variants(self):
        for text in self.WATERMARK_TEXTS:
            with self.subTest(text=text[:60]):
                chapter = parse_royalroad_chapter(
                    self._watermarked_html(text), self.META
                )
                self.assertNotIn(text, chapter.body_html)
                self.assertIn("<p>Before.</p>", chapter.body_html)
                self.assertIn("<p>After.</p>", chapter.body_html)

    def test_preserves_unwrapped_notice_like_prose(self):
        text = self.WATERMARK_TEXTS[1]
        html = (
            "<html><body><h1>Chapter 2 - The Notice</h1>"
            '<div class="chapter-content"><p>Before.</p>'
            f"<p>{text}</p>"
            "<p>After.</p></div></body></html>"
        )
        chapter = parse_royalroad_chapter(html, self.META)
        self.assertIn(text, chapter.body_html)
        self.assertIn("Before.", chapter.body_html)
        self.assertIn("After.", chapter.body_html)

    def test_removes_multiple_notices_in_one_chapter(self):
        first = self.WATERMARK_TEXTS[0]
        second = self.WATERMARK_TEXTS[3]
        html = (
            "<html><body><h1>Chapter 2 - The Notice</h1>"
            '<div class="chapter-content">'
            f'<span class="crandom"><br/>{first}<br/></span>'
            "<p>Middle prose.</p>"
            f'<span class="crandom"><br/>{second}<br/></span>'
            "<p>Ending prose.</p></div></body></html>"
        )
        chapter = parse_royalroad_chapter(html, self.META)
        self.assertNotIn(first, chapter.body_html)
        self.assertNotIn(second, chapter.body_html)
        self.assertIn("Middle prose.", chapter.body_html)
        self.assertIn("Ending prose.", chapter.body_html)

    def test_removes_notice_inside_paragraph_without_dropping_prose(self):
        text = self.WATERMARK_TEXTS[2]
        html = (
            "<html><body><h1>Chapter 2 - The Notice</h1>"
            '<div class="chapter-content">'
            f'<p>Before <span class="crandom"><br/>{text}<br/></span> after.</p>'
            "</div></body></html>"
        )
        chapter = parse_royalroad_chapter(html, self.META)
        self.assertNotIn(text, chapter.body_html)
        self.assertIn("Before", chapter.body_html)
        self.assertIn("after.", chapter.body_html)

    def test_preserves_legitimate_mentions_and_line_breaks(self):
        chapter = parse_royalroad_chapter(
            load_fixture("chapter_argent_wings_watermarked.html"), self.META
        )
        body = chapter.body_html
        self.assertNotIn("Royal Road carries", body)
        self.assertNotIn("An unapproved copy", body)
        self.assertNotIn("Copied without", body)
        self.assertNotIn("This author note", body)
        self.assertIn(
            "You can read the official version on Royal Road. "
            "Please support the author.",
            body,
        )
        self.assertIn("A line of verse", body)
        self.assertIn("Another line of verse", body)
        self.assertIn("The ruined hall stretched into darkness.", body)
        self.assertIn(
            "The door closed behind her with a sound like a held breath.",
            body,
        )
        soup = BeautifulSoup(body, "html.parser")
        self.assertEqual(len(soup.find_all("p")), 5)

    def test_strip_is_idempotent(self):
        chapter = parse_royalroad_chapter(
            load_fixture("chapter_argent_wings_watermarked.html"), self.META
        )
        soup = BeautifulSoup(chapter.body_html, "html.parser")
        self.assertEqual(strip_royalroad_watermarks(soup), 0)
