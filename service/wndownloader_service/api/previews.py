"""Short-lived in-memory preview tokens for the add-novel flow.

A preview fetches metadata and the chapter index once. The returned opaque token
lets ``POST /api/novels`` reuse that snapshot instead of fetching the source a
second time. Tokens expire after ten minutes, are single-process only, and are
never persisted.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from service.wndownloader_service.core.errors import NotFoundError
from service.wndownloader_service.core.types import (
    ChapterRef,
    NovelMetadata,
    SourceCapabilities,
)

DEFAULT_PREVIEW_TTL_SECONDS = 600.0
MAX_PREVIEW_ENTRIES = 100


@dataclass(frozen=True, slots=True)
class PreviewEntry:
    """One cached preview snapshot."""

    token: str
    metadata: NovelMetadata
    chapters: tuple[ChapterRef, ...]
    capabilities: SourceCapabilities
    expires_at: float
    expires_at_iso: str


class PreviewStore:
    """Thread-safe, process-local preview token store."""

    def __init__(
        self,
        *,
        ttl_seconds: float = DEFAULT_PREVIEW_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._entries: dict[str, PreviewEntry] = {}
        self._lock = threading.Lock()

    def add(
        self,
        metadata: NovelMetadata,
        chapters: tuple[ChapterRef, ...],
        capabilities: SourceCapabilities,
    ) -> PreviewEntry:
        """Store one preview and return its token and display expiry."""
        now = self._clock()
        token = secrets.token_urlsafe(24)
        entry = PreviewEntry(
            token=token,
            metadata=metadata,
            chapters=chapters,
            capabilities=capabilities,
            expires_at=now + self._ttl,
            expires_at_iso=_expiry_iso(self._ttl),
        )
        with self._lock:
            self._prune(now)
            while len(self._entries) >= MAX_PREVIEW_ENTRIES:
                oldest = min(self._entries, key=lambda key: self._entries[key].expires_at)
                del self._entries[oldest]
            self._entries[token] = entry
        return entry

    def require(self, token: str) -> PreviewEntry:
        """Return a live preview or raise ``not_found``."""
        now = self._clock()
        with self._lock:
            self._prune(now)
            entry = self._entries.get(token)
        if entry is None:
            raise _missing(token)
        return entry

    def remove(self, token: str) -> None:
        """Consume a token after a successful add."""
        with self._lock:
            self._entries.pop(token, None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def _prune(self, now: float) -> None:
        expired = [
            token
            for token, entry in self._entries.items()
            if now >= entry.expires_at
        ]
        for token in expired:
            del self._entries[token]


def _missing(token: str) -> NotFoundError:
    return NotFoundError(
        "preview token is missing or expired.",
        details={"preview_token": token},
    )


def _expiry_iso(ttl_seconds: float) -> str:
    moment = datetime.now(UTC) + timedelta(seconds=ttl_seconds)
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")
