import { describe, expect, it } from "vitest";

import {
  formatNewChapter,
  formatRemovedChapter,
  formatReorderedChapter,
  hasDiffPreview,
  hasUpdateChanges,
  isManualDownloadOnly,
  manualDownloadNote,
  newChapterReference,
  parseUpdateResult,
  removedChapterReference,
  reorderedChapterMove,
  supportsUpdateChecks,
  updateResultForNovel,
} from "../lib/update-check";
import { makeNovel, makeUpdateResult } from "./fixtures";

const FULL_CAPABILITIES = {
  has_index: true,
  has_stable_ids: true,
  supports_diff_update: true,
  supports_build_only: true,
  supports_list_only: true,
  update_note: null,
};

describe("update check helpers", () => {
  it("parses a service check result with counts and diff entries", () => {
    const result = parseUpdateResult({
      status: "updates_available",
      up_to_date: false,
      checked_at: "2026-12-16T12:00:00Z",
      next_check_at: "2026-12-17T12:03:00Z",
      new: [
        {
          chapter_id: "new-1",
          ordinal: 19,
          volume: 1,
          title: "The Long Night",
          chapter_number: "19",
        },
      ],
      reordered: [
        {
          chapter_id: "ch-5",
          title: "The Arrival",
          old_ordinal: 5,
          new_ordinal: 4,
        },
      ],
      removed: [
        { chapter_id: "old-1", ordinal: 7, title: "Lost Chapter" },
      ],
      reactivated: ["old-2"],
      unchanged: ["ch-1", "ch-2"],
      counts: {
        new: 1,
        removed: 1,
        reordered: 1,
        reactivated: 1,
        unchanged: 2,
        remote: 20,
        local: 18,
      },
    });

    expect(result).not.toBeNull();
    expect(result).toMatchObject({
      status: "updates_available",
      upToDate: false,
      checkedAt: "2026-12-16T12:00:00Z",
      nextCheckAt: "2026-12-17T12:03:00Z",
      counts: {
        new: 1,
        removed: 1,
        reordered: 1,
        reactivated: 1,
        unchanged: 2,
        remote: 20,
        local: 18,
      },
      error: null,
    });
    expect(result?.newChapters).toEqual([
      {
        chapterId: "new-1",
        ordinal: 19,
        volume: 1,
        title: "The Long Night",
        chapterNumber: "19",
      },
    ]);
    expect(result?.reorderedChapters[0]).toMatchObject({
      chapterId: "ch-5",
      oldOrdinal: 5,
      newOrdinal: 4,
    });
    expect(result?.removedChapters[0]).toMatchObject({
      chapterId: "old-1",
      ordinal: 7,
      title: "Lost Chapter",
    });
    expect(result?.reactivated).toEqual(["old-2"]);
  });

  it("derives counts from entries when counts are absent and tolerates bad rows", () => {
    const result = parseUpdateResult({
      status: "updates_available",
      new: [
        { chapter_id: "n1", title: "One" },
        "not-an-object",
      ],
      removed: [{ id: "r1", title: "Removed" }],
      reordered: [{ chapter_id: "o1", title: "Moved", old_ordinal: 3, new_ordinal: 1 }],
      reactivated: ["old-2", 42],
    });

    expect(result?.counts).toMatchObject({
      new: 1,
      removed: 1,
      reordered: 1,
      reactivated: 1,
      unchanged: 0,
    });
    expect(result?.newChapters).toHaveLength(1);
    expect(result?.reactivated).toEqual(["old-2"]);
    expect(parseUpdateResult(null)).toBeNull();
  });

  it("parses the stored error envelope and legacy check_failed payloads", () => {
    const failed = parseUpdateResult(
      makeUpdateResult({
        status: "check_failed",
        up_to_date: false,
        error: {
          code: "challenge_required",
          message: "Solve the browser challenge.",
          retryable: true,
          details: { url: "https://example.test" },
        },
      }),
    );
    expect(failed?.error).toEqual({
      code: "challenge_required",
      message: "Solve the browser challenge.",
      retryable: true,
      details: { url: "https://example.test" },
      diagnostics: null,
    });

    const legacy = updateResultForNovel(
      makeNovel({
        status: "check_failed",
        last_checked_at: "2026-12-15T10:00:00Z",
      }),
    );
    expect(legacy?.error).toMatchObject({
      code: null,
      retryable: true,
      message: "The last update check failed.",
    });
    expect(legacy?.checkedAt).toBe("2026-12-15T10:00:00Z");

    const withDefaults = updateResultForNovel(
      makeNovel({
        status: "up_to_date",
        last_checked_at: "2026-12-15T10:00:00Z",
        next_check_at: "2026-12-16T10:00:00Z",
        last_update_result: makeUpdateResult({
          status: "up_to_date",
          checked_at: null,
          next_check_at: null,
        }),
      }),
    );
    expect(withDefaults?.checkedAt).toBe("2026-12-15T10:00:00Z");
    expect(withDefaults?.nextCheckAt).toBe("2026-12-16T10:00:00Z");
    expect(updateResultForNovel(makeNovel({ status: "unknown" }))).toBeNull();
  });

  it("flags Fenrir and non-diff sources as manual download only", () => {
    const fenrir = makeNovel({
      source: "fenrirealm",
      capabilities: {
        ...FULL_CAPABILITIES,
        has_stable_ids: false,
        supports_diff_update: false,
        update_note: "Fenrir Realm has no stable chapter IDs.",
      },
    });
    expect(isManualDownloadOnly(fenrir)).toBe(true);
    expect(supportsUpdateChecks(fenrir)).toBe(false);
    expect(manualDownloadNote(fenrir)).toBe(
      "Fenrir Realm has no stable chapter IDs.",
    );

    const legacyFenrir = makeNovel({ source: "fenrirealm", capabilities: null });
    expect(isManualDownloadOnly(legacyFenrir)).toBe(true);
    expect(manualDownloadNote(legacyFenrir)).toContain(
      "This source does not support update checks.",
    );

    const novelight = makeNovel({
      source: "novelight",
      capabilities: FULL_CAPABILITIES,
    });
    expect(isManualDownloadOnly(novelight)).toBe(false);
    expect(supportsUpdateChecks(novelight)).toBe(true);
  });

  it("detects changes vs a diff preview from counts or entries", () => {
    const noChange = parseUpdateResult(
      makeUpdateResult({
        counts: { unchanged: 4, remote: 4, local: 4 },
      }),
    );
    const countsOnly = parseUpdateResult(
      makeUpdateResult({
        counts: { new: 2 },
      }),
    );
    const entriesOnly = parseUpdateResult({
      status: "updates_available",
      new: [{ chapter_id: "n1", title: "One" }],
    });
    const reactivatedOnly = parseUpdateResult({
      status: "updates_available",
      reactivated: ["old-1"],
    });

    expect(noChange && hasUpdateChanges(noChange)).toBe(false);
    expect(noChange && hasDiffPreview(noChange)).toBe(false);
    expect(countsOnly && hasUpdateChanges(countsOnly)).toBe(true);
    expect(countsOnly && hasDiffPreview(countsOnly)).toBe(false);
    expect(entriesOnly && hasUpdateChanges(entriesOnly)).toBe(true);
    expect(entriesOnly && hasDiffPreview(entriesOnly)).toBe(true);
    expect(reactivatedOnly && hasUpdateChanges(reactivatedOnly)).toBe(true);
    expect(reactivatedOnly && hasDiffPreview(reactivatedOnly)).toBe(true);
  });

  it("formats chapter diff entries for the preview", () => {
    const added = {
      chapterId: "n1",
      ordinal: 19,
      volume: 2,
      title: "The Long Night",
      chapterNumber: "19",
    };
    const removed = { chapterId: "r1", ordinal: 7, title: "Lost Chapter" };
    const reordered = {
      chapterId: "o1",
      title: "The Arrival",
      oldOrdinal: 5,
      newOrdinal: 4,
    };

    expect(newChapterReference(added)).toBe("Vol. 2 Ch. 19");
    expect(formatNewChapter(added)).toBe("Vol. 2 Ch. 19 — The Long Night");
    expect(
      formatNewChapter({ ...added, chapterNumber: null, volume: 0 }),
    ).toBe("#19 — The Long Night");
    expect(
      newChapterReference({ ...added, chapterNumber: null, volume: null, ordinal: null }),
    ).toBe("");
    expect(formatNewChapter({ ...added, title: "No Number", volume: null, ordinal: null, chapterNumber: null })).toBe(
      "No Number",
    );

    expect(removedChapterReference(removed)).toBe("#7");
    expect(formatRemovedChapter(removed)).toBe("#7 — Lost Chapter");
    expect(
      removedChapterReference({ ...removed, ordinal: null }),
    ).toBe("");
    expect(formatRemovedChapter({ ...removed, ordinal: null })).toBe(
      "Lost Chapter",
    );

    expect(reorderedChapterMove(reordered)).toBe("#5 → #4");
    expect(formatReorderedChapter(reordered)).toBe(
      "The Arrival (#5 → #4)",
    );
    expect(
      reorderedChapterMove({ ...reordered, oldOrdinal: null, newOrdinal: 1 }),
    ).toBe("? → #1");
    expect(
      reorderedChapterMove({ ...reordered, oldOrdinal: null, newOrdinal: null }),
    ).toBe("");
    expect(
      formatReorderedChapter({ ...reordered, oldOrdinal: null, newOrdinal: null }),
    ).toBe("The Arrival");
  });
});
