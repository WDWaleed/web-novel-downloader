"""Royal Road download orchestration.

M5.1 implements the end-to-end flow: fetch the fiction page, parse metadata
and the table of contents, download chapter pages with source-local pacing,
and save chapters through the shared HTML/EPUB-compatible pipeline.

EPUB assembly is wired in M6.1; this module only produces chapter files.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

# Match the other source orchestrators: Rich spinners use box-drawing and
# braille glyphs that cp1252 consoles cannot encode.
if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if _stream and hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.table import Table

from epub_builder import (
    build_epub,
    get_chapter_write_path,
    save_chapter_file,
)
from fetcher import download_cover_image
from manifest import ChapterLocation, ManifestStore
from parser import Chapter as SharedChapter
from parser import ChapterMeta as SharedChapterMeta
from results import ChapterResult, DownloadStatus, RunReport, render_status
from royalroad.fetcher import (
    RoyalRoadChallengeError,
    fetch_chapter_page,
    fetch_fiction_page,
    get_active_browser_context,
    wait_between_chapter_requests,
)
from royalroad.parser import (
    RoyalRoadChapter,
    RoyalRoadChapterMeta,
    RoyalRoadChapterNavigation,
    RoyalRoadNovelInfo,
    parse_royalroad_chapter,
    parse_royalroad_chapter_index,
    parse_royalroad_chapter_navigation,
    parse_royalroad_fiction_info,
    parse_royalroad_url,
)
from utils import extract_novel_slug, resolve_output_dir, slugify
from workflow import (
    prepare_library,
    resolve_epub_scope,
    select_epub_files,
)

console = Console(highlight=False)
logger = logging.getLogger(__name__)


def fetch_royalroad_details(
    url: str,
    *,
    fallback: bool = False,
    headless: bool | None = None,
) -> tuple[RoyalRoadNovelInfo, list[RoyalRoadChapterMeta]]:
    """Fetch a fiction page and parse its metadata and reading-order TOC.

    When ``fallback`` is true, challenge responses are retried through the
    Playwright browser fallback.

    Raises:
        ValueError: If ``url`` is not a Royal Road fiction/chapter URL.
        RoyalRoadChallengeError: If Royal Road serves an anti-bot interstitial.
    """
    ref = parse_royalroad_url(url)
    if ref is None:
        raise ValueError(f"not a Royal Road fiction URL: {url!r}")

    html = fetch_fiction_page(
        ref.fiction_url, fallback=fallback, headless=headless
    )
    info = parse_royalroad_fiction_info(html, ref.fiction_url)
    chapters = parse_royalroad_chapter_index(html, info.url)
    return info, chapters


def filter_royalroad_chapters(
    chapters: list[RoyalRoadChapterMeta],
    start_chapter: int = 1,
    max_chapters: int = 0,
) -> list[RoyalRoadChapterMeta]:
    """Slice a Royal Road chapter index using the shared 1-based semantics."""
    result = list(chapters)

    if start_chapter > 1:
        result = result[max(0, start_chapter - 1):]

    if max_chapters > 0:
        result = result[:max_chapters]

    return result


def _is_chapter_cached(
    ordinal: int,
    chapters_dir: str,
    *,
    chapter_id: str = "",
    manifest: ManifestStore | None = None,
) -> bool:
    """Return True when a chapter is cached and still matches its manifest record."""
    if manifest is not None:
        return manifest.is_complete(chapter_id)

    path = get_chapter_write_path(
        ordinal, output_dir=chapters_dir, use_volumes=False
    )
    return os.path.isfile(path) and os.path.getsize(path) > 0


def _resolve_metadata(
    args: argparse.Namespace, info: RoyalRoadNovelInfo
) -> None:
    """Fill unset title/author/EPUB filename defaults from fiction metadata."""
    if getattr(args, "title", None) is None and info.title:
        args.title = info.title
    if getattr(args, "author", None) is None and info.author:
        args.author = info.author
    if getattr(args, "title", None) is None:
        args.title = info.fiction_slug or "Royal Road Fiction"
    if getattr(args, "author", None) is None:
        args.author = "Unknown"
    if getattr(args, "epub_filename", None) is None:
        args.epub_filename = f"{slugify(args.title)}.epub"


def _resolve_cover(
    args: argparse.Namespace, info: RoyalRoadNovelInfo
) -> str | None:
    """Resolve an explicit cover or download the parsed fiction cover."""
    explicit_cover = getattr(args, "cover", None)
    if explicit_cover:
        return explicit_cover
    if not info.cover_url:
        return None

    try:
        cover_path = download_cover_image(
            cover_url=info.cover_url,
            dest_dir=args.output_dir,
            force=bool(getattr(args, "force", False)),
            browser_context=get_active_browser_context(),
        )
    except Exception as exc:
        logger.warning("Failed to download Royal Road cover image: %s", exc)
        return None

    if cover_path and not getattr(args, "cover", None):
        args.cover = cover_path
    return cover_path


def _to_shared_chapter(
    chapter: RoyalRoadChapter,
    navigation: RoyalRoadChapterNavigation | None,
) -> SharedChapter:
    """Adapt a parsed Royal Road chapter to the shared save/EPUB chapter type."""
    meta = chapter.meta
    title = chapter.title or meta.title or f"Chapter {meta.ordinal}"
    display_title = title or f"Ch. {meta.ordinal}"

    shared_meta = SharedChapterMeta(
        chapter_id=meta.chapter_id,
        volume=0,
        chapter_number=str(meta.ordinal),
        title=title,
        raw_title=title,
        url=meta.chapter_url,
        is_locked=False,
    )
    return SharedChapter(
        meta=shared_meta,
        body_html=chapter.body_html,
        display_title=display_title,
        ordinal=meta.ordinal,
        next_url=(navigation.next_url or None) if navigation else None,
    )


def _build_summary_table(chapters: list[ChapterResult]) -> Table:
    """Build the end-of-run chapter status table."""
    table = Table(title="Royal Road Download Summary")
    table.add_column("#", justify="right", style="dim")
    table.add_column("Chapter")
    table.add_column("Status")

    for chapter in chapters:
        table.add_row(
            str(chapter.ordinal),
            chapter.title,
            render_status(chapter.status),
        )
    return table


def _compile_epub(
    args: argparse.Namespace,
    *,
    chapters_dir: str,
    selected_files: list[str],
    lang: str,
    cover_image_path: str | None,
    description: str | None,
) -> None:
    """Compile the EPUB for the resolved scope and print the result panel."""
    if getattr(args, "no_epub", False):
        logger.info("Skipping EPUB creation (--no-epub specified).")
        return

    epub_scope = resolve_epub_scope(args)
    saved_files = select_epub_files(epub_scope, chapters_dir, selected_files)
    if not saved_files:
        logger.warning(
            "No chapter files found for EPUB scope %r in %s. EPUB cannot be created.",
            epub_scope,
            chapters_dir,
        )
        return

    logger.info(
        "Found %d saved chapter file(s). Generating EPUB...",
        len(saved_files),
    )
    try:
        with console.status(
            "[bold green]Compiling EPUB with Pandoc...[/bold green]",
            spinner="dots",
        ):
            epub_path = build_epub(
                chapter_files=saved_files,
                output_dir=args.output_dir,
                epub_filename=args.epub_filename,
                book_title=args.title,
                book_author=args.author,
                book_language=lang,
                book_description=description,
                cover_image=cover_image_path,
                css_file=getattr(args, "css", None),
                use_volumes=False,
            )

        console.print()
        console.print(
            Panel(
                f"[bold green]EPUB created successfully![/bold green]\n\n"
                f"[dim]Location :[/dim]  [cyan]{epub_path}[/cyan]\n"
                f"[dim]Chapters :[/dim]  [yellow]{len(saved_files)}[/yellow]",
                title="[bold green]SUCCESS[/bold green]",
                border_style="green",
                padding=(1, 4),
            )
        )
        console.print()
    except Exception as exc:
        logger.error("Failed to build EPUB: %s", exc)
        raise


def build_royalroad_info_table(
    info: RoyalRoadNovelInfo,
    chapters: list[RoyalRoadChapterMeta] | None = None,
) -> Table:
    """Build the metadata table used by ``--info``."""
    table = Table(title="Royal Road Fiction Info", show_header=False)
    table.add_column("Field", style="cyan", no_wrap=True)
    table.add_column("Value")

    table.add_row("Title", info.title or "Unknown")
    table.add_row("Author", info.author or "Unknown")
    table.add_row("URL", info.url)
    table.add_row("Fiction ID", info.fiction_id or "Unknown")
    if chapters is not None:
        table.add_row("Chapters", str(len(chapters)))
    if info.cover_url:
        table.add_row("Cover", info.cover_url)
    return table


def _build_chapter_table(
    chapters: list[RoyalRoadChapterMeta], title: str
) -> Table:
    table = Table(title=title)
    table.add_column("#", justify="right", style="dim")
    table.add_column("Chapter")
    table.add_column("Released", style="dim")

    for meta in chapters:
        table.add_row(
            str(meta.ordinal),
            meta.title or f"Chapter {meta.ordinal}",
            meta.release_text,
        )
    return table


def _royalroad_command_hints(info: RoyalRoadNovelInfo) -> str:
    return (
        f'[bold]Download all:[/bold] python scraper.py "{info.url}"\n'
        f'[bold]List chapters:[/bold] python scraper.py "{info.url}" --list-only\n'
        f'[bold]First 5:[/bold] python scraper.py "{info.url}" --max-chapters 5'
    )


def display_royalroad_info(
    info: RoyalRoadNovelInfo,
    chapters: list[RoyalRoadChapterMeta] | None = None,
) -> None:
    """Render fiction metadata, chapter count, and command hints."""
    console.print()
    console.print(build_royalroad_info_table(info, chapters))
    if info.description:
        console.print(
            Panel(
                info.description,
                title="Description",
                border_style="cyan",
                padding=(0, 2),
            )
        )
    console.print(
        Panel(
            _royalroad_command_hints(info),
            title="[bold green]Download Commands[/bold green]",
            border_style="green",
            padding=(0, 2),
        )
    )
    console.print()


def display_royalroad_chapter_list(
    chapters: list[RoyalRoadChapterMeta],
    info: RoyalRoadNovelInfo | None = None,
) -> None:
    """Render the table used by ``--list-only``."""
    title = f"Chapter Index ({len(chapters)} chapters)"
    if info is not None and info.title:
        title = f"{info.title} - {title}"
    console.print(_build_chapter_table(chapters, title))


def display_royalroad_info_flow(
    url: str,
    *,
    fallback: bool = False,
    headless: bool | None = None,
) -> None:
    """Fetch and display Royal Road fiction metadata without downloading."""
    with console.status(
        f"[bold cyan]Fetching Royal Road fiction info from {url}...[/bold cyan]",
        spinner="dots",
    ):
        info, chapters = fetch_royalroad_details(
            url, fallback=fallback, headless=headless
        )
    display_royalroad_info(info, chapters)


def scrape_royalroad(args: argparse.Namespace) -> None:
    """Download a Royal Road fiction into the shared chapter output layout.

    Expects ``args.url`` to be a Royal Road fiction or chapter URL. Metadata
    defaults come from the fiction page unless the user supplied explicit CLI
    values. Existing non-empty chapter files are skipped unless ``--force``.
    """
    lang = getattr(args, "lang", "en")

    if getattr(args, "build_only", False):
        prepare_library(args, source="royalroad", default_slug="royalroad")
        chapters_dir = os.path.join(args.output_dir, "chapters")
        logger.info("Build-only mode active. Skipping network fetches.")
        console.print()
        console.print(
            f"[bold cyan]Royal Road - Build Only[/bold cyan] - "
            f"[italic]{args.title}[/italic]\n"
            f"[dim]Output:[/dim] [yellow]{args.output_dir}[/yellow]"
        )
        console.print()
        _compile_epub(
            args,
            chapters_dir=chapters_dir,
            selected_files=[],
            lang=lang,
            cover_image_path=getattr(args, "cover", None),
            description=None,
        )
        return

    url = getattr(args, "url", None)
    if not url:
        raise ValueError(
            "A Royal Road fiction URL is required (positional URL or --url)."
        )

    fallback = bool(getattr(args, "rr_fallback", False))
    headless = getattr(args, "rr_headless", None)
    if headless is not None:
        headless = bool(headless)

    with console.status(
        f"[bold cyan]Fetching Royal Road fiction details from {url}...[/bold cyan]",
        spinner="dots",
    ):
        info, all_chapters = fetch_royalroad_details(
            url, fallback=fallback, headless=headless
        )

    _resolve_metadata(args, info)
    args.output_dir = resolve_output_dir(
        getattr(args, "output_dir", None),
        extract_novel_slug(url=info.url, title=args.title),
    )

    target_chapters = filter_royalroad_chapters(
        all_chapters,
        start_chapter=getattr(args, "start_chapter", 1),
        max_chapters=getattr(args, "max_chapters", 0),
    )
    logger.info(
        "Found %d Royal Road chapter(s). %d selected for download.",
        len(all_chapters),
        len(target_chapters),
    )

    if not target_chapters:
        logger.warning("No chapters match the selected criteria.")
        return

    if getattr(args, "list_only", False):
        display_royalroad_chapter_list(target_chapters, info)
        return

    chapters_dir = os.path.join(args.output_dir, "chapters")
    os.makedirs(chapters_dir, exist_ok=True)
    _resolve_cover(args, info)

    manifest = ManifestStore(
        args.output_dir,
        source="royalroad",
        source_novel_id=info.fiction_id
        or extract_novel_slug(url=info.url, title=args.title),
        source_url=info.url,
        title=args.title or "",
        author=args.author or "",
    )

    # Refresh ordinals for the whole TOC and move cached files when the author
    # reorders chapters. Identity remains the source chapter ID.
    manifest.sync_index(
        ChapterLocation(
            chapter_id=meta.chapter_id,
            ordinal=meta.ordinal,
            volume=0,
            chapter_number=str(meta.ordinal),
            title=meta.title or f"Chapter {meta.ordinal}",
            source_url=meta.chapter_url,
            file_path=manifest.relative_path(
                get_chapter_write_path(
                    meta.ordinal,
                    output_dir=chapters_dir,
                    use_volumes=False,
                )
            ),
        )
        for meta in all_chapters
    )

    force = bool(getattr(args, "force", False))
    delay = getattr(args, "delay", None)
    jitter = getattr(args, "jitter", None)
    fast_mode = bool(getattr(args, "fast", False))

    progress = Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(bar_width=30),
        MofNCompleteColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        TimeRemainingColumn(),
        console=console,
        transient=False,
    )
    task_id = progress.add_task(
        "[cyan]Fetching Royal Road chapters...",
        total=len(target_chapters),
    )

    report = RunReport(source="royalroad")
    selected_files: list[str] = []
    interrupted = False
    challenge_detected = False

    console.print()
    console.print(
        f"[bold cyan]Royal Road Scraper[/bold cyan] - [italic]{args.title}[/italic]\n"
        f"[dim]Selected:[/dim] [yellow]{len(target_chapters)}[/yellow]  "
        f"[dim]|[/dim]  [dim]Output:[/dim] [yellow]{args.output_dir}[/yellow]"
    )
    console.print()

    with progress:
        try:
            for position, meta in enumerate(target_chapters):
                progress.update(
                    task_id,
                    description=(
                        f"[cyan]Ch {meta.ordinal:>4}[/cyan] "
                        f"[dim]{meta.title or 'Untitled'}[/dim]"
                    ),
                )

                if not force and _is_chapter_cached(
                    meta.ordinal,
                    chapters_dir,
                    chapter_id=meta.chapter_id,
                    manifest=manifest,
                ):
                    logger.debug(
                        "Chapter %s already cached. Skipping.", meta.title
                    )
                    cached_path = manifest.cached_path(meta.chapter_id)
                    if cached_path:
                        selected_files.append(cached_path)
                    report.chapters.append(
                        ChapterResult(
                            chapter_id=meta.chapter_id,
                            ordinal=meta.ordinal,
                            volume=0,
                            title=meta.title or f"Chapter {meta.ordinal}",
                            status=DownloadStatus.CACHED,
                            path=cached_path,
                        )
                    )
                    progress.advance(task_id)
                    continue

                try:
                    html = fetch_chapter_page(
                        meta.chapter_url,
                        fallback=fallback,
                        headless=headless,
                    )
                    chapter = parse_royalroad_chapter(html, meta)
                    navigation = parse_royalroad_chapter_navigation(
                        html, meta.chapter_url
                    )
                    saved_path = save_chapter_file(
                        _to_shared_chapter(chapter, navigation),
                        output_dir=chapters_dir,
                        lang=lang,
                        use_volumes=False,
                        manifest=manifest,
                    )
                    selected_files.append(saved_path)
                    report.chapters.append(
                        ChapterResult(
                            chapter_id=meta.chapter_id,
                            ordinal=meta.ordinal,
                            volume=0,
                            title=chapter.title or meta.title,
                            status=DownloadStatus.SAVED,
                            path=saved_path,
                        )
                    )
                except RoyalRoadChallengeError as exc:
                    challenge_detected = True
                    logger.error(
                        "Royal Road challenge detected at %s: %s",
                        meta.chapter_url,
                        exc,
                    )
                    report.chapters.append(
                        ChapterResult(
                            chapter_id=meta.chapter_id,
                            ordinal=meta.ordinal,
                            volume=0,
                            title=meta.title or f"Chapter {meta.ordinal}",
                            status=DownloadStatus.ERROR,
                            error=str(exc),
                        )
                    )
                    break
                except Exception as exc:
                    logger.error(
                        "Failed to fetch/parse chapter %s: %s",
                        meta.title or meta.chapter_url,
                        exc,
                    )
                    report.chapters.append(
                        ChapterResult(
                            chapter_id=meta.chapter_id,
                            ordinal=meta.ordinal,
                            volume=0,
                            title=meta.title or f"Chapter {meta.ordinal}",
                            status=DownloadStatus.ERROR,
                            error=str(exc),
                        )
                    )

                progress.advance(task_id)

                # Pace only between chapter requests, never after the last one.
                if position < len(target_chapters) - 1:
                    wait_between_chapter_requests(
                        fast_mode=fast_mode,
                        delay=delay,
                        jitter=jitter,
                    )
        except KeyboardInterrupt:
            interrupted = True
            console.print()
            logger.warning("Royal Road scrape interrupted by user (Ctrl+C).")

    if interrupted:
        logger.info(
            "Stopped early; saved chapters remain available for resume."
        )

    if report.chapters:
        console.print()
        console.print(_build_summary_table(report.chapters))

    saved_count = report.count(DownloadStatus.SAVED)
    logger.info(
        "Saved %d Royal Road chapter(s) to %s.", saved_count, chapters_dir
    )

    # EPUB phase (shared pipeline). M6.1 keeps Royal Road chapters flat.
    if challenge_detected:
        logger.warning(
            "EPUB creation skipped because the Royal Road run was interrupted "
            "by a challenge page. Re-run after the challenge is resolved."
        )
        return

    _compile_epub(
        args,
        chapters_dir=chapters_dir,
        selected_files=selected_files,
        lang=lang,
        cover_image_path=getattr(args, "cover", None),
        description=info.description,
    )
