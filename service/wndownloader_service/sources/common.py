"""Shared helpers for the service source adapters."""

from __future__ import annotations

import hashlib

from service.wndownloader_service.core.types import ChapterRef


def content_hash(html: str) -> str:
    """Return the SHA-256 of parsed chapter HTML as UTF-8."""
    return hashlib.sha256(html.encode("utf-8")).hexdigest()


def page_slice(
    refs: list[ChapterRef],
    *,
    start: int = 1,
    max_chapters: int | None = None,
) -> list[ChapterRef]:
    """Apply the shared 1-based ``start``/``max`` selection semantics."""
    selected = refs[max(0, start - 1) :]
    if max_chapters is not None and max_chapters > 0:
        selected = selected[:max_chapters]
    return selected
