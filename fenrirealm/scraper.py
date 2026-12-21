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
    configure_flaresolverr,
    fetch_chapter_html,
    fetch_series_page_html,
    get_active_context,
    resolve_pacing,
)
from fenrirealm.parser import (
    is_end_of_series,
    parse_fenrirealm_chapter,
    parse_fenrirealm_chapter_numbers,
)
from fetcher import download_cover_image, sleep_with_jitter  # reuse existing rate-limiter
from flaresolverr import DEFAULT_EXPECT_MARKER, MIN_RESPONSE_BYTES
from manifest import ManifestStore
from results import ChapterResult, DownloadStatus, RunReport, render_status
from workflow import (
    EpubMetadata,
    finalize_epub,
    prepare_library,
    resolve_cover,
    resolve_run_context,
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


_CACHED_CHAPTER_MARKERS = tuple(
    marker.encode("utf-8") for marker in ('<meta charset="UTF-8">', DEFAULT_EXPECT_MARKER)
)


def _cached_chapter_is_valid(path: str) -> bool:
    """Return True when a cached chapter file carries real chapter content.

    save_chapter_file wraps extracted paragraphs in the EPUB template, so the
    reader-area wrapper is absent from saved files; accept either the template
    marker or the reader-area marker (raw-saved HTML) above the byte floor.
    A poisoned manifest can mark challenge-page junk as complete, so cached
    files are re-validated before a chapter is treated as CACHED; invalid
    files are re-fetched and overwritten by the save path.
    """
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError:
        return False
    if len(data) < MIN_RESPONSE_BYTES:
        return False
    return any(marker in data for marker in _CACHED_CHAPTER_MARKERS)


def _is_chapter_cached(
    chapter_number: int,
    chapters_dir: str,
    manifest: ManifestStore | None = None,
) -> bool:
    """Return True when a chapter is cached with valid, re-validated content."""
    if manifest is not None:
        path = manifest.cached_path(str(chapter_number))
    else:
        # Fenrir Realm chapters have no volume nesting (all in root chapters_dir)
        path = get_chapter_write_path(
            chapter_number, output_dir=chapters_dir, use_volumes=False
        )
    if not path or not os.path.isfile(path):
        return False
    return _cached_chapter_is_valid(path)


def _enforce_chapter_coverage(
    report: RunReport,
    *,
    start_ch: int,
    max_ch: int,
    fetched: int,
    interrupted: bool,
) -> None:
    """Raise before EPUB compilation when a full run stopped short of the
    chapter list published on the series page."""
    if interrupted:
        logger.info("Coverage check skipped: run was interrupted by user (Ctrl+C).")
        return
    if start_ch != FIRST_CHAPTER:
        logger.info(
            "Coverage check skipped: explicit start chapter %d (partial run requested).",
            start_ch,
        )
        return
    if max_ch > 0 and fetched >= max_ch:
        logger.info(
            "Coverage check skipped: max-chapters limit %d reached (partial run requested).",
            max_ch,
        )
        return
    series_url = f"{BASE_URL}/series/{SERIES_SLUG}"
    try:
        html = fetch_series_page_html(series_url)
        expected = set(parse_fenrirealm_chapter_numbers(html, series_url))
    except Exception as exc:
        logger.warning(
            "Coverage check skipped: could not fetch or parse series page %s: %s",
            series_url,
            exc,
        )
        return
    if not expected:
        logger.warning(
            "Coverage check skipped: no chapter links parsed from series page %s.",
            series_url,
        )
        return
    downloaded = {
        int(chapter.chapter_number)
        for chapter in report.chapters
        if chapter.status in (DownloadStatus.SAVED, DownloadStatus.CACHED)
        and chapter.chapter_number.isdigit()
    }
    missing = expected - downloaded
    if missing:
        raise ValueError(
            f"Incomplete download: series page lists {len(expected)} chapters, "
            f"{len(downloaded)} downloaded (missing {len(missing)}). "
            "No EPUB was compiled; re-run to resume."
        )
    logger.info(
        "Coverage check passed: all %d listed chapters downloaded.", len(expected)
    )


def scrape_fenrirealm(args: argparse.Namespace) -> None:
    """Fenrir Realm download orchestrator — called from scraper.py when --source=fenrirealm."""
    if getattr(args, "list_only", False):
        raise ValueError(
            "--list-only is not supported for Fenrir Realm; use --info instead."
        )

    configure_flaresolverr(
        getattr(args, "flaresolverr", None),
        getattr(args, "flaresolverr_session", None),
    )

    atexit.register(close_browser)

    lang: str = getattr(args, "lang", "en")
    run_report = getattr(args, "run_report", None)
    if run_report is None:
        run_report = RunReport(source="fenrirealm")
        args.run_report = run_report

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
        args.report_url = getattr(args, "url", None) or f"{BASE_URL}/series/{SERIES_SLUG}"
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
        finalize_epub(
            args,
            chapters_dir,
            metadata=EpubMetadata(
                title=args.title,
                author=args.author,
                filename=args.epub_filename,
                language=lang,
                cover_image=getattr(args, "cover", None),
            ),
            build=build_epub,
            console=console,
        )
        return

    context = resolve_run_context(
        args,
        source="fenrirealm",
        default_slug=SERIES_SLUG,
        default_title=SERIES_TITLE,
        default_author=SERIES_AUTHOR,
        url=getattr(args, "url", None),
    )
    chapters_dir = context.chapters_dir
    os.makedirs(chapters_dir, exist_ok=True)
    args.report_url = getattr(args, "url", None) or f"{BASE_URL}/series/{SERIES_SLUG}"

    manifest = ManifestStore(
        args.output_dir,
        source="fenrirealm",
        source_novel_id=context.slug,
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

        cover_image_path = resolve_cover(
            args,
            source="Fenrir Realm",
            cover_url=cover_url,
            download=download_cover_image,
            browser_context=get_active_context(),
        )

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
    report = run_report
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

                # A fetch failure aborts the run: a partial EPUB must never be
                # compiled and labeled as success.
                try:
                    html = fetch_chapter_html(url)
                except Exception as exc:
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
                    raise ValueError(
                        f"Chapter {chapter_number} fetch failed at {url}: {exc}. "
                        "Aborting run; no partial EPUB was compiled."
                    ) from exc

                # Parse and save inside the per-chapter handler so one
                # malformed page or failed write cannot abort the whole run.
                try:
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

    _enforce_chapter_coverage(
        report,
        start_ch=start_ch,
        max_ch=max_ch,
        fetched=fetched,
        interrupted=interrupted,
    )

    # EPUB phase (shared finalizer)
    finalize_epub(
        args,
        chapters_dir,
        selected_files=selected_files,
        metadata=EpubMetadata(
            title=args.title,
            author=args.author,
            filename=args.epub_filename,
            language=lang,
            cover_image=cover_image_path,
            css_file=getattr(args, "css", None),
        ),
        build=build_epub,
        console=console,
    )

