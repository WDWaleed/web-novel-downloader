"""Offline protocol, error, and event contract tests."""

from __future__ import annotations

import unittest

from service.wndownloader_service.core.errors import (
    ChallengeRequired,
    ChapterGap,
    EndOfSeries,
    ParseError,
    ServiceError,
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


def chapter_ref(ordinal: int, *, volume: int = 0) -> ChapterRef:
    return ChapterRef(
        source_chapter_id=str(100 + ordinal),
        ordinal=ordinal,
        volume=volume,
        chapter_number=str(ordinal),
        title=f"Chapter {ordinal}",
        source_url=f"https://example.test/chapter/{ordinal}",
    )


class FakeAdapter:
    """A complete adapter that never touches the network or a browser."""

    name: SourceName = "novelight"
    capabilities = SourceCapabilities(
        has_index=True,
        has_stable_ids=True,
        supports_diff_update=True,
        supports_build_only=True,
        supports_list_only=True,
        update_note=None,
    )

    def __init__(self, chapters: int = 3) -> None:
        self.chapters = [chapter_ref(number) for number in range(1, chapters + 1)]
        self.closed = False
        self.fetched: list[str] = []

    def fetch_metadata(self, url: str) -> NovelMetadata:
        return NovelMetadata(
            source=self.name,
            source_novel_id="337",
            source_url=url,
            title="Fake Novel",
            author="Fake Author",
            description="Offline fixture",
            cover_url=None,
            language="en",
            slug="fake-novel",
        )

    def fetch_index(
        self, url: str, metadata: NovelMetadata
    ) -> list[ChapterRef]:
        return list(self.chapters)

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
            for ref in self.chapters
            if (volumes is None or ref.volume in volumes)
            and (include_locked or not ref.is_locked)
        ]
        selected = selected[start - 1 :]
        if max_chapters is not None:
            selected = selected[:max_chapters]
        return selected

    def fetch_chapter(self, ref: ChapterRef) -> ChapterContent:
        self.fetched.append(ref.source_chapter_id)
        return ChapterContent(
            chapter_id=ref.source_chapter_id,
            title=ref.title,
            html=f"<p>Body {ref.ordinal}</p>",
            next_url=None,
            content_hash=f"hash-{ref.ordinal}",
        )

    def parse_raw(self, raw: bytes, ref: ChapterRef) -> ChapterContent:
        return ChapterContent(
            chapter_id=ref.source_chapter_id,
            title=ref.title,
            html=raw.decode("utf-8"),
            next_url=None,
            content_hash=f"raw-{ref.ordinal}",
        )

    def close(self) -> None:
        self.closed = True


class ProtocolTests(unittest.TestCase):
    def test_fake_adapter_satisfies_the_protocol(self) -> None:
        self.assertIsInstance(FakeAdapter(), SourceAdapter)

    def test_protocol_can_be_exercised_offline(self) -> None:
        adapter = FakeAdapter()
        metadata = adapter.fetch_metadata("https://example.test/novel")
        index = adapter.fetch_index(metadata.source_url, metadata)
        selected = adapter.plan_chapters(metadata, start=2, max_chapters=1)
        content = adapter.fetch_chapter(selected[0])
        reparsed = adapter.parse_raw(b"<p>raw</p>", selected[0])
        adapter.close()

        self.assertEqual(metadata.title, "Fake Novel")
        self.assertEqual([ref.ordinal for ref in index], [1, 2, 3])
        self.assertEqual([ref.ordinal for ref in selected], [2])
        self.assertEqual(content.chapter_id, "102")
        self.assertEqual(reparsed.html, "<p>raw</p>")
        self.assertEqual(adapter.fetched, ["102"])
        self.assertTrue(adapter.closed)

    def test_capability_gates_are_visible_to_the_engine(self) -> None:
        adapter = FakeAdapter()

        self.assertTrue(adapter.capabilities.has_index)
        self.assertTrue(adapter.capabilities.supports_diff_update)
        self.assertFalse(
            UnsupportedCapability(
                "unsupported_capability: Fenrir Realm has no remote index."
            ).retryable
        )


class ErrorEnvelopeTests(unittest.TestCase):
    def test_error_envelope_is_json_ready_and_omits_empty_details(self) -> None:
        error = ParseError("could not parse chapter")

        self.assertEqual(
            error.to_dict(),
            {
                "code": "parse_error",
                "message": "could not parse chapter",
                "retryable": False,
            },
        )

    def test_details_and_retryable_are_included_without_mutating_defaults(self) -> None:
        error = ChallengeRequired(
            "solve the challenge in the browser",
            details={"url": "https://example.test"},
            retryable=True,
        )

        self.assertEqual(
            error.to_dict(),
            {
                "code": "challenge_required",
                "message": "solve the challenge in the browser",
                "retryable": True,
                "details": {"url": "https://example.test"},
            },
        )
        self.assertEqual(
            ServiceError("plain").to_dict()["code"], "internal_error"
        )
        self.assertEqual(
            ValidationError("bad input").to_dict()["code"], "validation_error"
        )

    def test_chapter_gap_and_end_of_series_are_distinct_signals(self) -> None:
        gap = ChapterGap("42", url="https://example.test/chapter/42")

        self.assertEqual(gap.details["chapter_number"], "42")
        self.assertEqual(gap.details["url"], "https://example.test/chapter/42")
        self.assertTrue(gap.retryable)
        self.assertEqual(gap.to_dict()["code"], "source_error")

        with self.assertRaises(EndOfSeries):
            raise EndOfSeries("end marker")


class JobEventTests(unittest.TestCase):
    def test_event_serializes_with_an_ordered_sequence_and_timestamp(self) -> None:
        event = JobEvent(
            event="chapter_saved",
            job_id="job-1",
            sequence=4,
            data={"chapter_id": "102", "ordinal": 2},
        )

        payload = event.to_dict()

        self.assertEqual(payload["event"], "chapter_saved")
        self.assertEqual(payload["job_id"], "job-1")
        self.assertEqual(payload["sequence"], 4)
        self.assertEqual(payload["data"], {"chapter_id": "102", "ordinal": 2})
        self.assertIn("T", payload["timestamp"])


if __name__ == "__main__":
    unittest.main()
