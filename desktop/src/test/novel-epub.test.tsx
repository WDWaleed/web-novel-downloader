import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Capabilities, Chapter, Novel } from "../api/types";
import {
  SERVICE_ENDPOINT,
  SERVICE_TOKEN,
  TEST_PATHS,
  makeChapter,
  makeChapterPage,
  makeJob,
  makeJobDetail,
  makeNovel,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

const mocks = vi.hoisted(() => ({ invoke: vi.fn() }));

vi.mock("@tauri-apps/api/core", () => ({ invoke: mocks.invoke }));

const PATHS_URL = `${SERVICE_ENDPOINT}/api/system/paths`;
const LIBRARY_ROOT = TEST_PATHS.library_root;
const NOVELS_ROOT = TEST_PATHS.novels_root;

const FULL_CAPABILITIES: Capabilities = {
  has_index: true,
  has_stable_ids: true,
  supports_diff_update: true,
  supports_build_only: true,
  supports_list_only: true,
  update_note: null,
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

function serviceEndpoint() {
  return Promise.resolve({
    baseUrl: SERVICE_ENDPOINT,
    token: SERVICE_TOKEN,
    version: "2.0.0-alpha.2",
  });
}

function mockNative(overrides: Record<string, () => Promise<unknown>> = {}) {
  mocks.invoke.mockImplementation((command: string) => {
    if (command === "service_endpoint") {
      return serviceEndpoint();
    }
    const override = overrides[command];
    return override ? override() : Promise.resolve(undefined);
  });
}

function completeChapters(count: number): Chapter[] {
  return Array.from({ length: count }, (_, index) =>
    makeChapter({
      id: index + 1,
      ordinal: index + 1,
      title: `Chapter ${index + 1}`,
    }),
  );
}

beforeEach(() => {
  mockNative();
  server.use(http.get(PATHS_URL, () => HttpResponse.json(TEST_PATHS)));
});

describe("novel EPUB actions", () => {
  it("shows EPUB facts and resolves relative paths for open, save, and reveal", async () => {
    const user = userEvent.setup();
    const chapters = completeChapters(3);
    const novel = makeNovel({
      id: "epub-actions",
      title: "EPUB Actions",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      status: "up_to_date",
      capabilities: FULL_CAPABILITIES,
      epub_path: "novels/epub-actions/EPUB Actions.epub",
      epub_size_bytes: 1572864,
      epub_chapter_count: 3,
      epub_updated_at: new Date().toISOString(),
    });
    serveNovel(novel, chapters);
    const absoluteEpub = `${LIBRARY_ROOT}\\novels\\epub-actions\\EPUB Actions.epub`;

    renderApp({ route: "/novels/epub-actions" });

    await screen.findByRole("heading", { level: 2, name: "EPUB Actions" });
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Reveal files" }),
      ).toBeEnabled(),
    );

    expect(screen.getByText("EPUB Actions.epub")).toBeInTheDocument();
    expect(
      screen.getByText("1.50 MB · 3 chapters · Built just now"),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Open EPUB" }));
    await waitFor(() =>
      expect(mocks.invoke).toHaveBeenCalledWith("open_path", {
        path: absoluteEpub,
      }),
    );

    mockNative({
      save_epub_copy: () =>
        Promise.resolve("D:\\Backups\\EPUB Actions.epub"),
    });
    await user.click(screen.getByRole("button", { name: "Save a copy" }));
    expect(
      await screen.findByText("Saved a copy to D:\\Backups\\EPUB Actions.epub."),
    ).toBeInTheDocument();
    expect(mocks.invoke).toHaveBeenCalledWith("save_epub_copy", {
      source: absoluteEpub,
      suggested: "EPUB Actions.epub",
    });

    mockNative({ save_epub_copy: () => Promise.resolve(null) });
    await user.click(screen.getByRole("button", { name: "Save a copy" }));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Save a copy" }),
      ).toBeEnabled(),
    );
    expect(screen.queryByText(/Saved a copy to/)).not.toBeInTheDocument();

    mockNative({
      save_epub_copy: () => Promise.reject(new Error("Disk is full.")),
    });
    await user.click(screen.getByRole("button", { name: "Save a copy" }));
    expect(await screen.findByText("Disk is full.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Reveal files" }));
    await waitFor(() =>
      expect(mocks.invoke).toHaveBeenCalledWith("reveal_path", {
        path: `${NOVELS_ROOT}\\epub-actions`,
      }),
    );
  });

  it("rebuilds all chapters and reports the completed chapter count", async () => {
    const user = userEvent.setup();
    const chapters = completeChapters(3);
    const novel = makeNovel({
      id: "rebuild-all",
      title: "Rebuild All",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      status: "up_to_date",
      capabilities: FULL_CAPABILITIES,
      epub_path: "C:\\Library\\novels\\rebuild-all\\Rebuild All.epub",
      epub_updated_at: "2026-12-15T10:00:00Z",
    });
    serveNovel(novel, chapters);
    let rebuildCalls = 0;
    const payloads: unknown[] = [];
    const queued = makeJob({
      id: "job-rebuild-all",
      type: "rebuild",
      status: "queued",
      novel_id: novel.id,
    });
    const finished = makeJob({
      id: "job-rebuild-all",
      type: "rebuild",
      status: "succeeded",
      novel_id: novel.id,
      result: {
        mode: "rebuild",
        status: "complete",
        epub_path: novel.epub_path,
        epub_chapter_count: 3,
      },
    });
    server.use(
      http.post(`${novelUrl(novel.id)}/rebuild`, async ({ request }) => {
        rebuildCalls += 1;
        payloads.push(await request.json());
        return HttpResponse.json(queued, { status: 202 });
      }),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/${queued.id}`, () =>
        HttpResponse.json(makeJobDetail(finished, [])),
      ),
    );

    renderApp({ route: "/novels/rebuild-all" });

    await screen.findByRole("heading", { level: 2, name: "Rebuild All" });
    await user.click(screen.getByRole("button", { name: "Rebuild EPUB" }));

    expect(await screen.findByText("Rebuild queued.")).toBeInTheDocument();
    await waitFor(() => expect(rebuildCalls).toBe(1));
    expect(payloads[0]).toEqual({ build: true });
    expect(
      await screen.findByText("EPUB rebuilt. 3 chapters included."),
    ).toBeInTheDocument();
  });

  it("validates and queues rebuild selected with explicit range and state", async () => {
    const user = userEvent.setup();
    const chapters = completeChapters(4);
    const novel = makeNovel({
      id: "rebuild-selected",
      title: "Rebuild Selected",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      status: "up_to_date",
      capabilities: FULL_CAPABILITIES,
      epub_path: "C:\\Library\\novels\\rebuild-selected\\Selected.epub",
      epub_updated_at: "2026-12-15T10:00:00Z",
    });
    serveNovel(novel, chapters);
    let rebuildCalls = 0;
    const payloads: unknown[] = [];
    const queued = makeJob({
      id: "job-rebuild-selected",
      type: "rebuild",
      status: "queued",
      novel_id: novel.id,
    });
    const empty = makeJob({
      id: "job-rebuild-selected",
      type: "rebuild",
      status: "succeeded",
      novel_id: novel.id,
      result: {
        mode: "rebuild",
        status: "no_chapters",
        reason: "no_chapters",
      },
    });
    server.use(
      http.post(`${novelUrl(novel.id)}/rebuild`, async ({ request }) => {
        rebuildCalls += 1;
        payloads.push(await request.json());
        return HttpResponse.json(queued, { status: 202 });
      }),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/${queued.id}`, () =>
        HttpResponse.json(makeJobDetail(empty, [])),
      ),
    );

    renderApp({ route: "/novels/rebuild-selected" });

    await screen.findByRole("heading", { level: 2, name: "Rebuild Selected" });
    await user.click(screen.getByRole("button", { name: "Rebuild selected" }));

    const dialog = await screen.findByRole("dialog", {
      name: "Rebuild selected EPUB",
    });
    expect(within(dialog).getByText("All chapters")).toBeInTheDocument();
    expect(
      within(dialog).getByText("Complete and retained removed chapters"),
    ).toBeInTheDocument();

    const start = within(dialog).getByLabelText("Start chapter");
    const end = within(dialog).getByLabelText("End chapter");
    await user.type(start, "5");
    await user.type(end, "2");
    await user.click(
      within(dialog).getByRole("button", { name: "Start rebuild" }),
    );

    expect(
      within(dialog).getByRole("alert"),
    ).toHaveTextContent(
      "Start chapter must be less than or equal to end chapter.",
    );
    expect(rebuildCalls).toBe(0);

    await user.clear(start);
    await user.type(start, "2");
    await user.clear(end);
    await user.type(end, "4");
    await user.selectOptions(
      within(dialog).getByLabelText("Chapter state"),
      "complete",
    );
    await user.click(
      within(dialog).getByRole("checkbox", {
        name: /Current remote chapters only/,
      }),
    );

    expect(within(dialog).getByText("Chapters 2 to 4")).toBeInTheDocument();
    expect(
      within(dialog).getByText("Current remote complete chapters only"),
    ).toBeInTheDocument();

    await user.click(
      within(dialog).getByRole("button", { name: "Start rebuild" }),
    );

    expect(await screen.findByText("Rebuild queued.")).toBeInTheDocument();
    await waitFor(() => expect(rebuildCalls).toBe(1));
    expect(payloads[0]).toEqual({
      build: true,
      state: "complete",
      start: 2,
      end: 4,
      current_remote_only: true,
    });
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(
      await screen.findByText("No chapters available to rebuild."),
    ).toBeInTheDocument();
  });

  it("shows a concurrent rebuild conflict on the detail screen and in the dialog", async () => {
    const user = userEvent.setup();
    const chapters = completeChapters(2);
    const novel = makeNovel({
      id: "rebuild-conflict",
      title: "Rebuild Conflict",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      status: "up_to_date",
      capabilities: FULL_CAPABILITIES,
      epub_path: "C:\\Library\\novels\\rebuild-conflict\\Conflict.epub",
      epub_updated_at: "2026-12-15T10:00:00Z",
    });
    serveNovel(novel, chapters);
    server.use(
      http.post(`${novelUrl(novel.id)}/rebuild`, () =>
        HttpResponse.json(
          {
            code: "conflict",
            message: "Another job is already running for this novel.",
            retryable: true,
            details: { job_id: "job-running" },
          },
          { status: 409 },
        ),
      ),
    );

    renderApp({ route: "/novels/rebuild-conflict" });

    await screen.findByRole("heading", { level: 2, name: "Rebuild Conflict" });
    await user.click(screen.getByRole("button", { name: "Rebuild EPUB" }));

    expect(
      await screen.findByText("Another job is already running for this novel."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Rebuild queued.")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Rebuild selected" }));
    const dialog = await screen.findByRole("dialog", {
      name: "Rebuild selected EPUB",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Start rebuild" }),
    );

    expect(
      await within(dialog).findByRole("alert"),
    ).toHaveTextContent("Another job is already running for this novel.");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("disables rebuild actions when there are no complete or removed chapters", async () => {
    const chapters = [
      makeChapter({
        id: 1,
        ordinal: 1,
        title: "Waiting",
        state: "pending",
        file_path: null,
        byte_size: null,
        downloaded_at: null,
      }),
      makeChapter({
        id: 2,
        ordinal: 2,
        title: "Failed",
        state: "failed",
        error: "HTTP 500",
        file_path: null,
        byte_size: null,
        downloaded_at: null,
      }),
    ];
    const novel = makeNovel({
      id: "no-complete",
      title: "No Complete Chapters",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      status: "unknown",
      capabilities: FULL_CAPABILITIES,
    });
    serveNovel(novel, chapters);

    renderApp({ route: "/novels/no-complete" });

    await screen.findByRole("heading", {
      level: 2,
      name: "No Complete Chapters",
    });
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Reveal files" }),
      ).toBeEnabled(),
    );

    expect(screen.getByRole("button", { name: "Rebuild EPUB" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Rebuild selected" }),
    ).toBeDisabled();
    expect(screen.getByRole("button", { name: "Open EPUB" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save a copy" })).toBeDisabled();
    expect(screen.getByText("Not built yet")).toBeInTheDocument();
  });

  it("rebuilds a 1,000-chapter fixture and shows the rebuilt count", async () => {
    const user = userEvent.setup();
    const chapters = completeChapters(1_000);
    const novel = makeNovel({
      id: "thousand",
      title: "Thousand Chapters",
      chapter_count: chapters.length,
      counts: countStates(chapters),
      status: "up_to_date",
      capabilities: FULL_CAPABILITIES,
      epub_path: "C:\\Library\\novels\\thousand\\Thousand.epub",
      epub_size_bytes: 1_048_576,
      epub_chapter_count: 1_000,
      epub_updated_at: new Date().toISOString(),
    });
    serveNovel(novel, chapters);
    const queued = makeJob({
      id: "job-thousand",
      type: "rebuild",
      status: "queued",
      novel_id: novel.id,
    });
    const finished = makeJob({
      id: "job-thousand",
      type: "rebuild",
      status: "succeeded",
      novel_id: novel.id,
      result: {
        mode: "rebuild",
        status: "complete",
        epub_path: novel.epub_path,
        epub_chapter_count: 1_000,
      },
    });
    server.use(
      http.post(`${novelUrl(novel.id)}/rebuild`, () =>
        HttpResponse.json(queued, { status: 202 }),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/${queued.id}`, () =>
        HttpResponse.json(makeJobDetail(finished, [])),
      ),
    );

    renderApp({ route: "/novels/thousand" });

    await screen.findByRole("heading", {
      level: 2,
      name: "Thousand Chapters",
    });
    expect(
      screen.getByText("1.00 MB · 1000 chapters · Built just now"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Rebuild EPUB" }));

    expect(
      await screen.findByText("EPUB rebuilt. 1000 chapters included."),
    ).toBeInTheDocument();
  });
});
