"""Offline tests for the three service source adapters."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from fenrirealm.parser import END_OF_SERIES_SIGNALS
from parser import ChapterMeta, NovelInfo
from royalroad.fetcher import RoyalRoadChallengeError, RoyalRoadFetchError
from service.wndownloader_service.core.errors import (
    ChallengeRequired,
    ChapterGap,
    EndOfSeries,
    ParseError,
    SourceError,
    UnsupportedCapability,
)
from service.wndownloader_service.core.types import ChapterRef
from service.wndownloader_service.sources import (
    FenrirAdapter,
    NovelightAdapter,
    RoyalRoadAdapter,
    create_adapter,
    source_capabilities,
)
from service.wndownloader_service.sources.common import content_hash

FIXTURE_DIR = Path(__file__).parents[1] / "fixtures" / "royalroad"
FENRIR_FIXTURE_DIR = (
    Path(__file__).parents[1] / "fixtures" / "fenrirealm"
)
FENRIR_FIXTURE = FENRIR_FIXTURE_DIR / "series_absolute_regression.html"
RENDERED_FIXTURE = (
    FENRIR_FIXTURE_DIR / "series_absolute_regression_rendered.html"
)
CHAPTER_ZERO_FIXTURE = (
    FENRIR_FIXTURE_DIR
    / "series_how_the_first_wizard_survives_rendered.html"
)
LOADING_SKELETON_FIXTURE = (
    FENRIR_FIXTURE_DIR / "series_loading_skeleton.html"
)
LOADED_EMPTY_FIXTURE = FENRIR_FIXTURE_DIR / "series_loaded_empty.html"
ROYALROAD_URL = "https://www.royalroad.com/fiction/204902/argent-wings"
FENRIR_URL = "https://fenrirealm.com/series/absolute-regression"

FENRIR_SERIES_HTML = """
<html><body>
  <h1>Absolute Regression</h1>
  <div class="synopsis"><p>A warrior regresses.</p></div>
  <div class="lazy-image-wrapper">
    <img class="lazy-image-target" data-src="https://fenrirealm.com/cover.jpg">
  </div>
  <div class="genres"><a href="/genre/action">Action</a></div>
  <div class="status">Ongoing</div>
  <div class="chapter-list">
    <a href="/series/absolute-regression/1">1</a>
    <a href="/series/absolute-regression/5">5</a>
  </div>
</body></html>
"""

FENRIR_CHAPTER_HTML = """
<html><body>
  <div class="chapter-view">
    <div class="text-center"><h2>Absolute Regression - Chapter 1: The Fall</h2></div>
    <div class="reader-area"><p>It was a dark night.</p></div>
  </div>
</body></html>
"""

FENRIR_GAP_HTML = "<html><body><h1>404 - Page Not Found</h1></body></html>"

FENRIR_END_HTML = (
    "<html><body><div class='notice'>"
    f"{END_OF_SERIES_SIGNALS[0]}"
    "</div></body></html>"
)


def novelight_info() -> NovelInfo:
    return NovelInfo(
        url="https://novelight.net/book/fake-novel",
        book_id="337",
        title="Fake Novel",
        first_chapter_id="101",
        author="Fake Author",
        description="Offline fixture",
        cover_url="https://novelight.net/cover.jpg",
    )


def novelight_meta(
    chapter_id: str,
    ordinal: int,
    *,
    volume: int = 1,
    locked: bool = False,
) -> ChapterMeta:
    return ChapterMeta(
        chapter_id=chapter_id,
        volume=volume,
        chapter_number=str(ordinal),
        title=f"Chapter {ordinal}",
        raw_title=f"Chapter {ordinal}",
        url=f"https://novelight.net/book/chapter/{chapter_id}",
        is_locked=locked,
    )


def chapter_ref(
    chapter_id: str = "101", ordinal: int = 1, *, url: str | None = None
) -> ChapterRef:
    return ChapterRef(
        source_chapter_id=chapter_id,
        ordinal=ordinal,
        volume=1,
        chapter_number=str(ordinal),
        title=f"Chapter {ordinal}",
        source_url=url or f"https://novelight.net/book/chapter/{chapter_id}",
    )


class NovelightAdapterTests(unittest.TestCase):
    def test_metadata_and_index_preserve_stable_ids(self) -> None:
        with patch(
            "service.wndownloader_service.sources.novelight.fetch_novel_details",
            return_value=(
                novelight_info(),
                [
                    novelight_meta("101", 1),
                    novelight_meta("102", 2, locked=True),
                    novelight_meta("103", 3, volume=2),
                ],
            ),
        ):
            adapter = NovelightAdapter()
            metadata = adapter.fetch_metadata("fake-novel")
            index = adapter.fetch_index(metadata.source_url, metadata)
            selected = adapter.plan_chapters(
                metadata, start=1, max_chapters=2
            )
            volume_two = adapter.plan_chapters(
                metadata, volumes={2}, include_locked=True
            )

        self.assertEqual(metadata.source, "novelight")
        self.assertEqual(metadata.source_novel_id, "337")
        self.assertEqual(metadata.slug, "fake-novel")
        self.assertEqual(metadata.language, "en")
        self.assertEqual(metadata.metadata["first_chapter_id"], "101")
        self.assertEqual(
            [ref.source_chapter_id for ref in index],
            ["101", "102", "103"],
        )
        self.assertEqual([ref.ordinal for ref in index], [1, 2, 3])
        self.assertTrue(index[1].is_locked)
        self.assertEqual(
            [ref.source_chapter_id for ref in selected], ["101", "103"]
        )
        self.assertEqual(
            [ref.source_chapter_id for ref in volume_two], ["103"]
        )

    def test_fetch_chapter_returns_cleaned_content_and_hash(self) -> None:
        adapter = NovelightAdapter()
        ref = chapter_ref()

        with patch(
            "service.wndownloader_service.sources.novelight.fetch_json",
            return_value={
                "content": (
                    "<div class='chapter-text'>"
                    "<div>Body paragraph.</div>"
                    "</div>"
                )
            },
        ):
            content = adapter.fetch_chapter(ref)

        self.assertEqual(content.chapter_id, "101")
        self.assertIn("Body paragraph.", content.html)
        self.assertEqual(content.content_hash, content_hash(content.html))
        self.assertEqual(len(content.content_hash), 64)

    def test_empty_content_and_network_failure_are_typed(self) -> None:
        adapter = NovelightAdapter()
        ref = chapter_ref()

        with patch(
            "service.wndownloader_service.sources.novelight.fetch_json",
            return_value={"content": "<div class='chapter-text'></div>"},
        ):
            with self.assertRaises(ParseError):
                adapter.fetch_chapter(ref)

        with patch(
            "service.wndownloader_service.sources.novelight.fetch_json",
            side_effect=RuntimeError("network down"),
        ):
            with self.assertRaises(SourceError) as caught:
                adapter.fetch_chapter(ref)

        self.assertEqual(caught.exception.details["chapter_id"], "101")

    def test_raw_parsing_is_offline(self) -> None:
        adapter = NovelightAdapter()

        content = adapter.parse_raw(
            b"<div class='chapter-text'><div>Raw body.</div></div>",
            chapter_ref(),
        )

        self.assertIn("Raw body.", content.html)


class FenrirAdapterTests(unittest.TestCase):
    def _metadata(self, adapter: FenrirAdapter):
        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=FENRIR_SERIES_HTML,
        ):
            return adapter.fetch_metadata(FENRIR_URL)

    def test_metadata_and_sequential_plan_are_bounded(self) -> None:
        adapter = FenrirAdapter(probe_window=4)
        metadata = self._metadata(adapter)

        with self.assertRaises(UnsupportedCapability):
            adapter.fetch_index(FENRIR_URL, metadata)

        planned = adapter.plan_chapters(metadata, start=2, max_chapters=3)
        bounded = adapter.plan_chapters(metadata)

        self.assertEqual(metadata.source, "fenrirealm")
        self.assertEqual(metadata.slug, "absolute-regression")
        self.assertEqual(metadata.metadata["series_slug"], "absolute-regression")
        self.assertEqual(
            [ref.source_chapter_id for ref in planned], ["2", "3", "4"]
        )
        self.assertEqual(
            planned[0].source_url,
            "https://fenrirealm.com/series/absolute-regression/2",
        )
        self.assertEqual(len(bounded), 4)

    def test_metadata_from_captured_current_series_fixture(self) -> None:
        adapter = FenrirAdapter()
        html = FENRIR_FIXTURE.read_text(encoding="utf-8")

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ):
            metadata = adapter.fetch_metadata(FENRIR_URL)

        self.assertEqual(metadata.title, "Absolute Regression")
        self.assertEqual(metadata.author, "fenrirtl")
        self.assertEqual(
            metadata.cover_url,
            "https://fenrirealm.com/storage/161/"
            "1dbd31d969adcaac358e385b95c9916a.png",
        )
        self.assertEqual(metadata.metadata["status"], "Ongoing")
        self.assertEqual(metadata.metadata["translators"], [])
        self.assertIn("Great Regression Technique", metadata.description)
        self.assertNotIn("gateway to the realm", metadata.description)

    def test_chapter_success_gap_and_end_marker(self) -> None:
        adapter = FenrirAdapter()
        ref = chapter_ref(chapter_id="1", ordinal=1)

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_chapter_html",
            return_value=FENRIR_CHAPTER_HTML,
        ):
            content = adapter.fetch_chapter(ref)

        self.assertEqual(content.chapter_id, "1")
        self.assertIn("dark night", content.html)
        self.assertEqual(content.content_hash, content_hash(content.html))

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_chapter_html",
            return_value=FENRIR_GAP_HTML,
        ):
            with self.assertRaises(ChapterGap) as gap:
                adapter.fetch_chapter(ref)

        self.assertEqual(gap.exception.details["chapter_number"], "1")
        self.assertTrue(gap.exception.retryable)

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_chapter_html",
            return_value=FENRIR_END_HTML,
        ):
            with self.assertRaises(EndOfSeries):
                adapter.fetch_chapter(ref)

    def test_network_failure_is_a_typed_source_error(self) -> None:
        adapter = FenrirAdapter()

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_chapter_html",
            side_effect=TimeoutError("browser timed out"),
        ):
            with self.assertRaises(SourceError) as caught:
                adapter.fetch_chapter(chapter_ref(chapter_id="1"))

        self.assertEqual(caught.exception.details["chapter_number"], "1")

    def test_rendered_grid_builds_cached_index_and_plans_with_gaps(self) -> None:
        html = RENDERED_FIXTURE.read_text(encoding="utf-8")
        adapter = FenrirAdapter()

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ) as fetch:
            metadata = adapter.fetch_metadata(FENRIR_URL)
            index = adapter.fetch_index(FENRIR_URL, metadata)
            first_two = adapter.plan_chapters(metadata, max_chapters=2)
            across_gap = adapter.plan_chapters(
                metadata, start=896, max_chapters=2
            )
            tail = adapter.plan_chapters(metadata, start=897, max_chapters=1)

            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(
                fetch.call_args.args, (FENRIR_URL,)
            )
            fresh = FenrirAdapter()
            restarted = fresh.plan_chapters(metadata, start=1, max_chapters=1)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(restarted[0].source_chapter_id, "1")

        self.assertEqual(metadata.title, "Absolute Regression")
        self.assertEqual(metadata.metadata["total_chapters"], 897)
        self.assertEqual(metadata.metadata["first_chapter_title"], "Ch. 1")
        self.assertEqual(metadata.metadata["latest_chapter_title"], "Ch. 1000")
        self.assertEqual(
            metadata.metadata["free_chapter_range"],
            "Ch. 1 - Ch. 1000 (897 chapters)",
        )
        self.assertIs(metadata.metadata["index_available"], True)
        self.assertEqual(metadata.metadata["index_status"], "loaded")

        self.assertTrue(adapter.capabilities.has_index)
        self.assertFalse(adapter.capabilities.has_stable_ids)
        self.assertFalse(adapter.capabilities.supports_diff_update)
        self.assertTrue(adapter.capabilities.supports_build_only)
        self.assertFalse(adapter.capabilities.supports_list_only)
        self.assertIn(
            "rendered chapter grid", adapter.capabilities.update_note or ""
        )

        self.assertEqual(len(index), 897)
        self.assertEqual(
            [ref.ordinal for ref in index], list(range(1, 898))
        )
        self.assertEqual(
            [ref.source_chapter_id for ref in index[:2]], ["1", "2"]
        )
        self.assertEqual(index[0].chapter_number, "1")
        self.assertEqual(index[0].volume, 0)
        self.assertEqual(index[0].title, "Ch. 1")
        self.assertEqual(index[0].source_url, f"{FENRIR_URL}/1")
        self.assertEqual(index[-1].source_chapter_id, "1000")
        self.assertEqual(index[-1].ordinal, 897)
        self.assertEqual(index[-1].title, "Ch. 1000")
        self.assertEqual(index[-1].source_url, f"{FENRIR_URL}/1000")
        self.assertNotIn("897", {ref.source_chapter_id for ref in index})
        self.assertEqual(
            [ref.source_chapter_id for ref in first_two], ["1", "2"]
        )
        self.assertEqual(
            [ref.source_chapter_id for ref in across_gap], ["896", "1000"]
        )
        self.assertEqual(tail[0].source_chapter_id, "1000")

        for kwargs in ({"volumes": {1}}, {"include_locked": True}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(UnsupportedCapability):
                    adapter.plan_chapters(metadata, **kwargs)

    def test_rendered_grid_preserves_chapter_zero(self) -> None:
        url = "https://fenrirealm.com/series/how-the-first-wizard-survives"
        html = CHAPTER_ZERO_FIXTURE.read_text(encoding="utf-8")
        adapter = FenrirAdapter()

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ):
            metadata = adapter.fetch_metadata(url)
            index = adapter.fetch_index(metadata.source_url, metadata)

        self.assertEqual(metadata.metadata["total_chapters"], 52)
        self.assertEqual(metadata.metadata["index_status"], "loaded")
        self.assertTrue(adapter.capabilities.has_index)
        self.assertEqual(
            [ref.source_chapter_id for ref in index], [str(n) for n in range(52)]
        )
        first = index[0]
        self.assertEqual(first.source_chapter_id, "0")
        self.assertEqual(first.ordinal, 1)
        self.assertEqual(first.chapter_number, "0")
        self.assertEqual(first.title, "Ch. 0")
        self.assertEqual(first.source_url, f"{url}/0")
        self.assertEqual(index[-1].source_chapter_id, "51")

    def test_loaded_empty_grid_is_confirmed_zero(self) -> None:
        html = LOADED_EMPTY_FIXTURE.read_text(encoding="utf-8")
        adapter = FenrirAdapter()

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ):
            metadata = adapter.fetch_metadata(FENRIR_URL)
            index = adapter.fetch_index(FENRIR_URL, metadata)
            planned = adapter.plan_chapters(metadata, max_chapters=5)

        self.assertEqual(metadata.metadata["total_chapters"], 0)
        self.assertIs(metadata.metadata["index_available"], True)
        self.assertEqual(metadata.metadata["index_status"], "empty")
        self.assertTrue(adapter.capabilities.has_index)
        self.assertFalse(adapter.capabilities.supports_diff_update)
        self.assertEqual(index, [])
        self.assertEqual(planned, [])

    def test_loading_skeleton_disables_index_and_keeps_sequential_fallback(self) -> None:
        html = LOADING_SKELETON_FIXTURE.read_text(encoding="utf-8")
        adapter = FenrirAdapter(probe_window=4)

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ):
            metadata = adapter.fetch_metadata(FENRIR_URL)
            with self.assertRaises(UnsupportedCapability) as caught:
                adapter.fetch_index(FENRIR_URL, metadata)
            bounded = adapter.plan_chapters(metadata)
            selected = adapter.plan_chapters(
                metadata, start=2, max_chapters=3
            )
            capped = adapter.plan_chapters(metadata, max_chapters=2)

        self.assertIs(metadata.metadata["index_available"], False)
        self.assertEqual(metadata.metadata["index_status"], "loading")
        self.assertEqual(caught.exception.details["status"], "loading")
        self.assertFalse(adapter.capabilities.has_index)
        self.assertFalse(adapter.capabilities.supports_diff_update)
        self.assertEqual(
            [ref.source_chapter_id for ref in bounded],
            ["1", "2", "3", "4"],
        )
        self.assertEqual(
            [ref.source_chapter_id for ref in selected],
            ["2", "3", "4"],
        )
        self.assertEqual(selected[0].source_url, f"{FENRIR_URL}/2")
        self.assertEqual(
            [ref.source_chapter_id for ref in capped], ["1", "2"]
        )
        self.assertTrue(FenrirAdapter.capabilities.has_index)
        self.assertTrue(FenrirAdapter().capabilities.has_index)

    def test_legacy_capture_uses_bounded_sequential_fallback(self) -> None:
        html = FENRIR_FIXTURE.read_text(encoding="utf-8")
        adapter = FenrirAdapter(probe_window=2)

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ):
            metadata = adapter.fetch_metadata(FENRIR_URL)
            with self.assertRaises(UnsupportedCapability):
                adapter.fetch_index(FENRIR_URL, metadata)
            planned = adapter.plan_chapters(metadata)

        self.assertEqual(metadata.title, "Absolute Regression")
        self.assertIs(metadata.metadata["index_available"], False)
        self.assertEqual(metadata.metadata["index_status"], "unavailable")
        self.assertFalse(adapter.capabilities.has_index)
        self.assertEqual(
            [ref.source_chapter_id for ref in planned], ["1", "2"]
        )
        self.assertEqual(len(planned), 2)
        with self.assertRaises(ValueError):
            FenrirAdapter(probe_window=0)


class RoyalRoadAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fiction_html = (
            FIXTURE_DIR / "fiction_argent_wings.html"
        ).read_text(encoding="utf-8")
        self.chapter_html = (
            FIXTURE_DIR / "chapter_argent_wings.html"
        ).read_text(encoding="utf-8")

    def _load(self, adapter: RoyalRoadAdapter):
        with patch(
            "service.wndownloader_service.sources.royalroad.fetch_fiction_page",
            return_value=self.fiction_html,
        ):
            metadata = adapter.fetch_metadata(ROYALROAD_URL)
            index = adapter.fetch_index(metadata.source_url, metadata)
        return metadata, index

    def test_metadata_and_merged_index_use_stable_ids(self) -> None:
        adapter = RoyalRoadAdapter()
        metadata, index = self._load(adapter)

        self.assertEqual(metadata.source, "royalroad")
        self.assertEqual(metadata.source_novel_id, "204902")
        self.assertEqual(metadata.slug, "argent-wings")
        self.assertEqual(metadata.title, "Argent Wings")
        self.assertEqual(
            [ref.source_chapter_id for ref in index],
            ["4350007", "4350190", "4437800"],
        )
        self.assertEqual(len(index), len({ref.source_chapter_id for ref in index}))
        self.assertEqual([ref.ordinal for ref in index], [1, 2, 3])
        self.assertTrue(index[0].source_url.startswith("https://www.royalroad.com/"))

    def test_plan_applies_start_and_max(self) -> None:
        adapter = RoyalRoadAdapter()
        metadata, index = self._load(adapter)

        selected = adapter.plan_chapters(metadata, start=3, max_chapters=2)

        self.assertEqual(
            [ref.source_chapter_id for ref in selected],
            [ref.source_chapter_id for ref in index[2:4]],
        )

    def test_chapter_fetch_parses_and_keeps_navigation(self) -> None:
        adapter = RoyalRoadAdapter()
        metadata, index = self._load(adapter)

        with patch(
            "service.wndownloader_service.sources.royalroad.fetch_chapter_page",
            return_value=self.chapter_html,
        ):
            content = adapter.fetch_chapter(index[0])

        self.assertEqual(content.chapter_id, index[0].source_chapter_id)
        self.assertIn("<p>", content.html)
        self.assertEqual(content.content_hash, content_hash(content.html))

    def test_challenge_propagates_as_a_typed_error(self) -> None:
        adapter = RoyalRoadAdapter()
        metadata, index = self._load(adapter)

        with patch(
            "service.wndownloader_service.sources.royalroad.fetch_chapter_page",
            side_effect=RoyalRoadChallengeError(
                "cloudflare", url=index[0].source_url, status_code=403
            ),
        ):
            with self.assertRaises(ChallengeRequired) as caught:
                adapter.fetch_chapter(index[0])

        self.assertEqual(caught.exception.to_dict()["code"], "challenge_required")
        self.assertTrue(caught.exception.retryable)

    def test_fetch_failure_is_a_typed_source_error(self) -> None:
        adapter = RoyalRoadAdapter()
        metadata, index = self._load(adapter)

        with patch(
            "service.wndownloader_service.sources.royalroad.fetch_chapter_page",
            side_effect=RoyalRoadFetchError("boom", url=index[0].source_url),
        ):
            with self.assertRaises(SourceError):
                adapter.fetch_chapter(index[0])

    def test_raw_parsing_is_offline(self) -> None:
        adapter = RoyalRoadAdapter()
        metadata, index = self._load(adapter)

        content = adapter.parse_raw(
            self.chapter_html.encode("utf-8"), index[0]
        )

        self.assertIn("<p>", content.html)

    def test_close_targets_only_the_royalroad_session(self) -> None:
        adapter = RoyalRoadAdapter()

        with patch(
            "service.wndownloader_service.sources.royalroad.close_royalroad_browser"
        ) as close:
            adapter.close()

        close.assert_called_once_with()


class RegistryAndBoundaryTests(unittest.TestCase):
    def test_registry_creates_each_adapter(self) -> None:
        self.assertIsInstance(create_adapter("novelight"), NovelightAdapter)
        self.assertIsInstance(create_adapter("fenrirealm"), FenrirAdapter)
        self.assertIsInstance(create_adapter("royalroad"), RoyalRoadAdapter)

    def test_declared_capabilities_match_adapters_without_instantiating(self) -> None:
        for source in ("novelight", "fenrirealm", "royalroad"):
            declared = source_capabilities(source)
            self.assertEqual(declared, create_adapter(source).capabilities)
        fenrir = source_capabilities("fenrirealm")
        self.assertIsNotNone(fenrir)
        assert fenrir is not None
        self.assertTrue(fenrir.has_index)
        self.assertFalse(fenrir.has_stable_ids)
        self.assertFalse(fenrir.supports_diff_update)
        self.assertTrue(fenrir.supports_build_only)
        self.assertFalse(fenrir.supports_list_only)
        self.assertIn("rendered chapter grid", fenrir.update_note or "")
        self.assertIsNone(source_capabilities("unknown"))

    def test_unknown_source_is_rejected(self) -> None:
        with self.assertRaises(UnsupportedCapability):
            create_adapter("other")

    def test_service_package_has_no_rich_imports(self) -> None:
        service_root = Path(__file__).parents[2] / "service"
        offenders = []
        for path in service_root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "import rich" in text or "from rich" in text:
                offenders.append(path)

        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
