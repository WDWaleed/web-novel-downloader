"""Stable, atomic JSON run reports.

Reports are opt-in via ``--report PATH``. ``cli.scrape_novel`` writes the
document in a ``finally`` block so an interrupted or failed run still records
the chapters it completed. The schema is versioned and contains only plain
status strings, paths, and error messages: no Rich markup, cookies, secrets, or
response bodies.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

from manifest import atomic_write_text, utc_now
from results import ChapterResult, DownloadStatus

REPORT_SCHEMA_VERSION = 1

REPORT_KEYS = (
    "schema_version",
    "source",
    "url",
    "mode",
    "started_at",
    "finished_at",
    "counts",
    "chapters",
    "epub_path",
)


def resolve_mode(args) -> str:
    """Return the stable mode label for the current invocation."""
    if getattr(args, "reset_profile", False):
        return "reset_profile"
    if getattr(args, "open_login", False):
        return "open_login"
    if getattr(args, "fetch_info", False):
        return "info"
    if getattr(args, "check_updates", False):
        return "check_updates"
    if getattr(args, "new_only", False):
        return "new_only"
    if getattr(args, "build_only", False):
        return "build_only"
    if getattr(args, "list_only", False):
        return "list_only"
    return "download"


def status_counts(chapters: Iterable[ChapterResult]) -> dict[str, int]:
    """Count results by status, including zeroes for every known status."""
    counts = {status.value: 0 for status in DownloadStatus}
    for chapter in chapters:
        counts[chapter.status.value] += 1
    return counts


def build_report(
    *,
    source: str,
    url: str = "",
    mode: str = "download",
    started_at: str,
    finished_at: str | None = None,
    chapters: Iterable[ChapterResult] = (),
    epub_path: str | None = None,
    updates: Mapping[str, Any] | None = None,
    error: BaseException | None = None,
) -> dict[str, Any]:
    """Build a schema-versioned report document."""
    chapter_list = list(chapters)
    document: dict[str, Any] = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "source": source,
        "url": url,
        "mode": mode,
        "started_at": started_at,
        "finished_at": finished_at or utc_now(),
        "counts": status_counts(chapter_list),
        "chapters": [chapter.to_dict() for chapter in chapter_list],
        "epub_path": epub_path,
    }
    if updates is not None:
        document["updates"] = dict(updates)
    if error is not None:
        document["error"] = {
            "type": type(error).__name__,
            "message": str(error),
        }
    return document


def build_from_args(
    args,
    *,
    started_at: str,
    finished_at: str | None = None,
    error: BaseException | None = None,
) -> dict[str, Any]:
    """Build a report from the namespace populated by the CLI and adapters."""
    run_report = getattr(args, "run_report", None)
    chapters = list(getattr(run_report, "chapters", []) or [])
    return build_report(
        source=str(getattr(args, "source", "") or ""),
        url=str(
            getattr(args, "report_url", None)
            or getattr(args, "url", None)
            or ""
        ),
        mode=resolve_mode(args),
        started_at=started_at,
        finished_at=finished_at,
        chapters=chapters,
        epub_path=getattr(args, "epub_path", None),
        updates=getattr(args, "update_diff", None),
        error=error,
    )


def write_report(path: str, document: Mapping[str, Any]) -> str:
    """Atomically write ``document`` as UTF-8 JSON and return the path."""
    payload = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(path, payload)
    return path


def write_from_args(
    args,
    *,
    started_at: str,
    finished_at: str | None = None,
    error: BaseException | None = None,
) -> str | None:
    """Write the report when ``--report`` was requested."""
    path = getattr(args, "report", None)
    if not path:
        return None
    return write_report(
        path,
        build_from_args(
            args,
            started_at=started_at,
            finished_at=finished_at,
            error=error,
        ),
    )
