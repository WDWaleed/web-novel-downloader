"""Range-safe file streaming for EPUB and cover downloads."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from service.wndownloader_service.api.errors import error_body

_CHUNK_SIZE = 64 * 1024
_SAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


def stream_file(
    path: Path,
    *,
    media_type: str,
    filename: str,
    range_header: str | None,
) -> StreamingResponse:
    """Stream ``path`` and honor a single HTTP ``Range`` request."""
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise HTTPException(status_code=404, detail="file is not available.") from exc

    selected = parse_range(range_header, size)
    if selected is None:
        start, end = 0, size - 1
        status_code = 200
        headers: dict[str, str] = {}
    else:
        start, end = selected
        status_code = 206
        headers = {"Content-Range": f"bytes {start}-{end}/{size}"}

    length = max(0, end - start + 1)
    headers["Accept-Ranges"] = "bytes"
    headers["Content-Length"] = str(length)
    headers["Content-Disposition"] = _content_disposition(filename)
    return StreamingResponse(
        _iter_file(path, start, length),
        status_code=status_code,
        media_type=media_type,
        headers=headers,
    )


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Parse one ``bytes=`` range or raise a 416 with the total size."""
    if header is None or not header.strip():
        return None
    value = header.strip()
    if not value.lower().startswith("bytes="):
        raise _unsatisfiable(size)

    spec = value[len("bytes=") :].strip()
    if not spec or "," in spec:
        raise _unsatisfiable(size)

    start_raw, separator, end_raw = spec.partition("-")
    if not separator:
        raise _unsatisfiable(size)

    if not start_raw:
        if not end_raw.isdigit():
            raise _unsatisfiable(size)
        suffix = int(end_raw)
        if suffix <= 0 or size == 0:
            raise _unsatisfiable(size)
        start = max(0, size - suffix)
        end = size - 1
    else:
        if not start_raw.isdigit():
            raise _unsatisfiable(size)
        start = int(start_raw)
        if start >= size:
            raise _unsatisfiable(size)
        if end_raw:
            if not end_raw.isdigit():
                raise _unsatisfiable(size)
            end = min(int(end_raw), size - 1)
            if start > end:
                raise _unsatisfiable(size)
        else:
            end = size - 1
    return start, end


def _iter_file(path: Path, start: int, length: int) -> Iterator[bytes]:
    remaining = length
    with path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _unsatisfiable(size: int) -> HTTPException:
    return HTTPException(
        status_code=416,
        detail=error_body(
            "validation_error",
            "the requested byte range cannot be satisfied.",
            details={"size": size},
        ),
        headers={"Content-Range": f"bytes */{size}"},
    )


def _content_disposition(filename: str) -> str:
    ascii_name = filename.encode("ascii", "ignore").decode("ascii") or "file"
    safe = _SAFE_FILENAME.sub("_", ascii_name).strip("._") or "file"
    return f'inline; filename="{safe}"'
