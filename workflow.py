"""Shared CLI workflow rules and EPUB-scope helpers.

The capability table is the single source of truth for which workflow flags a
source supports. Validation must run before any network or browser work so an
unsupported combination fails fast instead of after a partial download.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from rich.console import Console
from rich.panel import Panel

import config
import source_config
from epub_builder import build_epub, get_saved_chapter_files
from manifest import NovelManifest, load_manifest
from utils import extract_novel_slug, resolve_output_dir, slugify

logger = logging.getLogger(__name__)

EPUB_SCOPE_SELECTED = "selected"
EPUB_SCOPE_LIBRARY = "library"
EPUB_SCOPES = (EPUB_SCOPE_SELECTED, EPUB_SCOPE_LIBRARY)

# Background/service updates compile the whole saved library, not just the
# chapters touched by one incremental update.
SERVICE_EPUB_SCOPE = EPUB_SCOPE_LIBRARY

SOURCE_CAPABILITIES: dict[str, dict[str, bool]] = {
    name: entry.capabilities.as_dict()
    for name, entry in source_config.SOURCE_CONFIGS.items()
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


def parse_volume_filter(raw: str | None) -> set[int] | None:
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
    source_entry = source_config.SOURCE_CONFIGS.get(source)
    if source_entry is None:
        raise ValueError(f"Unknown source {source!r}.")
    capabilities = source_entry.capabilities

    check_updates = bool(getattr(args, "check_updates", False))
    new_only = bool(getattr(args, "new_only", False))

    if (check_updates or new_only) and not capabilities.updates:
        flag = "--check-updates" if check_updates else "--new-only"
        raise ValueError(
            f"unsupported_capability: {flag} is not supported for source "
            f"{source!r}; Fenrir Realm exposes only sequential chapter "
            "numbers and no stable chapter index, so updates cannot be "
            "compared. Use a normal download or --build-only instead."
        )
    if check_updates and new_only:
        raise ValueError(
            "--check-updates and --new-only are mutually exclusive; run the "
            "check first, then request the delta."
        )
    if (check_updates or new_only) and getattr(args, "build_only", False):
        raise ValueError(
            "--check-updates/--new-only cannot be combined with --build-only; "
            "both update modes fetch the remote chapter index."
        )
    if (check_updates or new_only) and getattr(args, "list_only", False):
        raise ValueError(
            "--check-updates/--new-only cannot be combined with --list-only."
        )
    if (check_updates or new_only) and getattr(args, "fetch_info", False):
        raise ValueError(
            "--check-updates/--new-only cannot be combined with --info."
        )

    reset_profile = bool(getattr(args, "reset_profile", False))
    open_login = bool(getattr(args, "open_login", False))
    if reset_profile and open_login:
        raise ValueError(
            "--reset-profile and --open-login are mutually exclusive."
        )
    if reset_profile or open_login:
        if not source_entry.browser_profile:
            raise ValueError(
                f"unsupported_capability: source {source!r} does not use a "
                "persistent browser profile."
            )
        conflicts = [
            flag
            for flag, enabled in (
                ("--build-only", getattr(args, "build_only", False)),
                ("--list-only", getattr(args, "list_only", False)),
                ("--check-updates", check_updates),
                ("--new-only", new_only),
                ("--info", getattr(args, "fetch_info", False)),
            )
            if enabled
        ]
        if conflicts:
            raise ValueError(
                "--reset-profile/--open-login cannot be combined with "
                f"{', '.join(conflicts)}; profile commands exit without "
                "downloading."
            )
    if getattr(args, "profile_dir", None) and not source_entry.browser_profile:
        raise ValueError(
            f"unsupported_capability: --profile-dir is not supported for "
            f"source {source!r}; it has no persistent browser profile."
        )

    if getattr(args, "list_only", False) and not capabilities.list_only:
        raise ValueError(
            f"--list-only is not supported for source {source!r}; "
            "use --info to inspect metadata and chapters."
        )
    if getattr(args, "build_only", False) and not capabilities.build_only:
        raise ValueError(f"--build-only is not supported for source {source!r}.")
    if getattr(args, "volumes", None) and not capabilities.volumes:
        raise ValueError(f"--volumes is not supported for source {source!r}.")

    explicit: frozenset[str] = getattr(
        args, "explicit_capabilities", frozenset()
    )
    if "free_only" in explicit and not capabilities.free_only:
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
    if scope == EPUB_SCOPE_SELECTED and (
        getattr(args, "build_only", False) or new_only
    ):
        raise ValueError(
            "--epub-scope selected cannot be combined with --build-only or "
            "--new-only; both compile the saved library."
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


def find_existing_cover(output_dir: str) -> str | None:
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
) -> NovelManifest | None:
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
    new_only = bool(getattr(args, "new_only", False))
    if scope is None:
        return EPUB_SCOPE_LIBRARY if (build_only or new_only) else EPUB_SCOPE_SELECTED
    if scope == EPUB_SCOPE_SELECTED and (build_only or new_only):
        raise ValueError(
            "--epub-scope selected cannot be combined with --build-only or "
            "--new-only; both compile the saved library."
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


@dataclass(frozen=True, slots=True)
class RunContext:
    """Resolved metadata and paths shared by every adapter's setup phase."""

    source: str
    slug: str
    output_dir: str
    chapters_dir: str
    title: str
    author: str
    epub_filename: str
    cover_path: str | None


@dataclass(frozen=True, slots=True)
class EpubMetadata:
    """Explicit metadata passed to the shared EPUB finalizer."""

    title: str
    author: str
    filename: str
    language: str = "en"
    description: str | None = None
    cover_image: str | None = None
    css_file: str | None = None
    use_volumes: bool = False


def resolve_run_context(
    args,
    *,
    source: str,
    default_slug: str | None = None,
    default_title: str = "",
    default_author: str = "",
    discovered_title: str | None = None,
    discovered_author: str | None = None,
    url: str | None = None,
) -> RunContext:
    """Resolve metadata defaults, slug, output directory, and cover path.

    Priority is explicit CLI values, then discovered metadata, then the
    source's defaults. The helper mutates ``args`` the same way the adapters
    used to so existing direct-call tests keep working.
    """
    if getattr(args, "title", None) is None and discovered_title:
        args.title = discovered_title
    if getattr(args, "author", None) is None and discovered_author:
        args.author = discovered_author
    if getattr(args, "title", None) is None and default_title:
        args.title = default_title
    if getattr(args, "author", None) is None:
        args.author = default_author or "Unknown"

    slug = extract_novel_slug(
        url=url if url is not None else getattr(args, "url", None),
        title=getattr(args, "title", None),
        default_slug=default_slug,
    )
    args.output_dir = resolve_output_dir(
        getattr(args, "output_dir", None), slug
    )
    if getattr(args, "epub_filename", None) is None:
        args.epub_filename = f"{slugify(args.title or slug)}.epub"

    return RunContext(
        source=source,
        slug=slug,
        output_dir=args.output_dir,
        chapters_dir=os.path.join(args.output_dir, "chapters"),
        title=args.title,
        author=args.author,
        epub_filename=args.epub_filename,
        cover_path=getattr(args, "cover", None),
    )


def resolve_cover(
    args,
    *,
    cover_url: str | None,
    download: Callable[..., str | None],
    browser_context: Any = None,
    fallback_to_existing: bool = True,
    source: str = "",
) -> str | None:
    """Resolve an explicit cover, download the parsed URL, or reuse a local file.

    ``download`` is injected by each adapter so module-level patches continue
    to intercept the shared cover phase.
    """
    explicit_cover = getattr(args, "cover", None)
    if explicit_cover:
        return explicit_cover

    cover_path: str | None = None
    if cover_url:
        label = f"{source} " if source else ""
        try:
            cover_path = download(
                cover_url=cover_url,
                dest_dir=args.output_dir,
                force=bool(getattr(args, "force", False)),
                browser_context=browser_context,
            )
        except Exception as exc:
            logger.warning(
                "Failed to download %scover image: %s", label, exc
            )

    if cover_path:
        args.cover = cover_path
        return cover_path

    if fallback_to_existing:
        existing = find_existing_cover(args.output_dir)
        if existing:
            args.cover = existing
        return existing
    return None


def finalize_epub(
    args,
    chapters_dir: str,
    *,
    selected_files: Sequence[str] | None = None,
    metadata: EpubMetadata | None = None,
    build: Callable[..., str] | None = None,
    console: Console | None = None,
) -> str | None:
    """Compile the requested EPUB scope, print the result, or return ``None``.

    Adapters pass their module-level ``build_epub`` and console so existing
    patch points in tests remain effective.
    """
    args.epub_path = None
    if getattr(args, "no_epub", False):
        logger.info("Skipping EPUB creation (--no-epub specified).")
        return None

    epub_scope = resolve_epub_scope(args)
    saved_files = select_epub_files(
        epub_scope, chapters_dir, list(selected_files or [])
    )
    logger.debug(
        "EPUB scope %s selected %d chapter file(s).",
        epub_scope,
        len(saved_files),
    )
    if not saved_files:
        logger.warning(
            "No chapter files found for EPUB scope %r in %s. "
            "EPUB cannot be created.",
            epub_scope,
            chapters_dir,
        )
        return None

    if metadata is None:
        metadata = EpubMetadata(
            title=getattr(args, "title", "") or "",
            author=getattr(args, "author", "") or "",
            filename=getattr(args, "epub_filename", "") or "",
            language=getattr(args, "lang", "en") or "en",
            cover_image=getattr(args, "cover", None),
            css_file=getattr(args, "css", None),
        )

    output = console or Console(highlight=False, legacy_windows=False)
    builder = build or build_epub
    logger.info(
        "Found %d saved chapter file(s). Generating EPUB...", len(saved_files)
    )
    try:
        with output.status(
            "[bold green]Compiling EPUB with Pandoc...[/bold green]",
            spinner="dots",
        ):
            epub_path = builder(
                chapter_files=saved_files,
                output_dir=args.output_dir,
                epub_filename=metadata.filename,
                book_title=metadata.title,
                book_author=metadata.author,
                book_language=metadata.language,
                book_description=metadata.description,
                cover_image=metadata.cover_image,
                css_file=metadata.css_file,
                use_volumes=metadata.use_volumes,
            )

        output.print()
        output.print(
            Panel(
                f"[bold green]EPUB created successfully![/bold green]\n\n"
                f"[dim]Location :[/dim]  [cyan]{epub_path}[/cyan]\n"
                f"[dim]Chapters :[/dim]  [yellow]{len(saved_files)}[/yellow]",
                title="[bold green]SUCCESS[/bold green]",
                border_style="green",
                padding=(1, 4),
            )
        )
        output.print()
        args.epub_path = epub_path
        return epub_path
    except Exception as exc:
        logger.error("Failed to build EPUB: %s", exc)
        raise
