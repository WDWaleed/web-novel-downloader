"""
Fenrir Realm scraping orchestrator.
Iterates chapter URLs sequentially, handles Cloudflare via persistent browser,
parses HTML, and passes chapters to the existing save + EPUB pipeline.
"""

from __future__ import annotations

import argparse
import atexit
import logging
import os
import sys

# Ensure stdout/stderr use UTF-8 on Windows to avoid cp1252 UnicodeEncodeError
# with Rich's spinner/box-drawing characters.
if sys.platform == "win32":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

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
)
from rich.table import Table

from epub_builder import (
    build_epub,
    get_chapter_write_path,
    save_chapter_file,
)
from fenrirealm.config import (
    BASE_URL,
    CHAPTER_URL_TEMPLATE,
    FIRST_CHAPTER,
    SERIES_AUTHOR,
    SERIES_SLUG,
    SERIES_TITLE,
)
from fenrirealm.fetcher import (
    close_browser,
    fetch_chapter_html,
    get_active_context,
    resolve_pacing,
)
from fenrirealm.parser import is_end_of_series, parse_fenrirealm_chapter
from fetcher import download_cover_image, sleep_with_jitter  # reuse existing rate-limiter
from manifest import ManifestStore
from results import ChapterResult, DownloadStatus, RunReport, render_status
from utils import extract_novel_slug, resolve_output_dir, slugify
from workflow import (
    prepare_library,
    resolve_epub_scope,
    select_epub_files,
)

console = Console(highlight=False, legacy_windows=False)
logger = logging.getLogger(__name__)

MAX_GAP = 3  # Consecutive missing chapters before stopping


def _build_summary_table(chapters: list[ChapterResult]) -> Table:
    """Build a Rich Table summarising scraped chapters."""
    table = Table(
        title="Fenrir Realm Chapter Download Summary",
        show_header=True,
        header_style="bold magenta",
        border_style="bright_black",
        expand=False,
        padding=(0, 1),
    )
    table.add_column("#", style="cyan", justify="right", no_wrap=True)
    table.add_column("Ch", style="blue", justify="right", no_wrap=True)
    table.add_column("Title", style="white", justify="left", max_width=50)
    table.add_column("Status", style="bold", justify="center", no_wrap=True)
    for chapter in chapters:
        table.add_row(
            str(chapter.ordinal),
            chapter.chapter_number or "-",
            chapter.title,
            render_status(chapter.status),
        )
    return table


def _is_chapter_cached(
    chapter_number: int,
    chapters_dir: str,
    manifest: ManifestStore | None = None,
) -> bool:
    """Return True when a chapter is cached and still matches its manifest record."""
    if manifest is not None:
        return manifest.is_complete(str(chapter_number))

    # Fenrir Realm chapters have no volume nesting (all in root chapters_dir)
    path = get_chapter_write_path(
        chapter_number, output_dir=chapters_dir, use_volumes=False
    )
    return os.path.isfile(path) and os.path.getsize(path) > 0


def _compile_epub(
    args: argparse.Namespace,
    *,
    chapters_dir: str,
    selected_files: list[str],
    lang: str,
    cover_image_path: str | None,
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

    logger.info("Found %d saved chapter file(s). Generating EPUB...", len(saved_files))
    try:
        with console.status("[bold green]Compiling EPUB with Pandoc...[/bold green]", spinner="dots"):
            epub_path = build_epub(
                chapter_files=saved_files,
                output_dir=args.output_dir,
                epub_filename=args.epub_filename,
                book_title=args.title,
                book_author=args.author,
                book_language=lang,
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


def scrape_fenrirealm(args: argparse.Namespace) -> None:
    """Fenrir Realm download orchestrator — called from scraper.py when --source=fenrirealm."""
    if getattr(args, "list_only", False):
        raise ValueError(
            "--list-only is not supported for Fenrir Realm; use --info instead."
        )

    atexit.register(close_browser)

    lang: str = getattr(args, "lang", "en")

    if getattr(args, "build_only", False):
        default_series = (
            not getattr(args, "url", None)
            or SERIES_SLUG in str(getattr(args, "url", ""))
        )
        prepare_library(
            args,
            source="fenrirealm",
            default_slug=SERIES_SLUG,
            default_title=SERIES_TITLE if default_series else "",
            default_author=SERIES_AUTHOR if default_series else "",
        )
        chapters_dir = os.path.join(args.output_dir, "chapters")
        logger.info("Build-only mode active. Skipping network fetches.")
        console.print()
        console.print(
            Panel.fit(
                f"[bold cyan]Fenrir Realm - Build Only[/bold cyan] — [italic]{args.title}[/italic]\n"
                f"[dim]Output:[/dim] [yellow]{args.output_dir}[/yellow]",
                border_style="cyan",
                padding=(0, 2),
            )
        )
        console.print()
        _compile_epub(
            args,
            chapters_dir=chapters_dir,
            selected_files=[],
            lang=lang,
            cover_image_path=getattr(args, "cover", None),
        )
        return

    slug = extract_novel_slug(
        url=getattr(args, "url", None),
        title=getattr(args, "title", None),
        default_slug=SERIES_SLUG,
    )
    args.output_dir = resolve_output_dir(getattr(args, "output_dir", None), slug)

    if getattr(args, "title", None) is None:
        args.title = SERIES_TITLE
    if getattr(args, "author", None) is None:
        args.author = SERIES_AUTHOR
    if getattr(args, "epub_filename", None) is None:
        args.epub_filename = f"{slugify(args.title)}.epub"

    chapters_dir = os.path.join(args.output_dir, "chapters")
    os.makedirs(chapters_dir, exist_ok=True)

    manifest = ManifestStore(
        args.output_dir,
        source="fenrirealm",
        source_novel_id=slug,
        source_url=getattr(args, "url", None)
        or f"{BASE_URL}/series/{SERIES_SLUG}",
        title=args.title or "",
        author=args.author or "",
    )

    start_ch: int = getattr(args, "start_chapter", FIRST_CHAPTER)
    max_ch: int = getattr(args, "max_chapters", 0)   # 0 = unlimited
    force: bool = getattr(args, "force", False)
    delay, jitter = resolve_pacing(
        fast_mode=bool(getattr(args, "fast", False)),
        delay=getattr(args, "delay", None),
        jitter=getattr(args, "jitter", None),
    )

    # Resolve cover image (Issue 7: automatic cover fetching and embedding)
    cover_image_path: str | None = getattr(args, "cover", None)
    if not cover_image_path:
        cover_url = getattr(args, "cover_url", None)
        if not cover_url and getattr(args, "url", None):
            try:
                from fenrirealm.parser import fetch_fenrirealm_info
                series_info = fetch_fenrirealm_info(args.url)
                if series_info:
                    if series_info.cover_url:
                        cover_url = series_info.cover_url
                    if getattr(args, "title", None) == SERIES_TITLE and series_info.title:
                        args.title = series_info.title
                    if getattr(args, "author", None) == SERIES_AUTHOR and series_info.author:
                        args.author = series_info.author
            except Exception as exc:
                logger.debug("Could not fetch Fenrir Realm series info for cover: %s", exc)

        if cover_url:
            try:
                cover_image_path = download_cover_image(
                    cover_url=cover_url,
                    dest_dir=args.output_dir,
                    force=force,
                    browser_context=get_active_context(),
                )
            except Exception as exc:
                logger.warning("Failed to download cover image: %s", exc)

        if not cover_image_path:
            for cand in ("cover.jpg", "cover.jpeg", "cover.png", "cover.webp"):
                cand_path = os.path.join(args.output_dir, cand)
                if os.path.isfile(cand_path) and os.path.getsize(cand_path) > 0:
                    cover_image_path = cand_path
                    break

    console.print()
    console.print(
        Panel.fit(
            f"[bold cyan]Fenrir Realm Scraper[/bold cyan] — [italic]{args.title}[/italic]\n"
            f"[dim]Start chapter:[/dim] [yellow]{start_ch}[/yellow]  "
            f"[dim]|[/dim]  [dim]Max chapters:[/dim] [yellow]{max_ch if max_ch else 'unlimited'}[/yellow]  "
            f"[dim]|[/dim]  [dim]Output:[/dim] [yellow]{args.output_dir}[/yellow]",
            border_style="cyan",
            padding=(0, 2),
        )
    )
    console.print()

    chapter_number = start_ch
    fetched = 0
    consecutive_misses = 0
    report = RunReport(source="fenrirealm")
    selected_files: list[str] = []
    interrupted = False

    progress = Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(bar_width=30),
        MofNCompleteColumn(),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    )
    task_id = progress.add_task("[cyan]Fetching chapters...", total=None)

    with progress:
        try:
            while True:
                if max_ch and fetched >= max_ch:
                    logger.info("Reached max-chapters limit (%d).", max_ch)
                    break

                url = CHAPTER_URL_TEMPLATE.format(chapter_number=chapter_number)
                progress.update(
                    task_id,
                    description=f"[cyan]Ch {chapter_number:>4}[/cyan]",
                )

                # Cache skip
                if not force and _is_chapter_cached(
                    chapter_number, chapters_dir, manifest
                ):
                    logger.debug("Chapter %d already cached. Skipping.", chapter_number)
                    cached_path = manifest.cached_path(str(chapter_number))
                    if cached_path:
                        selected_files.append(cached_path)
                    report.chapters.append(
                        ChapterResult(
                            chapter_id=str(chapter_number),
                            ordinal=chapter_number,
                            volume=0,
                            chapter_number=str(chapter_number),
                            title=f"Ch. {chapter_number}",
                            status=DownloadStatus.CACHED,
                            path=cached_path,
                        )
                    )
                    chapter_number += 1
                    fetched += 1
                    consecutive_misses = 0
                    progress.advance(task_id)
                    continue

                # Fetch, parse, and save inside the per-chapter handler so one
                # malformed page or failed write cannot abort the whole run.
                try:
                    html = fetch_chapter_html(url)
                    chapter = parse_fenrirealm_chapter(html, chapter_number, url)

                    if chapter is None:
                        if is_end_of_series(html):
                            logger.info(
                                "Explicit end-of-series signal at chapter %d (%s).",
                                chapter_number,
                                url,
                            )
                            break

                        consecutive_misses += 1
                        logger.warning(
                            "Chapter %d missing (gap?) at %s. Consecutive misses: %d/%d",
                            chapter_number,
                            url,
                            consecutive_misses,
                            MAX_GAP,
                        )
                        report.chapters.append(
                            ChapterResult(
                                chapter_id=str(chapter_number),
                                ordinal=chapter_number,
                                volume=0,
                                chapter_number=str(chapter_number),
                                title=f"Ch. {chapter_number}",
                                status=DownloadStatus.GAP,
                            )
                        )
                        if consecutive_misses >= MAX_GAP:
                            logger.warning("Max gap reached. Stopping.")
                            break
                        chapter_number += 1
                        progress.advance(task_id)
                        sleep_with_jitter(delay, jitter)
                        continue

                    if not chapter.body_html.strip():
                        logger.warning(
                            "Chapter %d fetched but content is empty (challenge not resolved?) at %s.",
                            chapter_number,
                            url,
                        )
                        consecutive_misses += 1
                        report.chapters.append(
                            ChapterResult(
                                chapter_id=str(chapter_number),
                                ordinal=chapter_number,
                                volume=0,
                                chapter_number=str(chapter_number),
                                title=chapter.display_title,
                                status=DownloadStatus.EMPTY,
                            )
                        )
                        if consecutive_misses >= MAX_GAP:
                            logger.warning("Too many empty chapters. Stopping.")
                            break
                        chapter_number += 1
                        progress.advance(task_id)
                        sleep_with_jitter(delay, jitter)
                        continue

                    # Save
                    consecutive_misses = 0
                    saved_path = save_chapter_file(
                        chapter,
                        output_dir=chapters_dir,
                        lang=lang,
                        use_volumes=False,
                        manifest=manifest,
                    )
                    selected_files.append(saved_path)
                    report.chapters.append(
                        ChapterResult(
                            chapter_id=str(chapter_number),
                            ordinal=chapter_number,
                            volume=0,
                            chapter_number=str(chapter_number),
                            title=chapter.display_title,
                            status=DownloadStatus.SAVED,
                            path=saved_path,
                        )
                    )
                    fetched += 1
                    chapter_number += 1
                    progress.advance(task_id)
                except Exception as exc:
                    logger.error(
                        "Chapter %d failed at %s: %s",
                        chapter_number,
                        url,
                        exc,
                    )
                    report.chapters.append(
                        ChapterResult(
                            chapter_id=str(chapter_number),
                            ordinal=chapter_number,
                            volume=0,
                            chapter_number=str(chapter_number),
                            title=f"Ch. {chapter_number}",
                            status=DownloadStatus.ERROR,
                            error=str(exc),
                        )
                    )
                    consecutive_misses += 1
                    if consecutive_misses >= MAX_GAP:
                        logger.warning("Too many consecutive errors. Stopping.")
                        break
                    chapter_number += 1
                    progress.advance(task_id)
                    sleep_with_jitter(delay, jitter)
                    continue

                # Rate-limit only between requests
                if max_ch == 0 or fetched < max_ch:
                    sleep_with_jitter(delay, jitter)

        except KeyboardInterrupt:
            interrupted = True
            console.print()
            logger.warning("Scrape interrupted by user (Ctrl+C).")

    if interrupted:
        logger.info("Proceeding to compile EPUB with chapters downloaded so far...")

    if report.chapters:
        console.print()
        console.print(_build_summary_table(report.chapters))

    # EPUB phase (reuses existing pipeline)
    _compile_epub(
        args,
        chapters_dir=chapters_dir,
        selected_files=selected_files,
        lang=lang,
        cover_image_path=cover_image_path,
    )

