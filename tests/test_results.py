"""Tests for the shared typed run-result model and summary renderers."""

import json
import unittest

import fenrirealm.scraper as fenrir_scraper
import royalroad.scraper as royalroad_scraper
import scraper as novelight_scraper
from results import ChapterResult, DownloadStatus, RunReport, render_status


def make_result(
    *,
    chapter_id="1001",
    ordinal=1,
    volume=1,
    chapter_number="1",
    title="Chapter 1",
    status=DownloadStatus.SAVED,
    path=None,
    error=None,
):
    return ChapterResult(
        chapter_id=chapter_id,
        ordinal=ordinal,
        volume=volume,
        chapter_number=chapter_number,
        title=title,
        status=status,
        path=path,
        error=error,
    )


class TestDownloadStatus(unittest.TestCase):
    def test_values_are_plain_lowercase_strings(self):
        self.assertEqual(
            [status.value for status in DownloadStatus],
            ["cached", "saved", "empty", "error", "gap", "skipped", "removed"],
        )

    def test_status_is_a_string_subclass(self):
        self.assertIsInstance(DownloadStatus.SAVED, str)


class TestStatusRenderer(unittest.TestCase):
    def test_status_markup_matches_the_existing_summary_colors(self):
        expected = {
            DownloadStatus.CACHED: "[dim]Cached[/dim]",
            DownloadStatus.SAVED: "[green]Saved[/green]",
            DownloadStatus.EMPTY: "[yellow]Empty[/yellow]",
            DownloadStatus.ERROR: "[red]Error[/red]",
            DownloadStatus.GAP: "[yellow]Gap[/yellow]",
            DownloadStatus.SKIPPED: "[dim]Skipped[/dim]",
            DownloadStatus.REMOVED: "[red]Removed[/red]",
        }

        for status, markup in expected.items():
            with self.subTest(status=status):
                self.assertEqual(render_status(status), markup)


class TestSerialization(unittest.TestCase):
    def test_chapter_result_serializes_plain_status(self):
        result = make_result()

        self.assertEqual(
            result.to_dict(),
            {
                "chapter_id": "1001",
                "ordinal": 1,
                "volume": 1,
                "chapter_number": "1",
                "title": "Chapter 1",
                "status": "saved",
                "path": None,
                "error": None,
            },
        )
        self.assertNotIn("[", json.dumps(result.to_dict()))

    def test_run_report_serializes_chapters_and_counts(self):
        saved = make_result()
        failed = make_result(
            chapter_id="1002",
            ordinal=2,
            chapter_number="2",
            title="Chapter 2",
            status=DownloadStatus.ERROR,
            error="malformed chapter",
        )
        cached = make_result(
            chapter_id="1003",
            ordinal=3,
            chapter_number="3",
            title="Chapter 3",
            status=DownloadStatus.CACHED,
        )
        report = RunReport(source="novelight", chapters=[saved, failed, cached])

        self.assertEqual(report.chapters, [saved, failed, cached])
        self.assertEqual(report.count(DownloadStatus.SAVED), 1)
        self.assertEqual(report.count(DownloadStatus.ERROR), 1)
        self.assertEqual(report.count(DownloadStatus.GAP), 0)

        payload = report.to_dict()
        self.assertEqual(payload["source"], "novelight")
        self.assertEqual(
            [chapter["status"] for chapter in payload["chapters"]],
            ["saved", "error", "cached"],
        )
        self.assertEqual(json.loads(json.dumps(payload))["source"], "novelight")


class TestSummaryTables(unittest.TestCase):
    def test_columns_are_unchanged(self):
        chapter = make_result()
        cases = (
            (
                novelight_scraper._build_chapter_table([chapter]),
                ["#", "Vol", "Ch", "Title", "Status"],
            ),
            (
                fenrir_scraper._build_summary_table([chapter]),
                ["#", "Ch", "Title", "Status"],
            ),
            (
                royalroad_scraper._build_summary_table([chapter]),
                ["#", "Chapter", "Status"],
            ),
        )

        for table, headers in cases:
            with self.subTest(title=table.title):
                self.assertEqual(
                    [column.header for column in table.columns], headers
                )
