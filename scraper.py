"""Compatibility entry point for WNDownloader.

The implementation now lives in focused modules:

- ``cli``: argument parsing, source dispatch, and exit codes
- ``ui``: Rich presentation, logging, and info flows
- ``novelight.fetcher``: Novelight network access and metadata
- ``novelight.scraper``: Novelight download orchestration

This module keeps historical imports and ``python scraper.py`` working.
New code should import from the focused modules directly.
"""

from __future__ import annotations

from cli import logger, main, parse_arguments, scrape_novel
from epub_builder import build_epub
from fetcher import download_cover_image, fetch_json, fetch_page, sleep_with_jitter
from novelight.fetcher import (
    fetch_chapter_index,
    fetch_novel_details,
    normalize_novel_url,
)
from novelight.scraper import (
    filter_chapters,
    is_chapter_downloaded,
    scrape_novelight,
)
from ui import (
    console,
    create_progress,
    display_novel_info,
    display_novel_info_flow,
    print_chapter_summary,
    print_run_banner,
    setup_logging,
)

__all__ = [
    "build_epub",
    "console",
    "create_progress",
    "display_novel_info",
    "display_novel_info_flow",
    "download_cover_image",
    "fetch_chapter_index",
    "fetch_json",
    "fetch_novel_details",
    "fetch_page",
    "filter_chapters",
    "is_chapter_downloaded",
    "logger",
    "main",
    "normalize_novel_url",
    "parse_arguments",
    "print_chapter_summary",
    "print_run_banner",
    "scrape_novel",
    "scrape_novelight",
    "setup_logging",
    "sleep_with_jitter",
]


if __name__ == "__main__":
    main()
