"""
Unit tests for the Fenrir Realm HTML parser.
Uses captured fixture HTML — no network or browser needed.
"""

import unittest
from pathlib import Path

from fenrirealm.parser import (
    has_fenrirealm_legacy_chapter_links,
    is_end_of_series,
    parse_fenrirealm_chapter,
    parse_fenrirealm_chapter_index,
    parse_fenrirealm_chapter_index_state,
    parse_fenrirealm_series_info,
)

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "fenrirealm"
FENRIR_FIXTURE = FIXTURE_DIR / "series_absolute_regression.html"
RENDERED_FIXTURE = FIXTURE_DIR / "series_absolute_regression_rendered.html"
LOADING_SKELETON_FIXTURE = FIXTURE_DIR / "series_loading_skeleton.html"
LOADED_EMPTY_FIXTURE = FIXTURE_DIR / "series_loaded_empty.html"

SAMPLE_CHAPTER_HTML = """
<html><body>
  <div class="chapter-view">
    <div class="text-center"><h2>Absolute Regression — Chapter 1: The Fall</h2></div>
    <div class="reader-area">
      <p>It was a dark and stormy night.</p>
      <p>The protagonist fell from the sky.</p>
    </div>
  </div>
</body></html>
"""

SAMPLE_404_HTML = """
<html><body>
  <h1>404 - Page Not Found</h1>
  <p>The chapter you are looking for does not exist.</p>
</body></html>
"""

SAMPLE_END_OF_SERIES_HTML = """
<html><body>
  <div class="notice">You have reached the end of the series.</div>
</body></html>
"""

SAMPLE_NO_PARAGRAPH_HTML = """
<html><body>
  <div class="chapter-view">
    <div class="text-center"><h2>Escaped Fallback</h2></div>
    <div class="reader-area">AT&amp;T &lt;3 &gt; 2
second line</div>
  </div>
</body></html>
"""

# Realistic-ish series overview fixture
SAMPLE_SERIES_HTML = """
<!doctype html>
<html lang="en">
<head>
  <meta property="og:title" content="Absolute Regression">
  <meta property="og:image" content="https://fenrirealm.com/media/covers/absolute-regression.jpg">
  <meta name="description" content="A warrior regresses in time to fix past mistakes.">
</head>
<body>
  <h1>Absolute Regression</h1>
  <div class="synopsis">
    <p>After dying in battle, the greatest warrior regresses 20 years.</p>
    <p>Now he must use his knowledge to prevent a catastrophe.</p>
  </div>
  <div class="lazy-image-wrapper">
    <img class="lazy-image-target" data-src="https://fenrirealm.com/media/covers/absolute-regression.jpg" src="">
  </div>
  <div class="genres">
    <a href="/genre/action">Action</a>
    <a href="/genre/fantasy">Fantasy</a>
  </div>
  <div class="tags">
    <a href="/tag/regression">Regression</a>
    <a href="/tag/op-mc">OP MC</a>
  </div>
  <div class="status">Ongoing</div>
  <div class="translator"><a href="/team/xyz">XYZ Scans</a></div>
  <div class="chapter-list">
    <a href="/series/absolute-regression/1">Chapter 1</a>
    <a href="/series/absolute-regression/2">Chapter 2</a>
    <a href="/series/absolute-regression/3">Chapter 3</a>
    <a href="/series/absolute-regression/50">Chapter 50</a>
  </div>
</body>
</html>
"""

SERIES_URL = "https://fenrirealm.com/series/absolute-regression"


class TestFenrirRealmParser(unittest.TestCase):
    def test_parse_chapter_extracts_title(self):
        ch = parse_fenrirealm_chapter(
            SAMPLE_CHAPTER_HTML, chapter_number=1, url="https://example.com/1"
        )
        self.assertIsNotNone(ch)
        self.assertIn("Fall", ch.display_title)
        # Issue 6: Fenrir Realm has no volume concept — flat chapter with volume=0
        self.assertEqual(ch.meta.volume, 0)
        self.assertEqual(ch.volume, 0)
        self.assertNotIn("Vol.", ch.display_title)
        self.assertTrue(ch.display_title.startswith("Ch. 1 -"))

    def test_parse_chapter_extracts_body(self):
        ch = parse_fenrirealm_chapter(
            SAMPLE_CHAPTER_HTML, chapter_number=1, url="https://example.com/1"
        )
        self.assertIsNotNone(ch)
        self.assertIn("dark and stormy", ch.body_html)
        self.assertIn("protagonist", ch.body_html)

    def test_parse_chapter_correct_ordinal(self):
        ch = parse_fenrirealm_chapter(
            SAMPLE_CHAPTER_HTML, chapter_number=42, url="https://example.com/42"
        )
        self.assertIsNotNone(ch)
        self.assertEqual(ch.ordinal, 42)

    def test_parse_chapter_returns_none_for_missing_view(self):
        ch = parse_fenrirealm_chapter(
            "<html><body><p>Nothing here</p></body></html>",
            chapter_number=1,
            url="https://example.com/1",
        )
        self.assertIsNone(ch)

    def test_is_end_of_series_false_on_generic_404(self):
        # A bare 404/"not found" page is a transient gap, not the end.
        self.assertFalse(is_end_of_series(SAMPLE_404_HTML))

    def test_is_end_of_series_true_on_explicit_signal(self):
        self.assertTrue(is_end_of_series(SAMPLE_END_OF_SERIES_HTML))

    def test_is_end_of_series_false_on_valid(self):
        self.assertFalse(is_end_of_series(SAMPLE_CHAPTER_HTML))

    def test_no_paragraph_fallback_escapes_html(self):
        ch = parse_fenrirealm_chapter(
            SAMPLE_NO_PARAGRAPH_HTML, chapter_number=1, url="https://example.com/1"
        )
        self.assertIsNotNone(ch)
        self.assertIn("<p>AT&amp;T &lt;3 &gt; 2</p>", ch.body_html)
        self.assertIn("<p>second line</p>", ch.body_html)
        self.assertNotIn("AT&T <3", ch.body_html)


class TestFenrirRealmSeriesInfo(unittest.TestCase):
    def setUp(self):
        self.info = parse_fenrirealm_series_info(SAMPLE_SERIES_HTML, url=SERIES_URL)

    def test_title_extracted(self):
        self.assertEqual(self.info.title, "Absolute Regression")

    def test_url_stored(self):
        self.assertEqual(self.info.url, SERIES_URL)

    def test_book_id_is_slug(self):
        self.assertEqual(self.info.book_id, "absolute-regression")

    def test_first_chapter_id_is_one(self):
        self.assertEqual(self.info.first_chapter_id, "1")

    def test_description_extracted(self):
        self.assertIn("regresses", self.info.description)
        self.assertIn("catastrophe", self.info.description)

    def test_cover_url_from_data_src(self):
        self.assertEqual(
            self.info.cover_url,
            "https://fenrirealm.com/media/covers/absolute-regression.jpg",
        )

    def test_genres_extracted(self):
        self.assertIn("Action", self.info.genres)
        self.assertIn("Fantasy", self.info.genres)

    def test_tags_extracted(self):
        self.assertIn("Regression", self.info.tags)
        self.assertIn("OP MC", self.info.tags)

    def test_status_extracted(self):
        self.assertIn("Ongoing", self.info.status)

    def test_translators_extracted(self):
        self.assertIn("XYZ Scans", self.info.translators)

    def test_chapter_count_from_links(self):
        # Links: ch 1, 2, 3, 50 → 4 unique chapters detected
        self.assertEqual(self.info.total_chapters, 4)
        self.assertEqual(self.info.free_chapters_count, 4)
        self.assertEqual(self.info.locked_chapters_count, 0)

    def test_first_and_latest_chapter_titles(self):
        self.assertEqual(self.info.first_chapter_title, "Ch. 1")
        self.assertEqual(self.info.latest_chapter_title, "Ch. 50")

    def test_free_chapter_range(self):
        self.assertIn("Ch. 1", self.info.free_chapter_range)
        self.assertIn("Ch. 50", self.info.free_chapter_range)

    def test_fallback_cover_from_og_image(self):
        """When no lazy-image-wrapper, og:image meta is used."""
        minimal_html = """
        <html>
        <head><meta property="og:image" content="https://example.com/cover.png"></head>
        <body><h1>Test Novel</h1></body>
        </html>
        """
        info = parse_fenrirealm_series_info(
            minimal_html, url="https://fenrirealm.com/series/test-novel"
        )
        self.assertEqual(info.cover_url, "https://example.com/cover.png")

    def test_fallback_title_from_og_meta(self):
        """When no h1, title comes from og:title meta."""
        minimal_html = """
        <html>
        <head><meta property="og:title" content="Meta Title Novel"></head>
        <body></body>
        </html>
        """
        info = parse_fenrirealm_series_info(
            minimal_html, url="https://fenrirealm.com/series/meta-title-novel"
        )
        self.assertEqual(info.title, "Meta Title Novel")

    def test_empty_page_fallback(self):
        """Completely empty page doesn't crash; returns slug as title."""
        empty_html = "<html><body></body></html>"
        info = parse_fenrirealm_series_info(
            empty_html, url="https://fenrirealm.com/series/my-series"
        )
        self.assertEqual(info.book_id, "my-series")
        self.assertEqual(info.title, "my-series")
        self.assertEqual(info.total_chapters, 0)
        self.assertEqual(info.genres, [])
        self.assertEqual(info.cover_url, "")


class TestFenrirRealmCapturedSeriesInfo(unittest.TestCase):
    """Regression coverage for the current Fenrir Realm series markup."""

    @classmethod
    def setUpClass(cls):
        cls.html = FENRIR_FIXTURE.read_text(encoding="utf-8")
        cls.info = parse_fenrirealm_series_info(cls.html, url=SERIES_URL)

    def test_title_ignores_hidden_site_heading(self):
        self.assertEqual(self.info.title, "Absolute Regression")
        self.assertNotEqual(self.info.title, "Fenrir Realm")

    def test_author_comes_from_series_info_user_link(self):
        self.assertEqual(self.info.author, "fenrirtl")

    def test_cover_uses_og_image_not_lazy_placeholder(self):
        self.assertEqual(
            self.info.cover_url,
            "https://fenrirealm.com/storage/161/"
            "1dbd31d969adcaac358e385b95c9916a.png",
        )
        self.assertFalse(self.info.cover_url.startswith("data:"))

    def test_status_comes_from_series_badges(self):
        self.assertEqual(self.info.status, "Ongoing")

    def test_description_comes_from_synopsis_not_site_meta(self):
        self.assertIn("Great Regression Technique", self.info.description)
        self.assertNotIn("gateway to the realm", self.info.description)

    def test_translators_do_not_capture_navigation_labels(self):
        self.assertEqual(self.info.translators, [])


class TestFenrirRealmSeriesFallbacks(unittest.TestCase):
    def test_cleaned_title_tag_skips_hidden_site_heading_and_placeholder(self):
        html = """
        <html>
        <head><title>Captured Series - Fenrir Realm</title></head>
        <body>
          <header><h1 class="hidden sm:block">Fenrir Realm</h1></header>
          <div class="lazy-image-wrapper">
            <img class="lazy-image-placeholder" src="data:image/webp;base64,AAAA">
          </div>
        </body>
        </html>
        """
        info = parse_fenrirealm_series_info(
            html, url="https://fenrirealm.com/series/captured-series"
        )
        self.assertEqual(info.title, "Captured Series")
        self.assertEqual(info.cover_url, "")

    def test_og_description_preferred_over_site_meta_description(self):
        html = """
        <html>
        <head>
          <meta name="description" content="Site-wide description.">
          <meta property="og:description" content="Actual series synopsis.">
        </head>
        <body></body>
        </html>
        """
        info = parse_fenrirealm_series_info(
            html, url="https://fenrirealm.com/series/meta-series"
        )
        self.assertEqual(info.description, "Actual series synopsis.")

    def test_relative_lazy_target_is_resolved_and_data_uri_rejected(self):
        html = """
        <html><body>
          <div class="lazy-image-wrapper">
            <img class="lazy-image-target" data-src="/storage/cover.png" src="">
          </div>
        </body></html>
        """
        info = parse_fenrirealm_series_info(
            html, url="https://fenrirealm.com/series/relative-cover"
        )
        self.assertEqual(
            info.cover_url, "https://fenrirealm.com/storage/cover.png"
        )

        data_only = """
        <html><body>
          <div class="lazy-image-wrapper">
            <img class="lazy-image-target" src="data:image/webp;base64,AAAA">
          </div>
        </body></html>
        """
        data_info = parse_fenrirealm_series_info(
            data_only, url="https://fenrirealm.com/series/data-cover"
        )
        self.assertEqual(data_info.cover_url, "")


class TestFenrirRealmRenderedChapterIndex(unittest.TestCase):
    """Parsed counts and order for sanitized captures of the rendered grid."""

    def _state(self, filename: str, slug: str):
        html = (FIXTURE_DIR / filename).read_text(encoding="utf-8")
        url = f"https://fenrirealm.com/series/{slug}"
        return html, url, parse_fenrirealm_chapter_index_state(html, url)

    def test_absolute_regression_rendered_grid_matches_capture_with_gap(self):
        html, url, state = self._state(
            "series_absolute_regression_rendered.html", "absolute-regression"
        )

        self.assertEqual(state.status, "loaded")
        self.assertTrue(state.available)
        self.assertEqual(state.chapter_count, 897)
        self.assertEqual(len(state.entries), 897)
        numbers = [entry.chapter_number for entry in state.entries]
        self.assertEqual(numbers, sorted(set(numbers)))
        self.assertEqual(numbers[:3], [1, 2, 3])
        self.assertEqual(numbers[-2:], [896, 1000])
        self.assertEqual(len(numbers), 897)
        self.assertNotIn(897, numbers)
        self.assertNotIn(999, numbers)
        self.assertEqual(
            parse_fenrirealm_chapter_index(html, url), list(state.entries)
        )

        first = state.entries[0]
        last = state.entries[-1]
        self.assertEqual(
            (first.chapter_number, first.label, first.source_url),
            (
                1,
                "Ch. 1",
                "https://fenrirealm.com/series/absolute-regression/1",
            ),
        )
        self.assertEqual(
            (last.chapter_number, last.label, last.source_url),
            (
                1000,
                "Ch. 1000",
                "https://fenrirealm.com/series/absolute-regression/1000",
            ),
        )

        info = parse_fenrirealm_series_info(html, url)
        self.assertEqual(info.status, "Ongoing")
        self.assertEqual(info.total_chapters, 897)
        self.assertEqual(info.first_chapter_title, "Ch. 1")
        self.assertEqual(info.latest_chapter_title, "Ch. 1000")
        self.assertEqual(
            info.free_chapter_range, "Ch. 1 - Ch. 1000 (897 chapters)"
        )

    def test_rendered_fixtures_ignore_hidden_premium_auth_grids(self):
        # Each of these captures contains a second, hidden premium tabpanel
        # whose anchors point at /auth/login; only the visible free grid may
        # count. Pagination/load-more was not observed in these captures.
        cases = (
            ("series_a_single_path_to_heaven_rendered.html", "a-single-path-to-heaven", 33, "Ch. 33"),
            ("series_absolute_domination_rendered.html", "absolute-domination", 143, "Ch. 143"),
        )
        for filename, slug, expected_count, latest_label in cases:
            with self.subTest(slug=slug):
                html, url, state = self._state(filename, slug)
                self.assertEqual(state.status, "loaded")
                self.assertTrue(state.available)
                self.assertEqual(state.chapter_count, expected_count)
                self.assertEqual(
                    [entry.chapter_number for entry in state.entries],
                    list(range(1, expected_count + 1)),
                )
                for entry in state.entries:
                    self.assertNotIn("/auth/login", entry.source_url)
                    self.assertTrue(
                        entry.source_url.startswith(
                            f"https://fenrirealm.com/series/{slug}/"
                        )
                    )
                info = parse_fenrirealm_series_info(html, url)
                self.assertEqual(info.total_chapters, expected_count)
                self.assertEqual(info.first_chapter_title, "Ch. 1")
                self.assertEqual(info.latest_chapter_title, latest_label)

    def test_how_the_first_wizard_survives_preserves_chapter_zero(self):
        html, url, state = self._state(
            "series_how_the_first_wizard_survives_rendered.html",
            "how-the-first-wizard-survives",
        )

        self.assertEqual(state.status, "loaded")
        self.assertEqual(state.chapter_count, 52)
        self.assertEqual(
            [entry.chapter_number for entry in state.entries],
            list(range(0, 52)),
        )
        first = state.entries[0]
        self.assertEqual(
            (first.chapter_number, first.label, first.source_url),
            (
                0,
                "Ch. 0",
                "https://fenrirealm.com/series/how-the-first-wizard-survives/0",
            ),
        )
        self.assertNotIn(
            "/auth/login",
            " ".join(entry.source_url for entry in state.entries),
        )
        info = parse_fenrirealm_series_info(html, url)
        self.assertEqual(info.total_chapters, 52)
        self.assertEqual(info.first_chapter_title, "Ch. 0")
        self.assertEqual(info.latest_chapter_title, "Ch. 51")

    def test_captured_legacy_page_and_legacy_links_fall_back_cleanly(self):
        legacy = FENRIR_FIXTURE.read_text(encoding="utf-8")
        state = parse_fenrirealm_chapter_index_state(legacy, SERIES_URL)
        self.assertEqual(state.status, "unavailable")
        self.assertFalse(state.available)
        self.assertIsNone(state.chapter_count)
        self.assertEqual(state.entries, ())
        self.assertEqual(parse_fenrirealm_chapter_index(legacy, SERIES_URL), [])
        self.assertFalse(has_fenrirealm_legacy_chapter_links(legacy))

        self.assertEqual(
            parse_fenrirealm_chapter_index_state(SAMPLE_SERIES_HTML, SERIES_URL).status,
            "unavailable",
        )
        self.assertTrue(
            has_fenrirealm_legacy_chapter_links(SAMPLE_SERIES_HTML)
        )
        info = parse_fenrirealm_series_info(SAMPLE_SERIES_HTML, SERIES_URL)
        self.assertEqual(info.total_chapters, 4)
        self.assertEqual(info.first_chapter_title, "Ch. 1")
        self.assertEqual(info.latest_chapter_title, "Ch. 50")


class TestFenrirRealmChapterIndexStates(unittest.TestCase):
    URL = "https://fenrirealm.com/series/demo"

    def _state(self, html: str, url: str | None = None):
        return parse_fenrirealm_chapter_index_state(html, url or self.URL)

    def test_loading_skeleton_fixture_is_loading_never_zero(self):
        html = LOADING_SKELETON_FIXTURE.read_text(encoding="utf-8")
        state = self._state(html, "https://fenrirealm.com/series/absolute-regression")

        self.assertEqual(state.status, "loading")
        self.assertFalse(state.available)
        self.assertIsNone(state.chapter_count)
        self.assertEqual(state.entries, ())
        self.assertEqual(parse_fenrirealm_chapter_index(html, self.URL), [])
        self.assertFalse(has_fenrirealm_legacy_chapter_links(html))

    def test_loaded_empty_fixture_is_confirmed_zero(self):
        html = LOADED_EMPTY_FIXTURE.read_text(encoding="utf-8")
        url = "https://fenrirealm.com/series/absolute-regression"
        state = self._state(html, url)

        self.assertEqual(state.status, "empty")
        self.assertTrue(state.available)
        self.assertEqual(state.chapter_count, 0)
        self.assertEqual(state.entries, ())
        self.assertEqual(parse_fenrirealm_chapter_index(html, url), [])
        info = parse_fenrirealm_series_info(html, url)
        self.assertEqual(info.total_chapters, 0)
        self.assertEqual(info.first_chapter_title, "")
        self.assertEqual(info.latest_chapter_title, "")

    def test_missing_grid_is_unavailable(self):
        state = self._state("<html><body><h1>Series</h1></body></html>")
        self.assertEqual(state.status, "unavailable")
        self.assertIsNone(state.chapter_count)

    def test_visible_empty_grid_is_empty_without_message(self):
        state = self._state(
            '<div class="grid-chapter"></div>'
        )
        self.assertEqual(state.status, "empty")
        self.assertEqual(state.chapter_count, 0)

    def test_explicit_empty_markers_in_chapter_scope_are_empty(self):
        cases = (
            '<div id="list-chapter"><div data-slot="empty">Nothing here</div></div>',
            '<div class="chapter-list"><div data-empty="true">Nothing here</div></div>',
            '<div id="panel-chapters">No chapters have been released yet.</div>',
            '<div data-chapter-list>No chapter has been released yet.</div>',
        )
        for html in cases:
            with self.subTest(html=html):
                state = self._state(html)
                self.assertEqual(state.status, "empty")
                self.assertTrue(state.available)
                self.assertEqual(state.chapter_count, 0)

    def test_loading_markers_override_empty_state(self):
        cases = (
            '<div id="panel-chapters"><div class="grid-chapter"></div>'
            '<p>No chapters have been released yet.</p>'
            '<div data-slot="skeleton"></div></div>',
            '<div id="list-chapter" aria-busy="true">'
            '<div data-slot="empty">No chapters</div></div>',
            '<div class="chapter-list"><div class="animate-pulse"></div>'
            '<div data-empty="true"></div></div>',
        )
        for html in cases:
            with self.subTest(html=html):
                state = self._state(html)
                self.assertEqual(state.status, "loading")
                self.assertFalse(state.available)
                self.assertIsNone(state.chapter_count)

    def test_whole_page_skeleton_is_loading_and_hidden_marker_ignored(self):
        page_skeleton = '<div data-slot="skeleton"></div>'
        self.assertEqual(self._state(page_skeleton).status, "loading")
        self.assertEqual(
            self._state('<div hidden data-slot="skeleton"></div>').status,
            "unavailable",
        )
        self.assertEqual(
            self._state(
                '<div class="grid-chapter"></div>'
                '<div hidden class="animate-pulse"></div>'
            ).status,
            "empty",
        )

    def test_valid_entries_win_over_loading_markers(self):
        html = (
            '<div id="list-chapter">'
            '<div class="grid-chapter">'
            '<a class="btn-chapter" href="/series/demo/4">'
            '<div><span>Ch. 4</span></div></a>'
            "</div>"
            '<div data-slot="skeleton"></div>'
            "</div>"
        )
        state = self._state(html)
        self.assertEqual(state.status, "loaded")
        self.assertEqual(state.chapter_count, 1)
        self.assertEqual(state.entries[0].chapter_number, 4)

    def test_visible_grid_with_only_invalid_links_is_unavailable_not_zero(self):
        html = (
            '<div class="grid-chapter">'
            '<a class="btn-chapter" href="/auth/login">Locked</a>'
            '<a class="btn-chapter" href="/series/demo/not-a-number">Bad</a>'
            "</div>"
        )
        state = self._state(html)
        self.assertEqual(state.status, "unavailable")
        self.assertFalse(state.available)
        self.assertIsNone(state.chapter_count)
        self.assertEqual(parse_fenrirealm_chapter_index(html, self.URL), [])

    def test_hidden_grids_and_hidden_links_are_skipped(self):
        hidden_only = (
            '<div hidden><div class="grid-chapter">'
            '<a class="btn-chapter" href="/series/demo/1">'
            '<div><span>Ch. 1</span></div></a>'
            "</div></div>"
        )
        state = self._state(hidden_only)
        self.assertEqual(state.status, "unavailable")
        self.assertEqual(state.entries, ())

        visible_grid = (
            '<div class="grid-chapter">'
            '<a class="btn-chapter" href="/series/demo/1">'
            '<div><span class="hidden">Ch. 99</span><span>Ch. 1</span></div></a>'
            '<a class="btn-chapter hidden" href="/series/demo/2">'
            '<div><span>Ch. 2</span></div></a>'
            '<a class="btn-chapter" aria-hidden="true" href="/series/demo/3">'
            '<div><span>Ch. 3</span></div></a>'
            "</div>"
        )
        state = self._state(visible_grid)
        self.assertEqual(state.status, "loaded")
        self.assertEqual([entry.chapter_number for entry in state.entries], [1])
        self.assertEqual(state.entries[0].label, "Ch. 1")


class TestFenrirRealmChapterIndexLinkRules(unittest.TestCase):
    URL = "https://fenrirealm.com/series/demo"

    def test_dedupes_sorts_gaps_labels_and_chapter_zero(self):
        html = """
        <div class="grid-chapter">
          <a class="btn-chapter" href="https://fenrirealm.com/series/demo/3">
            <div><span>Ch. 3</span></div>
          </a>
          <a class="btn-chapter" href="/series/demo/0">
            <div><span>Ch. 0</span></div>
          </a>
          <a class="btn-chapter" href="/series/demo/7/">
            <div><span>Chapter 7: Return</span></div>
          </a>
          <a class="btn-chapter" href="/series/demo/3">
            <div><span>Ch. 3 duplicate</span></div>
          </a>
          <a class="btn-chapter" href="/series/demo/5">
            <div></div>
          </a>
        </div>
        """
        entries = parse_fenrirealm_chapter_index(html, self.URL)
        self.assertEqual(
            [entry.chapter_number for entry in entries], [0, 3, 5, 7]
        )
        self.assertEqual(
            [entry.label for entry in entries],
            ["Ch. 0", "Ch. 3", "Ch. 5", "Chapter 7: Return"],
        )
        self.assertEqual(
            [entry.source_url for entry in entries],
            [
                "https://fenrirealm.com/series/demo/0",
                "https://fenrirealm.com/series/demo/3",
                "https://fenrirealm.com/series/demo/5",
                "https://fenrirealm.com/series/demo/7",
            ],
        )
        info = parse_fenrirealm_series_info(html, self.URL)
        self.assertEqual(info.total_chapters, 4)
        self.assertEqual(info.first_chapter_title, "Ch. 0")
        self.assertEqual(info.latest_chapter_title, "Chapter 7: Return")

    def test_rejects_malformed_cross_series_auth_and_query_hrefs(self):
        invalid_hrefs = (
            "/series/demo/3?x=1",
            "/series/demo/4#top",
            "https://evil.example/series/demo/5",
            "https://user@fenrirealm.com/series/demo/6",
            "https://fenrirealm.com:444/series/demo/7",
            "/series/other/8",
            "/series/demo/abc",
            "/series/demo/9/extra",
            "/auth/login",
            "javascript:alert(1)",
            "//evil.example/series/demo/10",
            "   ",
        )
        anchors = "".join(
            f'<a class="btn-chapter" href="{href}"><div><span>Bad</span></div></a>'
            for href in invalid_hrefs
        )
        html = (
            f'<div class="grid-chapter">{anchors}'
            '<a class="btn-chapter" href="/series/demo/2">'
            "<div><span>Ch. 2</span></div></a>"
            "</div>"
        )
        state = parse_fenrirealm_chapter_index_state(html, self.URL)
        self.assertEqual(state.status, "loaded")
        self.assertEqual(
            [entry.chapter_number for entry in state.entries], [2]
        )
        self.assertEqual(
            state.entries[0].source_url,
            "https://fenrirealm.com/series/demo/2",
        )

    def test_invalid_base_series_urls_are_unavailable(self):
        html = (
            '<div class="grid-chapter">'
            '<a class="btn-chapter" href="/series/demo/1">'
            "<div><span>Ch. 1</span></div></a>"
            "</div>"
        )
        for url in (
            "javascript:alert(1)",
            "https://user@fenrirealm.com/series/demo",
            "https://fenrirealm.com/other/demo",
            "not a url",
        ):
            with self.subTest(url=url):
                state = parse_fenrirealm_chapter_index_state(html, url)
                self.assertEqual(state.status, "unavailable")
                self.assertIsNone(state.chapter_count)

    def test_only_current_rendered_grid_is_read_not_pagination_controls(self):
        # Pagination/load-more was not observed in the captured fixtures. The
        # parser intentionally reads only the current visible grid: an anchor
        # outside div.grid-chapter (for example a page control) is ignored.
        html = """
        <div class="grid-chapter">
          <a class="btn-chapter" href="/series/demo/1">
            <div><span>Ch. 1</span></div>
          </a>
          <a class="btn-chapter" href="/series/demo/5">
            <div><span>Ch. 5</span></div>
          </a>
        </div>
        <div class="pagination">
          <a class="btn-chapter" href="/series/demo/6">
            <div><span>Ch. 6</span></div>
          </a>
        </div>
        """
        state = parse_fenrirealm_chapter_index_state(html, self.URL)
        self.assertEqual(state.status, "loaded")
        self.assertEqual(
            [entry.chapter_number for entry in state.entries], [1, 5]
        )


class TestFenrirRealmNormalizeURL(unittest.TestCase):
    def test_full_url_passthrough(self):
        from fenrirealm.parser import _normalize_series_url

        url = "https://fenrirealm.com/series/absolute-regression"
        self.assertEqual(_normalize_series_url(url), url)

    def test_bare_slug_converted(self):
        from fenrirealm.parser import _normalize_series_url

        self.assertEqual(
            _normalize_series_url("absolute-regression"),
            "https://fenrirealm.com/series/absolute-regression",
        )

    def test_series_path_converted(self):
        from fenrirealm.parser import _normalize_series_url

        self.assertEqual(
            _normalize_series_url("/series/absolute-regression"),
            "https://fenrirealm.com/series/absolute-regression",
        )

    def test_chapter_url_normalized_to_series_url(self):
        from fenrirealm.parser import _normalize_series_url

        self.assertEqual(
            _normalize_series_url(
                "https://fenrirealm.com/series/absolute-regression/1"
            ),
            "https://fenrirealm.com/series/absolute-regression",
        )
        self.assertEqual(
            _normalize_series_url(
                "https://fenrirealm.com/series/absolute-regression/15/"
            ),
            "https://fenrirealm.com/series/absolute-regression",
        )


if __name__ == "__main__":
    unittest.main()
