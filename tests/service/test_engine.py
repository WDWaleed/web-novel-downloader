"""Offline tests for the cancellable service engine."""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from service.wndownloader_service.core.engine import Engine, JobResult
from service.wndownloader_service.core.errors import (
    ChallengeRequired,
    ChapterGap,
    ConflictError,
    EndOfSeries,
    SourceError,
    UnsupportedCapability,
    ValidationError,
)
from service.wndownloader_service.core.events import JobEvent
from service.wndownloader_service.core.protocol import SourceAdapter
from service.wndownloader_service.core.types import (
    ChapterContent,
    ChapterRef,
    NovelMetadata,
    SourceCapabilities,
    SourceName,
)
from service.wndownloader_service.sources import FenrirAdapter

NOVEL_URL = "https://novelight.net/book/fake-novel"
FENRIR_URL = "https://fenrirealm.com/series/absolute-regression"
FENRIR_FIXTURE_DIR = Path(__file__).parents[1] / "fixtures" / "fenrirealm"

INDEXED_CAPABILITIES = SourceCapabilities(
    has_index=True,
    has_stable_ids=True,
    supports_diff_update=True,
    supports_build_only=True,
    supports_list_only=True,
)
SEQUENTIAL_CAPABILITIES = SourceCapabilities(
    has_index=False,
    has_stable_ids=False,
    supports_diff_update=False,
    supports_build_only=True,
    supports_list_only=False,
    update_note="No remote index.",
)


def make_ref(
    ordinal: int,
    *,
    volume: int = 0,
    title: str | None = None,
    locked: bool = False,
) -> ChapterRef:
    return ChapterRef(
        source_chapter_id=str(ordinal),
        ordinal=ordinal,
        volume=volume,
        chapter_number=str(ordinal),
        title=title or f"Chapter {ordinal}",
        source_url=f"{NOVEL_URL}/chapter/{ordinal}",
        is_locked=locked,
    )


def fake_metadata(
    *,
    source: SourceName = "novelight",
    title: str = "Fake Novel",
    slug: str = "fake-novel",
    source_url: str = NOVEL_URL,
) -> NovelMetadata:
    return NovelMetadata(
        source=source,
        source_novel_id="1",
        source_url=source_url,
        title=title,
        author="Fake Author",
        description="Offline fixture",
        cover_url=None,
        language="en",
        slug=slug,
    )


class FakeAdapter:
    """In-memory source adapter with injectable per-chapter failures."""

    name: SourceName = "novelight"
    capabilities = INDEXED_CAPABILITIES

    def __init__(
        self,
        chapters: int = 3,
        *,
        refs: list[ChapterRef] | None = None,
        capabilities: SourceCapabilities | None = None,
        source: SourceName = "novelight",
        metadata: NovelMetadata | None = None,
        fail_ids: set[str] | None = None,
        gap_ids: set[str] | None = None,
        end_ids: set[str] | None = None,
        empty_ids: set[str] | None = None,
        metadata_error: Exception | None = None,
        on_fetch: Any = None,
    ) -> None:
        self.refs = refs or [make_ref(number) for number in range(1, chapters + 1)]
        self.capabilities = capabilities or INDEXED_CAPABILITIES
        self.name = source
        self.metadata = metadata or fake_metadata(
            source=source,
            source_url=(
                FENRIR_URL if source == "fenrirealm" else NOVEL_URL
            ),
            slug=(
                "absolute-regression"
                if source == "fenrirealm"
                else "fake-novel"
            ),
        )
        self.fail_ids = set(fail_ids or ())
        self.gap_ids = set(gap_ids or ())
        self.end_ids = set(end_ids or ())
        self.empty_ids = set(empty_ids or ())
        self.metadata_error = metadata_error
        self.on_fetch = on_fetch
        self.fetched: list[str] = []
        self.closed = False
        self.metadata_calls = 0
        self.index_calls = 0

    def fetch_metadata(self, url: str) -> NovelMetadata:
        self.metadata_calls += 1
        if self.metadata_error is not None:
            raise self.metadata_error
        return self.metadata

    def fetch_index(
        self, url: str, metadata: NovelMetadata
    ) -> list[ChapterRef]:
        self.index_calls += 1
        if not self.capabilities.has_index:
            raise UnsupportedCapability("no index")
        return list(self.refs)

    def plan_chapters(
        self,
        metadata: NovelMetadata,
        *,
        start: int = 1,
        max_chapters: int | None = None,
        volumes: set[int] | None = None,
        include_locked: bool = False,
    ) -> list[ChapterRef]:
        selected = [
            ref
            for ref in self.refs
            if (volumes is None or ref.volume in volumes)
            and (include_locked or not ref.is_locked)
        ]
        selected = selected[max(0, start - 1) :]
        if max_chapters is not None and max_chapters > 0:
            selected = selected[:max_chapters]
        return selected

    def fetch_chapter(self, ref: ChapterRef) -> ChapterContent:
        chapter_id = ref.source_chapter_id
        self.fetched.append(chapter_id)
        if self.on_fetch is not None:
            self.on_fetch(ref)
        if chapter_id in self.end_ids:
            raise EndOfSeries("end marker")
        if chapter_id in self.gap_ids:
            raise ChapterGap(ref.chapter_number, url=ref.source_url)
        if chapter_id in self.fail_ids:
            raise SourceError(
                "chapter failed", details={"chapter_id": chapter_id}
            )
        html = (
            ""
            if chapter_id in self.empty_ids
            else f"<p>Body {ref.ordinal}</p>"
        )
        return ChapterContent(
            chapter_id=chapter_id,
            title=ref.title,
            html=html,
            next_url=None,
            content_hash=f"hash-{chapter_id}",
        )

    def parse_raw(self, raw: bytes, ref: ChapterRef) -> ChapterContent:
        return ChapterContent(
            chapter_id=ref.source_chapter_id,
            title=ref.title,
            html=raw.decode("utf-8"),
            next_url=None,
            content_hash=f"raw-{ref.source_chapter_id}",
        )

    def close(self) -> None:
        self.closed = True


class FakeEpubBuilder:
    """Record builder arguments and write a placeholder EPUB file."""

    def __init__(self, *, write: bool = True) -> None:
        self.calls: list[dict[str, Any]] = []
        self.write = write

    def __call__(self, **kwargs: Any) -> str:
        self.calls.append(kwargs)
        path = Path(str(kwargs["output_dir"])) / str(kwargs["epub_filename"])
        if self.write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("epub", encoding="utf-8")
        return str(path)


class EngineTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.library = Path(self.temp_dir) / "library"
        self.novel_dir = self.library / "fake-novel"
        self.chapters_dir = self.novel_dir / "chapters"

    def engine(
        self,
        adapter: SourceAdapter,
        builder: FakeEpubBuilder | None = None,
        *,
        job_id: str = "job-1",
        **kwargs: Any,
    ) -> Engine:
        return Engine(
            library_root=self.library,
            job_id=job_id,
            adapter_factory=lambda source: adapter,
            epub_builder=builder or FakeEpubBuilder(),
            css_file="",
            delay=0,
            sleep=lambda seconds: None,
            **kwargs,
        )

    def seed(self, chapters: int = 2) -> tuple[JobResult, FakeEpubBuilder]:
        builder = FakeEpubBuilder()
        result = self.engine(FakeAdapter(chapters), builder).download_selection(
            NOVEL_URL
        )
        return result, builder

    def manifest(self) -> dict[str, Any]:
        return json.loads(
            (self.novel_dir / "manifest.json").read_text(encoding="utf-8")
        )


class DownloadSelectionTests(EngineTestBase):
    def test_download_saves_in_plan_order_and_emits_ordered_events(self) -> None:
        adapter = FakeAdapter(5)
        builder = FakeEpubBuilder()
        events: list[JobEvent] = []

        result = self.engine(
            adapter, builder, progress=events.append
        ).download_selection(NOVEL_URL, start=2, max_chapters=3)

        self.assertEqual(adapter.fetched, ["2", "3", "4"])
        self.assertEqual(result.status, "complete")
        self.assertEqual((result.saved, result.cached, result.failed), (3, 0, 0))
        self.assertEqual(
            sorted(path.name for path in self.chapters_dir.glob("*.html")),
            ["chapter_0002.html", "chapter_0003.html", "chapter_0004.html"],
        )
        saved = [event for event in events if event.event == "chapter_saved"]
        self.assertEqual(
            [event.data["chapter_id"] for event in saved], ["2", "3", "4"]
        )
        self.assertEqual(
            [event.sequence for event in events],
            list(range(1, len(events) + 1)),
        )
        self.assertEqual(
            [event.data["completed"] for event in events if event.event == "job_progress"],
            [1, 2, 3],
        )
        self.assertEqual(events[-1].event, "job_completed")
        self.assertEqual(events[-1].data["saved"], 3)
        self.assertEqual(len(builder.calls), 1)
        self.assertEqual(
            [Path(path).name for path in builder.calls[0]["chapter_files"]],
            ["chapter_0002.html", "chapter_0003.html", "chapter_0004.html"],
        )
        self.assertEqual(result.epub_path, str(self.novel_dir / "fake-novel.epub"))
        self.assertTrue(adapter.closed)

    def test_manifest_records_stable_ids_and_metadata(self) -> None:
        self.engine(FakeAdapter(2)).download_selection(NOVEL_URL)

        payload = self.manifest()

        self.assertEqual(payload["source"], "novelight")
        self.assertEqual(payload["source_novel_id"], "1")
        self.assertEqual(payload["title"], "Fake Novel")
        self.assertEqual(
            [record["chapter_id"] for record in payload["chapters"]],
            ["1", "2"],
        )

    def test_resume_skips_valid_files_and_force_redownloads(self) -> None:
        _, builder = self.seed(3)
        resumed = FakeAdapter(3)
        events: list[JobEvent] = []

        result = self.engine(
            resumed, builder, progress=events.append
        ).download_selection(NOVEL_URL)

        self.assertEqual(resumed.fetched, [])
        self.assertEqual((result.saved, result.cached), (0, 3))
        self.assertEqual(
            [event.event for event in events].count("chapter_skipped"), 3
        )
        self.assertEqual(len(builder.calls), 2)

        forced = FakeAdapter(3)
        forced_result = self.engine(forced, builder).download_selection(
            NOVEL_URL, force=True
        )

        self.assertEqual(forced.fetched, ["1", "2", "3"])
        self.assertEqual(forced_result.saved, 3)

    def test_chapter_failure_continues_and_marks_partial(self) -> None:
        adapter = FakeAdapter(3, fail_ids={"2"})
        builder = FakeEpubBuilder()
        events: list[JobEvent] = []

        result = self.engine(
            adapter, builder, progress=events.append
        ).download_selection(NOVEL_URL)

        self.assertEqual(adapter.fetched, ["1", "2", "3"])
        self.assertEqual(
            [outcome.status for outcome in result.outcomes],
            ["saved", "failed", "saved"],
        )
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.failed, 1)
        failed = [event for event in events if event.event == "chapter_failed"]
        self.assertEqual(failed[0].data["error"]["code"], "source_error")
        self.assertEqual(
            [Path(path).name for path in builder.calls[0]["chapter_files"]],
            ["chapter_0001.html", "chapter_0003.html"],
        )

    def test_empty_chapter_is_a_parse_failure(self) -> None:
        adapter = FakeAdapter(3, empty_ids={"2"})
        events: list[JobEvent] = []

        result = self.engine(adapter, progress=events.append).download_selection(
            NOVEL_URL
        )

        self.assertEqual(
            [outcome.status for outcome in result.outcomes],
            ["saved", "failed", "saved"],
        )
        failed = [event for event in events if event.event == "chapter_failed"]
        self.assertEqual(failed[0].data["error"]["code"], "parse_error")

    def test_cancel_stops_at_the_next_chapter_boundary(self) -> None:
        adapter = FakeAdapter(5)
        cancelled = {"flag": False}
        events: list[JobEvent] = []

        def record(event: JobEvent) -> None:
            events.append(event)
            if event.event == "chapter_saved":
                cancelled["flag"] = True

        started = time.perf_counter()
        result = self.engine(
            adapter,
            progress=record,
            cancel=lambda: cancelled["flag"],
        ).download_selection(NOVEL_URL)
        elapsed = time.perf_counter() - started

        self.assertLess(elapsed, 2.0)
        self.assertEqual(adapter.fetched, ["1"])
        self.assertEqual(result.status, "cancelled")
        self.assertIsNone(result.epub_path)
        self.assertEqual(events[-1].event, "job_cancelled")
        self.assertTrue(adapter.closed)

    def test_volume_titles_nest_chapter_files(self) -> None:
        refs = [
            make_ref(1, volume=1, title="Vol. 1 Ch. 1 - One"),
            make_ref(2, volume=2, title="Vol. 2 Ch. 2 - Two"),
        ]

        result = self.engine(FakeAdapter(refs=refs)).download_selection(NOVEL_URL)

        self.assertEqual(result.saved, 2)
        self.assertTrue(
            (self.chapters_dir / "vol_01" / "chapter_0001.html").is_file()
        )
        self.assertTrue(
            (self.chapters_dir / "vol_02" / "chapter_0002.html").is_file()
        )
        self.assertEqual(
            [record["volume"] for record in self.manifest()["chapters"]],
            [1, 2],
        )

    def test_metadata_failure_emits_job_failed_and_closes_adapter(self) -> None:
        adapter = FakeAdapter(1, metadata_error=SourceError("metadata boom"))
        events: list[JobEvent] = []

        with self.assertRaises(SourceError):
            self.engine(adapter, progress=events.append).download_selection(
                NOVEL_URL
            )

        self.assertTrue(adapter.closed)
        self.assertEqual(events[-1].event, "job_failed")
        self.assertEqual(events[-1].data["error"]["code"], "source_error")

    def test_build_false_skips_the_epub(self) -> None:
        builder = FakeEpubBuilder()

        result = self.engine(FakeAdapter(2), builder).download_selection(
            NOVEL_URL, build=False
        )

        self.assertEqual(builder.calls, [])
        self.assertIsNone(result.epub_path)


class SequentialStopTests(EngineTestBase):
    def _sequential(
        self, *, gap_ids: set[str] | None = None, end_ids: set[str] | None = None
    ) -> tuple[JobResult, FakeAdapter]:
        adapter = FakeAdapter(
            6,
            capabilities=SEQUENTIAL_CAPABILITIES,
            source="fenrirealm",
            gap_ids=gap_ids,
            end_ids=end_ids,
        )
        result = self.engine(adapter).download_selection(FENRIR_URL)
        return result, adapter

    def test_max_gap_stops_a_sequential_run(self) -> None:
        result, adapter = self._sequential(gap_ids={"2", "3", "4"})

        self.assertEqual(adapter.fetched, ["1", "2", "3", "4"])
        self.assertEqual(result.reason, "max_gap")
        self.assertEqual(result.status, "partial")
        self.assertEqual(result.saved, 1)
        self.assertEqual(result.failed, 3)

    def test_explicit_end_marker_stops_cleanly(self) -> None:
        result, adapter = self._sequential(end_ids={"3"})

        self.assertEqual(adapter.fetched, ["1", "2", "3"])
        self.assertEqual(result.reason, "end_of_series")
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.saved, 2)

    def test_indexed_source_does_not_stop_on_chapter_gaps(self) -> None:
        # Indexed sources report failures one chapter at a time; the MAX_GAP
        # tolerance is only for sequential sources without an index.
        adapter = FakeAdapter(5, gap_ids={"2", "3", "4"})

        result = self.engine(adapter).download_selection(NOVEL_URL)

        self.assertEqual(adapter.fetched, ["1", "2", "3", "4", "5"])
        self.assertEqual(result.saved, 2)
        self.assertEqual(result.failed, 3)


class FenrirAdapterEngineTests(EngineTestBase):
    """Engine behavior driven by the real rendered-grid Fenrir adapter."""

    RENDERED_GRID = """
    <html><body>
      <h1>Absolute Regression</h1>
      <div class="grid-chapter">
        <a class="btn-chapter" href="/series/absolute-regression/1">
          <div><span>Ch. 1</span></div>
        </a>
        <a class="btn-chapter" href="/series/absolute-regression/2">
          <div><span>Ch. 2</span></div>
        </a>
        <a class="btn-chapter" href="/series/absolute-regression/3">
          <div><span>Ch. 3</span></div>
        </a>
        <a class="btn-chapter" href="/series/absolute-regression/4">
          <div><span>Ch. 4</span></div>
        </a>
        <a class="btn-chapter" href="/series/absolute-regression/6">
          <div><span>Ch. 6</span></div>
        </a>
      </div>
    </body></html>
    """
    GAP_HTML = "<html><body><h1>404 - Page Not Found</h1></body></html>"

    def _chapter_html(self, number: str) -> str:
        return (
            '<html><body><div class="chapter-view">'
            '<div class="text-center">'
            f"<h2>Absolute Regression - Chapter {number}: Test</h2></div>"
            f'<div class="reader-area"><p>Body {number}</p></div>'
            "</div></body></html>"
        )

    def test_indexed_grid_keeps_downloading_past_consecutive_gaps(self) -> None:
        adapter = FenrirAdapter()
        fetched: list[str] = []

        def fake_chapter(url: str) -> str:
            number = url.rsplit("/", 1)[-1]
            fetched.append(number)
            if number in {"2", "3", "4"}:
                return self.GAP_HTML
            return self._chapter_html(number)

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=self.RENDERED_GRID,
        ), patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_chapter_html",
            side_effect=fake_chapter,
        ):
            result = self.engine(adapter).download_selection(FENRIR_URL)

        self.assertEqual(fetched, ["1", "2", "3", "4", "6"])
        self.assertEqual((result.saved, result.failed), (2, 3))
        self.assertEqual(result.status, "partial")
        self.assertIsNone(result.reason)
        self.assertTrue(adapter.capabilities.has_index)
        self.assertFalse(adapter.capabilities.supports_diff_update)
        novel_dir = self.library / "absolute-regression"
        manifest = json.loads(
            (novel_dir / "manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            [record["chapter_id"] for record in manifest["chapters"]],
            ["1", "6"],
        )
        self.assertTrue(
            (novel_dir / "chapters" / "chapter_0001.html").is_file()
        )
        self.assertTrue(
            (novel_dir / "chapters" / "chapter_0005.html").is_file()
        )

    def test_loaded_empty_grid_index_completes_without_downloading(self) -> None:
        adapter = FenrirAdapter()
        html = (
            FENRIR_FIXTURE_DIR / "series_loaded_empty.html"
        ).read_text(encoding="utf-8")
        fetched: list[str] = []

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ), patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_chapter_html",
            side_effect=fetched.append,
        ):
            result = self.engine(adapter).download_selection(FENRIR_URL)

        self.assertEqual(fetched, [])
        self.assertEqual(result.outcomes, ())
        self.assertEqual((result.saved, result.failed), (0, 0))
        self.assertEqual(result.status, "complete")
        self.assertIsNone(result.epub_path)
        self.assertTrue(adapter.capabilities.has_index)

    def test_loading_fallback_uses_sequential_plan_and_stops_at_max_gap(self) -> None:
        adapter = FenrirAdapter(probe_window=6)
        html = (
            FENRIR_FIXTURE_DIR / "series_loading_skeleton.html"
        ).read_text(encoding="utf-8")
        fetched: list[str] = []

        def fake_chapter(url: str) -> str:
            number = url.rsplit("/", 1)[-1]
            fetched.append(number)
            if number in {"2", "3", "4"}:
                return self.GAP_HTML
            return self._chapter_html(number)

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ), patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_chapter_html",
            side_effect=fake_chapter,
        ):
            result = self.engine(adapter).download_selection(FENRIR_URL)

        self.assertEqual(fetched, ["1", "2", "3", "4"])
        self.assertEqual((result.saved, result.failed), (1, 3))
        self.assertEqual(result.reason, "max_gap")
        self.assertEqual(result.status, "partial")
        self.assertFalse(adapter.capabilities.has_index)

    def test_rendered_grid_adapter_rejects_check_and_update_modes(self) -> None:
        adapter = FenrirAdapter()
        engine = self.engine(adapter)

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=self.RENDERED_GRID,
        ) as fetch, patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_chapter_html"
        ) as fetch_chapter:
            with self.assertRaises(UnsupportedCapability):
                engine.check_updates(FENRIR_URL)
            with self.assertRaises(UnsupportedCapability):
                engine.update_new(FENRIR_URL)

        fetch.assert_not_called()
        fetch_chapter.assert_not_called()


class UpdateTests(EngineTestBase):
    def test_check_updates_reports_new_without_downloading_or_writing(self) -> None:
        self.seed(2)
        adapter = FakeAdapter(3)
        events: list[JobEvent] = []

        result = self.engine(
            adapter, progress=events.append
        ).check_updates(NOVEL_URL)

        self.assertEqual(adapter.fetched, [])
        self.assertEqual(result.status, "complete")
        assert result.diff is not None
        self.assertEqual(
            [chapter.chapter_id for chapter in result.diff.new], ["3"]
        )
        self.assertEqual(len(self.manifest()["chapters"]), 2)
        self.assertEqual(events[-1].event, "job_completed")
        self.assertEqual(
            events[-1].data["diff"]["new"][0]["chapter_id"], "3"
        )
        self.assertTrue(adapter.closed)

    def test_check_updates_reports_up_to_date(self) -> None:
        self.seed(2)

        result = self.engine(FakeAdapter(2)).check_updates(NOVEL_URL)

        self.assertEqual(result.status, "up_to_date")
        assert result.diff is not None
        self.assertTrue(result.diff.up_to_date)

    def test_update_modes_reject_sources_without_diff_support(self) -> None:
        adapter = FakeAdapter(
            2,
            capabilities=SEQUENTIAL_CAPABILITIES,
            source="fenrirealm",
        )
        events: list[JobEvent] = []
        engine = self.engine(adapter, progress=events.append)

        with self.assertRaises(UnsupportedCapability):
            engine.check_updates(FENRIR_URL)
        with self.assertRaises(UnsupportedCapability):
            engine.update_new(FENRIR_URL)

        self.assertEqual(adapter.metadata_calls, 0)
        self.assertEqual(adapter.fetched, [])
        self.assertEqual(
            [event.event for event in events].count("job_failed"), 2
        )

    def test_update_new_downloads_only_missing_and_rebuilds_all(self) -> None:
        first, builder = self.seed(2)
        adapter = FakeAdapter(3)

        result = self.engine(adapter, builder).update_new(NOVEL_URL)

        self.assertEqual(adapter.fetched, ["3"])
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.saved, 1)
        self.assertEqual(len(builder.calls), 2)
        self.assertEqual(
            [Path(path).name for path in builder.calls[-1]["chapter_files"]],
            [
                "chapter_0001.html",
                "chapter_0002.html",
                "chapter_0003.html",
            ],
        )
        self.assertEqual(result.epub_path, first.epub_path)
        self.assertEqual(len(self.manifest()["chapters"]), 3)

    def test_update_new_with_no_changes_keeps_the_epub(self) -> None:
        _, builder = self.seed(2)
        adapter = FakeAdapter(2)
        events: list[JobEvent] = []

        result = self.engine(
            adapter, builder, progress=events.append
        ).update_new(NOVEL_URL)

        self.assertEqual(result.status, "up_to_date")
        self.assertEqual(adapter.fetched, [])
        self.assertEqual(len(builder.calls), 1)
        self.assertIsNone(result.epub_path)
        self.assertEqual(events[-1].data["status"], "up_to_date")

    def test_failed_update_retains_the_previous_epub(self) -> None:
        first, builder = self.seed(2)
        adapter = FakeAdapter(3, fail_ids={"3"})

        result = self.engine(adapter, builder).update_new(NOVEL_URL)

        self.assertEqual(result.status, "partial")
        self.assertIsNone(result.epub_path)
        self.assertEqual(result.retained_epub, first.epub_path)
        self.assertEqual(len(builder.calls), 1)
        self.assertEqual(len(self.manifest()["chapters"]), 2)

    def test_failed_update_retains_nothing_when_no_epub_exists(self) -> None:
        self.seed(2)
        (self.novel_dir / "fake-novel.epub").unlink()
        adapter = FakeAdapter(3, fail_ids={"3"})

        result = self.engine(adapter).update_new(NOVEL_URL)

        self.assertEqual(result.status, "partial")
        self.assertIsNone(result.retained_epub)

    def test_update_new_rebuilds_when_only_removed_chapters_change(self) -> None:
        _, builder = self.seed(3)
        adapter = FakeAdapter(refs=[make_ref(1), make_ref(3)])

        result = self.engine(adapter, builder).update_new(NOVEL_URL)

        self.assertEqual(adapter.fetched, [])
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(builder.calls), 2)
        self.assertEqual(
            [Path(path).name for path in builder.calls[-1]["chapter_files"]],
            [
                "chapter_0001.html",
                "chapter_0002.html",
                "chapter_0003.html",
            ],
        )


class RebuildTests(EngineTestBase):
    def test_rebuild_compiles_local_files_without_a_source(self) -> None:
        first, builder = self.seed(2)
        calls: list[str] = []

        def factory(source: str) -> FakeAdapter:
            calls.append(source)
            raise AssertionError("rebuild must not create a source adapter")

        engine = Engine(
            library_root=self.library,
            job_id="job-2",
            adapter_factory=factory,
            epub_builder=builder,
            css_file="",
            delay=0,
            sleep=lambda seconds: None,
        )

        result = engine.rebuild(first.metadata)

        self.assertEqual(calls, [])
        self.assertEqual(result.status, "complete")
        self.assertEqual(len(builder.calls), 2)
        self.assertEqual(
            [Path(path).name for path in builder.calls[-1]["chapter_files"]],
            ["chapter_0001.html", "chapter_0002.html"],
        )
        self.assertEqual(result.epub_path, first.epub_path)

    def test_rebuild_uses_edited_metadata_cover_css_and_filename(self) -> None:
        first, builder = self.seed(2)
        cover_path = str(self.novel_dir / "cover-local.jpg")
        css_file = str(self.novel_dir / "styles" / "override.css")
        engine = Engine(
            library_root=self.library,
            job_id="job-2",
            adapter_factory=lambda source: FakeAdapter(2),
            epub_builder=builder,
            css_file=css_file,
            cover_path=cover_path,
            epub_filename="Custom Book.epub",
            delay=0,
            sleep=lambda seconds: None,
        )
        edited = replace(
            first.metadata,
            title="Edited Title",
            author="Edited Author",
        )

        result = engine.rebuild(edited)

        self.assertEqual(result.status, "complete")
        call = builder.calls[-1]
        self.assertEqual(call["epub_filename"], "Custom Book.epub")
        self.assertEqual(call["book_title"], "Edited Title")
        self.assertEqual(call["book_author"], "Edited Author")
        self.assertEqual(call["cover_image"], cover_path)
        self.assertEqual(call["css_file"], css_file)
        self.assertTrue(str(result.epub_path).endswith("Custom Book.epub"))

    def test_rebuild_without_saved_chapters_returns_no_chapters(self) -> None:
        events: list[JobEvent] = []
        builder = FakeEpubBuilder()
        engine = self.engine(
            FakeAdapter(1), builder, progress=events.append
        )

        result = engine.rebuild(fake_metadata())

        self.assertEqual(result.status, "no_chapters")
        self.assertEqual(result.reason, "no_chapters")
        self.assertIsNone(result.epub_path)
        self.assertEqual(builder.calls, [])
        self.assertEqual(events[-1].event, "job_completed")
        self.assertEqual(events[-1].data["status"], "no_chapters")

    def test_rebuild_uses_injected_file_provider_in_returned_order(self) -> None:
        first, builder = self.seed(3)
        chosen = [
            str(self.chapters_dir / "chapter_0003.html"),
            str(self.chapters_dir / "chapter_0001.html"),
        ]
        engine = Engine(
            library_root=self.library,
            job_id="job-provider",
            adapter_factory=lambda source: FakeAdapter(3),
            epub_builder=builder,
            css_file="",
            delay=0,
            sleep=lambda seconds: None,
            rebuild_files=lambda: chosen,
        )

        result = engine.rebuild(first.metadata)

        self.assertEqual(result.status, "complete")
        self.assertEqual(
            [Path(path).name for path in builder.calls[-1]["chapter_files"]],
            ["chapter_0003.html", "chapter_0001.html"],
        )


class RetryTests(EngineTestBase):
    def test_retry_chapters_fetches_only_requested_ids_and_rebuilds(self) -> None:
        builder = FakeEpubBuilder()
        first = self.engine(
            FakeAdapter(3, fail_ids={"2"}), builder
        ).download_selection(NOVEL_URL)
        self.assertEqual(first.status, "partial")
        self.assertEqual(first.failed, 1)

        retry_adapter = FakeAdapter(3)
        events: list[JobEvent] = []
        result = self.engine(
            retry_adapter,
            builder,
            job_id="job-retry",
            log_path=self.temp_dir + "\\logs\\service.log",
            progress=events.append,
        ).retry_chapters(first.metadata, ["2", "2"])

        self.assertEqual(retry_adapter.fetched, ["2"])
        self.assertEqual(result.mode, "retry_chapters")
        self.assertEqual(result.status, "complete")
        self.assertEqual(result.saved, 1)
        self.assertEqual(
            [Path(path).name for path in builder.calls[-1]["chapter_files"]],
            ["chapter_0001.html", "chapter_0002.html", "chapter_0003.html"],
        )
        self.assertEqual(events[-1].event, "job_completed")

    def test_retry_unknown_chapter_is_reported_as_failed_with_diagnostics(
        self,
    ) -> None:
        first, builder = self.seed(2)
        events: list[JobEvent] = []
        result = self.engine(
            FakeAdapter(2),
            builder,
            job_id="job-retry",
            log_path="C:\\logs\\service.log",
            progress=events.append,
        ).retry_chapters(first.metadata, ["99"])

        self.assertEqual(result.status, "partial")
        self.assertEqual(result.failed, 1)
        outcome = result.outcomes[0]
        self.assertEqual(outcome.chapter_id, "99")
        error = outcome.error
        assert error is not None
        self.assertEqual(error["code"], "not_found")
        diagnostics = error["details"]["diagnostics"]
        self.assertEqual(diagnostics["job_id"], "job-retry")
        self.assertEqual(diagnostics["code"], "not_found")
        self.assertEqual(diagnostics["log_path"], "C:\\logs\\service.log")

    def test_retry_rejects_empty_targets(self) -> None:
        first, builder = self.seed(1)
        with self.assertRaises(ValidationError):
            self.engine(FakeAdapter(1), builder).retry_chapters(
                first.metadata, []
            )

    def test_retry_challenge_stops_job_and_keeps_prior_failures_per_chapter(
        self,
    ) -> None:
        builder = FakeEpubBuilder()
        first = self.engine(
            FakeAdapter(3, fail_ids={"1", "2", "3"}), builder
        ).download_selection(NOVEL_URL)
        self.assertEqual(first.status, "partial")
        adapter = FakeAdapter(3, fail_ids={"1"})
        events: list[JobEvent] = []

        def challenge(ref: ChapterRef) -> None:
            if ref.source_chapter_id == "3":
                raise ChallengeRequired(
                    "Human check needed.",
                    details={"url": ref.source_url},
                )

        adapter.on_fetch = challenge
        with self.assertRaises(ChallengeRequired) as caught:
            self.engine(
                adapter,
                builder,
                job_id="job-challenge",
                log_path="C:\\logs\\service.log",
                progress=events.append,
            ).retry_chapters(first.metadata, ["1", "2", "3"])

        self.assertEqual(adapter.fetched, ["1", "2", "3"])
        self.assertEqual(caught.exception.details["chapter_id"], "3")
        failed = [event for event in events if event.event == "chapter_failed"]
        self.assertEqual(
            [event.data["error"]["code"] for event in failed],
            ["source_error", "challenge_required"],
        )
        self.assertEqual(events[-1].event, "job_failed")
        self.assertEqual(
            events[-1].data["error"]["details"]["diagnostics"]["job_id"],
            "job-challenge",
        )


class ConcurrencyTests(EngineTestBase):
    def test_source_jobs_are_serialized_process_wide(self) -> None:
        inner = self.engine(FakeAdapter(1))

        def nested(_ref: ChapterRef) -> None:
            with self.assertRaises(ConflictError):
                inner.check_updates(NOVEL_URL)

        adapter = FakeAdapter(1, on_fetch=nested)

        result = self.engine(adapter).download_selection(NOVEL_URL)

        self.assertEqual(result.saved, 1)
        self.assertEqual(result.status, "complete")


if __name__ == "__main__":
    unittest.main()
