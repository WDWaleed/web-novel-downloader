import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { AddNovelRequest, Novel } from "../api/types";
import {
  EMPTY_LIBRARY,
  SERVICE_ENDPOINT,
  makeLibrary,
  makeNovel,
  makePreview,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

const LIBRARY_URL = `${SERVICE_ENDPOINT}/api/library`;
const PREVIEW_URL = `${SERVICE_ENDPOINT}/api/novels/preview`;
const NOVELS_URL = `${SERVICE_ENDPOINT}/api/novels`;

beforeEach(() => {
  server.use(http.get(LIBRARY_URL, () => HttpResponse.json(EMPTY_LIBRARY)));
});

async function openAddDialog() {
  const user = userEvent.setup();
  renderApp();
  await screen.findByText("Your library is empty");
  await user.click(screen.getAllByRole("button", { name: "Add novel" })[0]);
  const dialog = await screen.findByRole("dialog", { name: "Add a novel" });
  return { user, dialog };
}

async function previewFromDialog(
  user: ReturnType<typeof userEvent.setup>,
  dialog: HTMLElement,
  url = "https://novelight.net/novel/42",
) {
  await user.type(within(dialog).getByLabelText("Novel URL"), url);
  await user.click(within(dialog).getByRole("button", { name: "Preview" }));
}

function errorBody(
  code: string,
  message: string,
  details: Record<string, unknown>,
) {
  return { code, message, retryable: false, details };
}

describe("add novel", () => {
  it("rejects a URL that is not absolute http(s)", async () => {
    let previews = 0;
    server.use(
      http.post(PREVIEW_URL, () => {
        previews += 1;
        return HttpResponse.json(makePreview());
      }),
    );

    const { user, dialog } = await openAddDialog();
    await previewFromDialog(user, dialog, "novelight.net/novel/42");

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      /full http\(s\) URL/i,
    );
    expect(previews).toBe(0);
  });

  it("previews a novel, applies overrides, and shows it in the library", async () => {
    let previewBody: unknown;
    let addBody: Partial<AddNovelRequest> | undefined;
    let items: Novel[] = [];
    const created = makeNovel({
      id: "added",
      title: "Better Title!",
      slug: "custom-slug",
    });

    server.use(
      http.get(LIBRARY_URL, () => HttpResponse.json(makeLibrary(items))),
      http.post(PREVIEW_URL, async ({ request }) => {
        previewBody = await request.json();
        return HttpResponse.json(makePreview());
      }),
      http.post(NOVELS_URL, async ({ request }) => {
        addBody = (await request.json()) as Partial<AddNovelRequest>;
        items = [created];
        return HttpResponse.json(created, { status: 201 });
      }),
    );

    const { user, dialog } = await openAddDialog();
    await previewFromDialog(user, dialog);

    expect(
      await within(dialog).findByRole("heading", { name: "Fixture Novel" }),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Fixture Author")).toBeInTheDocument();
    expect(within(dialog).getByText("3", { selector: "dd" })).toBeInTheDocument();
    expect(within(dialog).getByText("Delta updates")).toBeInTheDocument();
    expect(previewBody).toEqual({
      url: "https://novelight.net/novel/42",
    });

    const titleInput = within(dialog).getByLabelText("Title");
    await user.clear(titleInput);
    await user.type(titleInput, "Better Title");
    const slugInput = within(dialog).getByLabelText("Slug");
    expect(slugInput).toHaveValue("better-title");

    await user.clear(slugInput);
    await user.type(slugInput, "custom-slug");
    await user.type(titleInput, "!");
    expect(slugInput).toHaveValue("custom-slug");

    await user.click(
      within(dialog).getByLabelText("Check for new chapters automatically"),
    );
    await user.click(
      within(dialog).getByRole("button", { name: "Add to library" }),
    );

    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(addBody).toEqual({
      preview_token: "preview-token",
      title: "Better Title!",
      slug: "custom-slug",
      auto_update: false,
    });
    expect(
      await screen.findByRole("link", { name: /Better Title!/ }),
    ).toBeInTheDocument();
  });

  it("passes an explicit source override to the preview", async () => {
    let previewBody: unknown;
    server.use(
      http.post(PREVIEW_URL, async ({ request }) => {
        previewBody = await request.json();
        return HttpResponse.json(
          makePreview({
            source: "royalroad",
            source_novel_id: "123",
            source_url: "https://www.royalroad.com/fiction/123",
            title: "Royal Fixture",
            slug: "royal-fixture",
          }),
        );
      }),
    );

    const { user, dialog } = await openAddDialog();
    await user.type(
      within(dialog).getByLabelText("Novel URL"),
      "https://example.test/fiction/123",
    );
    await user.selectOptions(
      within(dialog).getByLabelText("Source"),
      "royalroad",
    );
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));

    expect(
      await within(dialog).findByRole("heading", { name: "Royal Fixture" }),
    ).toBeInTheDocument();
    expect(previewBody).toEqual({
      url: "https://example.test/fiction/123",
      source: "royalroad",
    });
  });

  it("blocks a duplicate preview and links to the existing novel", async () => {
    server.use(
      http.post(PREVIEW_URL, () =>
        HttpResponse.json(
          makePreview({
            duplicate: {
              id: "existing",
              title: "Existing Novel",
              author: "Existing Author",
              chapter_count: 12,
            },
          }),
        ),
      ),
    );

    const { user, dialog } = await openAddDialog();
    await previewFromDialog(user, dialog);

    const warning = await within(dialog).findByRole("status");
    expect(warning).toHaveTextContent("Already in your library");
    expect(warning).toHaveTextContent("Existing Novel");
    expect(warning).toHaveTextContent("12 chapters");
    expect(
      within(warning).getByRole("link", { name: "Open existing novel" }),
    ).toHaveAttribute("href", "/novels/existing");
    expect(
      within(dialog).getByRole("button", { name: "Already in library" }),
    ).toBeDisabled();
    expect(within(dialog).queryByLabelText("Title")).not.toBeInTheDocument();
  });

  it("shows a duplicate with an unknown count without treating it as zero", async () => {
    server.use(
      http.post(PREVIEW_URL, () =>
        HttpResponse.json(
          makePreview({
            source: "fenrirealm",
            source_novel_id: "existing-fenrir",
            source_url: "https://fenrirealm.com/series/existing-fenrir",
            title: "Fenrir Duplicate",
            chapter_count: null,
            capabilities: {
              has_index: false,
              has_stable_ids: false,
              supports_diff_update: false,
              supports_build_only: true,
              supports_list_only: false,
              update_note:
                "Fenrir Realm's rendered chapter grid provides chapter counts and selection, but stable chapter IDs, missing chapters, and pagination are not yet validated, so update checks and delta downloads are unavailable.",
            },
            duplicate: {
              id: "existing-fenrir",
              title: "Existing Fenrir",
              author: "Existing Author",
              chapter_count: null,
            },
          }),
        ),
      ),
    );

    const { user, dialog } = await openAddDialog();
    await previewFromDialog(
      user,
      dialog,
      "https://fenrirealm.com/series/existing-fenrir",
    );

    const warning = await within(dialog).findByRole("status");
    expect(warning).toHaveTextContent("Already in your library");
    expect(warning).toHaveTextContent("Existing Fenrir");
    expect(warning).toHaveTextContent("is already saved");
    expect(warning).not.toHaveTextContent("0 chapters");
    expect(
      within(dialog).getByRole("button", { name: "Already in library" }),
    ).toBeDisabled();
  });

  it("blocks a duplicate discovered when the add is submitted", async () => {
    server.use(
      http.post(PREVIEW_URL, () => HttpResponse.json(makePreview())),
      http.post(NOVELS_URL, () =>
        HttpResponse.json(
          errorBody("conflict", "this novel is already in the library.", {
            existing_novel_id: "race",
            existing_title: "Race Winner",
          }),
          { status: 409 },
        ),
      ),
    );

    const { user, dialog } = await openAddDialog();
    await previewFromDialog(user, dialog);
    await user.click(
      within(dialog).getByRole("button", { name: "Add to library" }),
    );

    const warning = await within(dialog).findByRole("status");
    expect(warning).toHaveTextContent("Race Winner");
    expect(
      within(warning).getByRole("link", { name: "Open existing novel" }),
    ).toHaveAttribute("href", "/novels/race");
    expect(
      within(dialog).getByRole("button", { name: "Already in library" }),
    ).toBeDisabled();
  });

  it("asks for a fresh preview when the token expires", async () => {
    let previews = 0;
    server.use(
      http.post(PREVIEW_URL, () => {
        previews += 1;
        return HttpResponse.json(
          makePreview({ preview_token: `token-${previews}` }),
        );
      }),
      http.post(NOVELS_URL, () =>
        HttpResponse.json(
          errorBody("not_found", "preview token is missing or expired.", {
            preview_token: "token-1",
          }),
          { status: 404 },
        ),
      ),
    );

    const { user, dialog } = await openAddDialog();
    await previewFromDialog(user, dialog);
    await user.click(
      within(dialog).getByRole("button", { name: "Add to library" }),
    );

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      /preview expired/i,
    );
    expect(within(dialog).getByLabelText("Novel URL")).toHaveValue(
      "https://novelight.net/novel/42",
    );

    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(
      await within(dialog).findByRole("heading", { name: "Fixture Novel" }),
    ).toBeInTheDocument();
    expect(previews).toBe(2);
  });

  it("shows Fenrir Realm's manual update limitations", async () => {
    const updateNote =
      "Fenrir Realm's rendered chapter grid provides chapter counts and selection, but stable chapter IDs, missing chapters, and pagination are not yet validated, so update checks and delta downloads are unavailable.";
    server.use(
      http.post(PREVIEW_URL, () =>
        HttpResponse.json(
          makePreview({
            source: "fenrirealm",
            source_novel_id: "series-slug",
            source_url: "https://fenrirealm.com/series/series-slug",
            title: "Fenrir Fixture",
            slug: "fenrir-fixture",
            chapter_count: null,
            capabilities: {
              has_index: false,
              has_stable_ids: false,
              supports_diff_update: false,
              supports_build_only: true,
              supports_list_only: false,
              update_note: updateNote,
            },
          }),
        ),
      ),
    );

    const { user, dialog } = await openAddDialog();
    await user.type(
      within(dialog).getByLabelText("Novel URL"),
      "https://fenrirealm.com/series/series-slug",
    );
    expect(
      within(dialog).getByRole("option", {
        name: "Auto-detect (Fenrir Realm)",
      }),
    ).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Preview" }));
    expect(
      await within(dialog).findByText(updateNote),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Sequential chapters")).toBeInTheDocument();
    expect(
      within(dialog).getByText("Positional chapter IDs"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Full index refresh")).toBeInTheDocument();
    expect(
      within(dialog).getByText("Unknown", { selector: "dd" }),
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByText("Chapter index"),
    ).not.toBeInTheDocument();
  });

  it("shows a rendered Fenrir chapter index count with update limitations", async () => {
    const updateNote =
      "Fenrir Realm's rendered chapter grid provides chapter counts and selection, but stable chapter IDs, missing chapters, and pagination are not yet validated, so update checks and delta downloads are unavailable.";
    server.use(
      http.post(PREVIEW_URL, () =>
        HttpResponse.json(
          makePreview({
            source: "fenrirealm",
            source_novel_id: "absolute-regression",
            source_url: "https://fenrirealm.com/series/absolute-regression",
            title: "Absolute Regression",
            slug: "absolute-regression",
            chapter_count: 897,
            capabilities: {
              has_index: true,
              has_stable_ids: false,
              supports_diff_update: false,
              supports_build_only: true,
              supports_list_only: false,
              update_note: updateNote,
            },
          }),
        ),
      ),
    );

    const { user, dialog } = await openAddDialog();
    await user.type(
      within(dialog).getByLabelText("Novel URL"),
      "https://fenrirealm.com/series/absolute-regression",
    );
    await user.click(within(dialog).getByRole("button", { name: "Preview" }));

    expect(
      await within(dialog).findByRole("heading", {
        name: "Absolute Regression",
      }),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("897", { selector: "dd" })).toBeInTheDocument();
    expect(within(dialog).getByText("Chapter index")).toBeInTheDocument();
    expect(
      within(dialog).queryByText("Sequential chapters"),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).getByText("Positional chapter IDs"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Full index refresh")).toBeInTheDocument();
    expect(within(dialog).getByText(updateNote)).toBeInTheDocument();
  });

  it("loads the cached cover through the local service after add", async () => {
    let coverRequests = 0;
    let items: Novel[] = [];
    const created = makeNovel({
      id: "covered",
      title: "Covered Novel",
      slug: "covered-novel",
      cover_url: "https://novelight.net/cover/42.jpg",
      cover_path: "novels/covered/cover-source.png",
      cover_origin: "source",
      updated_at: "2027-01-31T12:00:00Z",
    });
    server.use(
      http.get(LIBRARY_URL, () => HttpResponse.json(makeLibrary(items))),
      http.post(PREVIEW_URL, () => HttpResponse.json(makePreview())),
      http.post(NOVELS_URL, () => {
        items = [created];
        return HttpResponse.json(created, { status: 201 });
      }),
      http.get(`${SERVICE_ENDPOINT}/api/novels/covered/cover`, () => {
        coverRequests += 1;
        return new HttpResponse(new Uint8Array([0x89, 0x50, 0x4e, 0x47]), {
          headers: { "Content-Type": "image/png" },
        });
      }),
    );

    const { user, dialog } = await openAddDialog();
    await previewFromDialog(user, dialog);
    await user.click(
      within(dialog).getByRole("button", { name: "Add to library" }),
    );

    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(
      await screen.findByRole("link", { name: /Covered Novel/ }),
    ).toBeInTheDocument();
    await waitFor(() => expect(coverRequests).toBe(1));
    await waitFor(() =>
      expect(document.querySelector("img.novel-cover")).toBeInTheDocument(),
    );
  });
});
