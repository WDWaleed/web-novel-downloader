"""Clean Royal Road's injected anti-piracy notices from saved chapters.

Usage:
    python scripts/clean_royalroad_watermarks.py output/argent-wings
    python scripts/clean_royalroad_watermarks.py output/argent-wings --no-rebuild
    python scripts/clean_royalroad_watermarks.py output/argent-wings --update
    python scripts/clean_royalroad_watermarks.py output/argent-wings --url URL

The script rewrites ``chapters/chapter_*.html`` in place using atomic
replacement, then rebuilds the EPUB through the normal Royal Road CLI. The
rebuild is limited to the chapters already on disk by default; pass ``--update``
to let the CLI fetch newly published chapters as well.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from bs4 import BeautifulSoup

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from royalroad.parser import (  # noqa: E402
    parse_royalroad_url,
    strip_royalroad_watermarks,
)


def find_fiction_url(chapter_files: list[Path]) -> str:
    """Return the fiction URL from a saved chapter's next-chapter metadata."""
    for path in chapter_files:
        soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
        meta = soup.find("meta", attrs={"name": "next-chapter-url"})
        content = str(meta.get("content") or "") if meta is not None else ""
        if not content:
            continue
        ref = parse_royalroad_url(content)
        if ref is not None:
            return ref.fiction_url
    return ""


def clean_chapter_file(path: Path, *, dry_run: bool = False) -> int:
    """Remove notices from one saved chapter file and return the count."""
    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    body = soup.body or soup
    removed = strip_royalroad_watermarks(body)

    for node in body.find_all(["p", "span", "div"]):
        if node.parent is None:
            continue
        if node.find(["img", "hr"]) is not None:
            continue
        if not node.get_text(strip=True):
            node.decompose()

    if removed and not dry_run:
        temp_path = path.with_name(path.name + ".tmp")
        temp_path.write_text(str(soup), encoding="utf-8")
        os.replace(temp_path, path)

    return removed


def _highest_chapter_ordinal(chapter_files: list[Path]) -> int:
    """Return the highest ``chapter_NNNN`` ordinal in ``chapter_files``."""
    ordinals = [
        int(match.group(1))
        for path in chapter_files
        if (match := re.search(r"chapter_(\d+)\.html$", path.name))
    ]
    return max(ordinals, default=0)


def rebuild_epub(
    novel_dir: Path,
    fiction_url: str,
    *,
    max_chapters: int = 0,
) -> None:
    """Rebuild the EPUB through the Royal Road CLI using cached chapters.

    ``max_chapters`` limits the CLI to the chapters already on disk so a
    cleanup does not silently download newly published chapters. Pass ``0`` to
    let the CLI consider every chapter.
    """
    command = [
        sys.executable,
        str(REPO_ROOT / "scraper.py"),
        fiction_url,
        "--source",
        "royalroad",
        "--output-dir",
        str(novel_dir.resolve()),
    ]
    if max_chapters:
        command.extend(["--max-chapters", str(max_chapters)])
    subprocess.run(command, cwd=REPO_ROOT, check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Remove Royal Road's injected anti-piracy notices from saved "
            "chapter HTML and rebuild the EPUB."
        )
    )
    parser.add_argument(
        "novel_dir",
        type=Path,
        help="Per-novel output directory containing chapters/",
    )
    parser.add_argument(
        "--url",
        help="Royal Road fiction URL; otherwise derived from chapter metadata",
    )
    parser.add_argument(
        "--no-rebuild",
        action="store_true",
        help="Only clean chapter files; do not rebuild the EPUB",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report how many notices would be removed without writing files",
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help=(
            "Let the rebuild fetch newly published chapters; by default the "
            "rebuild is limited to the chapters already on disk"
        ),
    )
    args = parser.parse_args(argv)

    novel_dir = args.novel_dir.resolve()
    chapters_dir = novel_dir / "chapters"
    if not chapters_dir.is_dir():
        parser.error(f"chapters directory not found: {chapters_dir}")

    chapter_files = sorted(chapters_dir.rglob("chapter_*.html"))
    if not chapter_files:
        parser.error(f"no chapter_*.html files found in {chapters_dir}")

    total_removed = 0
    changed_files = 0
    for path in chapter_files:
        removed = clean_chapter_file(path, dry_run=args.dry_run)
        if removed:
            total_removed += removed
            changed_files += 1
            action = "would remove" if args.dry_run else "removed"
            print(f"{action} {removed} notice(s): {path}")

    print(
        f"{'Would remove' if args.dry_run else 'Removed'} {total_removed} "
        f"notice(s) from {changed_files} of {len(chapter_files)} chapter file(s)."
    )

    if args.dry_run or args.no_rebuild:
        return 0

    fiction_url = ""
    if args.url:
        ref = parse_royalroad_url(args.url)
        if ref is None:
            parser.error(f"not a Royal Road fiction/chapter URL: {args.url!r}")
        fiction_url = ref.fiction_url
    else:
        fiction_url = find_fiction_url(chapter_files)

    if not fiction_url:
        print(
            "Could not derive the fiction URL from chapter metadata. "
            "Pass --url with the fiction or chapter URL to rebuild the EPUB.",
            file=sys.stderr,
        )
        return 1

    max_chapters = 0 if args.update else _highest_chapter_ordinal(chapter_files)
    print(f"Rebuilding EPUB for {fiction_url} ...")
    rebuild_epub(novel_dir, fiction_url, max_chapters=max_chapters)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
