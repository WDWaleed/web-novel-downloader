"""Novelight parser compatibility layer.

The parser implementation still lives in the top-level ``parser`` module so
existing imports and fixtures keep working. This package path is the canonical
import for the Novelight adapter while the full move is deferred.
"""

from parser import (
    HOMOGLYPHS,
    TITLE_PATTERN,
    WATERMARK_PATTERN,
    Chapter,
    ChapterMeta,
    NovelInfo,
    clean_chapter_content,
    is_chapter_content_empty,
    is_redundant_header_paragraph,
    normalize_title,
    normalize_watermark_char,
    parse_chapter,
    parse_chapter_list,
    parse_chapter_title,
    parse_novel_info,
    strip_watermarks,
)

__all__ = [
    "HOMOGLYPHS",
    "TITLE_PATTERN",
    "WATERMARK_PATTERN",
    "Chapter",
    "ChapterMeta",
    "NovelInfo",
    "clean_chapter_content",
    "is_chapter_content_empty",
    "is_redundant_header_paragraph",
    "normalize_title",
    "normalize_watermark_char",
    "parse_chapter",
    "parse_chapter_list",
    "parse_chapter_title",
    "parse_novel_info",
    "strip_watermarks",
]
