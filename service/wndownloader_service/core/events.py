"""Job progress events emitted by the service engine.

Events are deliberately plain data: the future job queue persists them, the
SSE endpoint serializes them, and the engine never depends on a UI toolkit.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

JobEventType = Literal[
    "job_started",
    "metadata_resolved",
    "index_resolved",
    "chapter_started",
    "chapter_saved",
    "chapter_skipped",
    "chapter_failed",
    "job_progress",
    "job_completed",
    "job_cancelled",
    "job_failed",
]


def utc_now_iso() -> str:
    """Return the current UTC time in ISO 8601 form."""
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class JobEvent:
    """One ordered progress event for a service job."""

    event: JobEventType
    job_id: str
    sequence: int
    data: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=utc_now_iso)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-ready event payload."""
        return {
            "event": self.event,
            "job_id": self.job_id,
            "sequence": self.sequence,
            "timestamp": self.timestamp,
            "data": dict(self.data),
        }


EventSink = Callable[[JobEvent], None]
