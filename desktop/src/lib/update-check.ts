import type { Novel } from "../api/types";
import {
  parseJobDiagnostics,
  parseJobError,
  type JobDiagnostics,
} from "./job-error";

export interface NewChapterEntry {
  chapterId: string;
  ordinal: number | null;
  volume: number | null;
  title: string;
  chapterNumber: string | null;
}

export interface RemovedChapterEntry {
  chapterId: string;
  ordinal: number | null;
  title: string;
}

export interface ReorderedChapterEntry {
  chapterId: string;
  title: string;
  oldOrdinal: number | null;
  newOrdinal: number | null;
}

export interface FailedChapterEntry {
  chapterId: string;
  explicitId: string | null;
  ordinal: number | null;
  title: string;
  errorMessage: string | null;
  errorCode: string | null;
  diagnostics: JobDiagnostics | null;
}

export interface UpdateCheckError {
  code: string | null;
  message: string;
  retryable: boolean;
  details: Record<string, unknown> | null;
  diagnostics: JobDiagnostics | null;
}

export interface UpdateCheckCounts {
  new: number;
  removed: number;
  reordered: number;
  reactivated: number;
  unchanged: number;
  remote: number;
  local: number;
}

export interface UpdateCheckResult {
  status: string;
  upToDate: boolean;
  checkedAt: string | null;
  nextCheckAt: string | null;
  newChapters: NewChapterEntry[];
  removedChapters: RemovedChapterEntry[];
  reorderedChapters: ReorderedChapterEntry[];
  reactivated: string[];
  counts: UpdateCheckCounts;
  error: UpdateCheckError | null;
}

const DEFAULT_MANUAL_NOTE =
  "This source does not support update checks. Download chapters manually from the source.";

type UnknownRecord = Record<string, unknown>;

function isRecord(value: unknown): value is UnknownRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function stringValue(value: unknown): string | null {
  return typeof value === "string" && value.length > 0 ? value : null;
}

function numberValue(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function parseNewChapter(value: unknown, index: number): NewChapterEntry | null {
  if (!isRecord(value)) {
    return null;
  }
  return {
    chapterId:
      stringValue(value.chapter_id) ??
      stringValue(value.id) ??
      `new-chapter-${index}`,
    ordinal: numberValue(value.ordinal),
    volume: numberValue(value.volume),
    title: stringValue(value.title) ?? "Untitled chapter",
    chapterNumber: stringValue(value.chapter_number),
  };
}

function parseRemovedChapter(
  value: unknown,
  index: number,
): RemovedChapterEntry | null {
  if (!isRecord(value)) {
    return null;
  }
  return {
    chapterId:
      stringValue(value.chapter_id) ??
      stringValue(value.id) ??
      `removed-chapter-${index}`,
    ordinal: numberValue(value.ordinal),
    title: stringValue(value.title) ?? "Untitled chapter",
  };
}

function parseReorderedChapter(
  value: unknown,
  index: number,
): ReorderedChapterEntry | null {
  if (!isRecord(value)) {
    return null;
  }
  return {
    chapterId:
      stringValue(value.chapter_id) ??
      stringValue(value.id) ??
      `reordered-chapter-${index}`,
    title: stringValue(value.title) ?? "Untitled chapter",
    oldOrdinal: numberValue(value.old_ordinal),
    newOrdinal: numberValue(value.new_ordinal),
  };
}

function parseError(value: unknown): UpdateCheckError | null {
  if (typeof value === "string" && value.length > 0) {
    return {
      code: null,
      message: value,
      retryable: false,
      details: null,
      diagnostics: null,
    };
  }
  if (!isRecord(value)) {
    return null;
  }
  const details = isRecord(value.details) ? value.details : null;
  return {
    code: stringValue(value.code),
    message: stringValue(value.message) ?? "The last update check failed.",
    retryable: value.retryable === true,
    details,
    diagnostics: parseJobDiagnostics(details?.diagnostics),
  };
}

function parseStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.filter((item): item is string => typeof item === "string");
}

/** Turn the service's untyped `last_update_result` JSON into a safe view model. */
export function parseUpdateResult(
  value: Record<string, unknown> | null | undefined,
): UpdateCheckResult | null {
  if (!isRecord(value)) {
    return null;
  }

  const newChapters = Array.isArray(value.new)
    ? value.new
        .map(parseNewChapter)
        .filter((entry): entry is NewChapterEntry => entry !== null)
    : [];
  const removedChapters = Array.isArray(value.removed)
    ? value.removed
        .map(parseRemovedChapter)
        .filter((entry): entry is RemovedChapterEntry => entry !== null)
    : [];
  const reorderedChapters = Array.isArray(value.reordered)
    ? value.reordered
        .map(parseReorderedChapter)
        .filter((entry): entry is ReorderedChapterEntry => entry !== null)
    : [];
  const reactivated = parseStringArray(value.reactivated);
  const unchanged = parseStringArray(value.unchanged);
  const rawCounts = isRecord(value.counts) ? value.counts : {};
  const counts: UpdateCheckCounts = {
    new: numberValue(rawCounts.new) ?? newChapters.length,
    removed: numberValue(rawCounts.removed) ?? removedChapters.length,
    reordered: numberValue(rawCounts.reordered) ?? reorderedChapters.length,
    reactivated: numberValue(rawCounts.reactivated) ?? reactivated.length,
    unchanged: numberValue(rawCounts.unchanged) ?? unchanged.length,
    remote: numberValue(rawCounts.remote) ?? 0,
    local: numberValue(rawCounts.local) ?? 0,
  };
  const status = stringValue(value.status) ?? "unknown";
  const parsedError = parseError(value.error);
  const error =
    parsedError ??
    (status === "check_failed"
      ? {
          code: null,
          message: "The last update check failed.",
          retryable: true,
          details: null,
          diagnostics: null,
        }
      : null);
  const upToDate =
    typeof value.up_to_date === "boolean"
      ? value.up_to_date
      : status === "up_to_date";

  return {
    status,
    upToDate,
    checkedAt: stringValue(value.checked_at),
    nextCheckAt: stringValue(value.next_check_at),
    newChapters,
    removedChapters,
    reorderedChapters,
    reactivated,
    counts,
    error,
  };
}

/** Read the last update result for a novel, synthesizing legacy failures. */
export function updateResultForNovel(novel: Novel): UpdateCheckResult | null {
  const parsed = parseUpdateResult(novel.last_update_result);
  if (parsed) {
    return {
      ...parsed,
      checkedAt: parsed.checkedAt ?? novel.last_checked_at,
      nextCheckAt: parsed.nextCheckAt ?? novel.next_check_at,
    };
  }
  if (novel.status === "check_failed") {
    return {
      status: "check_failed",
      upToDate: false,
      checkedAt: novel.last_checked_at,
      nextCheckAt: novel.next_check_at,
      newChapters: [],
      removedChapters: [],
      reorderedChapters: [],
      reactivated: [],
      counts: {
        new: 0,
        removed: 0,
        reordered: 0,
        reactivated: 0,
        unchanged: 0,
        remote: 0,
        local: 0,
      },
      error: {
        code: null,
        message: "The last update check failed.",
        retryable: true,
        details: null,
        diagnostics: null,
      },
    };
  }
  return null;
}

export function isManualDownloadOnly(
  novel: Pick<Novel, "source" | "capabilities">,
): boolean {
  if (novel.capabilities) {
    return !novel.capabilities.supports_diff_update;
  }
  return novel.source === "fenrirealm";
}

export function supportsUpdateChecks(
  novel: Pick<Novel, "source" | "capabilities">,
): boolean {
  return !isManualDownloadOnly(novel);
}

export function manualDownloadNote(
  novel: Pick<Novel, "capabilities">,
): string {
  const note = novel.capabilities?.update_note?.trim();
  return note || DEFAULT_MANUAL_NOTE;
}

export function hasUpdateChanges(result: UpdateCheckResult): boolean {
  return (
    result.counts.new > 0 ||
    result.counts.reordered > 0 ||
    result.counts.removed > 0 ||
    result.counts.reactivated > 0 ||
    result.newChapters.length > 0 ||
    result.reorderedChapters.length > 0 ||
    result.removedChapters.length > 0 ||
    result.reactivated.length > 0
  );
}

export function hasDiffPreview(result: UpdateCheckResult): boolean {
  return (
    result.newChapters.length > 0 ||
    result.removedChapters.length > 0 ||
    result.reorderedChapters.length > 0 ||
    result.reactivated.length > 0
  );
}

function chapterReference(
  ordinal: number | null,
  chapterNumber: string | null,
  volume: number | null,
): string {
  const parts: string[] = [];
  if (volume !== null && volume > 0) {
    parts.push(`Vol. ${volume}`);
  }
  if (chapterNumber) {
    parts.push(`Ch. ${chapterNumber}`);
  } else if (ordinal !== null) {
    parts.push(`#${ordinal}`);
  }
  return parts.join(" ");
}

/** Parse per-chapter failures recorded in a partial update job result. */
export function parseFailedChapters(value: unknown): FailedChapterEntry[] {
  if (!Array.isArray(value)) {
    return [];
  }
  const entries: FailedChapterEntry[] = [];
  value.forEach((item, index) => {
    if (!isRecord(item)) {
      return;
    }
    const parsedError = parseJobError(item.error);
    entries.push({
      chapterId: stringValue(item.chapter_id) ?? `failed-${index}`,
      explicitId: stringValue(item.chapter_id) ?? stringValue(item.id),
      ordinal: numberValue(item.ordinal),
      title: stringValue(item.title) ?? "Untitled chapter",
      errorMessage: parsedError?.message ?? null,
      errorCode: parsedError?.code ?? null,
      diagnostics: parsedError?.diagnostics ?? null,
    });
  });
  return entries;
}

export function newChapterReference(entry: NewChapterEntry): string {
  return chapterReference(entry.ordinal, entry.chapterNumber, entry.volume);
}

export function removedChapterReference(entry: RemovedChapterEntry): string {
  return entry.ordinal !== null ? `#${entry.ordinal}` : "";
}

export function reorderedChapterMove(entry: ReorderedChapterEntry): string {
  if (entry.oldOrdinal === null && entry.newOrdinal === null) {
    return "";
  }
  const from = entry.oldOrdinal !== null ? `#${entry.oldOrdinal}` : "?";
  const to = entry.newOrdinal !== null ? `#${entry.newOrdinal}` : "?";
  return `${from} → ${to}`;
}

export function formatNewChapter(entry: NewChapterEntry): string {
  const reference = newChapterReference(entry);
  return reference ? `${reference} — ${entry.title}` : entry.title;
}

export function formatRemovedChapter(entry: RemovedChapterEntry): string {
  const reference = removedChapterReference(entry);
  return reference ? `${reference} — ${entry.title}` : entry.title;
}

export function formatReorderedChapter(entry: ReorderedChapterEntry): string {
  const move = reorderedChapterMove(entry);
  return move ? `${entry.title} (${move})` : entry.title;
}
