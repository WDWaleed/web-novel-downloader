"""Tests for the versioned JSON run report."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cli import parse_arguments, scrape_novel
from report import (
    REPORT_KEYS,
    REPORT_SCHEMA_VERSION,
    build_report,
    resolve_mode,
    status_counts,
    write_from_args,
    write_report,
)
from results import ChapterResult, DownloadStatus, RunReport


def _chapter(
    status: DownloadStatus = DownloadStatus.SAVED,
    chapter_id: str | None = "ch-1",
    ordinal: int = 1,
    volume: int = 1,
    title: str = "Chapter One",
    path: str | None = "chapters/chapter_0001.html",
    error: str | None = None,
) -> ChapterResult:
    return ChapterResult(
        chapter_id=chapter_id,
        ordinal=ordinal,
        volume=volume,
        title=title,
        status=status,
        path=path,
        error=error,
    )


class ReportDocumentTests(unittest.TestCase):
    def test_schema_and_plain_values(self) -> None:
        document = build_report(
            source="novelight",
            url="https://novelight.net/book/example",
            mode="download",
            started_at="2027-01-21T12:00:00+00:00",
            finished_at="2027-01-21T12:01:00+00:00",
            chapters=[
                _chapter(),
                _chapter(
                    status=DownloadStatus.ERROR,
                    chapter_id="ch-2",
                    ordinal=2,
                    title="Chapter Two",
                    path=None,
                    error="HTTP 500",
                ),
            ],
            epub_path="output/example/example.epub",
        )

        self.assertEqual(document["schema_version"], REPORT_SCHEMA_VERSION)
        self.assertEqual(document["source"], "novelight")
        self.assertEqual(document["mode"], "download")
        self.assertEqual(document["epub_path"], "output/example/example.epub")
        self.assertEqual(document["counts"]["saved"], 1)
        self.assertEqual(document["counts"]["error"], 1)
        self.assertEqual(document["counts"]["cached"], 0)
        self.assertEqual(document["chapters"][0]["status"], "saved")
        self.assertIsNone(document["chapters"][0]["error"])
        self.assertEqual(document["chapters"][1]["status"], "error")
        self.assertEqual(document["chapters"][1]["error"], "HTTP 500")
        self.assertTrue(set(REPORT_KEYS).issubset(document))

        serialized = json.dumps(document).casefold()
        self.assertNotIn("[green]", serialized)
        self.assertNotIn("[red]", serialized)
        self.assertNotIn("cookie", serialized)
        self.assertNotIn("response_body", serialized)

    def test_all_statuses_are_counted(self) -> None:
        chapters = [
            _chapter(status=status) for status in DownloadStatus
        ]
        counts = status_counts(chapters)
        self.assertEqual(set(counts), {status.value for status in DownloadStatus})
        self.assertTrue(all(value == 1 for value in counts.values()))

    def test_error_field_is_structured(self) -> None:
        document = build_report(
            source="royalroad",
            started_at="2027-01-21T12:00:00+00:00",
            error=RuntimeError("adapter failed"),
        )
        self.assertEqual(
            document["error"],
            {"type": "RuntimeError", "message": "adapter failed"},
        )

    def test_updates_are_included_when_present(self) -> None:
        document = build_report(
            source="novelight",
            started_at="2027-01-21T12:00:00+00:00",
            updates={"up_to_date": True, "new": [], "removed": []},
        )
        self.assertEqual(document["updates"]["up_to_date"], True)


class ReportWriterTests(unittest.TestCase):
    def test_write_creates_parents_and_leaves_no_temp_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nested", "run.json")
            write_report(
                path,
                {"schema_version": REPORT_SCHEMA_VERSION, "source": "novelight"},
            )
            with open(path, encoding="utf-8") as handle:
                loaded = json.load(handle)
            self.assertEqual(loaded["source"], "novelight")
            leftovers = [
                name
                for name in os.listdir(os.path.dirname(path))
                if name.endswith(".tmp")
            ]
            self.assertEqual(leftovers, [])

    def test_write_from_args_uses_shared_run_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "run.json")
            run_report = RunReport(source="fenrirealm")
            run_report.chapters.append(_chapter())
            args = SimpleNamespace(
                source="fenrirealm",
                url="https://fenrirealm.com/series/absolute-regression",
                report=path,
                report_url="https://fenrirealm.com/series/absolute-regression",
                run_report=run_report,
                epub_path=None,
                update_diff=None,
            )

            result = write_from_args(
                args, started_at="2027-01-21T12:00:00+00:00"
            )

            self.assertEqual(result, path)
            with open(path, encoding="utf-8") as handle:
                loaded = json.load(handle)
            self.assertEqual(loaded["source"], "fenrirealm")
            self.assertEqual(loaded["chapters"][0]["status"], "saved")


class ReportModeTests(unittest.TestCase):
    def test_mode_labels(self) -> None:
        cases = [
            ({"reset_profile": True}, "reset_profile"),
            ({"open_login": True}, "open_login"),
            ({"fetch_info": True}, "info"),
            ({"check_updates": True}, "check_updates"),
            ({"new_only": True}, "new_only"),
            ({"build_only": True}, "build_only"),
            ({"list_only": True}, "list_only"),
            ({}, "download"),
        ]
        for values, expected in cases:
            self.assertEqual(resolve_mode(SimpleNamespace(**values)), expected)


class CliReportTests(unittest.TestCase):
    def test_report_flag_parses(self) -> None:
        args = parse_arguments(
            ["--report", "reports/run.json", "https://novelight.net/book/example"]
        )
        self.assertEqual(args.report, "reports/run.json")

    def test_interrupted_run_writes_completed_chapters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "run.json")
            args = parse_arguments(
                ["--report", path, "https://novelight.net/book/example"]
            )

            def fake_dispatch(namespace) -> None:
                namespace.run_report.chapters.append(_chapter())
                raise KeyboardInterrupt

            with patch("cli._dispatch", side_effect=fake_dispatch):
                with self.assertRaises(KeyboardInterrupt):
                    scrape_novel(args)

            with open(path, encoding="utf-8") as handle:
                document = json.load(handle)
            self.assertEqual(document["schema_version"], REPORT_SCHEMA_VERSION)
            self.assertEqual(document["source"], "novelight")
            self.assertEqual(document["mode"], "download")
            self.assertEqual(document["error"]["type"], "KeyboardInterrupt")
            self.assertEqual(document["chapters"][0]["status"], "saved")
            self.assertEqual(document["counts"]["saved"], 1)
            self.assertTrue(document["finished_at"])

    def test_failed_run_writes_a_valid_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "run.json")
            args = parse_arguments(
                ["--report", path, "https://royalroad.com/fiction/1/example"]
            )

            with patch(
                "cli._dispatch", side_effect=RuntimeError("adapter failed")
            ):
                with self.assertRaises(RuntimeError):
                    scrape_novel(args)

            with open(path, encoding="utf-8") as handle:
                document = json.load(handle)
            self.assertEqual(document["source"], "royalroad")
            self.assertEqual(document["error"]["message"], "adapter failed")
            self.assertEqual(document["chapters"], [])


if __name__ == "__main__":
    unittest.main()
