import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { Capabilities, Chapter, Novel } from "../api/types";
import {
  SERVICE_ENDPOINT,
  TEST_PATHS,
  makeChapter,
  makeChapterPage,
  makeJob,
  makeJobDetail,
  makeNovel,
  makeUpdateResult,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

const PATHS_URL = `${SERVICE_ENDPOINT}/api/system/paths`;

const FULL_CAPABILITIES: Capabilities = {
  has_index: true,
  has_stable_ids: true,
  supports_diff_update: true,
  supports_build_only: true,
  supports_list_only: true,
  update_note: null,
};

const FENRIR_CAPABILITIES: Capabilities = {
  has_index: true,
  has_stable_ids: false,
  supports_diff_update: false,
  supports_build_only: true,
  supports_list_only: false,
  update_note:
    "Fenrir Realm's rendered chapter grid provides chapter counts and selection, but stable chapter IDs, missing chapters, and pagination are not yet validated, so update checks and delta downloads are unavailable.",
};

const SEQUENTIAL_CAPABILITIES: Capabilities = {
  ...FENRIR_CAPABILITIES,
  has_index: false,
};

function novelUrl(id: string): string {
  return `${SERVICE_ENDPOINT}/api/novels/${id}`;
}

function chaptersUrl(id: string): string {
  return `${SERVICE_ENDPOINT}/api/novels/${id}/chapters`;
}

function countStates(chapters: Chapter[]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const chapter of chapters) {
    counts[chapter.state] = (counts[chapter.state] ?? 0) + 1;
  }
  return counts;
}

/** Serve one novel and its complete chapter index, honoring limit/offset. */
function serveNovel(novel: Novel, chapters: Chapter[]) {
  server.use(
    http.get(novelUrl(novel.id), () => HttpResponse.json(novel)),
    http.get(chaptersUrl(novel.id), ({ request }) => {
      const url = new URL(request.url);
      const limit = Math.max(1, Number(url.searchParams.get("limit") ?? 500));
      const offset = Math.max(0, Number(url.searchParams.get("offset") ?? 0));
      return HttpResponse.json(
        makeChapterPage(chapters.slice(offset, offset + limit), {
          total: chapters.length,
          limit,
          offset,
          counts: novel.counts,
        }),
      );
    }),
  );
}

beforeEach(() => {
  server.use(
    http.get(PATHS_URL, () => HttpResponse.json(TEST_PATHS)),
  );
});

describe("novel detail", () => {
  it("loads every page but virtualizes a 2,000-row chapter list", async () => {
    const user = userEvent.setup();
    const chapters = Array.from({ length: 2_000 }, (_, index) =>
      makeChapter({
        id: index + 1,
        ordinal: index + 1,
        title: `Chapter ${index + 1}`,
      }),
    );
    const novel = makeNovel({
      id: "huge",
      title: "Huge Saga",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      status: "up_to_date",
      capabilities: FULL_CAPABILITIES,
      epub_path: "C:\\Library\\novels\\huge\\Huge Saga.epub",
      epub_updated_at: "2026-12-15T10:00:00Z",
    });
    serveNovel(novel, chapters);

    renderApp({ route: "/novels/huge" });

    expect(
      await screen.findByRole("heading", { level: 2, name: "Huge Saga" }),
    ).toBeInTheDocument();
    const table = await screen.findByRole("table", {
      name: "Chapters in Huge Saga",
    });

    expect(within(table).getByText("Chapter 1")).toBeInTheDocument();
    expect(
      screen.getByText("2000 of 2000 chapters downloaded"),
    ).toBeInTheDocument();
    expect(table).toHaveAttribute("aria-rowcount", "2001");
    expect(within(table).queryByText("Chapter 100")).not.toBeInTheDocument();
    expect(within(table).getAllByRole("row").length).toBeLessThan(40);

    await user.type(screen.getByLabelText("Search chapters"), "1999");

    expect(within(table).getByText("Chapter 1999")).toBeInTheDocument();
    expect(within(table).queryByText("Chapter 1")).not.toBeInTheDocument();
    expect(screen.getByText("1 of 2000 chapters")).toBeInTheDocument();
  });

  it("filters chapters by state and title", async () => {
    const user = userEvent.setup();
    const chapters = [
      makeChapter({ id: 1, ordinal: 1, title: "The Arrival" }),
      makeChapter({
        id: 2,
        ordinal: 2,
        title: "Broken Bridge",
        state: "failed",
        error: "HTTP 500",
        byte_size: null,
        downloaded_at: null,
      }),
      makeChapter({
        id: 3,
        ordinal: 3,
        title: "A New Dawn",
        state: "pending",
        file_path: null,
        byte_size: null,
        downloaded_at: null,
      }),
      makeChapter({ id: 4, ordinal: 4, title: "The Long Road" }),
      makeChapter({
        id: 5,
        ordinal: 5,
        title: "Storm Warning",
        state: "failed",
        error: "Timed out",
        byte_size: null,
        downloaded_at: null,
      }),
      makeChapter({ id: 6, ordinal: 6, title: "Homecoming" }),
      makeChapter({
        id: 7,
        ordinal: 7,
        title: "Lost Pages",
        state: "missing",
        file_path: null,
        byte_size: null,
        downloaded_at: null,
      }),
    ];
    const novel = makeNovel({
      id: "mixed",
      title: "Mixed States",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      capabilities: FULL_CAPABILITIES,
    });
    serveNovel(novel, chapters);

    renderApp({ route: "/novels/mixed" });

    const table = await screen.findByRole("table", {
      name: "Chapters in Mixed States",
    });
    expect(within(table).getByText("The Arrival")).toBeInTheDocument();

    const stateFilter = screen.getByLabelText("Filter by state");
    expect(
      screen.getByRole("option", { name: "Failed (2)" }),
    ).toBeInTheDocument();

    await user.selectOptions(stateFilter, "failed");

    expect(screen.getByText("2 of 7 chapters")).toBeInTheDocument();
    expect(within(table).getByText("Broken Bridge")).toBeInTheDocument();
    expect(within(table).getByText("Storm Warning")).toBeInTheDocument();
    expect(within(table).getByText("HTTP 500")).toBeInTheDocument();
    expect(within(table).queryByText("The Arrival")).not.toBeInTheDocument();

    await user.selectOptions(stateFilter, "all");
    await user.type(screen.getByLabelText("Search chapters"), "storm");

    expect(within(table).getByText("Storm Warning")).toBeInTheDocument();
    expect(screen.getByText("1 of 7 chapters")).toBeInTheDocument();
    expect(within(table).queryByText("The Arrival")).not.toBeInTheDocument();

    await user.clear(screen.getByLabelText("Search chapters"));
    await user.type(screen.getByLabelText("Search chapters"), "dragon");

    expect(await screen.findByText("No chapters match")).toBeInTheDocument();

    await user.click(screen.getAllByRole("button", { name: "Clear filters" })[0]);

    const restored = await screen.findByRole("table", {
      name: "Chapters in Mixed States",
    });
    expect(within(restored).getByText("The Arrival")).toBeInTheDocument();
    expect(
      screen.queryByText("No chapters match"),
    ).not.toBeInTheDocument();
  });

  it("renders an indexed novel with a genuine zero total normally", async () => {
    const novel = makeNovel({
      id: "empty",
      title: "Empty Draft",
      chapter_count: 0,
      counts: {},
      status: "unknown",
      capabilities: FULL_CAPABILITIES,
    });
    serveNovel(novel, []);

    renderApp({ route: "/novels/empty" });

    await screen.findByRole("heading", { level: 2, name: "Empty Draft" });

    expect(screen.getByText("0 complete")).toBeInTheDocument();
    expect(screen.queryByText("Total chapters unknown")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check now" })).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "Download missing" }),
    ).toBeEnabled();
    expect(screen.getByRole("button", { name: "Update" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Rebuild EPUB" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Rebuild selected" }),
    ).toBeDisabled();
    expect(screen.getByRole("button", { name: "Open EPUB" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save a copy" })).toBeDisabled();
    expect(screen.getByText("Not built yet")).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Reveal files" }),
      ).toBeEnabled(),
    );
    expect(
      screen.getByRole("button", { name: "Edit metadata" }),
    ).toBeEnabled();
  });

  it("enables rebuild and EPUB actions once chapters are downloaded", async () => {
    const chapters = [1, 2, 3].map((ordinal) =>
      makeChapter({ id: ordinal, ordinal, title: `Chapter ${ordinal}` }),
    );
    const novel = makeNovel({
      id: "full",
      title: "Finished Book",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      status: "up_to_date",
      capabilities: FULL_CAPABILITIES,
      epub_path: "C:\\Library\\novels\\full\\Finished Book.epub",
      epub_updated_at: "2026-12-15T10:00:00Z",
    });
    serveNovel(novel, chapters);

    renderApp({ route: "/novels/full" });

    await screen.findByRole("heading", { level: 2, name: "Finished Book" });
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Reveal files" }),
      ).toBeEnabled(),
    );

    expect(screen.getByRole("button", { name: "Check now" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Update" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Rebuild EPUB" })).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "Rebuild selected" }),
    ).toBeEnabled();
    expect(screen.getByRole("button", { name: "Open EPUB" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Save a copy" })).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "Download missing" }),
    ).toBeDisabled();
  });

  it("shows an unknown total and keeps sequential download available without an index", async () => {
    const novel = makeNovel({
      id: "no-index",
      title: "No Index",
      source: "fenrirealm",
      chapter_count: null,
      counts: {},
      capabilities: SEQUENTIAL_CAPABILITIES,
    });
    serveNovel(novel, []);

    renderApp({ route: "/novels/no-index" });

    await screen.findByRole("heading", { level: 2, name: "No Index" });

    expect(screen.getByText("Total chapters unknown")).toBeInTheDocument();
    expect(screen.queryByText("0 / 0 chapters")).not.toBeInTheDocument();
    const check = screen.getByRole("button", { name: "Check now" });
    expect(check).toBeDisabled();
    expect(check).toHaveAttribute(
      "title",
      "This source does not support update checks.",
    );
    expect(screen.getByRole("button", { name: "Update" })).toBeDisabled();
    const download = screen.getByRole("button", {
      name: "Download missing",
    });
    expect(download).toBeEnabled();
    expect(download).toHaveAttribute(
      "title",
      "Download chapters sequentially from the source.",
    );
    expect(screen.getByRole("button", { name: "Rebuild EPUB" })).toBeDisabled();
  });

  it("disables check and update for a rendered Fenrir index with a known count", async () => {
    const novel = makeNovel({
      id: "fenrir-rendered",
      title: "Fenrir Rendered",
      source: "fenrirealm",
      chapter_count: 897,
      counts: { pending: 897 },
      capabilities: FENRIR_CAPABILITIES,
    });
    serveNovel(novel, []);

    renderApp({ route: "/novels/fenrir-rendered" });

    await screen.findByRole("heading", {
      level: 2,
      name: "Fenrir Rendered",
    });

    expect(
      screen.queryByText("Total chapters unknown"),
    ).not.toBeInTheDocument();
    expect(screen.getByText("897 chapters missing")).toBeInTheDocument();
    const check = screen.getByRole("button", { name: "Check now" });
    expect(check).toBeDisabled();
    expect(check).toHaveAttribute(
      "title",
      "This source does not support update checks.",
    );
    expect(screen.getByText("Manual download only")).toBeInTheDocument();
    expect(
      screen.getByText(FENRIR_CAPABILITIES.update_note as string),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Retry" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Update" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Download missing" }),
    ).toBeEnabled();
    expect(screen.getByRole("button", { name: "Rebuild EPUB" })).toBeDisabled();
  });

  it("falls back to index actions when capabilities are null", async () => {
    const chapters = [
      makeChapter({ id: 1, ordinal: 1, title: "Chapter 1" }),
      makeChapter({
        id: 2,
        ordinal: 2,
        title: "Chapter 2",
        state: "pending",
        file_path: null,
        byte_size: null,
        downloaded_at: null,
      }),
    ];
    const novel = makeNovel({
      id: "legacy-capabilities",
      title: "Legacy Capabilities",
      chapter_count: 2,
      counts: countStates(chapters),
      capabilities: null,
    });
    serveNovel(novel, chapters);

    renderApp({ route: "/novels/legacy-capabilities" });

    await screen.findByRole("heading", {
      level: 2,
      name: "Legacy Capabilities",
    });
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Reveal files" }),
      ).toBeEnabled(),
    );

    expect(screen.getByRole("button", { name: "Check now" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Update" })).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "Download missing" }),
    ).toBeEnabled();
    expect(screen.getByRole("button", { name: "Rebuild EPUB" })).toBeEnabled();
  });

  it("bases rebuild on completed chapters when the total is unknown", async () => {
    const chapters = [
      makeChapter({ id: 1, ordinal: 1, title: "Chapter 1" }),
    ];
    const novel = makeNovel({
      id: "fenrir-progress",
      title: "Fenrir Progress",
      source: "fenrirealm",
      chapter_count: null,
      counts: { complete: chapters.length },
      capabilities: SEQUENTIAL_CAPABILITIES,
    });
    serveNovel(novel, chapters);

    renderApp({ route: "/novels/fenrir-progress" });

    await screen.findByRole("heading", { level: 2, name: "Fenrir Progress" });

    expect(screen.getByText("Total chapters unknown")).toBeInTheDocument();
    expect(screen.getByText("1 complete")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check now" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Update" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Download missing" }),
    ).toBeEnabled();
    expect(screen.getByRole("button", { name: "Rebuild EPUB" })).toBeEnabled();
  });

  it("queues an action and links to the activity screen", async () => {
    const user = userEvent.setup();
    const novel = makeNovel({
      id: "action",
      title: "Action Book",
      chapter_count: 1,
      counts: { complete: 1 },
      capabilities: FULL_CAPABILITIES,
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);
    server.use(
      http.post(`${novelUrl(novel.id)}/check`, () =>
        HttpResponse.json(
          makeJob({
            id: "job-check",
            type: "check",
            novel_id: novel.id,
          }),
        ),
      ),
    );

    renderApp({ route: "/novels/action" });

    await screen.findByRole("heading", { level: 2, name: "Action Book" });
    await user.click(screen.getByRole("button", { name: "Check now" }));

    expect(await screen.findByText("Check queued.")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "View activity" }),
    ).toHaveAttribute("href", "/activity");
  });

  it("shows update counts and a chapter diff preview on the detail screen", async () => {
    const novel = makeNovel({
      id: "diff",
      title: "Diff Saga",
      chapter_count: 20,
      counts: { complete: 18 },
      status: "updates_available",
      capabilities: FULL_CAPABILITIES,
      last_checked_at: "2026-12-16T12:00:00Z",
      last_update_result: makeUpdateResult({
        status: "updates_available",
        new: [
          {
            chapter_id: "new-a",
            ordinal: 19,
            volume: 1,
            title: "The Long Night",
            chapter_number: "19",
          },
          {
            chapter_id: "new-b",
            ordinal: 20,
            volume: 1,
            title: "Ashes of Dawn",
            chapter_number: "20",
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
          { chapter_id: "ch-old", ordinal: 7, title: "Lost Chapter" },
        ],
        counts: {
          new: 2,
          removed: 1,
          reordered: 1,
          reactivated: 0,
          unchanged: 16,
          remote: 20,
          local: 18,
        },
      }),
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);

    renderApp({ route: "/novels/diff" });

    await screen.findByRole("heading", { level: 2, name: "Diff Saga" });

    expect(screen.getByText("Updates available")).toBeInTheDocument();
    expect(screen.getByText("2 new")).toBeInTheDocument();
    expect(screen.getByText("1 reordered")).toBeInTheDocument();
    expect(screen.getByText("1 removed")).toBeInTheDocument();
    expect(screen.getByText("16 unchanged")).toBeInTheDocument();
    expect(
      screen.getByText("Changes were found in the source chapter index."),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("heading", { level: 3, name: "New chapters" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: "Reordered chapters" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: "Removed chapters" }),
    ).toBeInTheDocument();
    expect(screen.getByText("The Long Night")).toBeInTheDocument();
    expect(screen.getByText("Vol. 1 Ch. 19")).toBeInTheDocument();
    expect(screen.getByText("Ashes of Dawn")).toBeInTheDocument();
    expect(screen.getByText("Vol. 1 Ch. 20")).toBeInTheDocument();
    expect(screen.getByText("The Arrival")).toBeInTheDocument();
    expect(screen.getByText("#5 → #4")).toBeInTheDocument();
    expect(screen.getByText("Lost Chapter")).toBeInTheDocument();
    expect(screen.getByText("#7")).toBeInTheDocument();
  });

  it("shows added chapters in the diff preview", async () => {
    const novel = makeNovel({
      id: "added-only",
      title: "Added Only",
      chapter_count: 4,
      counts: { complete: 3 },
      status: "updates_available",
      capabilities: FULL_CAPABILITIES,
      last_update_result: makeUpdateResult({
        status: "updates_available",
        up_to_date: false,
        new: [
          {
            chapter_id: "new-only",
            ordinal: 4,
            volume: 1,
            title: "A Fresh Chapter",
            chapter_number: "4",
          },
        ],
        counts: { new: 1, unchanged: 3, remote: 4, local: 3 },
      }),
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);

    renderApp({ route: "/novels/added-only" });

    await screen.findByRole("heading", { level: 2, name: "Added Only" });
    expect(screen.getByText("1 new")).toBeInTheDocument();
    expect(screen.getByText("0 reordered")).toBeInTheDocument();
    expect(screen.getByText("0 removed")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: "New chapters" }),
    ).toBeInTheDocument();
    expect(screen.getByText("A Fresh Chapter")).toBeInTheDocument();
    expect(screen.getByText("Vol. 1 Ch. 4")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Reordered chapters" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Removed chapters" }),
    ).not.toBeInTheDocument();
  });

  it("shows reordered chapters in the diff preview", async () => {
    const novel = makeNovel({
      id: "reordered-only",
      title: "Reordered Only",
      chapter_count: 2,
      counts: { complete: 2 },
      status: "updates_available",
      capabilities: FULL_CAPABILITIES,
      last_update_result: makeUpdateResult({
        status: "updates_available",
        up_to_date: false,
        reordered: [
          {
            chapter_id: "ch-2",
            title: "The Arrival",
            old_ordinal: 2,
            new_ordinal: 1,
          },
        ],
        counts: { reordered: 1, unchanged: 1, remote: 2, local: 2 },
      }),
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);

    renderApp({ route: "/novels/reordered-only" });

    await screen.findByRole("heading", { level: 2, name: "Reordered Only" });
    expect(screen.getByText("0 new")).toBeInTheDocument();
    expect(screen.getByText("1 reordered")).toBeInTheDocument();
    expect(screen.getByText("0 removed")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: "Reordered chapters" }),
    ).toBeInTheDocument();
    expect(screen.getByText("The Arrival")).toBeInTheDocument();
    expect(screen.getByText("#2 → #1")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "New chapters" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Removed chapters" }),
    ).not.toBeInTheDocument();
  });

  it("shows removed chapters in the diff preview", async () => {
    const novel = makeNovel({
      id: "removed-only",
      title: "Removed Only",
      chapter_count: 5,
      counts: { complete: 4, removed: 1 },
      status: "updates_available",
      capabilities: FULL_CAPABILITIES,
      last_update_result: makeUpdateResult({
        status: "updates_available",
        up_to_date: false,
        removed: [
          { chapter_id: "ch-4", ordinal: 4, title: "Lost Chapter" },
        ],
        counts: { removed: 1, unchanged: 4, remote: 4, local: 5 },
      }),
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);

    renderApp({ route: "/novels/removed-only" });

    await screen.findByRole("heading", { level: 2, name: "Removed Only" });
    expect(screen.getByText("0 new")).toBeInTheDocument();
    expect(screen.getByText("0 reordered")).toBeInTheDocument();
    expect(screen.getByText("1 removed")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 3, name: "Removed chapters" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Lost Chapter")).toBeInTheDocument();
    expect(screen.getByText("#4")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "New chapters" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Reordered chapters" }),
    ).not.toBeInTheDocument();
  });

  it("shows a challenge failure with Retry and queues another check", async () => {
    const user = userEvent.setup();
    const novel = makeNovel({
      id: "challenged",
      title: "Challenged Book",
      chapter_count: 1,
      counts: { complete: 1 },
      status: "check_failed",
      capabilities: FULL_CAPABILITIES,
      last_checked_at: "2026-12-16T12:00:00Z",
      last_update_result: makeUpdateResult({
        status: "check_failed",
        up_to_date: false,
        error: {
          code: "challenge_required",
          message:
            "The source requires a browser challenge before the chapter index can be read.",
          retryable: true,
        },
      }),
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);
    let checks = 0;
    server.use(
      http.post(`${novelUrl(novel.id)}/check`, () => {
        checks += 1;
        return HttpResponse.json(
          makeJob({
            id: "job-retry-check",
            type: "check",
            novel_id: novel.id,
          }),
        );
      }),
    );

    renderApp({ route: "/novels/challenged" });

    await screen.findByRole("heading", { level: 2, name: "Challenged Book" });
    expect(screen.getByText("Check failed")).toBeInTheDocument();
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("Last check failed")).toBeInTheDocument();
    expect(
      within(alert).getByText(
        "The source requires a browser challenge before the chapter index can be read.",
      ),
    ).toBeInTheDocument();
    expect(within(alert).getByText("challenge_required")).toBeInTheDocument();
    const retry = within(alert).getByRole("button", { name: "Retry" });
    expect(retry).toBeEnabled();

    await user.click(retry);

    expect(await screen.findByText("Check queued.")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "View activity" }),
    ).toHaveAttribute("href", "/activity");
    expect(checks).toBe(1);
  });

  it("shows a source check failure from the stored result", async () => {
    const novel = makeNovel({
      id: "source-failed",
      title: "Source Failed",
      chapter_count: 1,
      counts: { complete: 1 },
      status: "check_failed",
      capabilities: FULL_CAPABILITIES,
      last_update_result: makeUpdateResult({
        status: "check_failed",
        up_to_date: false,
        error: {
          code: "source_error",
          message: "The source returned HTTP 503 while reading the index.",
          retryable: true,
        },
      }),
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);

    renderApp({ route: "/novels/source-failed" });

    await screen.findByRole("heading", { level: 2, name: "Source Failed" });
    const alert = screen.getByRole("alert");
    expect(
      within(alert).getByText(
        "The source returned HTTP 503 while reading the index.",
      ),
    ).toBeInTheDocument();
    expect(within(alert).getByText("source_error")).toBeInTheDocument();
    expect(within(alert).getByRole("button", { name: "Retry" })).toBeEnabled();
    expect(screen.queryByText("2 new")).not.toBeInTheDocument();
  });

  it("confirms a delta update and handles partial failure with recovery actions", async () => {
    const user = userEvent.setup();
    const chapters = [
      makeChapter({ id: 1, ordinal: 1, title: "Chapter 1" }),
      makeChapter({ id: 2, ordinal: 2, title: "Chapter 2" }),
      makeChapter({ id: 3, ordinal: 3, title: "Chapter 3" }),
    ];
    const novel = makeNovel({
      id: "delta-saga",
      title: "Delta Saga",
      chapter_count: 5,
      counts: { complete: 3 },
      status: "updates_available",
      capabilities: FULL_CAPABILITIES,
      last_update_result: makeUpdateResult({
        status: "updates_available",
        new: [
          {
            chapter_id: "new-1",
            ordinal: 4,
            volume: 0,
            title: "A Fresh Chapter",
            chapter_number: "4",
          },
          {
            chapter_id: "new-2",
            ordinal: 5,
            volume: 0,
            title: "Ashes of Dawn",
            chapter_number: "5",
          },
        ],
        counts: { new: 2, unchanged: 3, remote: 5, local: 3 },
      }),
    });
    serveNovel(novel, chapters);
    let updateCalls = 0;
    const updatePayloads: unknown[] = [];
    const partialJob = makeJob({
      id: "job-update-partial",
      type: "update",
      status: "partial",
      novel_id: novel.id,
      message: "source_error",
      result: {
        mode: "update_new",
        status: "partial",
        saved: 1,
        cached: 0,
        failed: 1,
        epub_path: null,
        retained_epub: "C:\\Library\\novels\\delta-saga\\Delta Saga.epub",
        failed_chapters: [
          {
            chapter_id: "new-2",
            ordinal: 5,
            title: "Ashes of Dawn",
            error: { code: "source_error", message: "chapter failed" },
          },
        ],
      },
    });
    server.use(
      http.post(`${novelUrl(novel.id)}/update`, async ({ request }) => {
        updateCalls += 1;
        updatePayloads.push(await request.json());
        return HttpResponse.json(
          makeJob({
            id: partialJob.id,
            type: "update",
            status: "queued",
            novel_id: novel.id,
          }),
          { status: 202 },
        );
      }),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/${partialJob.id}`, () =>
        HttpResponse.json(makeJobDetail(partialJob, [])),
      ),
    );

    renderApp({ route: "/novels/delta-saga" });

    await screen.findByRole("heading", { level: 2, name: "Delta Saga" });
    await user.click(screen.getByRole("button", { name: "Update" }));

    const confirm = await screen.findByRole("dialog", {
      name: "Update Delta Saga?",
    });
    expect(within(confirm).getByText("2 new chapters")).toBeInTheDocument();
    expect(
      within(confirm).getByText("2 chapters to download + 1 EPUB rebuild"),
    ).toBeInTheDocument();
    expect(
      within(confirm).getByText(/All existing \+ new/),
    ).toBeInTheDocument();
    expect(
      within(confirm).getByText(/previous EPUB is kept/),
    ).toBeInTheDocument();
    expect(updateCalls).toBe(0);

    await user.click(within(confirm).getByRole("button", { name: "Start update" }));

    expect(await screen.findByText("Update queued.")).toBeInTheDocument();
    await waitFor(() => expect(updateCalls).toBe(1));
    expect(updatePayloads[0]).toEqual({ build: true });

    const partial = await screen.findByRole("dialog", {
      name: "Update partially failed",
    });
    expect(
      within(partial).getByText(/1 new chapter could not be downloaded/),
    ).toBeInTheDocument();
    expect(
      within(partial).getByText(/previous EPUB was kept/),
    ).toBeInTheDocument();
    expect(
      within(partial).getByText("#5 — Ashes of Dawn"),
    ).toBeInTheDocument();
    expect(within(partial).getByText("chapter failed")).toBeInTheDocument();
    expect(
      within(partial).getByRole("button", { name: "Retry failed" }),
    ).toBeEnabled();
    expect(
      within(partial).getByRole("button", { name: "Rebuild anyway" }),
    ).toBeEnabled();
  });

  it("retries failed update chapters from the partial sheet", async () => {
    const user = userEvent.setup();
    const novel = makeNovel({
      id: "partial-actions",
      title: "Partial Actions",
      chapter_count: 2,
      counts: { complete: 1, failed: 1 },
      status: "updates_available",
      capabilities: FULL_CAPABILITIES,
      last_update_result: makeUpdateResult({
        status: "updates_available",
        counts: { new: 1, unchanged: 1, remote: 2, local: 1 },
      }),
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);
    const partialJob = makeJob({
      id: "job-partial-actions",
      type: "update",
      status: "partial",
      novel_id: novel.id,
      result: {
        status: "partial",
        failed: 1,
        retained_epub: "C:\\Library\\novels\\partial-actions\\Partial Actions.epub",
        failed_chapters: [
          {
            chapter_id: "ch-2",
            ordinal: 2,
            title: "Chapter 2",
            error: { message: "timed out" },
          },
        ],
      },
    });
    const retryJob = makeJob({
      id: "job-retry-actions",
      type: "retry",
      status: "running",
      novel_id: novel.id,
    });
    let updateCalls = 0;
    let retryCalls = 0;
    let rebuildCalls = 0;
    const retryPayloads: unknown[] = [];
    server.use(
      http.post(`${novelUrl(novel.id)}/update`, () => {
        updateCalls += 1;
        return HttpResponse.json(
          makeJob({
            id: partialJob.id,
            type: "update",
            status: "queued",
            novel_id: novel.id,
          }),
          { status: 202 },
        );
      }),
      http.post(
        `${SERVICE_ENDPOINT}/api/jobs/${partialJob.id}/retry`,
        async ({ request }) => {
          retryCalls += 1;
          retryPayloads.push(await request.json());
          return HttpResponse.json(
            makeJob({
              id: retryJob.id,
              type: "retry",
              status: "queued",
              novel_id: novel.id,
            }),
            { status: 202 },
          );
        },
      ),
      http.post(`${novelUrl(novel.id)}/rebuild`, () => {
        rebuildCalls += 1;
        return HttpResponse.json(
          makeJob({
            id: "job-rebuild-actions",
            type: "rebuild",
            status: "queued",
            novel_id: novel.id,
          }),
          { status: 202 },
        );
      }),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/${partialJob.id}`, () =>
        HttpResponse.json(makeJobDetail(partialJob, [])),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/${retryJob.id}`, () =>
        HttpResponse.json(makeJobDetail(retryJob, [])),
      ),
    );

    renderApp({ route: "/novels/partial-actions" });

    await screen.findByRole("heading", { level: 2, name: "Partial Actions" });
    await user.click(screen.getByRole("button", { name: "Update" }));
    const confirm = await screen.findByRole("dialog", {
      name: "Update Partial Actions?",
    });
    await user.click(
      within(confirm).getByRole("button", { name: "Start update" }),
    );

    const partial = await screen.findByRole("dialog", {
      name: "Update partially failed",
    });
    await user.click(
      within(partial).getByRole("button", { name: "Retry failed" }),
    );

    expect(await screen.findByText("Retry queued.")).toBeInTheDocument();
    await waitFor(() => expect(retryCalls).toBe(1));
    expect(retryPayloads[0]).toEqual({
      chapter_ids: ["ch-2"],
      build: true,
    });
    expect(updateCalls).toBe(1);
    expect(rebuildCalls).toBe(0);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("routes a challenge failure to browser verification and resumes after confirmation", async () => {
    const user = userEvent.setup();
    const novel = makeNovel({
      id: "challenge-saga",
      title: "Challenge Saga",
      chapter_count: 3,
      counts: { complete: 1, failed: 1 },
      status: "updates_available",
      capabilities: FULL_CAPABILITIES,
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);
    const diagnostics = {
      job_id: "job-challenge",
      source: "novelight",
      url: "https://novelight.net/novel/42/chapter/2",
      code: "challenge_required",
      log_path: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\service.log",
    };
    const challengeJob = makeJob({
      id: "job-challenge",
      type: "update",
      status: "failed",
      novel_id: novel.id,
      message: "Browser verification required.",
      error: {
        code: "challenge_required",
        message: "The source requires browser verification.",
        retryable: true,
        details: {
          chapter_id: "ch-2",
          ordinal: 2,
          title: "Chapter 2",
          diagnostics,
        },
      },
    });
    const resumedJob = makeJob({
      id: "job-after-verify",
      type: "update",
      status: "running",
      novel_id: novel.id,
      started_at: new Date().toISOString(),
    });
    const retryCalls: unknown[] = [];
    server.use(
      http.post(`${novelUrl(novel.id)}/update`, () =>
        HttpResponse.json(
          makeJob({
            id: challengeJob.id,
            type: "update",
            status: "queued",
            novel_id: novel.id,
          }),
          { status: 202 },
        ),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/${challengeJob.id}`, () =>
        HttpResponse.json(makeJobDetail(challengeJob, [])),
      ),
      http.post(
        `${SERVICE_ENDPOINT}/api/jobs/${challengeJob.id}/retry`,
        async ({ request }) => {
          retryCalls.push(await request.json());
          return HttpResponse.json(
            makeJob({
              id: resumedJob.id,
              type: "update",
              status: "queued",
              novel_id: novel.id,
            }),
            { status: 202 },
          );
        },
      ),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/${resumedJob.id}`, () =>
        HttpResponse.json(makeJobDetail(resumedJob, [])),
      ),
    );

    renderApp({ route: "/novels/challenge-saga" });

    await screen.findByRole("heading", { level: 2, name: "Challenge Saga" });
    await user.click(screen.getByRole("button", { name: "Update" }));
    const confirm = await screen.findByRole("dialog", {
      name: "Update Challenge Saga?",
    });
    await user.click(
      within(confirm).getByRole("button", { name: "Start update" }),
    );

    const challenge = await screen.findByRole("dialog", {
      name: "Browser verification required",
    });
    expect(
      within(challenge).getByText("The source requires browser verification."),
    ).toBeInTheDocument();
    expect(within(challenge).getByText(/Stopped at #2 — Chapter 2/)).toBeInTheDocument();
    expect(within(challenge).getByText(/never solves CAPTCHAs automatically/)).toBeInTheDocument();
    expect(within(challenge).getByText("job-challenge")).toBeInTheDocument();
    expect(within(challenge).getByText("novelight")).toBeInTheDocument();
    expect(
      within(challenge).getByText("https://novelight.net/novel/42/chapter/2"),
    ).toBeInTheDocument();
    expect(
      within(challenge).getByText(
        "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\service.log",
      ),
    ).toBeInTheDocument();
    expect(
      within(challenge).getByRole("button", { name: "Open log" }),
    ).toBeInTheDocument();

    await user.click(
      within(challenge).getByRole("button", { name: "Retry when verified" }),
    );

    expect(await screen.findByText("Retry queued.")).toBeInTheDocument();
    await waitFor(() => expect(retryCalls).toHaveLength(1));
    expect(retryCalls[0]).toEqual({});
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: "Browser verification required" }),
      ).not.toBeInTheDocument(),
    );
  });

  it("rebuilds anyway from the partial failure sheet", async () => {
    const user = userEvent.setup();
    const novel = makeNovel({
      id: "partial-rebuild",
      title: "Partial Rebuild",
      chapter_count: 2,
      counts: { complete: 1 },
      status: "updates_available",
      capabilities: FULL_CAPABILITIES,
    });
    serveNovel(novel, [makeChapter({ id: 1, ordinal: 1 })]);
    const partialJob = makeJob({
      id: "job-partial-rebuild",
      type: "update",
      status: "partial",
      novel_id: novel.id,
      result: {
        status: "partial",
        failed: 1,
        retained_epub: "C:\\Library\\novels\\partial-rebuild\\Partial Rebuild.epub",
        failed_chapters: [
          {
            chapter_id: "ch-2",
            ordinal: 2,
            title: "Chapter 2",
            error: { message: "timed out" },
          },
        ],
      },
    });
    let rebuildCalls = 0;
    const rebuildPayloads: unknown[] = [];
    server.use(
      http.post(`${novelUrl(novel.id)}/update`, () =>
        HttpResponse.json(
          makeJob({
            id: partialJob.id,
            type: "update",
            status: "queued",
            novel_id: novel.id,
          }),
          { status: 202 },
        ),
      ),
      http.post(`${novelUrl(novel.id)}/rebuild`, async ({ request }) => {
        rebuildCalls += 1;
        rebuildPayloads.push(await request.json());
        return HttpResponse.json(
          makeJob({
            id: "job-rebuild-only",
            type: "rebuild",
            status: "queued",
            novel_id: novel.id,
          }),
          { status: 202 },
        );
      }),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/${partialJob.id}`, () =>
        HttpResponse.json(makeJobDetail(partialJob, [])),
      ),
    );

    renderApp({ route: "/novels/partial-rebuild" });

    await screen.findByRole("heading", { level: 2, name: "Partial Rebuild" });
    await user.click(screen.getByRole("button", { name: "Update" }));
    const confirm = await screen.findByRole("dialog", {
      name: "Update Partial Rebuild?",
    });
    await user.click(
      within(confirm).getByRole("button", { name: "Start update" }),
    );

    const partial = await screen.findByRole("dialog", {
      name: "Update partially failed",
    });
    await user.click(
      within(partial).getByRole("button", { name: "Rebuild anyway" }),
    );

    expect(await screen.findByText("Rebuild queued.")).toBeInTheDocument();
    await waitFor(() => expect(rebuildCalls).toBe(1));
    expect(rebuildPayloads[0]).toEqual({ build: true });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps the up-to-date badge after a no-change check refreshes the novel", async () => {
    const user = userEvent.setup();
    const chapters = [1, 2, 3, 4].map((ordinal) =>
      makeChapter({ id: ordinal, ordinal, title: `Chapter ${ordinal}` }),
    );
    const novel = makeNovel({
      id: "steady-detail",
      title: "Steady Detail",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      status: "up_to_date",
      capabilities: FULL_CAPABILITIES,
      last_checked_at: "2026-12-15T10:00:00Z",
      last_update_result: makeUpdateResult({
        status: "up_to_date",
        unchanged: ["1", "2", "3", "4"],
        counts: {
          new: 0,
          removed: 0,
          reordered: 0,
          reactivated: 0,
          unchanged: 4,
          remote: 4,
          local: 4,
        },
      }),
    });
    serveNovel(novel, chapters);
    let gets = 0;
    server.use(
      http.get(novelUrl(novel.id), () => {
        gets += 1;
        return HttpResponse.json(novel);
      }),
      http.post(`${novelUrl(novel.id)}/check`, () =>
        HttpResponse.json(
          makeJob({
            id: "job-steady",
            type: "check",
            novel_id: novel.id,
          }),
        ),
      ),
    );

    renderApp({ route: "/novels/steady-detail" });

    await screen.findByRole("heading", { level: 2, name: "Steady Detail" });
    expect(screen.getByText("Up to date")).toBeInTheDocument();
    expect(screen.getByText("0 new")).toBeInTheDocument();
    expect(screen.getByText("0 reordered")).toBeInTheDocument();
    expect(screen.getByText("0 removed")).toBeInTheDocument();
    expect(screen.getByText("4 unchanged")).toBeInTheDocument();
    expect(screen.getByText("No chapter changes found.")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "New chapters" }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Check now" }));

    expect(await screen.findByText("Check queued.")).toBeInTheDocument();
    await waitFor(() => expect(gets).toBeGreaterThanOrEqual(2));
    expect(screen.getByText("Up to date")).toBeInTheDocument();
    expect(screen.queryByText("Updates available")).not.toBeInTheDocument();
    expect(screen.getByText("0 new")).toBeInTheDocument();
    expect(screen.getByText("No chapter changes found.")).toBeInTheDocument();
  });
});
