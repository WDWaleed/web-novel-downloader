import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { LibraryPage } from "../api/types";
import {
  EMPTY_LIBRARY,
  SERVICE_ENDPOINT,
  makeLibrary,
  makeNovel,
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
});
