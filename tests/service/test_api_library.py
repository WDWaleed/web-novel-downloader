"""Offline tests for the library, novel, chapter, settings, and stream routes."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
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
    store_source_cover,
)
from tests.service.api_helpers import (
    TOKEN,
    FakeAdapter,
    FakeFactory,
    api_request,
    fixture_metadata,
)


class LibraryApiTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.temp_dir, ignore_errors=True)
        self.factory = FakeFactory()
        self.app = create_app(
            self.config(), adapter_factory=self.factory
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

        real_app = create_app(self.config())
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


if __name__ == "__main__":
    unittest.main()
