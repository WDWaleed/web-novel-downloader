import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { LibraryPage } from "../api/types";
import {
  EMPTY_LIBRARY,
  SERVICE_ENDPOINT,
  makeJob,
  makeLibrary,
  makeNovel,
  makeUpdateResult,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

const NOVELS = [
  makeNovel({
    id: "first",
    title: "First Novel",
    author: "Ada Lovelace",
    source: "novelight",
    status: "up_to_date",
    chapter_count: 20,
    counts: { complete: 12, failed: 2, pending: 6 },
    last_checked_at: "2026-12-15T10:00:00Z",
  }),
  makeNovel({
    id: "second",
    title: "Second Novel",
    author: "Bao Tran",
    source: "royalroad",
    status: "updates_available",
    chapter_count: 8,
    counts: { complete: 8 },
    slug: "second-novel",
  }),
];

const ALL_COUNTS = makeLibrary(NOVELS);

function filteredLibrary(url: URL): LibraryPage {
  const query = url.searchParams.get("q")?.toLowerCase();
  const source = url.searchParams.get("source");
  const status = url.searchParams.get("status");
  const sort = url.searchParams.get("sort");

  let items = NOVELS.filter(
    (novel) =>
      (!query ||
        [novel.title, novel.author, novel.slug].some((value) =>
          value.toLowerCase().includes(query),
        )) &&
      (!source || novel.source === source) &&
      (!status || novel.status === status),
  );
  if (sort === "title") {
    items = [...items].sort((left, right) =>
      left.title.localeCompare(right.title),
    );
  }

  return makeLibrary(items, {
    counts: ALL_COUNTS.counts,
    sources: ALL_COUNTS.sources,
  });
}

function serveLibrary() {
  server.use(
    http.get(`${SERVICE_ENDPOINT}/api/library`, ({ request }) =>
      HttpResponse.json(filteredLibrary(new URL(request.url))),
    ),
  );
}

describe("library", () => {
  it("renders covers, counts, source, status, and last checked time", async () => {
    serveLibrary();
    renderApp();

    expect(
      await screen.findByRole("link", { name: /First Novel/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("12 / 20 chapters")).toBeInTheDocument();
    expect(screen.getByText("2 failed")).toBeInTheDocument();
    expect(screen.getByText("Novelight")).toBeInTheDocument();
    expect(screen.getByText("Up to date")).toBeInTheDocument();
    expect(screen.getByText("Second Novel")).toBeInTheDocument();
    expect(screen.getByText("Never checked")).toBeInTheDocument();
    expect(screen.getByText(/^Checked /)).toHaveAttribute(
      "title",
      "2026-12-15T10:00:00Z",
    );
  });

  it("shows unknown totals for no-index sources and zero for indexed sources", async () => {
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
        HttpResponse.json(
          makeLibrary([
            makeNovel({
              id: "fenrir",
              title: "Fenrir Unknown",
              source: "fenrirealm",
              chapter_count: null,
              counts: {},
            }),
            makeNovel({
              id: "indexed-zero",
              title: "Indexed Zero",
              source: "novelight",
              chapter_count: 0,
              counts: {},
            }),
          ]),
        ),
      ),
    );
    renderApp();

    const fenrir = await screen.findByRole("link", { name: /Fenrir Unknown/ });
    expect(
      within(fenrir).getByText("0 downloaded · total unknown"),
    ).toBeInTheDocument();
    expect(
      within(fenrir).queryByText("0 / 0 chapters"),
    ).not.toBeInTheDocument();

    const zero = screen.getByRole("link", { name: /Indexed Zero/ });
    expect(within(zero).getByText("0 / 0 chapters")).toBeInTheDocument();
  });

  it("filters by search, source, and status, then clears", async () => {
    const requests: URL[] = [];
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/library`, ({ request }) => {
        const url = new URL(request.url);
        requests.push(url);
        return HttpResponse.json(filteredLibrary(url));
      }),
    );
    const user = userEvent.setup();
    renderApp();

    await screen.findByRole("link", { name: /First Novel/ });
    const search = screen.getByRole("searchbox", { name: "Search" });
    await user.type(search, "second");

    expect(
      await screen.findByRole("link", { name: /Second Novel/ }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        screen.queryByRole("link", { name: /First Novel/ }),
      ).not.toBeInTheDocument(),
    );
    expect(
      requests.some((url) => url.searchParams.get("q") === "second"),
    ).toBe(true);

    await user.clear(search);
    await user.selectOptions(screen.getByLabelText("Source"), "royalroad");
    await waitFor(() =>
      expect(
        screen.queryByRole("link", { name: /First Novel/ }),
      ).not.toBeInTheDocument(),
    );
    expect(
      screen.getByRole("link", { name: /Second Novel/ }),
    ).toBeInTheDocument();
    expect(
      requests.some(
        (url) => url.searchParams.get("source") === "royalroad",
      ),
    ).toBe(true);

    await user.selectOptions(screen.getByLabelText("Status"), "up_to_date");
    expect(await screen.findByText("No novels match")).toBeInTheDocument();
    expect(
      requests.some(
        (url) => url.searchParams.get("status") === "up_to_date",
      ),
    ).toBe(true);

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(
      await screen.findByRole("link", { name: /First Novel/ }),
    ).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Sort"), "title");
    await waitFor(() =>
      expect(
        requests.some((url) => url.searchParams.get("sort") === "title"),
      ).toBe(true),
    );
  });

  it("persists the grid or list view preference", async () => {
    serveLibrary();
    const user = userEvent.setup();
    const firstRender = renderApp();

    await screen.findByRole("link", { name: /First Novel/ });
    expect(screen.getByRole("button", { name: "Grid view" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    await user.click(screen.getByRole("button", { name: "List view" }));
    expect(screen.getByRole("button", { name: "List view" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(window.localStorage.getItem("wndownloader.library.view")).toBe(
      "list",
    );
    expect(screen.getByRole("list", { name: "Novels" })).toHaveClass(
      "library-list",
    );

    firstRender.unmount();
    renderApp();

    expect(
      await screen.findByRole("button", { name: "List view" }),
    ).toHaveAttribute("aria-pressed", "true");
    await screen.findByRole("link", { name: /First Novel/ });
    expect(screen.getByRole("list", { name: "Novels" })).toHaveClass(
      "library-list",
    );
  });

  it("shows the empty library state and opens the add dialog", async () => {
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
        HttpResponse.json(EMPTY_LIBRARY),
      ),
    );
    const user = userEvent.setup();
    renderApp();

    expect(
      await screen.findByText("Your library is empty"),
    ).toBeInTheDocument();

    const emptyPanel = screen
      .getByText("Your library is empty")
      .closest("section");
    expect(emptyPanel).not.toBeNull();
    await user.click(
      within(emptyPanel as HTMLElement).getByRole("button", {
        name: "Add novel",
      }),
    );

    expect(
      screen.getByRole("dialog", { name: "Add a novel" }),
    ).toBeInTheDocument();
  });

  it("shows an error state and retries the request", async () => {
    let calls = 0;
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/library`, () => {
        calls += 1;
        if (calls === 1) {
          return HttpResponse.json(
            {
              code: "internal_error",
              message: "Database unavailable.",
              retryable: true,
            },
            { status: 500 },
          );
        }
        return HttpResponse.json(makeLibrary(NOVELS));
      }),
    );
    const user = userEvent.setup();
    renderApp();

    expect(await screen.findByText("Database unavailable.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(
      await screen.findByRole("link", { name: /First Novel/ }),
    ).toBeInTheDocument();
  });

  it("supports keyboard search and item navigation", async () => {
    serveLibrary();
    const user = userEvent.setup();
    renderApp();

    await screen.findByRole("link", { name: /First Novel/ });
    screen.getByRole("link", { name: /Second Novel/ });

    await user.keyboard("/");
    const search = screen.getByRole("searchbox", { name: "Search" });
    expect(search).toHaveFocus();

    await user.type(search, "first");
    await waitFor(() => expect(search).toHaveValue("first"));
    await user.keyboard("{Escape}");
    expect(search).toHaveValue("");

    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: /Second Novel/ }),
      ).toBeInTheDocument(),
    );
    const visibleItems = screen.getAllByRole("link", { name: /Novel/ });
    expect(visibleItems).toHaveLength(2);

    visibleItems[0].focus();
    await user.keyboard("{ArrowRight}");
    expect(visibleItems[1]).toHaveFocus();

    await user.keyboard("{Home}");
    expect(visibleItems[0]).toHaveFocus();
    await user.keyboard("{End}");
    expect(visibleItems[1]).toHaveFocus();
  });

  it("queues a background check now from a novel card", async () => {
    const novel = makeNovel({
      id: "checkable",
      title: "Checkable Book",
      status: "up_to_date",
      chapter_count: 10,
      counts: { complete: 10 },
    });
    let posted = 0;
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
        HttpResponse.json(makeLibrary([novel])),
      ),
      http.post(
        `${SERVICE_ENDPOINT}/api/novels/${novel.id}/check`,
        () => {
          posted += 1;
          return HttpResponse.json(
            makeJob({
              id: "job-library-check",
              type: "check",
              novel_id: novel.id,
            }),
          );
        },
      ),
    );
    const user = userEvent.setup();
    renderApp();

    const link = await screen.findByRole("link", { name: /Checkable Book/ });
    const card = link.closest("li");
    expect(card).not.toBeNull();
    const check = within(card as HTMLElement).getByRole("button", {
      name: "Check now",
    });
    expect(check).toBeEnabled();
    expect(check).toHaveAttribute("title", "Check the source for new chapters.");

    await user.click(check);

    expect(await screen.findByText("Check queued.")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "View activity" }),
    ).toHaveAttribute("href", "/activity");
    expect(posted).toBe(1);
    await waitFor(() =>
      expect(
        within(card as HTMLElement).getByRole("button", { name: "Check now" }),
      ).toBeEnabled(),
    );
  });

  it("shows update counts, filters updates available, and labels Fenrir manual-only", async () => {
    const updateNote =
      "Fenrir Realm's rendered chapter grid provides chapter counts and selection, but stable chapter IDs, missing chapters, and pagination are not yet validated, so update checks and delta downloads are unavailable.";
    const updated = makeNovel({
      id: "updated",
      title: "Updated Saga",
      status: "updates_available",
      chapter_count: 20,
      counts: { complete: 18 },
      last_update_result: makeUpdateResult({
        status: "updates_available",
        new: [
          {
            chapter_id: "new-1",
            ordinal: 19,
            volume: 1,
            title: "The Long Night",
            chapter_number: "19",
          },
          {
            chapter_id: "new-2",
            ordinal: 20,
            volume: 1,
            title: "Ashes of Dawn",
            chapter_number: "20",
          },
        ],
        reordered: [
          {
            chapter_id: "re-1",
            title: "The Arrival",
            old_ordinal: 5,
            new_ordinal: 4,
          },
        ],
        removed: [
          { chapter_id: "old-1", ordinal: 7, title: "Lost Chapter" },
        ],
        counts: {
          new: 2,
          reordered: 1,
          removed: 1,
          reactivated: 0,
          unchanged: 16,
          remote: 20,
          local: 18,
        },
      }),
    });
    const fenrir = makeNovel({
      id: "fenrir",
      title: "Fenrir Tale",
      source: "fenrirealm",
      chapter_count: null,
      counts: {},
      capabilities: {
        has_index: true,
        has_stable_ids: false,
        supports_diff_update: false,
        supports_build_only: true,
        supports_list_only: false,
        update_note: updateNote,
      },
    });
    const all = makeLibrary([updated, fenrir]);
    const requests: URL[] = [];
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/library`, ({ request }) => {
        const url = new URL(request.url);
        requests.push(url);
        const status = url.searchParams.get("status");
        const items = status
          ? [updated, fenrir].filter((novel) => novel.status === status)
          : [updated, fenrir];
        return HttpResponse.json(
          makeLibrary(items, { counts: all.counts, sources: all.sources }),
        );
      }),
    );
    const user = userEvent.setup();
    renderApp();

    const updatedLink = await screen.findByRole("link", {
      name: /Updated Saga/,
    });
    expect(within(updatedLink).getByText("Updates available")).toBeInTheDocument();
    expect(within(updatedLink).getByText("2 new")).toBeInTheDocument();
    expect(within(updatedLink).getByText("1 reordered")).toBeInTheDocument();
    expect(within(updatedLink).getByText("1 removed")).toBeInTheDocument();
    const updatedCard = updatedLink.closest("li");
    expect(updatedCard).not.toBeNull();
    expect(
      within(updatedCard as HTMLElement).getByRole("button", {
        name: "Check now",
      }),
    ).toBeEnabled();

    const fenrirLink = screen.getByRole("link", { name: /Fenrir Tale/ });
    const manualBadge = within(fenrirLink).getByText("Manual download only");
    expect(manualBadge).toHaveAttribute("title", updateNote);
    const fenrirCard = fenrirLink.closest("li");
    expect(fenrirCard).not.toBeNull();
    const fenrirCheck = within(fenrirCard as HTMLElement).getByRole(
      "button",
      { name: "Check now" },
    );
    expect(fenrirCheck).toBeDisabled();
    expect(fenrirCheck).toHaveAttribute(
      "title",
      "This source does not support update checks.",
    );

    const filter = screen.getByRole("button", {
      name: "Updates available (1)",
    });
    expect(filter).toHaveAttribute("aria-pressed", "false");
    await user.click(filter);
    await waitFor(() =>
      expect(
        screen.queryByRole("link", { name: /Fenrir Tale/ }),
      ).not.toBeInTheDocument(),
    );
    expect(screen.getByRole("link", { name: /Updated Saga/ })).toBeInTheDocument();
    expect(filter).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByLabelText("Status")).toHaveValue("updates_available");
    expect(
      requests.some(
        (url) => url.searchParams.get("status") === "updates_available",
      ),
    ).toBe(true);

    await user.click(filter);
    expect(
      await screen.findByRole("link", { name: /Fenrir Tale/ }),
    ).toBeInTheDocument();
    expect(filter).toHaveAttribute("aria-pressed", "false");
  });

  it("shows the last check error on a card and retries with Check now", async () => {
    const novel = makeNovel({
      id: "failed-card",
      title: "Failed Tale",
      status: "check_failed",
      chapter_count: 5,
      counts: { complete: 2 },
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
    let posted = 0;
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
        HttpResponse.json(makeLibrary([novel])),
      ),
      http.post(
        `${SERVICE_ENDPOINT}/api/novels/${novel.id}/check`,
        () => {
          posted += 1;
          return HttpResponse.json(
            makeJob({
              id: "job-retry-card",
              type: "check",
              novel_id: novel.id,
            }),
          );
        },
      ),
    );
    const user = userEvent.setup();
    renderApp();

    const link = await screen.findByRole("link", { name: /Failed Tale/ });
    expect(within(link).getByText("Check failed")).toBeInTheDocument();
    expect(
      within(link).getByText(
        "The source requires a browser challenge before the chapter index can be read.",
      ),
    ).toBeInTheDocument();
    const card = link.closest("li");
    expect(card).not.toBeNull();
    const retry = within(card as HTMLElement).getByRole("button", {
      name: "Check now",
    });
    expect(retry).toBeEnabled();
    expect(retry).toHaveAttribute("title", "Retry the source check.");

    await user.click(retry);

    expect(await screen.findByText("Check queued.")).toBeInTheDocument();
    expect(posted).toBe(1);
  });

  it("leaves the update badge unchanged after a no-change check", async () => {
    const novel = makeNovel({
      id: "steady",
      title: "Steady Tale",
      status: "up_to_date",
      chapter_count: 4,
      counts: { complete: 4 },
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
    let gets = 0;
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/library`, () => {
        gets += 1;
        return HttpResponse.json(makeLibrary([novel]));
      }),
      http.post(
        `${SERVICE_ENDPOINT}/api/novels/${novel.id}/check`,
        () =>
          HttpResponse.json(
            makeJob({
              id: "job-no-change",
              type: "check",
              novel_id: novel.id,
            }),
          ),
      ),
    );
    const user = userEvent.setup();
    renderApp();

    const link = await screen.findByRole("link", { name: /Steady Tale/ });
    expect(within(link).getByText("Up to date")).toBeInTheDocument();
    expect(within(link).queryByText("0 new")).not.toBeInTheDocument();
    expect(within(link).queryByText(/new$/)).not.toBeInTheDocument();
    expect(
      screen.queryByText("Updates available", { exact: true }),
    ).not.toBeInTheDocument();
    const card = link.closest("li");
    expect(card).not.toBeNull();

    await user.click(
      within(card as HTMLElement).getByRole("button", {
        name: "Check now",
      }),
    );
    expect(await screen.findByText("Check queued.")).toBeInTheDocument();
    await waitFor(() => expect(gets).toBeGreaterThanOrEqual(2));

    const refreshed = screen.getByRole("link", { name: /Steady Tale/ });
    expect(within(refreshed).getByText("Up to date")).toBeInTheDocument();
    expect(within(refreshed).queryByText("0 new")).not.toBeInTheDocument();
    expect(within(refreshed).queryByText(/reordered$/)).not.toBeInTheDocument();
    expect(within(refreshed).queryByText(/removed$/)).not.toBeInTheDocument();
    expect(
      screen.queryByText("Updates available", { exact: true }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Updates available (0)" }),
    ).toHaveAttribute("aria-pressed", "false");
  });
});
