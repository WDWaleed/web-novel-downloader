"""Cover and EPUB presentation helpers shared by routes and the worker.

Covers follow a strict precedence: a user-uploaded local image wins over the
source image, and both win over the typographic fallback. The database keeps
the two candidate paths plus the active ``cover_path`` so removing a local
override can fall back without another network fetch. EPUB stylesheet
overrides are stored inside the novel directory so the worker never reads an
arbitrary path chosen outside the library.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import requests

from service.wndownloader_service.context import AppContext
from service.wndownloader_service.models import NovelRow

logger = logging.getLogger(__name__)

MAX_COVER_BYTES = 5 * 1024 * 1024
COVER_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36"
)

CoverFetcher = Callable[[str], tuple[bytes, str] | None]


def sniff_image_type(data: bytes) -> str | None:
    """Return a supported cover suffix from the image signature, if any."""
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


def fetch_remote_cover(
    url: str,
    *,
    session: requests.Session | None = None,
    timeout: float = 15.0,
    max_bytes: int = MAX_COVER_BYTES,
) -> tuple[bytes, str] | None:
    """Download one cover image and return ``(bytes, suffix)`` on success."""
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        return None
    client = session or requests
    headers = {
        "Accept": "image/avif,image/webp,image/png,image/jpeg,image/*;q=0.8",
        "User-Agent": USER_AGENT,
    }
    try:
        response = client.get(
            url, stream=True, timeout=timeout, headers=headers
        )
    except requests.RequestException as exc:
        logger.info("Cover download failed for %s: %s", url, exc)
        return None
    with response:
        if response.status_code != 200:
            logger.info(
                "Cover download returned HTTP %s for %s.",
                response.status_code,
                url,
            )
            return None
        content_type = response.headers.get("content-type", "").lower()
        if content_type and "text/html" in content_type:
            logger.info("Cover URL returned HTML instead of an image: %s", url)
            return None
        declared = response.headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > max_bytes:
                    logger.info("Cover exceeds %s bytes: %s", max_bytes, url)
                    return None
            except ValueError:
                pass
        chunks: list[bytes] = []
        total = 0
        try:
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    logger.info("Cover exceeds %s bytes: %s", max_bytes, url)
                    return None
                chunks.append(chunk)
        except requests.RequestException as exc:
            logger.info("Cover download failed for %s: %s", url, exc)
            return None
    data = b"".join(chunks)
    suffix = sniff_image_type(data)
    if suffix is None:
        logger.info("Cover response is not a supported image: %s", url)
        return None
    return data, suffix


def store_local_cover(
    context: AppContext,
    novel: NovelRow,
    data: bytes,
    *,
    suffix: str,
) -> NovelRow:
    """Store the user's local override and make it the active cover."""
    _drop_replaced_cover(context, novel.cover_local_path, suffix)
    path = context.files.write_cover(
        novel.id, data, suffix=suffix, variant="cover-local"
    )
    relative = context.files.relative(path)
    updated = context.novels.update(
        novel.id,
        cover_local_path=relative,
        cover_path=relative,
    )
    return updated or novel


def store_source_cover(
    context: AppContext,
    novel: NovelRow,
    data: bytes,
    *,
    suffix: str,
) -> NovelRow:
    """Store the source cover while keeping a local override on top."""
    _drop_replaced_cover(context, novel.cover_source_path, suffix)
    path = context.files.write_cover(
        novel.id, data, suffix=suffix, variant="cover-source"
    )
    source = context.files.relative(path)
    local = novel.cover_local_path
    if local and not _exists(context, local):
        local = None
    active = local or source
    updated = context.novels.update(
        novel.id,
        cover_local_path=local,
        cover_source_path=source,
        cover_path=active,
    )
    return updated or novel


def cache_source_cover(
    context: AppContext,
    novel: NovelRow,
    *,
    fetcher: CoverFetcher = fetch_remote_cover,
) -> NovelRow | None:
    """Best-effort download and store of ``novel.cover_url``.

    Returns the updated row when a source cover was stored, otherwise ``None``
    while leaving the novel unchanged. Invalid URLs and fetch/store failures are
    logged and never fail the caller.
    """
    raw_url = (novel.cover_url or "").strip()
    if not raw_url:
        return None
    parts = urlsplit(raw_url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        logger.info(
            "Skipping non-HTTP(S) source cover URL for %s: %s",
            novel.id,
            raw_url,
        )
        return None
    try:
        fetched = fetcher(raw_url)
    except Exception:
        logger.exception("Source cover download failed for %s.", novel.id)
        return None
    if fetched is None:
        logger.info("Could not cache the source cover for %s.", novel.id)
        return None
    data, suffix = fetched
    try:
        return store_source_cover(context, novel, data, suffix=suffix)
    except Exception:
        logger.exception("Could not store the source cover for %s.", novel.id)
        return None


def backfill_source_covers(
    context: AppContext,
    *,
    fetcher: CoverFetcher = fetch_remote_cover,
    limit: int = 25,
) -> int:
    """Cache missing source covers for existing novels in one bounded pass.

    Rows with a local override or an already cached source cover are excluded,
    which keeps the pass idempotent and preserves local precedence. Each stored
    cover emits a ``library_changed`` event. Returns the number stored.
    """
    stored = 0
    rows = context.novels.list_missing_source_covers(limit=limit)
    for novel in rows:
        updated = cache_source_cover(context, novel, fetcher=fetcher)
        if updated is None:
            continue
        stored += 1
        context.events.append(
            "library_changed",
            novel_id=novel.id,
            data={"action": "cover", "origin": "source"},
        )
    return stored


def remove_local_cover(context: AppContext, novel: NovelRow) -> NovelRow:
    """Delete the local override and fall back to the source cover."""
    if novel.cover_local_path:
        _delete(context, novel.cover_local_path)
    source = novel.cover_source_path
    if source and not _exists(context, source):
        source = None
    updated = context.novels.update(
        novel.id,
        cover_local_path=None,
        cover_source_path=source,
        cover_path=source,
    )
    return updated or novel


def store_css(context: AppContext, novel: NovelRow, content: str) -> NovelRow:
    """Store a per-novel EPUB stylesheet override atomically."""
    path = context.files.write_override_css(novel.id, content)
    updated = context.novels.update(
        novel.id, css_path=context.files.relative(path)
    )
    return updated or novel


def remove_css(context: AppContext, novel: NovelRow) -> NovelRow:
    """Delete the stylesheet override and fall back to the bundled stylesheet."""
    if novel.css_path:
        _delete(context, novel.css_path)
    updated = context.novels.update(novel.id, css_path=None)
    return updated or novel


def _drop_replaced_cover(
    context: AppContext, previous: str | None, suffix: str
) -> None:
    if previous is None:
        return
    if Path(previous).suffix.casefold() != suffix.casefold():
        _delete(context, previous)


def _exists(context: AppContext, relative: str) -> bool:
    try:
        return context.files.resolve(relative).is_file()
    except Exception:
        return False


def _delete(context: AppContext, relative: str) -> None:
    try:
        context.files.delete_relative(relative)
    except Exception:
        logger.warning("Could not delete presentation file %s.", relative)
