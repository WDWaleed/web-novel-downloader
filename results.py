"""Typed chapter results shared by every source adapter.

The adapters keep their source-specific Rich tables, but every outcome is
recorded as a :class:`ChapterResult`. Result data contains plain status values;
Rich markup is applied only by :func:`render_status` at render time, so the
same model can later be serialized to JSON.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class DownloadStatus(StrEnum):
    """Terminal state of one chapter in a download run."""

    CACHED = "cached"
    SAVED = "saved"
    EMPTY = "empty"
    ERROR = "error"
    GAP = "gap"
    SKIPPED = "skipped"
    REMOVED = "removed"


_STATUS_STYLES: dict[DownloadStatus, str] = {
    DownloadStatus.CACHED: "dim",
    DownloadStatus.SAVED: "green",
    DownloadStatus.EMPTY: "yellow",
    DownloadStatus.ERROR: "red",
    DownloadStatus.GAP: "yellow",
    DownloadStatus.SKIPPED: "dim",
    DownloadStatus.REMOVED: "red",
}


def render_status(status: DownloadStatus) -> str:
    """Return the Rich markup for a status without storing markup in the data."""
    style = _STATUS_STYLES[status]
    return f"[{style}]{status.value.capitalize()}[/{style}]"


@dataclass(frozen=True, slots=True)
class ChapterResult:
    """One chapter's outcome, independent of any terminal formatting."""

    chapter_id: str | None
    ordinal: int
    volume: int
    title: str
    status: DownloadStatus
    chapter_number: str = ""
    path: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-ready record with a plain status string."""
        return {
            "chapter_id": self.chapter_id,
            "ordinal": self.ordinal,
            "volume": self.volume,
            "chapter_number": self.chapter_number,
            "title": self.title,
            "status": self.status.value,
            "path": self.path,
            "error": self.error,
        }


@dataclass
class RunReport:
    """All chapter results produced by one adapter run."""

    source: str
    chapters: list[ChapterResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-ready record for the whole run."""
        return {
            "source": self.source,
            "chapters": [chapter.to_dict() for chapter in self.chapters],
        }

    def count(self, status: DownloadStatus) -> int:
        """Return how many chapters finished in ``status``."""
        return sum(1 for chapter in self.chapters if chapter.status is status)
