"""Offline tests for the library, novel, chapter, settings, and stream routes."""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from service.wndownloader_service.api.previews import PreviewStore
from service.wndownloader_service.config import (
    DATA_DIR_ENV,
    LOG_DIR_ENV,
    TOKEN_ENV,
    ServiceConfig,
)
from service.wndownloader_service.main import create_app
from service.wndownloader_service.presentation import (
    MAX_COVER_BYTES,
    backfill_source_covers,
    cache_source_cover,
    store_local_cover,
    store_source_cover,
)
from service.wndownloader_service.sources import FenrirAdapter
from tests.service.api_helpers import (
    TOKEN,
    FakeAdapter,
    FakeFactory,
    api_request,
    fixture_chapters,
    fixture_metadata,
)


class LibraryApiTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.factory = FakeFactory()
        self.cover_requests: list[str] = []
        self.cover_result: tuple[bytes, str] | None = None
        self.cover_error: Exception | None = None

        def fetch_cover(url: str) -> tuple[bytes, str] | None:
            self.cover_requests.append(url)
            if self.cover_error is not None:
                raise self.cover_error
            return self.cover_result

        self.cover_fetcher = fetch_cover
        self.app = create_app(
            self.config(),
            adapter_factory=self.factory,
            cover_fetcher=self.cover_fetcher,
        )
        self.context = self.app.state.context

    def config(self) -> ServiceConfig:
        return ServiceConfig.from_env(
            {
                DATA_DIR_ENV: str(self.temp_dir / "data"),
                LOG_DIR_ENV: str(self.temp_dir / "logs"),
                TOKEN_ENV: TOKEN,
            }
        )

    def add_novel(
        self,
        *,
        source_novel_id: str = "42",
        title: str = "Fixture Novel",
    ) -> dict[str, Any]:
        if source_novel_id != "42":
            metadata = fixture_metadata()
            self.factory.adapter = FakeAdapter(
                metadata=type(metadata)(
                    source=metadata.source,
                    source_novel_id=source_novel_id,
                    source_url=f"https://novelight.net/novel/{source_novel_id}",
                    title=title,
                    author=metadata.author,
                    description=metadata.description,
                    cover_url=metadata.cover_url,
                    language=metadata.language,
                    slug=f"fixture-{source_novel_id}",
                    metadata=metadata.metadata,
                )
            )
        response = api_request(
            self.app,
            "POST",
            "/api/novels",
            json={
                "url": f"https://novelight.net/novel/{source_novel_id}"
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()


class PreviewAndLibraryTests(LibraryApiTestBase):
    def test_preview_add_list_detail_and_chapter_list(self) -> None:
        preview = api_request(
            self.app,
            "POST",
            "/api/novels/preview",
            json={"url": fixture_metadata().source_url},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        snapshot = preview.json()
        self.assertEqual(snapshot["chapter_count"], 3)
        self.assertEqual(snapshot["source"], "novelight")
        self.assertEqual(snapshot["title"], "Fixture Novel")
        self.assertIsNone(snapshot["duplicate"])
        self.assertTrue(snapshot["capabilities"]["has_index"])
        self.assertEqual(self.factory.adapter.metadata_calls, 1)
        self.assertEqual(self.factory.adapter.index_calls, 1)
        self.assertEqual(self.factory.adapter.chapter_calls, 0)

        added = api_request(
            self.app,
            "POST",
            "/api/novels",
            json={"preview_token": snapshot["preview_token"]},
        )
        self.assertEqual(added.status_code, 201, added.text)
        novel = added.json()
        self.assertEqual(novel["chapter_count"], 3)
        self.assertEqual(novel["counts"]["pending"], 3)
        self.assertEqual(novel["metadata"], {"rating": 4.5})
        self.assertTrue(novel["auto_update"])
        self.assertFalse(novel["auto_apply_updates"])
        self.assertIsNotNone(novel["next_check_at"])
        self.assertEqual(novel["check_interval_minutes"], 1440)
        self.assertEqual(self.factory.adapter.metadata_calls, 1)
        self.assertTrue(
            self.context.files.novel_dir(novel["id"]).is_dir()
        )

        again = api_request(
            self.app,
            "POST",
            "/api/novels/preview",
            json={"url": fixture_metadata().source_url},
        )
        self.assertEqual(again.status_code, 200, again.text)
        duplicate_preview = again.json()["duplicate"]
        self.assertEqual(duplicate_preview["id"], novel["id"])
        self.assertEqual(duplicate_preview["title"], "Fixture Novel")
        self.assertEqual(duplicate_preview["chapter_count"], 3)

        library = api_request(self.app, "GET", "/api/library")
        self.assertEqual(library.status_code, 200)
        body = library.json()
        self.assertEqual(body["total"], 1)
        self.assertEqual(body["counts"]["unknown"], 1)
        self.assertEqual(body["sources"]["novelight"], 1)
        self.assertEqual(body["items"][0]["id"], novel["id"])
        self.assertEqual(body["items"][0]["chapter_count"], 3)

        detail = api_request(
            self.app, "GET", f"/api/novels/{novel['id']}"
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["title"], "Fixture Novel")
        self.assertTrue(detail.json()["capabilities"]["supports_diff_update"])

        chapters = api_request(
            self.app,
            "GET",
            f"/api/novels/{novel['id']}/chapters",
            params={"state": "pending", "limit": 2},
        )
        self.assertEqual(chapters.status_code, 200)
        chapter_body = chapters.json()
        self.assertEqual(chapter_body["total"], 3)
        self.assertEqual(len(chapter_body["items"]), 2)
        self.assertEqual(chapter_body["items"][0]["title"], "Chapter 1")
        self.assertEqual(chapter_body["counts"]["pending"], 3)

        reused = api_request(
            self.app,
            "POST",
            "/api/novels",
            json={"preview_token": snapshot["preview_token"]},
        )
        self.assertEqual(reused.status_code, 404)
        self.assertEqual(reused.json()["code"], "not_found")

        duplicate = api_request(
            self.app,
            "POST",
            "/api/novels",
            json={"url": fixture_metadata().source_url},
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["code"], "conflict")
        self.assertEqual(
            duplicate.json()["details"]["existing_novel_id"], novel["id"]
        )
        self.assertEqual(
            duplicate.json()["details"]["existing_title"], "Fixture Novel"
        )
        self.assertEqual(self.factory.adapter.chapter_calls, 0)

    def test_indexed_source_with_zero_chapters_keeps_zero_total(self) -> None:
        self.factory.adapter = FakeAdapter(chapters=[])
        preview = api_request(
            self.app,
            "POST",
            "/api/novels/preview",
            json={"url": fixture_metadata().source_url},
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        snapshot = preview.json()
        self.assertEqual(snapshot["chapter_count"], 0)

        added = api_request(
            self.app,
            "POST",
            "/api/novels",
            json={"preview_token": snapshot["preview_token"]},
        )
        self.assertEqual(added.status_code, 201, added.text)
        novel = added.json()
        self.assertEqual(novel["chapter_count"], 0)
        self.assertTrue(all(value == 0 for value in novel["counts"].values()))

        detail = api_request(
            self.app, "GET", f"/api/novels/{novel['id']}"
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["chapter_count"], 0)

        library = api_request(self.app, "GET", "/api/library")
        self.assertEqual(library.status_code, 200)
        self.assertEqual(library.json()["items"][0]["chapter_count"], 0)

        again = api_request(
            self.app,
            "POST",
            "/api/novels/preview",
            json={"url": fixture_metadata().source_url},
        )
        self.assertEqual(again.status_code, 200, again.text)
        self.assertEqual(again.json()["duplicate"]["chapter_count"], 0)

    def test_add_applies_custom_title_and_slug(self) -> None:
        preview = api_request(
            self.app,
            "POST",
            "/api/novels/preview",
            json={"url": fixture_metadata().source_url},
        )
        self.assertEqual(preview.status_code, 200, preview.text)

        added = api_request(
            self.app,
            "POST",
            "/api/novels",
            json={
                "preview_token": preview.json()["preview_token"],
                "title": "  Renamed Fixture  ",
                "slug": "renamed-fixture",
                "auto_update": False,
            },
        )
        self.assertEqual(added.status_code, 201, added.text)
        novel = added.json()
        self.assertEqual(novel["title"], "Renamed Fixture")
        self.assertEqual(novel["slug"], "renamed-fixture")
        self.assertFalse(novel["auto_update"])
        self.assertEqual(self.factory.adapter.metadata_calls, 1)
        self.assertEqual(self.factory.adapter.index_calls, 1)

        invalid_slug = api_request(
            self.app,
            "POST",
            "/api/novels",
            json={
                "url": fixture_metadata().source_url,
                "slug": "Bad Slug!",
            },
        )
        self.assertEqual(invalid_slug.status_code, 422)
        self.assertEqual(invalid_slug.json()["code"], "validation_error")

        blank_title = api_request(
            self.app,
            "POST",
            "/api/novels",
            json={"url": fixture_metadata().source_url, "title": "   "},
        )
        self.assertEqual(blank_title.status_code, 422)
        self.assertEqual(blank_title.json()["code"], "validation_error")

    def test_add_from_url_and_library_filters(self) -> None:
        first = self.add_novel()
        self.context.novels.update(first["id"], status="up_to_date")
        second = self.add_novel(source_novel_id="43", title="Second Novel")
        self.assertEqual(second["check_interval_minutes"], 1440)
        self.assertEqual(
            api_request(
                self.app,
                "PATCH",
                f"/api/novels/{second['id']}",
                json={
                    "auto_update": False,
                    "auto_apply_updates": True,
                    "check_interval_minutes": 720,
                },
            ).json()["check_interval_minutes"],
            720,
        )

        filtered = api_request(
            self.app, "GET", "/api/library", params={"q": "second"}
        )
        self.assertEqual(filtered.json()["total"], 1)
        self.assertEqual(filtered.json()["items"][0]["title"], "Second Novel")

        by_status = api_request(
            self.app,
            "GET",
            "/api/library",
            params={"status": "up_to_date"},
        )
        self.assertEqual(by_status.json()["total"], 1)
        self.assertEqual(by_status.json()["items"][0]["id"], first["id"])

        by_source = api_request(
            self.app,
            "GET",
            "/api/library",
            params={"source": "novelight"},
        )
        self.assertEqual(by_source.json()["total"], 2)
        self.assertEqual(by_source.json()["sources"]["novelight"], 2)
        self.assertEqual(by_source.json()["sources"]["royalroad"], 0)

        no_royalroad = api_request(
            self.app,
            "GET",
            "/api/library",
            params={"source": "royalroad"},
        )
        self.assertEqual(no_royalroad.json()["total"], 0)
        self.assertEqual(no_royalroad.json()["items"], [])

        invalid_sort = api_request(
            self.app, "GET", "/api/library", params={"sort": "bogus"}
        )
        self.assertEqual(invalid_sort.status_code, 422)
        invalid_source = api_request(
            self.app,
            "GET",
            "/api/library",
            params={"source": "bogus"},
        )
        self.assertEqual(invalid_source.status_code, 422)

    def test_preview_expiry_and_invalid_inputs(self) -> None:
        clock = [100.0]
        app = create_app(
            self.config(),
            adapter_factory=self.factory,
            cover_fetcher=self.cover_fetcher,
            previews=PreviewStore(ttl_seconds=5, clock=lambda: clock[0]),
        )
        preview = api_request(
            app,
            "POST",
            "/api/novels/preview",
            json={"url": fixture_metadata().source_url},
        )
        self.assertEqual(preview.status_code, 200)
        clock[0] += 6.0

        expired = api_request(
            app,
            "POST",
            "/api/novels",
            json={"preview_token": preview.json()["preview_token"]},
        )
        self.assertEqual(expired.status_code, 404)
        self.assertEqual(expired.json()["code"], "not_found")

        invalid_url = api_request(
            app,
            "POST",
            "/api/novels/preview",
            json={"url": "ftp://example.test/novel"},
        )
        self.assertEqual(invalid_url.status_code, 422)
        self.assertEqual(invalid_url.json()["code"], "validation_error")

        real_app = create_app(
            self.config(), cover_fetcher=self.cover_fetcher
        )
        unknown_source = api_request(
            real_app,
            "POST",
            "/api/novels/preview",
            json={
                "url": "https://example.test/novel",
                "source": "myspace",
            },
        )
        self.assertEqual(unknown_source.status_code, 409)
        self.assertEqual(unknown_source.json()["code"], "unsupported_capability")

        both = api_request(
            app,
            "POST",
            "/api/novels",
            json={"url": fixture_metadata().source_url, "preview_token": "x"},
        )
        neither = api_request(app, "POST", "/api/novels", json={})
        self.assertEqual(both.status_code, 422)
        self.assertEqual(neither.status_code, 422)


class NovelMutationTests(LibraryApiTestBase):
    def test_patch_delete_and_missing_ids(self) -> None:
        novel = self.add_novel()

        patched = api_request(
            self.app,
            "PATCH",
            f"/api/novels/{novel['id']}",
            json={
                "title": "Renamed Novel",
                "auto_update": False,
                "auto_apply_updates": True,
            },
        )
        self.assertEqual(patched.status_code, 200, patched.text)
        self.assertEqual(patched.json()["title"], "Renamed Novel")
        self.assertFalse(patched.json()["auto_update"])
        self.assertTrue(patched.json()["auto_apply_updates"])

        self.assertEqual(
            api_request(
                self.app, "PATCH", f"/api/novels/{novel['id']}", json={}
            ).status_code,
            422,
        )
        self.assertEqual(
            api_request(
                self.app,
                "PATCH",
                f"/api/novels/{novel['id']}",
                json={"title": None},
            ).status_code,
            422,
        )

        for method, path in (
            ("GET", "/api/novels/missing"),
            ("PATCH", "/api/novels/missing"),
            ("DELETE", "/api/novels/missing"),
            ("GET", "/api/novels/missing/chapters"),
            ("POST", "/api/novels/missing/check"),
            ("GET", "/api/novels/missing/epub"),
        ):
            response = api_request(
                self.app,
                method,
                path,
                json={"title": "x"} if method == "PATCH" else None,
            )
            self.assertEqual(response.status_code, 404, f"{method} {path}")
            self.assertEqual(response.json()["code"], "not_found")

        deleted = api_request(
            self.app, "DELETE", f"/api/novels/{novel['id']}"
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse(deleted.json()["files_deleted"])
        self.assertTrue(self.context.files.novel_dir(novel["id"]).is_dir())

        again = self.add_novel()
        deleted_files = api_request(
            self.app,
            "DELETE",
            f"/api/novels/{again['id']}",
            params={"delete_files": "true"},
        )
        self.assertEqual(deleted_files.status_code, 200)
        self.assertTrue(deleted_files.json()["files_deleted"])
        self.assertFalse(self.context.files.novel_dir(again["id"]).exists())

    def test_enqueue_jobs_and_duplicate_conflict(self) -> None:
        novel = self.add_novel()

        check = api_request(
            self.app, "POST", f"/api/novels/{novel['id']}/check"
        )
        self.assertEqual(check.status_code, 202, check.text)
        check_job = check.json()
        self.assertEqual(check_job["type"], "check")
        self.assertEqual(check_job["status"], "queued")

        conflict = api_request(
            self.app, "POST", f"/api/novels/{novel['id']}/check"
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["details"]["job_id"], check_job["id"])
        self.context.jobs.finish(check_job["id"], "succeeded")

        download = api_request(
            self.app,
            "POST",
            f"/api/novels/{novel['id']}/download",
            json={
                "start": 2,
                "max_chapters": 5,
                "volumes": [0],
                "include_locked": True,
                "force": True,
                "build": False,
            },
        )
        self.assertEqual(download.status_code, 202, download.text)
        self.assertEqual(download.json()["payload"]["start"], 2)
        self.assertEqual(download.json()["payload"]["volumes"], [0])
        self.context.jobs.finish(download.json()["id"], "succeeded")

        update = api_request(
            self.app, "POST", f"/api/novels/{novel['id']}/update"
        )
        self.assertEqual(update.status_code, 202)
        self.assertEqual(update.json()["payload"], {"build": True})
        self.context.jobs.finish(update.json()["id"], "succeeded")

        rebuild = api_request(
            self.app,
            "POST",
            f"/api/novels/{novel['id']}/rebuild",
            json={"build": False},
        )
        self.assertEqual(rebuild.status_code, 202)
        self.assertEqual(rebuild.json()["payload"], {"build": False})
        self.context.jobs.finish(rebuild.json()["id"], "succeeded")

        metadata = api_request(
            self.app, "POST", f"/api/novels/{novel['id']}/metadata"
        )
        self.assertEqual(metadata.status_code, 202)
        self.assertEqual(metadata.json()["type"], "metadata")

        invalid = api_request(
            self.app,
            "POST",
            f"/api/novels/{novel['id']}/download",
            json={"start": 0},
        )
        self.assertEqual(invalid.status_code, 422)

        rows, total = self.context.jobs.list_jobs(limit=20)
        self.assertEqual(total, 5)
        self.assertEqual(len(rows), 5)

    def test_rebuild_selection_validation_and_concurrent_conflict(self) -> None:
        novel = self.add_novel()
        payload = {
            "start": 2,
            "end": 4,
            "state": "complete",
            "build": True,
        }
        first = api_request(
            self.app, "POST", f"/api/novels/{novel['id']}/rebuild", json=payload
        )
        self.assertEqual(first.status_code, 202, first.text)
        self.assertEqual(first.json()["payload"], payload)

        conflict = api_request(
            self.app, "POST", f"/api/novels/{novel['id']}/rebuild"
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(
            conflict.json()["details"]["job_id"], first.json()["id"]
        )
        self.context.jobs.finish(first.json()["id"], "succeeded")

        for invalid in (
            {"start": 4, "end": 2},
            {"start": 0},
            {"state": "removed", "current_remote_only": True},
            {"unknown": True},
        ):
            response = api_request(
                self.app,
                "POST",
                f"/api/novels/{novel['id']}/rebuild",
                json=invalid,
            )
            self.assertEqual(response.status_code, 422, invalid)

        remote_only = api_request(
            self.app,
            "POST",
            f"/api/novels/{novel['id']}/rebuild",
            json={"current_remote_only": True},
        )
        self.assertEqual(remote_only.status_code, 202, remote_only.text)
        self.assertEqual(
            remote_only.json()["payload"],
            {"build": True, "current_remote_only": True},
        )


class PresentationSettingsTests(LibraryApiTestBase):
    """Metadata, cover precedence, and EPUB presentation overrides."""

    JPEG = b"\xff\xd8\xff\xe0fixture-local-jpeg"
    PNG = b"\x89PNG\r\n\x1a\nfixture-source-png"

    def test_patch_metadata_and_epub_filename(self) -> None:
        novel = self.add_novel()

        patched = api_request(
            self.app,
            "PATCH",
            f"/api/novels/{novel['id']}",
            json={
                "description": "  A corrected description.  ",
                "language": "pt-BR",
                "epub_filename": "  Corrected Book  ",
                "auto_update": False,
                "auto_apply_updates": True,
                "check_interval_minutes": 720,
            },
        )
        self.assertEqual(patched.status_code, 200, patched.text)
        body = patched.json()
        self.assertEqual(body["description"], "A corrected description.")
        self.assertEqual(body["language"], "pt-BR")
        self.assertEqual(body["epub_filename"], "Corrected Book.epub")
        self.assertFalse(body["auto_update"])
        self.assertTrue(body["auto_apply_updates"])
        self.assertEqual(body["check_interval_minutes"], 720)

        reset = api_request(
            self.app,
            "PATCH",
            f"/api/novels/{novel['id']}",
            json={"epub_filename": "", "author": None},
        )
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertIsNone(reset.json()["epub_filename"])
        self.assertEqual(reset.json()["author"], "")

        invalid = api_request(
            self.app,
            "PATCH",
            f"/api/novels/{novel['id']}",
            json={"epub_filename": "bad/name.epub"},
        )
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json()["code"], "validation_error")

        blank = api_request(
            self.app,
            "PATCH",
            f"/api/novels/{novel['id']}",
            json={"title": "   "},
        )
        self.assertEqual(blank.status_code, 422)

    def test_cover_precedence_and_local_override_removal(self) -> None:
        novel = self.add_novel()
        row = self.context.novels.require(novel["id"])

        sourced = store_source_cover(
            self.context, row, self.PNG, suffix=".png"
        )
        self.assertEqual(sourced.cover_path, sourced.cover_source_path)
        detail = api_request(
            self.app, "GET", f"/api/novels/{novel['id']}"
        ).json()
        self.assertEqual(detail["cover_origin"], "source")
        self.assertEqual(
            api_request(
                self.app, "GET", f"/api/novels/{novel['id']}/cover"
            ).content,
            self.PNG,
        )

        uploaded = api_request(
            self.app,
            "PUT",
            f"/api/novels/{novel['id']}/cover/local",
            content=self.JPEG,
            headers={"Content-Type": "image/jpeg"},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        self.assertEqual(uploaded.json()["cover_origin"], "local")
        self.assertIn("cover-local.jpg", uploaded.json()["cover_path"])
        self.assertEqual(
            api_request(
                self.app, "GET", f"/api/novels/{novel['id']}/cover"
            ).content,
            self.JPEG,
        )

        refreshed = self.context.novels.require(novel["id"])
        store_source_cover(
            self.context, refreshed, self.PNG + b"-two", suffix=".png"
        )
        kept = api_request(
            self.app, "GET", f"/api/novels/{novel['id']}"
        ).json()
        self.assertEqual(kept["cover_origin"], "local")
        self.assertIn("cover-local.jpg", kept["cover_path"])

        removed = api_request(
            self.app,
            "DELETE",
            f"/api/novels/{novel['id']}/cover/local",
        )
        self.assertEqual(removed.status_code, 200, removed.text)
        self.assertEqual(removed.json()["cover_origin"], "source")
        self.assertIn("cover-source.png", removed.json()["cover_path"])
        self.assertEqual(
            api_request(
                self.app, "GET", f"/api/novels/{novel['id']}/cover"
            ).content,
            self.PNG + b"-two",
        )

        invalid = api_request(
            self.app,
            "PUT",
            f"/api/novels/{novel['id']}/cover/local",
            content=b"not an image",
            headers={"Content-Type": "image/jpeg"},
        )
        self.assertEqual(invalid.status_code, 422)

        too_large = api_request(
            self.app,
            "PUT",
            f"/api/novels/{novel['id']}/cover/local",
            content=b"\xff\xd8\xff" + b"x" * MAX_COVER_BYTES,
            headers={"Content-Type": "image/jpeg"},
        )
        self.assertEqual(too_large.status_code, 422)

        fallback = api_request(
            self.app,
            "DELETE",
            f"/api/novels/{novel['id']}/cover/local",
        )
        self.assertEqual(fallback.status_code, 200)
        self.assertEqual(fallback.json()["cover_origin"], "source")

        bare = self.add_novel(source_novel_id="77", title="Bare Cover")
        bare_removed = api_request(
            self.app,
            "DELETE",
            f"/api/novels/{bare['id']}/cover/local",
        )
        self.assertEqual(bare_removed.status_code, 200)
        self.assertIsNone(bare_removed.json()["cover_path"])
        self.assertIsNone(bare_removed.json()["cover_origin"])

    def test_cover_refresh_from_source(self) -> None:
        novel = self.add_novel()
        with patch(
            "service.wndownloader_service.api.library.fetch_remote_cover",
            return_value=(self.PNG, ".png"),
        ):
            response = api_request(
                self.app,
                "POST",
                f"/api/novels/{novel['id']}/cover/refresh",
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["cover_origin"], "source")
        self.assertIn("cover-source.png", response.json()["cover_path"])

        with patch(
            "service.wndownloader_service.api.library.fetch_remote_cover",
            return_value=None,
        ):
            failed = api_request(
                self.app,
                "POST",
                f"/api/novels/{novel['id']}/cover/refresh",
            )
        self.assertEqual(failed.status_code, 502)
        self.assertEqual(failed.json()["code"], "source_error")

        self.context.novels.update(novel["id"], cover_url=None)
        missing = api_request(
            self.app,
            "POST",
            f"/api/novels/{novel['id']}/cover/refresh",
        )
        self.assertEqual(missing.status_code, 422)

    def test_add_caches_source_cover_without_manual_refresh(self) -> None:
        self.cover_result = (self.PNG, ".png")

        novel = self.add_novel()

        self.assertEqual(self.cover_requests, [fixture_metadata().cover_url])
        self.assertIn("cover-source.png", novel["cover_path"])
        self.assertEqual(novel["cover_origin"], "source")
        self.assertEqual(novel["cover_url"], fixture_metadata().cover_url)
        detail = api_request(
            self.app, "GET", f"/api/novels/{novel['id']}"
        ).json()
        self.assertEqual(detail["cover_origin"], "source")
        self.assertEqual(
            api_request(
                self.app, "GET", f"/api/novels/{novel['id']}/cover"
            ).content,
            self.PNG,
        )

    def test_add_succeeds_when_source_cover_fetch_fails(self) -> None:
        with self.assertLogs(
            "service.wndownloader_service.presentation", level="INFO"
        ) as logs:
            novel = self.add_novel()

        self.assertIsNone(novel["cover_path"])
        self.assertIsNone(novel["cover_origin"])
        self.assertEqual(novel["cover_url"], fixture_metadata().cover_url)
        self.assertEqual(self.cover_requests, [fixture_metadata().cover_url])
        self.assertTrue(
            any(
                "Could not cache the source cover" in line
                for line in logs.output
            )
        )
        self.assertEqual(
            api_request(
                self.app, "GET", f"/api/novels/{novel['id']}/cover"
            ).status_code,
            404,
        )

        with patch(
            "service.wndownloader_service.api.library.fetch_remote_cover",
            return_value=(self.PNG, ".png"),
        ):
            refreshed = api_request(
                self.app,
                "POST",
                f"/api/novels/{novel['id']}/cover/refresh",
            )
        self.assertEqual(refreshed.status_code, 200, refreshed.text)
        self.assertEqual(refreshed.json()["cover_origin"], "source")
        self.assertEqual(
            api_request(
                self.app, "GET", f"/api/novels/{novel['id']}/cover"
            ).content,
            self.PNG,
        )

    def test_add_succeeds_when_cover_fetcher_raises(self) -> None:
        self.cover_error = RuntimeError("network down")

        with self.assertLogs(
            "service.wndownloader_service.presentation", level="ERROR"
        ) as logs:
            novel = self.add_novel()

        self.assertIsNone(novel["cover_path"])
        self.assertIsNone(novel["cover_origin"])
        self.assertTrue(
            any(
                "Source cover download failed" in line for line in logs.output
            )
        )

    def test_add_ignores_data_uri_cover_url(self) -> None:
        self.factory.adapter = FakeAdapter(
            metadata=replace(
                fixture_metadata(),
                cover_url="data:image/webp;base64,AAAA",
            )
        )

        novel = self.add_novel()

        self.assertIsNone(novel["cover_path"])
        self.assertEqual(self.cover_requests, [])

    def test_cache_helper_ignores_non_http_and_data_urls(self) -> None:
        self.context.initialize()
        calls: list[str] = []

        def fetcher(url: str) -> tuple[bytes, str] | None:
            calls.append(url)
            return self.PNG, ".png"

        for index, url in enumerate(
            (
                "data:image/webp;base64,AAAA",
                "ftp://example.test/cover.png",
                "   ",
                "/relative-cover.png",
            )
        ):
            row = self.context.novels.create(
                source="novelight",
                source_novel_id=f"invalid-{index}",
                source_url=f"https://novelight.net/novel/invalid-{index}",
                slug=f"invalid-{index}",
                title="Invalid Cover",
                cover_url=url,
            )
            self.assertIsNone(
                cache_source_cover(self.context, row, fetcher=fetcher)
            )
        self.assertEqual(calls, [])

    def test_cache_helper_keeps_local_override_active(self) -> None:
        novel = self.add_novel()
        row = self.context.novels.require(novel["id"])
        local = store_local_cover(
            self.context, row, self.JPEG, suffix=".jpg"
        )

        updated = cache_source_cover(
            self.context,
            local,
            fetcher=lambda url: (self.PNG, ".png"),
        )

        self.assertIsNotNone(updated)
        assert updated is not None
        self.assertIn("cover-source.png", updated.cover_source_path or "")
        self.assertEqual(updated.cover_path, updated.cover_local_path)
        self.assertIn("cover-local.jpg", updated.cover_path or "")

    def test_css_override_round_trip(self) -> None:
        novel = self.add_novel()

        saved = api_request(
            self.app,
            "PUT",
            f"/api/novels/{novel['id']}/css",
            json={"content": "body { font-family: serif; }"},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        css_path = saved.json()["css_path"]
        self.assertIn("styles/override.css", css_path)
        self.assertTrue(self.context.files.resolve(css_path).is_file())

        blank = api_request(
            self.app,
            "PUT",
            f"/api/novels/{novel['id']}/css",
            json={"content": "   "},
        )
        self.assertEqual(blank.status_code, 422)

        reset = api_request(
            self.app, "DELETE", f"/api/novels/{novel['id']}/css"
        )
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertIsNone(reset.json()["css_path"])
        self.assertFalse(self.context.files.resolve(css_path).exists())


class FenrirPreviewAddTests(LibraryApiTestBase):
    """Captured current Fenrir markup flows through preview/add and ISS-14."""

    FENRIR_URL = "https://fenrirealm.com/series/absolute-regression"
    FENRIR_COVER = (
        "https://fenrirealm.com/storage/161/"
        "1dbd31d969adcaac358e385b95c9916a.png"
    )
    PNG = b"\x89PNG\r\n\x1a\nfenrir-cover"

    def test_preview_and_add_show_parsed_metadata_and_cache_cover(self) -> None:
        fixture = (
            Path(__file__).parents[1]
            / "fixtures"
            / "fenrirealm"
            / "series_absolute_regression.html"
        )
        html = fixture.read_text(encoding="utf-8")
        config = ServiceConfig.from_env(
            {
                DATA_DIR_ENV: str(self.temp_dir / "fenrir-data"),
                LOG_DIR_ENV: str(self.temp_dir / "fenrir-logs"),
                TOKEN_ENV: TOKEN,
            }
        )
        app = create_app(
            config,
            adapter_factory=lambda source: FenrirAdapter(),
            cover_fetcher=self.cover_fetcher,
            start_background=False,
        )
        self.addCleanup(app.state.context.close)
        self.cover_result = (self.PNG, ".png")

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ):
            preview = api_request(
                app,
                "POST",
                "/api/novels/preview",
                json={"url": self.FENRIR_URL},
            )
            self.assertEqual(preview.status_code, 200, preview.text)
            snapshot = preview.json()
            self.assertEqual(snapshot["source"], "fenrirealm")
            self.assertEqual(snapshot["title"], "Absolute Regression")
            self.assertEqual(snapshot["author"], "fenrirtl")
            self.assertEqual(snapshot["cover_url"], self.FENRIR_COVER)
            self.assertIsNone(snapshot["chapter_count"])
            self.assertFalse(snapshot["capabilities"]["has_index"])

            added = api_request(
                app,
                "POST",
                "/api/novels",
                json={"preview_token": snapshot["preview_token"]},
            )
            again = api_request(
                app,
                "POST",
                "/api/novels/preview",
                json={"url": self.FENRIR_URL},
            )

        self.assertEqual(added.status_code, 201, added.text)
        novel = added.json()
        self.assertEqual(novel["title"], "Absolute Regression")
        self.assertEqual(novel["author"], "fenrirtl")
        self.assertEqual(novel["cover_url"], self.FENRIR_COVER)
        self.assertEqual(novel["cover_origin"], "source")
        self.assertIn("cover-source.png", novel["cover_path"])
        self.assertIsNone(novel["chapter_count"])
        self.assertTrue(all(value == 0 for value in novel["counts"].values()))
        self.assertEqual(self.cover_requests, [self.FENRIR_COVER])

        self.assertEqual(again.status_code, 200, again.text)
        duplicate = again.json()["duplicate"]
        self.assertEqual(duplicate["id"], novel["id"])
        self.assertIsNone(duplicate["chapter_count"])

        detail = api_request(
            app, "GET", f"/api/novels/{novel['id']}"
        )
        self.assertEqual(detail.status_code, 200)
        self.assertIsNone(detail.json()["chapter_count"])
        self.assertTrue(
            all(value == 0 for value in detail.json()["counts"].values())
        )

        library = api_request(app, "GET", "/api/library")
        self.assertEqual(library.status_code, 200)
        library_novel = library.json()["items"][0]
        self.assertEqual(library_novel["id"], novel["id"])
        self.assertIsNone(library_novel["chapter_count"])
        self.assertTrue(
            all(value == 0 for value in library_novel["counts"].values())
        )

        app.state.context.chapters.sync_index(
            novel["id"], fixture_chapters(1)
        )
        detail_with_rows = api_request(
            app, "GET", f"/api/novels/{novel['id']}"
        )
        self.assertEqual(detail_with_rows.status_code, 200)
        self.assertIsNone(detail_with_rows.json()["chapter_count"])
        self.assertEqual(detail_with_rows.json()["counts"]["pending"], 1)

        library_with_rows = api_request(app, "GET", "/api/library")
        self.assertEqual(library_with_rows.status_code, 200)
        self.assertIsNone(
            library_with_rows.json()["items"][0]["chapter_count"]
        )
        self.assertEqual(
            library_with_rows.json()["items"][0]["counts"]["pending"], 1
        )

        cover = api_request(
            app, "GET", f"/api/novels/{novel['id']}/cover"
        )
        self.assertEqual(cover.status_code, 200)
        self.assertEqual(cover.content, self.PNG)

    def _app(self, name: str, *, default_factory: bool = False):
        config = ServiceConfig.from_env(
            {
                DATA_DIR_ENV: str(self.temp_dir / f"{name}-data"),
                LOG_DIR_ENV: str(self.temp_dir / f"{name}-logs"),
                TOKEN_ENV: TOKEN,
            }
        )
        options: dict[str, Any] = {}
        if not default_factory:
            options["adapter_factory"] = lambda source: FenrirAdapter()
        app = create_app(
            config,
            cover_fetcher=self.cover_fetcher,
            start_background=False,
            **options,
        )
        self.addCleanup(app.state.context.close)
        return app

    def _fixture(self, name: str) -> str:
        return (
            Path(__file__).parents[1]
            / "fixtures"
            / "fenrirealm"
            / name
        ).read_text(encoding="utf-8")

    def _assert_fenrir_capabilities(self, caps: dict[str, Any], *, has_index: bool) -> None:
        self.assertIs(caps["has_index"], has_index)
        self.assertIs(caps["has_stable_ids"], False)
        self.assertIs(caps["supports_diff_update"], False)
        self.assertIs(caps["supports_build_only"], True)
        self.assertIs(caps["supports_list_only"], False)
        self.assertIn("rendered chapter grid", caps["update_note"] or "")

    def test_rendered_grid_flows_through_preview_add_detail_library_and_duplicate(self) -> None:
        app = self._app("rendered")
        html = self._fixture("series_absolute_regression_rendered.html")

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ):
            preview = api_request(
                app,
                "POST",
                "/api/novels/preview",
                json={"url": self.FENRIR_URL},
            )
            self.assertEqual(preview.status_code, 200, preview.text)
            snapshot = preview.json()
            self.assertEqual(snapshot["source"], "fenrirealm")
            self.assertEqual(snapshot["chapter_count"], 897)
            self.assertIn('"chapter_count":897', preview.text)
            self._assert_fenrir_capabilities(
                snapshot["capabilities"], has_index=True
            )
            self.assertIsNone(snapshot["duplicate"])

            added = api_request(
                app,
                "POST",
                "/api/novels",
                json={"preview_token": snapshot["preview_token"]},
            )
            self.assertEqual(added.status_code, 201, added.text)
            novel = added.json()
            novel_id = novel["id"]
            self.assertEqual(novel["chapter_count"], 897)
            self.assertEqual(novel["counts"]["pending"], 897)
            self.assertEqual(novel["counts"]["complete"], 0)
            self._assert_fenrir_capabilities(
                novel["capabilities"], has_index=True
            )
            self.assertIs(novel["metadata"]["index_available"], True)
            self.assertEqual(novel["metadata"]["index_status"], "loaded")
            self.assertEqual(novel["metadata"]["total_chapters"], 897)
            self.assertEqual(novel["metadata"]["first_chapter_title"], "Ch. 1")
            self.assertEqual(
                novel["metadata"]["latest_chapter_title"], "Ch. 1000"
            )

            detail = api_request(app, "GET", f"/api/novels/{novel_id}")
            self.assertEqual(detail.status_code, 200, detail.text)
            self.assertEqual(detail.json()["chapter_count"], 897)
            self.assertEqual(detail.json()["counts"]["pending"], 897)
            self._assert_fenrir_capabilities(
                detail.json()["capabilities"], has_index=True
            )

            library = api_request(app, "GET", "/api/library")
            self.assertEqual(library.status_code, 200, library.text)
            item = next(
                row
                for row in library.json()["items"]
                if row["id"] == novel_id
            )
            self.assertEqual(item["chapter_count"], 897)
            self._assert_fenrir_capabilities(
                item["capabilities"], has_index=True
            )

            duplicate = api_request(
                app,
                "POST",
                "/api/novels/preview",
                json={"url": self.FENRIR_URL},
            )
            self.assertEqual(duplicate.status_code, 200, duplicate.text)
            duplicate_snapshot = duplicate.json()
            self.assertEqual(duplicate_snapshot["chapter_count"], 897)
            self.assertEqual(
                duplicate_snapshot["duplicate"]["id"], novel_id
            )
            self.assertEqual(
                duplicate_snapshot["duplicate"]["chapter_count"], 897
            )

            chapters = api_request(
                app, "GET", f"/api/novels/{novel_id}/chapters"
            )
            self.assertEqual(chapters.status_code, 200, chapters.text)
            self.assertEqual(chapters.json()["total"], 897)
            tail = api_request(
                app,
                "GET",
                f"/api/novels/{novel_id}/chapters",
                params={"offset": 896, "limit": 1},
            )
            self.assertEqual(tail.status_code, 200, tail.text)
            tail_item = tail.json()["items"][0]
            self.assertEqual(tail_item["chapter_number"], "1000")
            self.assertEqual(tail_item["title"], "Ch. 1000")
            self.assertEqual(
                tail_item["source_url"], f"{self.FENRIR_URL}/1000"
            )

    def test_loaded_empty_grid_serializes_and_renders_confirmed_zero(self) -> None:
        app = self._app("empty")
        html = self._fixture("series_loaded_empty.html")

        with patch(
            "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
            return_value=html,
        ):
            preview = api_request(
                app,
                "POST",
                "/api/novels/preview",
                json={"url": self.FENRIR_URL},
            )
            self.assertEqual(preview.status_code, 200, preview.text)
            snapshot = preview.json()
            self.assertIs(snapshot["chapter_count"], 0)
            self.assertIn('"chapter_count":0', preview.text)
            self._assert_fenrir_capabilities(
                snapshot["capabilities"], has_index=True
            )

            added = api_request(
                app,
                "POST",
                "/api/novels",
                json={"preview_token": snapshot["preview_token"]},
            )
            self.assertEqual(added.status_code, 201, added.text)
            novel = added.json()
            novel_id = novel["id"]
            self.assertIs(novel["chapter_count"], 0)
            self.assertIn('"chapter_count":0', added.text)
            self.assertTrue(
                all(value == 0 for value in novel["counts"].values())
            )
            self._assert_fenrir_capabilities(
                novel["capabilities"], has_index=True
            )
            self.assertIs(novel["metadata"]["index_available"], True)
            self.assertEqual(novel["metadata"]["index_status"], "empty")

            detail = api_request(app, "GET", f"/api/novels/{novel_id}")
            self.assertEqual(detail.status_code, 200, detail.text)
            self.assertIs(detail.json()["chapter_count"], 0)

            library = api_request(app, "GET", "/api/library")
            self.assertEqual(library.status_code, 200, library.text)
            item = next(
                row
                for row in library.json()["items"]
                if row["id"] == novel_id
            )
            self.assertIs(item["chapter_count"], 0)
            self._assert_fenrir_capabilities(
                item["capabilities"], has_index=True
            )

            duplicate = api_request(
                app,
                "POST",
                "/api/novels/preview",
                json={"url": self.FENRIR_URL},
            )
            self.assertEqual(duplicate.status_code, 200, duplicate.text)
            duplicate_snapshot = duplicate.json()
            self.assertIs(duplicate_snapshot["chapter_count"], 0)
            self.assertIs(
                duplicate_snapshot["duplicate"]["chapter_count"], 0
            )

    def test_loading_and_unavailable_grids_stay_unknown_after_rows_download(self) -> None:
        cases = (
            ("series_loading_skeleton.html", "loading"),
            ("series_absolute_regression.html", "unavailable"),
        )
        for index, (filename, expected_status) in enumerate(cases):
            with self.subTest(filename=filename):
                app = self._app(f"unknown-{index}")
                html = self._fixture(filename)
                with patch(
                    "service.wndownloader_service.sources.fenrirealm.fetch_series_page_html",
                    return_value=html,
                ):
                    preview = api_request(
                        app,
                        "POST",
                        "/api/novels/preview",
                        json={"url": self.FENRIR_URL},
                    )
                    self.assertEqual(preview.status_code, 200, preview.text)
                    snapshot = preview.json()
                    self.assertIsNone(snapshot["chapter_count"])
                    self._assert_fenrir_capabilities(
                        snapshot["capabilities"], has_index=False
                    )

                    added = api_request(
                        app,
                        "POST",
                        "/api/novels",
                        json={"preview_token": snapshot["preview_token"]},
                    )
                    self.assertEqual(added.status_code, 201, added.text)
                    novel = added.json()
                    novel_id = novel["id"]
                    self.assertIsNone(novel["chapter_count"])
                    self.assertTrue(
                        all(
                            value == 0
                            for value in novel["counts"].values()
                        )
                    )
                    self._assert_fenrir_capabilities(
                        novel["capabilities"], has_index=False
                    )
                    self.assertIs(
                        novel["metadata"]["index_available"], False
                    )
                    self.assertEqual(
                        novel["metadata"]["index_status"], expected_status
                    )

                    detail = api_request(
                        app, "GET", f"/api/novels/{novel_id}"
                    )
                    self.assertEqual(detail.status_code, 200, detail.text)
                    self.assertIsNone(detail.json()["chapter_count"])
                    self._assert_fenrir_capabilities(
                        detail.json()["capabilities"], has_index=False
                    )

                    library = api_request(app, "GET", "/api/library")
                    self.assertEqual(library.status_code, 200, library.text)
                    item = next(
                        row
                        for row in library.json()["items"]
                        if row["id"] == novel_id
                    )
                    self.assertIsNone(item["chapter_count"])
                    self._assert_fenrir_capabilities(
                        item["capabilities"], has_index=False
                    )

                    duplicate = api_request(
                        app,
                        "POST",
                        "/api/novels/preview",
                        json={"url": self.FENRIR_URL},
                    )
                    self.assertEqual(
                        duplicate.status_code, 200, duplicate.text
                    )
                    duplicate_snapshot = duplicate.json()
                    self.assertIsNone(duplicate_snapshot["chapter_count"])
                    self.assertIsNone(
                        duplicate_snapshot["duplicate"]["chapter_count"]
                    )

                    app.state.context.chapters.sync_index(
                        novel_id, fixture_chapters(1)
                    )
                    with_rows = api_request(
                        app, "GET", f"/api/novels/{novel_id}"
                    )
                    self.assertEqual(
                        with_rows.status_code, 200, with_rows.text
                    )
                    self.assertIsNone(with_rows.json()["chapter_count"])
                    self.assertEqual(
                        with_rows.json()["counts"]["pending"], 1
                    )
                    self._assert_fenrir_capabilities(
                        with_rows.json()["capabilities"], has_index=False
                    )
                    library_with_rows = api_request(
                        app, "GET", "/api/library"
                    )
                    row = next(
                        item
                        for item in library_with_rows.json()["items"]
                        if item["id"] == novel_id
                    )
                    self.assertIsNone(row["chapter_count"])
                    self.assertEqual(row["counts"]["pending"], 1)
                    self._assert_fenrir_capabilities(
                        row["capabilities"], has_index=False
                    )

    def test_persisted_rows_derive_fenrir_index_capability_from_metadata(self) -> None:
        cases: tuple[
            tuple[str, dict[str, bool | str], int, bool, int | None], ...
        ] = (
            ("loaded", {"index_available": True, "index_status": "loaded"}, 2, True, 2),
            ("empty", {"index_available": True, "index_status": "empty"}, 0, True, 0),
            ("loading", {"index_available": False, "index_status": "loading"}, 1, False, None),
            ("unavailable", {"index_available": False, "index_status": "unavailable"}, 1, False, None),
            ("legacy-missing-marker", {}, 1, False, None),
        )
        for label, default_factory in (
            ("default-factory", True),
            ("custom-factory", False),
        ):
            with self.subTest(factory=label):
                app = self._app(f"persisted-{label}", default_factory=default_factory)
                context = app.state.context
                context.initialize()
                created: dict[str, tuple[str, bool, int | None, int]] = {}
                for name, metadata, row_count, has_index, expected in cases:
                    row = context.novels.create(
                        source="fenrirealm",
                        source_novel_id=f"{label}-{name}",
                        source_url=f"{self.FENRIR_URL}-{name}",
                        slug=f"{label}-{name}",
                        title=f"Fenrir {name}",
                        metadata=metadata,
                    )
                    if row_count:
                        context.chapters.sync_index(
                            row.id, fixture_chapters(row_count)
                        )
                    created[row.id] = (name, has_index, expected, row_count)

                for novel_id, (name, has_index, expected, row_count) in created.items():
                    with self.subTest(factory=label, case=name):
                        detail = api_request(
                            app, "GET", f"/api/novels/{novel_id}"
                        )
                        self.assertEqual(detail.status_code, 200, detail.text)
                        body = detail.json()
                        self.assertEqual(body["chapter_count"], expected)
                        self._assert_fenrir_capabilities(
                            body["capabilities"], has_index=has_index
                        )
                        self.assertEqual(body["counts"]["pending"], row_count)

                library = api_request(
                    app, "GET", "/api/library", params={"source": "fenrirealm"}
                )
                self.assertEqual(library.status_code, 200, library.text)
                items = {item["id"]: item for item in library.json()["items"]}
                for novel_id, (name, has_index, expected, row_count) in created.items():
                    with self.subTest(factory=label, case=name, view="library"):
                        item = items[novel_id]
                        self.assertEqual(item["chapter_count"], expected)
                        self._assert_fenrir_capabilities(
                            item["capabilities"], has_index=has_index
                        )
                        self.assertEqual(item["counts"]["pending"], row_count)


class SourceCoverBackfillTests(LibraryApiTestBase):
    """Bounded startup backfill for existing rows without cached covers."""

    PNG = b"\x89PNG\r\n\x1a\nbackfill-source"
    JPEG = b"\xff\xd8\xffbackfill-local"

    def _create(
        self, source_novel_id: str, cover_url: str | None
    ) -> str:
        row = self.context.novels.create(
            source="novelight",
            source_novel_id=source_novel_id,
            source_url=f"https://novelight.net/novel/{source_novel_id}",
            slug=f"backfill-{source_novel_id}",
            title=f"Backfill {source_novel_id}",
            cover_url=cover_url,
        )
        return row.id

    def test_backfill_is_bounded_idempotent_and_preserves_local_override(
        self,
    ) -> None:
        self.context.initialize()
        first_id = self._create("101", "https://novelight.net/cover/101.png")
        second_id = self._create("102", "https://novelight.net/cover/102.png")
        local_id = self._create("103", "https://novelight.net/cover/103.png")
        cached_id = self._create("104", "https://novelight.net/cover/104.png")
        self._create("105", None)
        local_row = store_local_cover(
            self.context,
            self.context.novels.require(local_id),
            self.JPEG,
            suffix=".jpg",
        )
        cached_row = store_source_cover(
            self.context,
            self.context.novels.require(cached_id),
            self.PNG,
            suffix=".png",
        )
        cached_source_path = cached_row.cover_source_path
        self.cover_result = (self.PNG, ".png")

        self.assertEqual(
            backfill_source_covers(
                self.context, fetcher=self.cover_fetcher, limit=1
            ),
            1,
        )
        self.assertEqual(
            self.cover_requests, ["https://novelight.net/cover/101.png"]
        )
        first_row = self.context.novels.require(first_id)
        self.assertIn("cover-source.png", first_row.cover_source_path or "")
        self.assertEqual(first_row.cover_path, first_row.cover_source_path)
        self.assertIsNone(
            self.context.novels.require(second_id).cover_source_path
        )

        self.assertEqual(
            backfill_source_covers(
                self.context, fetcher=self.cover_fetcher, limit=10
            ),
            1,
        )
        self.assertEqual(
            self.cover_requests,
            [
                "https://novelight.net/cover/101.png",
                "https://novelight.net/cover/102.png",
            ],
        )
        second_row = self.context.novels.require(second_id)
        self.assertIn("cover-source.png", second_row.cover_source_path or "")
        self.assertEqual(
            backfill_source_covers(
                self.context, fetcher=self.cover_fetcher, limit=10
            ),
            0,
        )
        self.assertEqual(len(self.cover_requests), 2)

        local_after = self.context.novels.require(local_id)
        self.assertEqual(local_after.cover_local_path, local_row.cover_local_path)
        self.assertEqual(local_after.cover_path, local_row.cover_local_path)
        self.assertIsNone(local_after.cover_source_path)
        cached_after = self.context.novels.require(cached_id)
        self.assertEqual(cached_after.cover_source_path, cached_source_path)
        self.assertEqual(cached_after.cover_path, cached_source_path)

        events = [
            event
            for event in self.context.events.events_after(0)
            if event.type == "library_changed"
        ]
        self.assertEqual(
            [event.novel_id for event in events], [first_id, second_id]
        )
        for event in events:
            self.assertEqual(
                json.loads(event.data_json),
                {"action": "cover", "origin": "source"},
            )

    def test_backfill_fetch_failure_is_non_fatal(self) -> None:
        self.context.initialize()
        first_id = self._create("201", "https://novelight.net/cover/201.png")
        second_id = self._create("202", "https://novelight.net/cover/202.png")
        seen: list[str] = []

        def fetcher(url: str) -> tuple[bytes, str] | None:
            seen.append(url)
            if url.endswith("201.png"):
                return None
            return self.PNG, ".png"

        with self.assertLogs(
            "service.wndownloader_service.presentation", level="INFO"
        ):
            stored = backfill_source_covers(
                self.context, fetcher=fetcher, limit=10
            )

        self.assertEqual(stored, 1)
        self.assertEqual(len(seen), 2)
        self.assertIsNone(
            self.context.novels.require(first_id).cover_source_path
        )
        self.assertIn(
            "cover-source.png",
            self.context.novels.require(second_id).cover_source_path or "",
        )

    def test_startup_backfill_caches_existing_rows(self) -> None:
        config = ServiceConfig.from_env(
            {
                DATA_DIR_ENV: str(self.temp_dir / "startup-data"),
                LOG_DIR_ENV: str(self.temp_dir / "startup-logs"),
                TOKEN_ENV: TOKEN,
            }
        )
        app = create_app(
            config,
            cover_fetcher=self.cover_fetcher,
            start_background=False,
        )
        context = app.state.context
        context.initialize()
        novel = context.novels.create(
            source="novelight",
            source_novel_id="301",
            source_url="https://novelight.net/novel/301",
            slug="startup-cover",
            title="Startup Cover",
            cover_url="https://novelight.net/cover/301.png",
        )
        self.cover_result = (self.PNG, ".png")

        async def run_lifespan() -> None:
            async with app.router.lifespan_context(app):
                thread = app.state.cover_backfill
                self.assertIsNotNone(thread)
                assert thread is not None
                await asyncio.to_thread(thread.join, 5.0)
                self.assertFalse(thread.is_alive())

        asyncio.run(run_lifespan())

        updated = context.novels.require(novel.id)
        self.assertIn("cover-source.png", updated.cover_source_path or "")
        self.assertEqual(
            self.cover_requests, ["https://novelight.net/cover/301.png"]
        )
        self.assertTrue(
            any(
                event.type == "library_changed"
                and event.novel_id == novel.id
                for event in context.events.events_after(0)
            )
        )
        context.close()


class StreamingTests(LibraryApiTestBase):
    def _attach_epub(self, novel_id: str, data: bytes) -> str:
        relative = f"novels/{novel_id}/novel.epub"
        self.context.files.atomic_write_bytes(relative, data)
        self.context.novels.update(novel_id, epub_path=relative)
        return relative

    def test_epub_streams_ranges_and_cover_content_type(self) -> None:
        novel = self.add_novel()
        data = b"PK\x03\x04fixture-epub-body"
        self._attach_epub(novel["id"], data)

        full = api_request(
            self.app, "GET", f"/api/novels/{novel['id']}/epub"
        )
        self.assertEqual(full.status_code, 200)
        self.assertEqual(full.content, data)
        self.assertEqual(full.headers["content-type"], "application/epub+zip")
        self.assertEqual(full.headers["accept-ranges"], "bytes")
        self.assertIn("inline", full.headers["content-disposition"])

        partial = api_request(
            self.app,
            "GET",
            f"/api/novels/{novel['id']}/epub",
            headers={"Range": "bytes=0-3"},
        )
        self.assertEqual(partial.status_code, 206)
        self.assertEqual(partial.content, data[:4])
        self.assertEqual(
            partial.headers["content-range"], f"bytes 0-3/{len(data)}"
        )

        suffix = api_request(
            self.app,
            "GET",
            f"/api/novels/{novel['id']}/epub",
            headers={"Range": "bytes=-4"},
        )
        self.assertEqual(suffix.status_code, 206)
        self.assertEqual(suffix.content, data[-4:])

        invalid = api_request(
            self.app,
            "GET",
            f"/api/novels/{novel['id']}/epub",
            headers={"Range": "bytes=999-"},
        )
        self.assertEqual(invalid.status_code, 416)
        self.assertEqual(
            invalid.headers["content-range"], f"bytes */{len(data)}"
        )

        cover = b"\x89PNG\r\n\x1a\nfixture-cover"
        cover_relative = f"novels/{novel['id']}/cover.png"
        self.context.files.atomic_write_bytes(cover_relative, cover)
        self.context.novels.update(novel["id"], cover_path=cover_relative)
        cover_response = api_request(
            self.app, "GET", f"/api/novels/{novel['id']}/cover"
        )
        self.assertEqual(cover_response.status_code, 200)
        self.assertEqual(cover_response.content, cover)
        self.assertEqual(cover_response.headers["content-type"], "image/png")

        no_epub = self.add_novel(source_novel_id="99", title="No EPUB")
        missing = api_request(
            self.app, "GET", f"/api/novels/{no_epub['id']}/epub"
        )
        self.assertEqual(missing.status_code, 404)
        no_cover = api_request(
            self.app, "GET", f"/api/novels/{no_epub['id']}/cover"
        )
        self.assertEqual(no_cover.status_code, 404)

    def test_traversal_paths_are_never_served(self) -> None:
        novel = self.add_novel()
        secret = self.temp_dir / "secret.epub"
        secret.write_bytes(b"outside-secret")
        self.context.novels.update(novel["id"], epub_path="../secret.epub")

        response = api_request(
            self.app, "GET", f"/api/novels/{novel['id']}/epub"
        )

        self.assertEqual(response.status_code, 404)
        self.assertNotIn(b"outside-secret", response.content)
        self.assertEqual(response.json()["code"], "not_found")


class SettingsAndPathsTests(LibraryApiTestBase):
    def test_settings_round_trip(self) -> None:
        empty = api_request(self.app, "GET", "/api/settings")
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.json(), {})

        patched = api_request(
            self.app,
            "PATCH",
            "/api/settings",
            json={
                "scheduler_enabled": True,
                "nested": {"limit": 50, "labels": ["a", "b"]},
            },
        )
        self.assertEqual(patched.status_code, 200, patched.text)
        self.assertTrue(patched.json()["scheduler_enabled"])
        self.assertEqual(patched.json()["nested"]["limit"], 50)

        current = api_request(self.app, "GET", "/api/settings")
        self.assertEqual(current.json(), patched.json())

        invalid = api_request(
            self.app, "PATCH", "/api/settings", json=["not", "an", "object"]
        )
        self.assertEqual(invalid.status_code, 422)

    def test_system_paths_are_reported(self) -> None:
        response = api_request(self.app, "GET", "/api/system/paths")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertTrue(body["database_path"].endswith("library.db"))
        self.assertTrue(body["novels_root"].endswith("novels"))
        self.assertEqual(body["data_dir"], str(self.context.config.data_dir))
        self.assertIn("logs", body["log_dir"])


class OpenApiTests(LibraryApiTestBase):
    def test_every_m5_library_route_is_documented(self) -> None:
        paths = self.app.openapi()["paths"]

        expected = {
            "/api/health": {"get"},
            "/api/library": {"get"},
            "/api/novels/preview": {"post"},
            "/api/novels": {"post"},
            "/api/novels/{novel_id}": {"get", "patch", "delete"},
            "/api/novels/{novel_id}/chapters": {"get"},
            "/api/novels/{novel_id}/check": {"post"},
            "/api/novels/{novel_id}/download": {"post"},
            "/api/novels/{novel_id}/update": {"post"},
            "/api/novels/{novel_id}/rebuild": {"post"},
            "/api/novels/{novel_id}/metadata": {"post"},
            "/api/novels/{novel_id}/epub": {"get"},
            "/api/novels/{novel_id}/cover": {"get"},
            "/api/novels/{novel_id}/cover/local": {"put", "delete"},
            "/api/novels/{novel_id}/cover/refresh": {"post"},
            "/api/novels/{novel_id}/css": {"put", "delete"},
            "/api/jobs": {"get"},
            "/api/jobs/{job_id}": {"get"},
            "/api/jobs/{job_id}/cancel": {"post"},
            "/api/events": {"get"},
            "/api/settings": {"get", "patch"},
            "/api/system/paths": {"get"},
            "/api/system/shutdown": {"post"},
        }

        for path, methods in expected.items():
            self.assertIn(path, paths)
            self.assertTrue(methods.issubset(paths[path]), path)

        schema = json.dumps(self.app.openapi())
        self.assertIn("NovelOut", schema)
        self.assertIn("DownloadRequest", schema)

        models = self.app.openapi()["components"]["schemas"]
        for model in ("NovelOut", "DuplicateNovelOut", "NovelPreviewOut"):
            chapter_count = models[model]["properties"]["chapter_count"]
            self.assertIn("anyOf", chapter_count)
            self.assertIn({"type": "null"}, chapter_count["anyOf"])


if __name__ == "__main__":
    unittest.main()
