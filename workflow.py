"""Shared CLI workflow rules and EPUB-scope helpers.

The capability table is the single source of truth for which workflow flags a
source supports. Validation must run before any network or browser work so an
unsupported combination fails fast instead of after a partial download.
"""

from __future__ import annotations

import os
from typing import Optional

import config
from epub_builder import get_saved_chapter_files
from manifest import NovelManifest, load_manifest
from utils import extract_novel_slug, resolve_output_dir, slugify

EPUB_SCOPE_SELECTED = "selected"
EPUB_SCOPE_LIBRARY = "library"
EPUB_SCOPES = (EPUB_SCOPE_SELECTED, EPUB_SCOPE_LIBRARY)

# Background/service updates compile the whole saved library, not just the
# chapters touched by one incremental update.
SERVICE_EPUB_SCOPE = EPUB_SCOPE_LIBRARY

SOURCE_CAPABILITIES: dict[str, dict[str, bool]] = {
    "novelight": {
        "build_only": True,
        "list_only": True,
        "volumes": True,
        "free_only": True,
        "start": True,
        "max": True,
    },
    "fenrirealm": {
        "build_only": True,
        "list_only": False,
        "volumes": False,
        "free_only": False,
        "start": True,
        "max": True,
    },
    "royalroad": {
        "build_only": True,
        "list_only": True,
        "volumes": False,
        "free_only": False,
        "start": True,
        "max": True,
    },
}

_EXPLICIT_FLAG_CAPABILITIES = {
    "--build-only": "build_only",
    "--list-only": "list_only",
    "--include-locked": "free_only",
    "--volumes": "volumes",
    "--start-chapter": "start",
    "--start": "start",
    "-s": "start",
    "--max-chapters": "max",
    "--chapters": "max",
    "-n": "max",
}

_COVER_CANDIDATES = ("cover.jpg", "cover.jpeg", "cover.png", "cover.webp")


def detect_explicit_capabilities(argv: list[str]) -> frozenset[str]:
    """Return capability names the user explicitly selected on the command line."""
    found: set[str] = set()
    for token in argv:
        name = str(token).split("=", 1)[0]
        capability = _EXPLICIT_FLAG_CAPABILITIES.get(name)
        if capability:
            found.add(capability)
    return frozenset(found)


def parse_volume_filter(raw: Optional[str]) -> Optional[set[int]]:
    """Parse ``--volumes`` into positive integers, rejecting invalid tokens."""
    if raw is None:
        return None
    tokens = [token.strip() for token in str(raw).split(",")]
    if not tokens or any(not token for token in tokens):
        raise ValueError(
            "--volumes must be a comma-separated list of positive integers, "
            "e.g. '1,2,3'."
        )

    volumes: set[int] = set()
    for token in tokens:
        if not token.isdigit() or int(token) < 1:
            raise ValueError(
                f"--volumes token {token!r} is invalid; use positive integers "
                "such as '1,2,3'."
            )
        volumes.add(int(token))
    return volumes


def validate_workflow(args) -> None:
    """Reject unsupported workflow combinations before any network work."""
    source = getattr(args, "source", "novelight")
    capabilities = SOURCE_CAPABILITIES.get(source)
    if capabilities is None:
        raise ValueError(f"Unknown source {source!r}.")

    if getattr(args, "list_only", False) and not capabilities["list_only"]:
        raise ValueError(
            f"--list-only is not supported for source {source!r}; "
            "use --info to inspect metadata and chapters."
        )
    if getattr(args, "build_only", False) and not capabilities["build_only"]:
        raise ValueError(f"--build-only is not supported for source {source!r}.")
    if getattr(args, "volumes", None) and not capabilities["volumes"]:
        raise ValueError(f"--volumes is not supported for source {source!r}.")

    explicit = getattr(args, "explicit_capabilities", frozenset())
    if "free_only" in explicit and not capabilities["free_only"]:
        raise ValueError(
            f"--include-locked is not supported for source {source!r}; "
            "the source does not expose locked chapters."
        )

    start = getattr(args, "start_chapter", 1)
    if start < 1:
        raise ValueError("--start-chapter must be at least 1.")
    max_chapters = getattr(args, "max_chapters", 0)
    if max_chapters < 0:
        raise ValueError("--max-chapters must be 0 (all) or a positive integer.")

    scope = getattr(args, "epub_scope", None)
    if scope is not None and scope not in EPUB_SCOPES:
        raise ValueError(
            f"--epub-scope must be one of {EPUB_SCOPE_SELECTED!r} or "
            f"{EPUB_SCOPE_LIBRARY!r}."
        )
    if scope == EPUB_SCOPE_SELECTED and getattr(args, "build_only", False):
        raise ValueError(
            "--epub-scope selected cannot be combined with --build-only; "
            "build-only compiles the saved library."
        )

    if (
        source == "novelight"
        and not getattr(args, "build_only", False)
        and not getattr(args, "fetch_info", False)
        and str(getattr(args, "book_id", config.BOOK_ID)) != str(config.BOOK_ID)
        and not getattr(args, "url", None)
    ):
        missing = []
        if getattr(args, "title", None) is None:
            missing.append("--title")
        if str(getattr(args, "first_chapter_id", "")) == str(
            config.FIRST_CHAPTER_ID
        ):
            missing.append("--first-chapter-id")
        if missing:
            raise ValueError(
                "Novelight --book-id without --url cannot discover metadata "
                f"or the pagination start; pass {' and '.join(missing)} "
                "(or pass --url)."
            )


def find_existing_cover(output_dir: str) -> Optional[str]:
    """Return an existing cover file in ``output_dir`` if one is present."""
    for candidate in _COVER_CANDIDATES:
        path = os.path.join(output_dir, candidate)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    return None


def prepare_library(
    args,
    *,
    source: str,
    default_slug: str,
    default_title: str = "",
    default_author: str = "",
) -> Optional[NovelManifest]:
    """Resolve a build-only output directory and fill metadata without network.

    Metadata priority: explicit CLI values, then the existing manifest, then
    source defaults. If no title can be resolved, raise a clear error instead of
    compiling an EPUB with another novel's metadata.
    """
    slug = extract_novel_slug(
        url=getattr(args, "url", None),
        title=getattr(args, "title", None),
        default_slug=default_slug,
    )
    args.output_dir = resolve_output_dir(
        getattr(args, "output_dir", None), slug
    )

    manifest = load_manifest(args.output_dir)
    if manifest is not None:
        if getattr(args, "title", None) is None and manifest.title:
            args.title = manifest.title
        if getattr(args, "author", None) is None and manifest.author:
            args.author = manifest.author
        if not getattr(args, "url", None) and manifest.source_url:
            args.url = manifest.source_url

    if getattr(args, "title", None) is None and default_title:
        args.title = default_title
    if getattr(args, "author", None) is None and default_author:
        args.author = default_author

    if getattr(args, "title", None) is None:
        raise ValueError(
            f"--build-only for {source} requires --title or an existing "
            f"manifest.json in {args.output_dir}; no metadata fetch is performed."
        )
    if getattr(args, "author", None) is None:
        args.author = "Unknown"
    if getattr(args, "epub_filename", None) is None:
        args.epub_filename = f"{slugify(args.title)}.epub"
    if getattr(args, "cover", None) is None:
        args.cover = find_existing_cover(args.output_dir)

    return manifest


def resolve_epub_scope(args) -> str:
    """Resolve the effective EPUB scope for this run.

    Normal filtered runs default to ``selected``. ``--build-only`` defaults to
    ``library``. An explicit value always wins unless it contradicts build-only.
    """
    scope = getattr(args, "epub_scope", None)
    build_only = bool(getattr(args, "build_only", False))
    if scope is None:
        return EPUB_SCOPE_LIBRARY if build_only else EPUB_SCOPE_SELECTED
    if scope == EPUB_SCOPE_SELECTED and build_only:
        raise ValueError(
            "--epub-scope selected cannot be combined with --build-only; "
            "build-only compiles the saved library."
        )
    return scope


def select_epub_files(
    scope: str,
    chapters_dir: str,
    selected_files: list[str],
) -> list[str]:
    """Return the chapter file set for the requested EPUB scope.

    ``selected`` keeps this run's chapters in download order; ``library`` reads
    every saved chapter in positional order. Missing or empty files are dropped.
    """
    if scope == EPUB_SCOPE_LIBRARY:
        candidates = get_saved_chapter_files(chapters_dir)
    else:
        candidates = list(selected_files)

    ordered: list[str] = []
    seen: set[str] = set()
    for path in candidates:
        absolute = os.path.abspath(path)
        if absolute in seen:
            continue
        if not os.path.isfile(path) or os.path.getsize(path) <= 0:
            continue
        seen.add(absolute)
        ordered.append(path)
    return ordered
