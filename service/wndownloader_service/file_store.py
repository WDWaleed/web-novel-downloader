"""Path-safe, atomic file access under the injected library root.

The desktop UI never touches these files directly. Routes stream them only after
:meth:`FileStore.resolve` proves the canonical path stays inside the library
root; job writers use the same resolver so ``..`` and absolute paths cannot
escape it.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

from service.wndownloader_service.core.errors import FilesystemError

_SAFE_ID = re.compile(r"[^A-Za-z0-9._-]+")


class FileStore:
    """Resolve and atomically write novel files below one library root."""

    def __init__(self, library_root: str | Path) -> None:
        self.library_root = Path(library_root).expanduser().resolve()
        self.novels_root = self.library_root / "novels"

    def ensure_library(self) -> None:
        """Create the library and novels roots."""
        self.novels_root.mkdir(parents=True, exist_ok=True)

    def novel_dir(self, novel_id: str) -> Path:
        """Return the canonical directory for ``novel_id``."""
        _validate_component(novel_id)
        path = (self.novels_root / novel_id).resolve()
        self._require_inside(path)
        return path

    def ensure_novel_dir(self, novel_id: str) -> Path:
        path = self.novel_dir(novel_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def novel_relative_dir(self, novel_id: str) -> str:
        return f"novels/{novel_id}"

    def resolve(self, relative: str | Path) -> Path:
        """Resolve a library-relative path and reject any escape from the root."""
        raw = Path(str(relative))
        if raw.is_absolute():
            raise FilesystemError(
                "absolute paths are not allowed in the library.",
                details={"path": str(relative)},
            )
        if any(part == ".." for part in raw.parts):
            raise FilesystemError(
                "path traversal is not allowed in the library.",
                details={"path": str(relative)},
            )
        candidate = (self.library_root / raw).resolve()
        self._require_inside(candidate)
        return candidate

    def relative(self, path: str | Path) -> str:
        """Return a POSIX path relative to the library root."""
        candidate = Path(path).resolve()
        self._require_inside(candidate)
        return candidate.relative_to(self.library_root).as_posix()

    def is_inside(self, path: str | Path) -> bool:
        try:
            candidate = Path(path).resolve()
        except OSError:
            return False
        return candidate.is_relative_to(self.library_root)

    def atomic_write_bytes(self, relative: str | Path, data: bytes) -> Path:
        """Write ``data`` atomically and return the canonical path."""
        destination = self.resolve(relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=destination.parent,
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary = handle.name
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        except OSError as exc:
            if temporary:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
            raise FilesystemError(
                f"could not write {relative}: {exc}",
                details={"path": str(relative)},
            ) from exc
        return destination

    def atomic_write_text(
        self, relative: str | Path, text: str, *, encoding: str = "utf-8"
    ) -> Path:
        return self.atomic_write_bytes(relative, text.encode(encoding))

    def write_chapter(
        self,
        novel_id: str,
        ordinal: int,
        source_chapter_id: str,
        html: str,
        *,
        encoding: str = "utf-8",
    ) -> Path:
        """Write one chapter below ``novels/<id>/chapters`` atomically."""
        safe_id = _SAFE_ID.sub("_", source_chapter_id).strip("._") or "chapter"
        relative = (
            f"{self.novel_relative_dir(novel_id)}/chapters/"
            f"{ordinal:04d}-{safe_id[:80]}.html"
        )
        return self.atomic_write_text(relative, html, encoding=encoding)

    def write_epub(self, novel_id: str, filename: str, data: bytes) -> Path:
        safe_name = _SAFE_ID.sub("_", Path(filename).name).strip("._") or "novel.epub"
        if not safe_name.casefold().endswith(".epub"):
            safe_name += ".epub"
        return self.atomic_write_bytes(
            f"{self.novel_relative_dir(novel_id)}/{safe_name}", data
        )

    def write_cover(
        self,
        novel_id: str,
        data: bytes,
        *,
        suffix: str = ".jpg",
        variant: str = "cover",
    ) -> Path:
        safe_suffix = suffix if re.fullmatch(r"\.[A-Za-z0-9]{1,8}", suffix) else ".jpg"
        safe_variant = _SAFE_ID.sub("_", variant).strip("._") or "cover"
        return self.atomic_write_bytes(
            f"{self.novel_relative_dir(novel_id)}/"
            f"{safe_variant}{safe_suffix.casefold()}",
            data,
        )

    def write_override_css(self, novel_id: str, text: str) -> Path:
        """Store a per-novel EPUB stylesheet override below ``styles``."""
        return self.atomic_write_text(
            f"{self.novel_relative_dir(novel_id)}/styles/override.css", text
        )

    def delete_relative(self, relative: str | Path) -> bool:
        """Delete one file or directory inside the library."""
        target = self.resolve(relative)
        if not target.exists():
            return False
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return True

    def delete_novel(self, novel_id: str) -> bool:
        """Delete a novel directory after canonical containment checks."""
        target = self.novel_dir(novel_id)
        if target.parent != self.novels_root.resolve():
            raise FilesystemError(
                "refusing to delete a directory outside novels/.",
                details={"path": str(target)},
            )
        if not target.exists():
            return False
        shutil.rmtree(target)
        return True

    def _require_inside(self, path: Path) -> None:
        if not path.is_relative_to(self.library_root):
            raise FilesystemError(
                "path escapes the library root.",
                details={"path": str(path)},
            )


def _validate_component(value: str) -> None:
    if (
        not value
        or value in {".", ".."}
        or value != Path(value).name
        or "\\" in value
        or "/" in value
        or "\x00" in value
    ):
        raise FilesystemError(
            "invalid novel id for a filesystem path.",
            details={"novel_id": value},
        )
