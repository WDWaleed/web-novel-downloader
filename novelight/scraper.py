"""Novelight download orchestration.

Fetches the chapter index, downloads chapter JSON, saves shared chapter files,
and hands the selected files to the shared EPUB finalizer. Presentation goes
through ``ui`` so this package stays free of Rich imports.
"""

from __future__ import annotations

import argparse
import logging
import os
import re

import config
import ui
from epub_builder import (
    build_epub,
    get_chapter_write_path,
    get_saved_chapter_files,
    save_chapter_file,
)
from fetcher import download_cover_image, fetch_json, sleep_with_jitter
from manifest import ChapterLocation, ManifestStore
from novelight.fetcher import fetch_chapter_index, fetch_novel_details
from novelight.parser import ChapterMeta, is_chapter_content_empty, parse_chapter
from results import ChapterResult, DownloadStatus, RunReport
from source_config import resolve_pacing
from updates import diff_manifest, has_download_failures, remote_from_novelight
from workflow import (
    EpubMetadata,
    finalize_epub,
    parse_volume_filter,
    prepare_library,
    resolve_cover,
    resolve_run_context,
)

logger = logging.getLogger(__name__)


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


def scrape_novelight(args: argparse.Namespace) -> None:
    """Execute the Novelight scraping workflow with the provided arguments."""
    run_report = getattr(args, "run_report", None)
    if run_report is None:
        run_report = RunReport(source="novelight")
        args.run_report = run_report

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
        args.report_url = getattr(args, "url", None) or ""

        has_volumes = any(
            re.search(r"vol_\d+", path, re.IGNORECASE)
            for path in saved_for_check
        )
        logger.info("Build-only mode active. Skipping network fetches.")
        ui.print_run_banner(args, build_only=True)
    else:
        novel_url = getattr(args, "url", None) or (
            config.BOOK_URL
            if not custom_book_id
            else f"{config.BASE_URL}/book/{args.book_id}"
        )
        novel_cover_url: str | None = None
        if getattr(args, "url", None):
            with ui.console.status(
                "[bold cyan]Fetching novel details from URL...[/bold cyan]",
                spinner="dots",
            ):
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

        args.report_url = novel_url
        context = resolve_run_context(
            args,
            source="novelight",
            default_slug=(
                config.BOOK_SLUG
                if not custom_book_id
                else f"book_{args.book_id}"
            ),
            default_title=config.BOOK_TITLE,
            default_author=config.BOOK_AUTHOR or "Unknown",
            url=getattr(args, "url", None),
        )
        chapters_dir = context.chapters_dir

        ui.print_run_banner(args)

        # Phase 1: Fetch Index
        with ui.console.status(
            "[bold cyan]Fetching chapter index from Novelight...[/bold cyan]",
            spinner="dots",
        ):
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

        check_updates = bool(getattr(args, "check_updates", False))
        new_only = bool(getattr(args, "new_only", False))
        manifest: ManifestStore | None = None
        diff = None

        if check_updates or new_only:
            manifest = ManifestStore(
                args.output_dir,
                source="novelight",
                source_novel_id=str(args.book_id),
                source_url=novel_url,
                title=args.title or "",
                author=args.author or "",
            )
            diff = diff_manifest(
                manifest.manifest,
                remote_from_novelight(all_chapters),
                is_complete=manifest.is_complete,
            )
            args.update_diff = diff.to_dict()

            if check_updates:
                ui.print_update_summary(diff)
                return

        # If list-only mode, display table and exit
        if getattr(args, "list_only", False):
            ui.console.print(
                ui._build_index_table(
                    target_chapters,
                    title=f"Chapter Index ({total_selected} chapters)",
                )
            )
            return

        if new_only:
            assert diff is not None
            target_chapters = [
                chapter
                for chapter in target_chapters
                if chapter.chapter_id in diff.download_ids
            ]
            total_selected = len(target_chapters)
            if not target_chapters:
                ui.print_update_summary(diff)
                return

        if not target_chapters:
            logger.warning("No chapters match the selected criteria.")
            return

        os.makedirs(chapters_dir, exist_ok=True)
        delay, jitter = resolve_pacing(
            "novelight",
            fast_mode=bool(getattr(args, "fast", False)),
            delay=getattr(args, "delay", None),
            jitter=getattr(args, "jitter", None),
        )

        if manifest is None:
            manifest = ManifestStore(
                args.output_dir,
                source="novelight",
                source_novel_id=str(args.book_id),
                source_url=novel_url,
                title=args.title or "",
                author=args.author or "",
            )

        cover_image_path = resolve_cover(
            args,
            source="novelight",
            cover_url=getattr(args, "cover_url", None) or novel_cover_url,
            download=download_cover_image,
        )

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
        progress = ui.create_progress()

        task_id = progress.add_task(
            "[cyan]Scraping chapters...",
            total=total_selected,
        )

        report = run_report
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
                        sleep_with_jitter(delay, jitter)

                    progress.advance(task_id)

            except KeyboardInterrupt:
                interrupted = True
                ui.console.print()
                logger.warning("Scrape interrupted by user (Ctrl+C).")

        if interrupted:
            logger.info("Proceeding to compile EPUB with chapters downloaded so far...")

        if report.chapters:
            ui.print_chapter_summary(report.chapters)

        if new_only and not getattr(args, "no_epub", False) and (
            interrupted or has_download_failures(report.chapters)
        ):
            logger.warning(
                "Keeping the previous EPUB because a new chapter failed."
            )
            ui.console.print(
                "[yellow]Keeping the previous EPUB because at least one new "
                "chapter failed or the run was interrupted.[/yellow]"
            )
            previous_epub = os.path.join(args.output_dir, args.epub_filename)
            if os.path.isfile(previous_epub):
                args.epub_path = previous_epub
            return

    # Phase 4: Compile EPUB through the shared finalizer.
    finalize_epub(
        args,
        chapters_dir,
        selected_files=selected_files,
        metadata=EpubMetadata(
            title=args.title,
            author=args.author,
            filename=args.epub_filename,
            language=getattr(args, "lang", "en"),
            description=novel_description,
            cover_image=cover_image_path,
            css_file=getattr(args, "css", None),
            use_volumes=has_volumes,
        ),
        build=build_epub,
        console=ui.console,
    )
