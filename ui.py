"""Rich terminal presentation for WNDownloader.

All Rich imports live here so source packages and the future service layer can
reuse the download logic without pulling in terminal rendering.
"""

from __future__ import annotations

import logging
from collections import defaultdict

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

from novelight.fetcher import fetch_novel_details, normalize_novel_url
from novelight.parser import ChapterMeta, NovelInfo
from results import ChapterResult, render_status
from updates import ChapterDiff
from utils import detect_source

console = Console(highlight=False)
logger = logging.getLogger(__name__)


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


def create_progress() -> Progress:
    """Build the shared chapter-download progress bar."""
    return Progress(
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


def print_run_banner(args, *, build_only: bool = False) -> None:
    """Render the Novelight run header (normal or build-only)."""
    console.print()
    if build_only:
        text = (
            f"[bold cyan]WNDownloader - Build Only[/bold cyan]\n"
            f"[dim]Title:[/dim] [yellow]{args.title}[/yellow]  "
            f"[dim]|[/dim]  [dim]Output:[/dim] [yellow]{args.output_dir}[/yellow]"
        )
    else:
        text = (
            f"[bold cyan]WNDownloader[/bold cyan]\n"
            f"[dim]Book ID:[/dim] [yellow]{args.book_id}[/yellow]  "
            f"[dim]|[/dim]  [dim]Free Only:[/dim] [yellow]{args.free_only}[/yellow]  "
            f"[dim]|[/dim]  [dim]Output:[/dim] [yellow]{args.output_dir}[/yellow]"
        )
    console.print(
        Panel.fit(text, border_style="cyan", padding=(0, 2))
    )
    console.print()


def print_chapter_summary(chapters: list[ChapterResult]) -> None:
    """Render the end-of-run chapter status table."""
    console.print()
    console.print(_build_chapter_table(chapters))


def print_update_summary(diff: ChapterDiff) -> None:
    """Render the manifest diff used by update checking and delta downloads."""
    console.print()
    if diff.up_to_date:
        console.print(
            "[bold green]Up to date.[/bold green] No new, removed, reordered, "
            "or incomplete chapters."
        )
        console.print()
        return

    table = Table(title="Chapter Updates")
    table.add_column("Change", style="cyan", no_wrap=True)
    table.add_column("Chapter")
    table.add_column("Details", style="dim")

    for chapter in diff.new:
        table.add_row("New", f"{chapter.ordinal}. {chapter.title}", "")
    for record in diff.removed:
        table.add_row(
            "Removed",
            f"{record.ordinal}. {record.title}",
            "not in the remote index",
        )
    for entry in diff.reordered:
        table.add_row(
            "Reordered",
            f"{entry['new_ordinal']}. {entry['title']}",
            f"was {entry['old_ordinal']}",
        )
    for chapter in diff.incomplete:
        table.add_row(
            "Incomplete",
            f"{chapter.ordinal}. {chapter.title}",
            "local file missing or damaged",
        )

    console.print(table)
    console.print()


def display_novel_info(
    info: NovelInfo, chapters: list[ChapterMeta] | None = None
) -> None:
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
    with console.status(
        f"[bold cyan]Fetching novel details from {canonical_url}...[/bold cyan]",
        spinner="dots",
    ):
        info, chapters = fetch_novel_details(canonical_url)

    display_novel_info(info, chapters)


def _build_index_table(
    chapters: list[ChapterMeta], title: str = "Chapter List"
) -> Table:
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
