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
  makeNovel,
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
    expect(screen.getByRole("button", { name: "Rebuild" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Open EPUB" })).toBeDisabled();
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
    expect(screen.getByRole("button", { name: "Rebuild" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Open EPUB" })).toBeEnabled();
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
    expect(screen.getByRole("button", { name: "Rebuild" })).toBeDisabled();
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
    expect(screen.getByRole("button", { name: "Update" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Download missing" }),
    ).toBeEnabled();
    expect(screen.getByRole("button", { name: "Rebuild" })).toBeDisabled();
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
    expect(screen.getByRole("button", { name: "Rebuild" })).toBeEnabled();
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
    expect(screen.getByRole("button", { name: "Rebuild" })).toBeEnabled();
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
});
