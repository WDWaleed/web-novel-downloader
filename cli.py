"""WNDownloader command-line interface.

Owns argument parsing, source detection, adapter dispatch, and exit codes.
Source packages receive the parsed namespace and do the actual work.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Sequence

# Ensure UTF-8 output on Windows consoles to prevent UnicodeEncodeError
# before Rich creates its console.
if sys.platform == "win32":
    try:
        if sys.stdout and hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr and hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

import config
from flaresolverr import DEFAULT_SESSION_NAME
from manifest import utc_now
from profiles import apply_profile_override, print_profile_status, run_profile_command
from report import write_from_args
from results import RunReport
from ui import display_novel_info_flow, setup_logging
from utils import detect_source
from workflow import (
    detect_explicit_capabilities,
    parse_volume_filter,
    validate_workflow,
)

logger = logging.getLogger("wndownloader")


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
    parser.add_argument(
        "--report",
        type=str,
        default=None,
        metavar="PATH",
        help=(
            "Write a versioned, atomic JSON run report to PATH; interrupted "
            "and failed runs still record completed chapters"
        ),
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
            "novel (default: selected, or library for --build-only, "
            "--new-only, and background updates)"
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
        "--check-updates",
        action="store_true",
        help=(
            "Fetch the remote index and report new, removed, and reordered "
            "chapters without downloading chapter pages"
        ),
    )
    parser.add_argument(
        "--new-only",
        action="store_true",
        help=(
            "Download only chapters missing from the manifest, then rebuild "
            "the EPUB from all retained and new chapters"
        ),
    )
    parser.add_argument(
        "--profile-dir",
        type=str,
        default=None,
        metavar="PATH",
        help=(
            "Override the selected source's persistent browser profile "
            "directory for this run"
        ),
    )
    parser.add_argument(
        "--reset-profile",
        action="store_true",
        help=(
            "Delete the selected source's browser profile after confirmation, "
            "then exit"
        ),
    )
    parser.add_argument(
        "--open-login",
        action="store_true",
        help=(
            "Open the selected source's browser profile, wait for a manual "
            "challenge/login, then close it"
        ),
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the --reset-profile confirmation prompt (non-interactive use)",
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
        "--flaresolverr",
        type=str,
        default=os.environ.get("FLARESOLVERR_URL") or None,
        metavar="URL",
        help=(
            "Route Fenrir Realm fetches through the FlareSolverr instance at URL "
            "(env: FLARESOLVERR_URL; the flag wins over the env var)"
        ),
    )
    parser.add_argument(
        "--flaresolverr-session",
        type=str,
        default=os.environ.get("FLARESOLVERR_SESSION") or DEFAULT_SESSION_NAME,
        metavar="NAME",
        help=(
            "FlareSolverr session name used to persist cookies between fetches "
            f"(env: FLARESOLVERR_SESSION; default: {DEFAULT_SESSION_NAME})"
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
        target_url = args.url or (
            args.fetch_info if isinstance(args.fetch_info, str) else None
        )
        args.source = detect_source(target_url, default="novelight")

    # Keep only explicit pacing overrides here. Each adapter resolves its own
    # source defaults from source_config so no source-specific branch is needed.
    args.delay = getattr(args, "delay", None)
    args.jitter = getattr(args, "jitter", None)

    try:
        args.volume_set = parse_volume_filter(args.volumes)
        validate_workflow(args)
    except ValueError as exc:
        parser.error(str(exc))

    return args


def scrape_novel(args: argparse.Namespace) -> None:
    """Dispatch a parsed namespace and write the optional JSON report."""
    # Resolve source platform if still auto
    if getattr(args, "source", "auto") == "auto":
        target_url = getattr(args, "url", None) or (
            getattr(args, "fetch_info", None)
            if isinstance(getattr(args, "fetch_info", None), str)
            else None
        )
        args.source = detect_source(target_url, default="novelight")

    validate_workflow(args)

    started_at = utc_now()
    args.run_report = getattr(args, "run_report", None) or RunReport(
        source=args.source
    )
    if not getattr(args, "report_url", None):
        args.report_url = getattr(args, "url", None) or ""
    args.epub_path = None

    error: BaseException | None = None
    try:
        _dispatch(args)
    except BaseException as exc:
        error = exc
        raise
    finally:
        if getattr(args, "report", None):
            write_from_args(args, started_at=started_at, error=error)


def _dispatch(args: argparse.Namespace) -> None:
    """Route a validated namespace to the info flow or a source adapter."""
    if getattr(args, "reset_profile", False) or getattr(args, "open_login", False):
        run_profile_command(args)
        return

    profile_status = apply_profile_override(
        str(getattr(args, "source", "")), getattr(args, "profile_dir", None)
    )
    if profile_status is not None:
        print_profile_status(profile_status)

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

    from novelight.scraper import scrape_novelight

    scrape_novelight(args)


def main() -> None:
    args = parse_arguments()
    setup_logging(args.verbose)
    try:
        scrape_novel(args)
    except ValueError as exc:
        logger.error("%s", exc)
        raise SystemExit(2) from exc
    except KeyboardInterrupt:
        logger.warning("Interrupted by user.")
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
