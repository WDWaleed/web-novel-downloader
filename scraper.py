"""
Main orchestrator CLI for WNDownloader.
Coordinates index fetching, chapter filtering, JSON downloading,
and volume-nested EPUB compilation with resume and graceful exit support.
Uses Rich for terminal output with Windows cp1252 safety.
"""

import argparse
import logging
import os
import sys
from collections import defaultdict
from collections.abc import Sequence

from rich.console import Console
from rich.logging import RichHandler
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

import config
from epub_builder import (
    build_epub,
    get_chapter_write_path,
    get_saved_chapter_files,
    save_chapter_file,
)
from fetcher import download_cover_image, fetch_json, fetch_page, sleep_with_jitter
from manifest import ChapterLocation, ManifestStore
from parser import (
    ChapterMeta,
    NovelInfo,
    is_chapter_content_empty,
    parse_chapter,
    parse_chapter_list,
    parse_novel_info,
)
from results import ChapterResult, DownloadStatus, RunReport, render_status
from utils import detect_source, extract_novel_slug, resolve_output_dir, slugify
from workflow import (
    detect_explicit_capabilities,
    find_existing_cover,
    parse_volume_filter,
    prepare_library,
    resolve_epub_scope,
    select_epub_files,
    validate_workflow,
)

# Ensure UTF-8 output on Windows consoles to prevent UnicodeEncodeError
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

console = Console(highlight=False)
logger = logging.getLogger("wndownloader")

def fetch_chapter_index(
    book_id: str = config.BOOK_ID,
    chapter_id: str = config.FIRST_CHAPTER_ID,
) -> list[ChapterMeta]:
    """
    Fetch all chapters from Novelight's pagination API in one request.
    Returns chapters sorted oldest-first (chronological reading order).
    """
    params = {
        "book_id": book_id,
        "current_id": chapter_id,
        "page": 1,
        "pagination": 0,
    }
    data = fetch_json(config.CHAPTER_PAGINATION_URL, params=params)
    html = data.get("html", "")
    chapters = parse_chapter_list(html, base_url=config.BASE_URL)
    # The API returns newest first; reverse so index is chronological
    return list(reversed(chapters))


def normalize_novel_url(url_or_slug: str, base_url: str = config.BASE_URL) -> str:
    """Normalize a novel URL, path, or slug into a canonical Novelight book URL."""
    url = url_or_slug.strip()
    if not url:
        return config.BOOK_URL
    if url.startswith("http://") or url.startswith("https://"):
        return url
    if url.startswith("/book/"):
        return f"{base_url.rstrip('/')}{url}"
    if url.startswith("/"):
        return f"{base_url.rstrip('/')}{url}"
    return f"{base_url.rstrip('/')}/book/{url}"


def fetch_novel_details(
    url_or_slug: str,
    base_url: str = config.BASE_URL,
) -> tuple[NovelInfo, list[ChapterMeta]]:
    """
    Fetch the novel overview page HTML and the full chapter pagination index.
    Returns the enriched NovelInfo and the chronological list of all chapters.
    """
    canonical_url = normalize_novel_url(url_or_slug, base_url=base_url)
    html = fetch_page(canonical_url)
    info = parse_novel_info(html, url=canonical_url, base_url=base_url)

    chapters: list[ChapterMeta] = []
    if info.book_id and info.first_chapter_id:
        chapters = fetch_chapter_index(
            book_id=info.book_id,
            chapter_id=info.first_chapter_id,
        )

    # Compute chapter statistics
    info.total_chapters = len(chapters)
    free_chapters = [ch for ch in chapters if not ch.is_locked]
    locked_chapters = [ch for ch in chapters if ch.is_locked]
    info.free_chapters_count = len(free_chapters)
    info.locked_chapters_count = len(locked_chapters)

    distinct_volumes = {ch.volume for ch in chapters if ch.volume > 0}
    explicit_vol_titles = any(
        "vol." in ch.raw_title.lower() or "vol." in ch.display_title.lower()
        for ch in chapters
    )
    has_volumes = len(distinct_volumes) > 1 and explicit_vol_titles

    if not has_volumes:
        for ch in chapters:
            ch.volume = 0
        info.volumes_count = 0
    else:
        info.volumes_count = len(distinct_volumes)

    if chapters:
        info.first_chapter_title = chapters[0].display_title
        info.latest_chapter_title = chapters[-1].display_title

    if free_chapters:
        info.free_chapter_range = (
            f"Ch. {free_chapters[0].chapter_number} - Ch. {free_chapters[-1].chapter_number} "
            f"({len(free_chapters):,} chapters)"
        )
    if locked_chapters:
        info.locked_chapter_range = (
            f"Ch. {locked_chapters[0].chapter_number} - Ch. {locked_chapters[-1].chapter_number} "
            f"({len(locked_chapters):,} chapters)"
        )

    return info, chapters


def display_novel_info(info: NovelInfo, chapters: list[ChapterMeta] | None = None) -> None:
    """Render rich terminal view of novel details and chapter availability."""
    console.print()
    console.print(
        Panel(
            f"[bold cyan]{info.title}[/bold cyan]\n"
            + (f"[dim italic]{info.alternative_title}[/dim italic]\n" if info.alternative_title else "")
            + f"[dim]URL:[/dim] [cyan]{info.url}[/cyan]",
            title="[bold magenta]Novel Overview[/bold magenta]",
            border_style="cyan",
            padding=(1, 2),
        )
    )

    # Metadata Grid Table
    meta_table = Table(show_header=False, box=None, padding=(0, 2))
    meta_table.add_column("Field", style="bold yellow", no_wrap=True)
    meta_table.add_column("Value", style="white")

    meta_table.add_row("Author", info.author or "Unknown")
    if info.novel_type or info.country or info.release_year:
        type_parts = [p for p in (info.novel_type, info.country, info.release_year) if p]
        meta_table.add_row("Classification", " • ".join(type_parts))
    if info.status or info.translation_status:
        status_str = f"[green]{info.status}[/green]" if info.status else ""
        if info.translation_status:
            status_str += f" (Translation: {info.translation_status})"
        meta_table.add_row("Status", status_str)
    if info.rating:
        rating_str = f"[gold1]⭐ {info.rating}[/gold1]"
        if info.rating_count:
            rating_str += f" [dim]({info.rating_count} ratings)[/dim]"
        meta_table.add_row("Rating", rating_str)
    if info.translators:
        meta_table.add_row("Translators", ", ".join(info.translators))
    if info.genres:
        meta_table.add_row("Genres", " • ".join(f"[cyan]{g}[/cyan]" for g in info.genres))
    if info.tags:
        tag_disp = " • ".join(f"[dim]{t}[/dim]" for t in info.tags[:12])
        if len(info.tags) > 12:
            tag_disp += f" [dim](+{len(info.tags) - 12} more)[/dim]"
        meta_table.add_row("Tags", tag_disp)
    if info.cover_url:
        meta_table.add_row("Cover URL", f"[dim]{info.cover_url}[/dim]")

    console.print(
        Panel(
            meta_table,
            title="[bold magenta]Details & Metadata[/bold magenta]",
            border_style="bright_black",
            padding=(0, 1),
        )
    )

    # Chapter Availability Table
    avail_table = Table(
        title="Chapter & Download Availability",
        header_style="bold magenta",
        border_style="bright_black",
        expand=False,
        padding=(0, 2),
    )
    avail_table.add_column("Metric", style="bold cyan")
    avail_table.add_column("Details", style="white")

    total_str = f"[bold cyan]{info.total_chapters:,}[/bold cyan]" if info.total_chapters else str(info.loaded_chapters or "Unknown")
    avail_table.add_row("Total Chapters", total_str)

    if info.total_chapters:
        avail_table.add_row(
            "Free / Downloadable",
            f"[bold green]{info.free_chapters_count:,} chapters ({info.free_percentage:.1f}% free)[/bold green]",
        )
        avail_table.add_row(
            "Locked / Premium",
            f"[bold red]{info.locked_chapters_count:,} chapters[/bold red]",
        )
    else:
        avail_table.add_row("Free / Downloadable", "[green]Unknown[/green]")
        avail_table.add_row("Locked / Premium", "[dim]Unknown[/dim]")

    if info.free_chapter_range:
        avail_table.add_row("Free Range", f"[green]{info.free_chapter_range}[/green]")
    if info.locked_chapter_range:
        avail_table.add_row("Locked Range", f"[yellow]{info.locked_chapter_range}[/yellow]")
    if info.volumes_count:
        avail_table.add_row("Volumes", f"[yellow]{info.volumes_count} volumes[/yellow]")
    if info.first_chapter_title:
        avail_table.add_row("First Chapter", info.first_chapter_title)
    if info.latest_chapter_title:
        avail_table.add_row("Latest Chapter", info.latest_chapter_title)

    # Only show API identifiers for Novelight (Fenrir Realm has no numeric book/chapter IDs)
    if detect_source(info.url) != "fenrirealm":
        avail_table.add_row(
            "API Identifiers",
            f"[dim]Book ID:[/dim] [yellow]{info.book_id}[/yellow]  [dim]|  First Chapter ID:[/dim] [yellow]{info.first_chapter_id}[/yellow]",
        )

    console.print(avail_table)

    # Volume Breakdown Table (if multiple volumes, Novelight only)
    if chapters and info.volumes_count > 1:
        vol_groups: dict[int, list[ChapterMeta]] = defaultdict(list)
        for ch in chapters:
            if ch.volume > 0:
                vol_groups[ch.volume].append(ch)

        if vol_groups:
            vol_table = Table(
                title="Volume Breakdown",
                header_style="bold magenta",
                border_style="bright_black",
                expand=False,
                padding=(0, 1),
            )
            vol_table.add_column("Volume", style="yellow", justify="center")
            vol_table.add_column("Total Chapters", style="cyan", justify="right")
            vol_table.add_column("Free Chapters", style="green", justify="right")
            vol_table.add_column("Locked Chapters", style="red", justify="right")
            vol_table.add_column("Availability", style="bold", justify="center")

            for vol_num in sorted(vol_groups.keys()):
                v_chs = vol_groups[vol_num]
                v_free = sum(1 for c in v_chs if not c.is_locked)
                v_locked = sum(1 for c in v_chs if c.is_locked)
                if v_locked == 0:
                    status = "[bold green]100% Free[/bold green]"
                elif v_free == 0:
                    status = "[bold red]All Locked[/bold red]"
                else:
                    pct = (v_free / len(v_chs)) * 100
                    status = f"[yellow]{pct:.0f}% Free[/yellow]"
                vol_table.add_row(
                    f"Vol. {vol_num}",
                    f"{len(v_chs):,}",
                    f"{v_free:,}",
                    f"{v_locked:,}",
                    status,
                )
            console.print()
            console.print(vol_table)

    # Synopsis Panel
    if info.description:
        console.print()
        console.print(
            Panel(
                info.description,
                title="[bold magenta]Synopsis[/bold magenta]",
                border_style="bright_black",
                padding=(1, 2),
            )
        )

    # Download suggestions guide
    console.print()
    if detect_source(info.url) == "fenrirealm":
        guide_text = (
            f"[bold]To download all chapters of this series:[/bold]\n"
            f"  [cyan]python scraper.py \"{info.url}\"[/cyan]\n\n"
            f"[bold]To download starting from a specific chapter:[/bold]\n"
            f"  [cyan]python scraper.py \"{info.url}\" --start 10[/cyan]\n\n"
            f"[bold]To limit the number of chapters downloaded:[/bold]\n"
            f"  [cyan]python scraper.py \"{info.url}\" --max-chapters 50[/cyan]"
        )
    else:
        guide_text = (
            f"[bold]To download all free chapters of this novel:[/bold]\n"
            f"  [cyan]python scraper.py --url \"{info.url}\"[/cyan]\n\n"
            f"[bold]To download specific volume(s) (e.g. Volume 1):[/bold]\n"
            f"  [cyan]python scraper.py --url \"{info.url}\" --volumes 1[/cyan]\n\n"
            f"[bold]To preview chapter index table:[/bold]\n"
            f"  [cyan]python scraper.py --url \"{info.url}\" --list-only[/cyan]"
        )
    console.print(
        Panel(
            guide_text,
            title="[bold green]Download Command Guide[/bold green]",
            border_style="green",
            padding=(0, 2),
        )
    )
    console.print()


def display_novel_info_flow(
    url_or_slug: str,
    *,
    rr_fallback: bool = False,
    rr_headless: bool | None = None,
) -> None:
    """Fetch and display novel details with rich progress spinner.

    Dispatches Fenrir Realm and Royal Road URLs to their source adapters;
    Novelight remains the default flow. ``rr_fallback``/``rr_headless`` apply
    only to the Royal Road adapter.
    """
    source = detect_source(url_or_slug)
    if source == "fenrirealm":
        from fenrirealm.parser import fetch_fenrirealm_info
        with console.status(
            f"[bold cyan]Fetching Fenrir Realm series info from {url_or_slug}...[/bold cyan]",
            spinner="dots",
        ):
            info = fetch_fenrirealm_info(url_or_slug)
        display_novel_info(info)
        return

    if source == "royalroad":
        from royalroad.scraper import display_royalroad_info_flow
        display_royalroad_info_flow(
            url_or_slug,
            fallback=rr_fallback,
            headless=rr_headless,
        )
        return

    canonical_url = normalize_novel_url(url_or_slug)
    with console.status(f"[bold cyan]Fetching novel details from {canonical_url}...[/bold cyan]", spinner="dots"):
        info, chapters = fetch_novel_details(canonical_url)

    display_novel_info(info, chapters)


def filter_chapters(
    chapters: list[ChapterMeta],
    free_only: bool = True,
    volumes: set[int] | None = None,
    start_chapter: int = 1,
    max_chapters: int = 0,
) -> list[ChapterMeta]:
    """Filter and slice the chapter list according to criteria."""
    result = list(chapters)

    if free_only:
        result = [ch for ch in result if not ch.is_locked]

    if volumes:
        result = [ch for ch in result if ch.volume in volumes]

    if start_chapter > 1:
        start_idx = max(0, start_chapter - 1)
        result = result[start_idx:]

    if max_chapters > 0:
        result = result[:max_chapters]

    return result


def is_chapter_downloaded(
    meta: ChapterMeta,
    ordinal: int,
    chapters_dir: str,
    manifest: ManifestStore | None = None,
) -> bool:
    """Check whether a chapter is already saved and still matches its record.

    A manifest-backed check is keyed by the stable source chapter ID and
    verifies the recorded path, size, and SHA-256. Without a manifest the
    legacy positional non-empty check is retained for callers and tests.
    """
    if manifest is not None:
        return manifest.is_complete(meta.chapter_id)

    path = get_chapter_write_path(
        ordinal,
        volume=meta.volume,
        raw_title=meta.raw_title,
        display_title=meta.display_title,
        output_dir=chapters_dir,
        use_volumes=True,
    )
    return os.path.isfile(path) and os.path.getsize(path) > 0


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Configure and parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="WNDownloader -> EPUB",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        epilog=(
            "Workflow capabilities: Novelight supports build-only, list-only, "
            "volumes, locked/free filters, start, and max. Fenrir Realm supports "
            "build-only, start, and max (list-only is rejected; use --info). "
            "Royal Road supports build-only, list-only, start, and max. "
            "EPUB scope defaults to 'selected' for normal runs, 'library' for "
            "--build-only, and 'library' for background updates."
        ),
    )

    # Target Novel (Positional URL or --url flag)
    parser.add_argument(
        "positional_url",
        nargs="?",
        default=None,
        metavar="URL",
        help="Optional novel URL on novelight.net (e.g. https://novelight.net/book/<slug>)",
    )
    parser.add_argument(
        "--url",
        "--book-url",
        dest="url",
        type=str,
        default=None,
        help="Novel URL on novelight.net (e.g. https://novelight.net/book/<slug>)",
    )
    parser.add_argument(
        "--info",
        "--fetch-info",
        "--novel-info",
        dest="fetch_info",
        nargs="?",
        const=True,
        default=False,
        help="Fetch and display novel details & chapter availability without downloading (optional: specify novel URL)",
    )
    parser.add_argument(
        "--book-id",
        "--novel-id",
        dest="book_id",
        type=str,
        default=config.BOOK_ID,
        help="Novel ID on novelight.net",
    )
    parser.add_argument(
        "--first-chapter-id",
        type=str,
        default=config.FIRST_CHAPTER_ID,
        help="First chapter ID for pagination query",
    )

    # Scraping Filters & Controls
    parser.add_argument(
        "--free-only",
        action="store_true",
        default=True,
        help="Only download free (unlocked) chapters",
    )
    parser.add_argument(
        "--include-locked",
        dest="free_only",
        action="store_false",
        help="Include locked/premium chapters in download",
    )
    parser.add_argument(
        "--volumes",
        type=str,
        default=None,
        help="Comma-separated volume numbers to download (e.g. '1,2,3')",
    )
    parser.add_argument(
        "--start-chapter",
        "--start",
        "-s",
        dest="start_chapter",
        type=int,
        default=config.START_CHAPTER,
        help="1-based starting index in the filtered chapter list",
    )
    parser.add_argument(
        "--max-chapters",
        "--chapters",
        "-n",
        dest="max_chapters",
        type=int,
        default=config.NUM_CHAPTERS,
        help="Maximum chapters to download (0 = all available)",
    )
    parser.add_argument(
        "--fast",
        action="store_true",
        help="Fast download mode (0.1s delay, 0.05s jitter)",
    )
    parser.add_argument(
        "--delay",
        "-d",
        type=float,
        default=argparse.SUPPRESS,
        help=(
            "Seconds delay between HTTP requests (default: 0.5s Novelight, "
            "1.5s Fenrir Realm/Royal Road; 0.1s with --fast)"
        ),
    )
    parser.add_argument(
        "--jitter",
        type=float,
        default=argparse.SUPPRESS,
        help=(
            "Random variation (+/- seconds) applied to delay (default: 0.2s "
            "Novelight, 0.5s Fenrir Realm/Royal Road; 0.05s with --fast)"
        ),
    )

    # Output Paths & Files
    parser.add_argument(
        "--output-dir",
        "-o",
        type=str,
        default=config.OUTPUT_DIR,
        help="Root output directory for chapters and EPUB (default: output/<novel-slug>)",
    )
    parser.add_argument(
        "--epub-filename",
        type=str,
        default=None,
        help="Output EPUB filename",
    )

    # Metadata & Styling
    parser.add_argument(
        "--title",
        type=str,
        default=None,
        help="EPUB book title metadata",
    )
    parser.add_argument(
        "--author",
        type=str,
        default=None,
        help="EPUB book author metadata",
    )
    parser.add_argument(
        "--lang",
        type=str,
        default=config.BOOK_LANGUAGE,
        help="EPUB book language code",
    )
    parser.add_argument(
        "--cover",
        type=str,
        default=None,
        help="Path to book cover image",
    )
    parser.add_argument(
        "--css",
        type=str,
        default="styles.css" if os.path.exists("styles.css") else None,
        help="Path to custom CSS stylesheet for EPUB formatting",
    )

    # Source Selection
    parser.add_argument(
        "--source",
        choices=["auto", "novelight", "fenrirealm", "royalroad"],
        default="auto",
        help="Source site to scrape from",
    )

    # Workflow Flags
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download chapters even if already saved on disk",
    )
    parser.add_argument(
        "--build-only",
        action="store_true",
        help="Skip downloading and compile EPUB from existing saved files",
    )
    parser.add_argument(
        "--epub-scope",
        choices=["selected", "library"],
        default=None,
        help=(
            "Chapters to include in the EPUB: 'selected' = only chapters "
            "selected by this run; 'library' = every saved chapter for the "
            "novel (default: selected, or library for --build-only and "
            "background updates)"
        ),
    )
    parser.add_argument(
        "--no-epub",
        action="store_true",
        help="Download and save chapters without generating EPUB",
    )
    parser.add_argument(
        "--list-only",
        action="store_true",
        help="Fetch and display chapter index table, then exit",
    )
    parser.add_argument(
        "--rr-fallback",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=(
            "Use Playwright when Royal Road returns a challenge page "
            "(default: enabled; use --no-rr-fallback for requests-only)"
        ),
    )
    parser.add_argument(
        "--rr-headless",
        action=argparse.BooleanOptionalAction,
        default=False,
        help=(
            "Run the Royal Road fallback browser headless "
            "(default: headed so a challenge can be solved once)"
        ),
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose debug logging",
    )

    raw_argv = list(argv) if argv is not None else list(sys.argv[1:])
    args = parser.parse_args(argv)
    args.explicit_capabilities = detect_explicit_capabilities(raw_argv)
    args.url = args.url or args.positional_url
    args.start = args.start_chapter
    args.chapters = args.max_chapters
    args.novel_id = args.book_id

    # Resolve platform source if auto
    if getattr(args, "source", "auto") == "auto":
        target_url = args.url or (args.fetch_info if isinstance(args.fetch_info, str) else None)
        args.source = detect_source(target_url, default="novelight")

    # Resolve delay and jitter defaults based on --fast flag and explicit overrides.
    # Fenrir Realm and Royal Road resolve their own source-local defaults in
    # their adapters, so only explicit CLI overrides are forwarded.
    delay = getattr(args, "delay", None)
    jitter = getattr(args, "jitter", None)
    if getattr(args, "source", "novelight") in ("fenrirealm", "royalroad"):
        args.delay = delay
        args.jitter = jitter
    elif args.fast:
        args.delay = delay if delay is not None else config.FAST_DELAY
        args.jitter = jitter if jitter is not None else config.FAST_JITTER
    else:
        args.delay = delay if delay is not None else config.REQUEST_DELAY
        args.jitter = jitter if jitter is not None else config.REQUEST_JITTER

    try:
        args.volume_set = parse_volume_filter(args.volumes)
        validate_workflow(args)
    except ValueError as exc:
        parser.error(str(exc))

    return args


def setup_logging(verbose: bool = False) -> None:
    """Initialize Rich logging format and log levels."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[
            RichHandler(
                console=console,
                rich_tracebacks=True,
                show_path=verbose,
                markup=True,
            )
        ],
    )


def _build_index_table(chapters: list[ChapterMeta], title: str = "Chapter List") -> Table:
    """Build a Rich Table displaying chapters in the index."""
    table = Table(
        title=title,
        show_header=True,
        header_style="bold magenta",
        border_style="bright_black",
        expand=False,
        padding=(0, 1),
    )
    table.add_column("#", style="cyan", justify="right", no_wrap=True)
    table.add_column("Vol", style="yellow", justify="center", no_wrap=True)
    table.add_column("Ch", style="blue", justify="right", no_wrap=True)
    table.add_column("Title", style="white", justify="left", max_width=45)
    table.add_column("Translator", style="dim", justify="left", no_wrap=True)
    table.add_column("Date", style="dim", justify="center", no_wrap=True)
    table.add_column("Status", style="bold", justify="center", no_wrap=True)

    for idx, ch in enumerate(chapters, start=1):
        status = "[red]Locked[/red]" if ch.is_locked else "[green]Free[/green]"
        table.add_row(
            str(idx),
            str(ch.volume) if ch.volume > 0 else "-",
            str(ch.chapter_number),
            ch.title or ch.raw_title,
            ch.translator or "-",
            ch.date or "-",
            status,
        )
    return table


def _build_chapter_table(chapters: list[ChapterResult]) -> Table:
    """Build a Rich Table summarising scraped chapters."""
    table = Table(
        title="Chapter Download Summary",
        show_header=True,
        header_style="bold magenta",
        border_style="bright_black",
        expand=False,
        padding=(0, 1),
    )
    table.add_column("#", style="cyan", justify="right", no_wrap=True)
    table.add_column("Vol", style="yellow", justify="center", no_wrap=True)
    table.add_column("Ch", style="blue", justify="right", no_wrap=True)
    table.add_column("Title", style="white", justify="left", max_width=45)
    table.add_column("Status", style="bold", justify="center", no_wrap=True)

    for chapter in chapters:
        table.add_row(
            str(chapter.ordinal),
            str(chapter.volume) if chapter.volume > 0 else "-",
            chapter.chapter_number or "-",
            chapter.title,
            render_status(chapter.status),
        )
    return table


def scrape_novel(args: argparse.Namespace) -> None:
    """Execute the scraping workflow with the provided arguments."""
    # Resolve source platform if still auto
    if getattr(args, "source", "auto") == "auto":
        target_url = getattr(args, "url", None) or (
            args.fetch_info if isinstance(getattr(args, "fetch_info", None), str) else None
        )
        args.source = detect_source(target_url, default="novelight")

    validate_workflow(args)

    # Phase 0: Novel Info fetch mode
    if getattr(args, "fetch_info", False):
        source = getattr(args, "source", None)
        if source == "fenrirealm":
            default_url = "https://fenrirealm.com/series/absolute-regression"
        elif source == "royalroad":
            from royalroad.config import SAMPLE_FICTION_URL
            default_url = SAMPLE_FICTION_URL
        elif str(getattr(args, "book_id", config.BOOK_ID)) != str(config.BOOK_ID):
            default_url = f"{config.BASE_URL}/book/{args.book_id}"
        else:
            default_url = config.BOOK_URL
        target_url = (
            args.fetch_info
            if isinstance(args.fetch_info, str)
            else (args.url or default_url)
        )
        if source == "fenrirealm" and "fenrirealm.com" not in target_url:
            from fenrirealm.parser import _normalize_series_url
            target_url = _normalize_series_url(target_url)
        display_novel_info_flow(
            target_url,
            rr_fallback=bool(getattr(args, "rr_fallback", False)),
            rr_headless=getattr(args, "rr_headless", None),
        )
        return

    # Dispatch to Fenrir Realm scraper if --source=fenrirealm
    if getattr(args, "source", "novelight") == "fenrirealm":
        from fenrirealm.scraper import scrape_fenrirealm
        scrape_fenrirealm(args)
        return

    # Dispatch to Royal Road scraper if --source=royalroad
    if getattr(args, "source", "novelight") == "royalroad":
        from royalroad.scraper import scrape_royalroad
        scrape_royalroad(args)
        return

    selected_files: list[str] = []
    novel_description: str | None = None
    cover_image_path: str | None = getattr(args, "cover", None)
    chapters_dir = ""
    has_volumes = False
    custom_book_id = str(args.book_id) != str(config.BOOK_ID)

    if getattr(args, "build_only", False):
        prepare_library(
            args,
            source="novelight",
            default_slug=(
                config.BOOK_SLUG
                if not custom_book_id
                else f"book_{args.book_id}"
            ),
            default_title=config.BOOK_TITLE if not custom_book_id else "",
            default_author=config.BOOK_AUTHOR if not custom_book_id else "",
        )
        chapters_dir = os.path.join(args.output_dir, "chapters")
        saved_for_check = get_saved_chapter_files(chapters_dir)
        cover_image_path = getattr(args, "cover", None)
        import re as _re

        has_volumes = any(
            _re.search(r"vol_\d+", path, _re.IGNORECASE)
            for path in saved_for_check
        )
        logger.info("Build-only mode active. Skipping network fetches.")
        console.print()
        console.print(
            Panel.fit(
                f"[bold cyan]WNDownloader - Build Only[/bold cyan]\n"
                f"[dim]Title:[/dim] [yellow]{args.title}[/yellow]  "
                f"[dim]|[/dim]  [dim]Output:[/dim] [yellow]{args.output_dir}[/yellow]",
                border_style="cyan",
                padding=(0, 2),
            )
        )
        console.print()
    else:
        novel_url = getattr(args, "url", None) or (
            config.BOOK_URL
            if not custom_book_id
            else f"{config.BASE_URL}/book/{args.book_id}"
        )
        novel_cover_url: str | None = None
        if getattr(args, "url", None):
            with console.status("[bold cyan]Fetching novel details from URL...[/bold cyan]", spinner="dots"):
                info, _ = fetch_novel_details(args.url)
                if info.url:
                    novel_url = info.url
                if info.book_id:
                    args.book_id = info.book_id
                if info.first_chapter_id:
                    args.first_chapter_id = info.first_chapter_id
                if getattr(args, "title", None) is None and info.title:
                    args.title = info.title
                if getattr(args, "author", None) is None and info.author:
                    args.author = info.author
                if info.description:
                    novel_description = info.description
                if info.cover_url:
                    novel_cover_url = info.cover_url

        # Populate defaults for any metadata still unset
        if getattr(args, "title", None) is None:
            args.title = config.BOOK_TITLE
        if getattr(args, "author", None) is None:
            args.author = config.BOOK_AUTHOR or "Unknown"
        if getattr(args, "epub_filename", None) is None:
            args.epub_filename = f"{slugify(args.title)}.epub"

        slug = extract_novel_slug(
            url=getattr(args, "url", None),
            title=getattr(args, "title", None),
            default_slug=(
                config.BOOK_SLUG
                if not custom_book_id
                else f"book_{args.book_id}"
            ),
        )
        args.output_dir = resolve_output_dir(getattr(args, "output_dir", None), slug)
        chapters_dir = os.path.join(args.output_dir, "chapters")

        # Header banner
        console.print()
        console.print(
            Panel.fit(
                f"[bold cyan]WNDownloader[/bold cyan]\n"
                f"[dim]Book ID:[/dim] [yellow]{args.book_id}[/yellow]  "
                f"[dim]|[/dim]  [dim]Free Only:[/dim] [yellow]{args.free_only}[/yellow]  "
                f"[dim]|[/dim]  [dim]Output:[/dim] [yellow]{args.output_dir}[/yellow]",
                border_style="cyan",
                padding=(0, 2),
            )
        )
        console.print()

        # Phase 1: Fetch Index
        with console.status("[bold cyan]Fetching chapter index from Novelight...[/bold cyan]", spinner="dots"):
            all_chapters = fetch_chapter_index(
                book_id=args.book_id,
                chapter_id=args.first_chapter_id,
            )

        # Detect whether novel actually uses multiple volumes (Issue 6)
        distinct_volumes = {ch.volume for ch in all_chapters if ch.volume > 0}
        explicit_vol_titles = any(
            "vol." in ch.raw_title.lower() or "vol." in ch.display_title.lower()
            for ch in all_chapters
        )
        has_volumes = len(distinct_volumes) > 1 and explicit_vol_titles

        volumes_set = getattr(args, "volume_set", None)
        if volumes_set is None and getattr(args, "volumes", None):
            volumes_set = parse_volume_filter(args.volumes)

        # Phase 2: Filter chapters
        target_chapters = filter_chapters(
            chapters=all_chapters,
            free_only=args.free_only,
            volumes=volumes_set,
            start_chapter=args.start_chapter,
            max_chapters=args.max_chapters,
        )

        # If novel has flat chapters (no multiple volumes), normalize chapter volume to 0
        if not has_volumes:
            for ch in all_chapters:
                ch.volume = 0

        total_available = len(all_chapters)
        total_selected = len(target_chapters)
        logger.info(
            "Found %d total chapters. %d selected for download.",
            total_available,
            total_selected,
        )

        # If list-only mode, display table and exit
        if getattr(args, "list_only", False):
            console.print(_build_index_table(target_chapters, title=f"Chapter Index ({total_selected} chapters)"))
            return

        if not target_chapters:
            logger.warning("No chapters match the selected criteria.")
            return

        os.makedirs(chapters_dir, exist_ok=True)

        manifest = ManifestStore(
            args.output_dir,
            source="novelight",
            source_novel_id=str(args.book_id),
            source_url=novel_url,
            title=args.title or "",
            author=args.author or "",
        )

        # Resolve cover image (Issue 7: automatic cover fetching and embedding)
        if not cover_image_path:
            cover_url = getattr(args, "cover_url", None) or novel_cover_url
            if cover_url:
                try:
                    cover_image_path = download_cover_image(
                        cover_url=cover_url,
                        dest_dir=args.output_dir,
                        force=getattr(args, "force", False),
                    )
                except Exception as exc:
                    logger.warning("Failed downloading cover image: %s", exc)

            if not cover_image_path:
                cover_image_path = find_existing_cover(args.output_dir)

        # Chapter identity is the source ID; the ordinal is the full index
        # position, not the filtered position, so filter changes cannot shift
        # a cached chapter onto a different chapter's filename.
        source_ordinals = {
            ch.chapter_id: position
            for position, ch in enumerate(all_chapters, start=1)
        }
        manifest.sync_index(
            ChapterLocation(
                chapter_id=ch.chapter_id,
                ordinal=source_ordinals[ch.chapter_id],
                volume=ch.volume,
                chapter_number=ch.chapter_number,
                title=ch.display_title,
                source_url=ch.url,
                file_path=manifest.relative_path(
                    get_chapter_write_path(
                        source_ordinals[ch.chapter_id],
                        volume=ch.volume,
                        raw_title=ch.raw_title,
                        display_title=ch.display_title,
                        output_dir=chapters_dir,
                        use_volumes=has_volumes,
                    )
                ),
            )
            for ch in all_chapters
        )

        # Phase 3: Download Loop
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
            "[cyan]Scraping chapters...",
            total=total_selected,
        )

        report = RunReport(source="novelight")
        interrupted = False

        with progress:
            try:
                for idx, meta in enumerate(target_chapters, start=args.start_chapter):
                    ordinal = source_ordinals.get(meta.chapter_id, idx)
                    progress.update(
                        task_id,
                        description=f"[cyan]Ch {ordinal:>4}[/cyan] [dim]Vol.{meta.volume} Ch.{meta.chapter_number}[/dim]",
                    )

                    # Check cache
                    if not args.force and is_chapter_downloaded(
                        meta, ordinal, chapters_dir, manifest=manifest
                    ):
                        logger.debug("Chapter %s already exists. Skipping.", meta.display_title)
                        cached_path = manifest.cached_path(meta.chapter_id)
                        if cached_path:
                            selected_files.append(cached_path)
                        report.chapters.append(
                            ChapterResult(
                                chapter_id=meta.chapter_id,
                                ordinal=ordinal,
                                volume=meta.volume,
                                chapter_number=meta.chapter_number,
                                title=meta.display_title,
                                status=DownloadStatus.CACHED,
                                path=cached_path,
                            )
                        )
                        progress.advance(task_id)
                        continue

                    # Fetch chapter content
                    try:
                        read_url = f"{config.READ_CHAPTER_URL}/{meta.chapter_id}"
                        data = fetch_json(read_url)
                        content_html = data.get("content", "")

                        if is_chapter_content_empty(content_html):
                            logger.warning(
                                "Chapter %s (ID %s) has empty content (locked/unavailable).",
                                meta.display_title,
                                meta.chapter_id,
                            )
                            report.chapters.append(
                                ChapterResult(
                                    chapter_id=meta.chapter_id,
                                    ordinal=ordinal,
                                    volume=meta.volume,
                                    chapter_number=meta.chapter_number,
                                    title=meta.display_title,
                                    status=DownloadStatus.EMPTY,
                                )
                            )
                        else:
                            chapter = parse_chapter(content_html, meta=meta, ordinal=ordinal)
                            saved_path = save_chapter_file(
                                chapter,
                                output_dir=chapters_dir,
                                lang=args.lang,
                                use_volumes=has_volumes,
                                manifest=manifest,
                            )
                            selected_files.append(saved_path)
                            report.chapters.append(
                                ChapterResult(
                                    chapter_id=meta.chapter_id,
                                    ordinal=ordinal,
                                    volume=meta.volume,
                                    chapter_number=meta.chapter_number,
                                    title=chapter.display_title,
                                    status=DownloadStatus.SAVED,
                                    path=saved_path,
                                )
                            )

                    except Exception as exc:
                        logger.error("Failed fetching chapter %s: %s", meta.display_title, exc)
                        report.chapters.append(
                            ChapterResult(
                                chapter_id=meta.chapter_id,
                                ordinal=ordinal,
                                volume=meta.volume,
                                chapter_number=meta.chapter_number,
                                title=meta.display_title,
                                status=DownloadStatus.ERROR,
                                error=str(exc),
                            )
                        )

                    # Rate limiting
                    if idx < (args.start_chapter + total_selected - 1):
                        sleep_with_jitter(args.delay, args.jitter)

                    progress.advance(task_id)

            except KeyboardInterrupt:
                interrupted = True
                console.print()
                logger.warning("Scrape interrupted by user (Ctrl+C).")

        if interrupted:
            logger.info("Proceeding to compile EPUB with chapters downloaded so far...")

        if report.chapters:
            console.print()
            console.print(_build_chapter_table(report.chapters))

    # Phase 4: Compile EPUB
    if args.no_epub:
        logger.info("Skipping EPUB creation (--no-epub specified).")
        return

    epub_scope = resolve_epub_scope(args)
    saved_files = select_epub_files(epub_scope, chapters_dir, selected_files)
    logger.debug(
        "EPUB scope %s selected %d chapter file(s).",
        epub_scope,
        len(saved_files),
    )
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
                book_language=args.lang,
                book_description=novel_description,
                cover_image=cover_image_path,
                css_file=args.css,
                use_volumes=has_volumes,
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


def main() -> None:
    args = parse_arguments()
    setup_logging(args.verbose)
    try:
        scrape_novel(args)
    except ValueError as exc:
        logger.error("%s", exc)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
