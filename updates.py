"""Manifest-based update checks and delta-download selection.

Stable source chapter IDs decide what is new; file positions never do. A
chapter that only moved in the table of contents is reported as reordered
instead of being downloaded again, and a removed chapter is reported so an
author's edit stays visible rather than silently becoming a positional
overwrite.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from manifest import ChapterRecord, NovelManifest
from results import ChapterResult, DownloadStatus

if TYPE_CHECKING:
    from parser import ChapterMeta
    from royalroad.parser import RoyalRoadChapterMeta


@dataclass(frozen=True, slots=True)
class RemoteChapter:
    """A chapter currently present in the remote table of contents."""

    chapter_id: str
    ordinal: int
    volume: int
    title: str
    chapter_number: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "chapter_id": self.chapter_id,
            "ordinal": self.ordinal,
            "volume": self.volume,
            "title": self.title,
            "chapter_number": self.chapter_number,
        }


@dataclass(frozen=True, slots=True)
class ChapterDiff:
    """The identity-level difference between the manifest and the remote index."""

    new: tuple[RemoteChapter, ...] = ()
    removed: tuple[ChapterRecord, ...] = ()
    reordered: tuple[dict[str, Any], ...] = ()
    incomplete: tuple[RemoteChapter, ...] = ()

    @property
    def up_to_date(self) -> bool:
        """Return True when there is nothing to download and nothing to report."""
        return not (self.new or self.removed or self.reordered or self.incomplete)

    @property
    def download_ids(self) -> frozenset[str]:
        """Return IDs that need a download attempt for ``--new-only``."""
        return frozenset(
            chapter.chapter_id for chapter in (*self.new, *self.incomplete)
        )

    def to_dict(self) -> dict[str, object]:
        """Return the JSON-ready diff stored in the run report."""
        return {
            "up_to_date": self.up_to_date,
            "new": [chapter.to_dict() for chapter in self.new],
            "removed": [
                {
                    "chapter_id": record.chapter_id,
                    "ordinal": record.ordinal,
                    "title": record.title,
                }
                for record in self.removed
            ],
            "reordered": [dict(entry) for entry in self.reordered],
            "incomplete": [chapter.to_dict() for chapter in self.incomplete],
        }


def remote_from_novelight(chapters: Iterable[ChapterMeta]) -> list[RemoteChapter]:
    """Adapt the Novelight index to identity-level remote chapters."""
    return [
        RemoteChapter(
            chapter_id=str(chapter.chapter_id),
            ordinal=position,
            volume=int(chapter.volume or 0),
            title=chapter.display_title,
            chapter_number=str(chapter.chapter_number),
        )
        for position, chapter in enumerate(chapters, start=1)
    ]


def remote_from_royalroad(
    chapters: Iterable[RoyalRoadChapterMeta],
) -> list[RemoteChapter]:
    """Adapt the Royal Road reading-order TOC to identity-level chapters."""
    return [
        RemoteChapter(
            chapter_id=str(chapter.chapter_id),
            ordinal=int(chapter.ordinal),
            volume=0,
            title=chapter.title or f"Chapter {chapter.ordinal}",
            chapter_number=str(chapter.ordinal),
        )
        for chapter in chapters
    ]


def diff_manifest(
    manifest: NovelManifest | None,
    remote: Iterable[RemoteChapter],
    *,
    is_complete: Callable[[str], bool] | None = None,
) -> ChapterDiff:
    """Compare stable chapter IDs and reading order against the manifest.

    ``is_complete`` lets the caller verify that a recorded chapter still has a
    valid local file. Without it, every recorded ID counts as present.
    """
    remote_list = sorted(remote, key=lambda chapter: chapter.ordinal)
    remote_by_id: dict[str, RemoteChapter] = {}
    for chapter in remote_list:
        remote_by_id.setdefault(chapter.chapter_id, chapter)

    records = list(manifest.chapters.values()) if manifest is not None else []
    records.sort(key=lambda record: record.ordinal)
    local_by_id = {record.chapter_id: record for record in records}

    new = tuple(
        chapter
        for chapter in remote_list
        if chapter.chapter_id not in local_by_id
    )
    removed = tuple(
        record for record in records if record.chapter_id not in remote_by_id
    )

    if is_complete is None:
        incomplete: tuple[RemoteChapter, ...] = ()
    else:
        incomplete = tuple(
            chapter
            for chapter in remote_list
            if chapter.chapter_id in local_by_id
            and not is_complete(chapter.chapter_id)
        )

    # Compare order only among IDs present on both sides. Additions and
    # removals shift absolute positions but are not reorders by themselves.
    local_order = [
        record.chapter_id for record in records if record.chapter_id in remote_by_id
    ]
    remote_order = [
        chapter.chapter_id
        for chapter in remote_list
        if chapter.chapter_id in local_by_id
    ]
    reordered: tuple[dict[str, Any], ...] = ()
    if local_order != remote_order:
        old_position = {
            chapter_id: position for position, chapter_id in enumerate(local_order)
        }
        reordered = tuple(
            {
                "chapter_id": chapter_id,
                "title": remote_by_id[chapter_id].title,
                "old_ordinal": local_by_id[chapter_id].ordinal,
                "new_ordinal": remote_by_id[chapter_id].ordinal,
            }
            for position, chapter_id in enumerate(remote_order)
            if old_position[chapter_id] != position
        )

    return ChapterDiff(
        new=new,
        removed=removed,
        reordered=reordered,
        incomplete=incomplete,
    )


def has_download_failures(chapters: Iterable[ChapterResult]) -> bool:
    """Return True when a delta run must keep the previous EPUB."""
    failing = {
        DownloadStatus.ERROR,
        DownloadStatus.EMPTY,
        DownloadStatus.GAP,
    }
    return any(chapter.status in failing for chapter in chapters)
