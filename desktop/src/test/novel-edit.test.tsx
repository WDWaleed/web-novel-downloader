import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { Novel, NovelPatch } from "../api/types";
import {
  SERVICE_ENDPOINT,
  TEST_PATHS,
  makeChapterPage,
  makeNovel,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

const PATHS_URL = `${SERVICE_ENDPOINT}/api/system/paths`;

function novelUrl(id: string): string {
  return `${SERVICE_ENDPOINT}/api/novels/${id}`;
}

function coverUrl(id: string): string {
  return `${novelUrl(id)}/cover`;
}

/** Serve the detail screen, an empty chapter index, and a cover image. */
function serveDetail(novel: Novel) {
  server.use(
    http.get(novelUrl(novel.id), () => HttpResponse.json(novel)),
    http.get(`${novelUrl(novel.id)}/chapters`, () =>
      HttpResponse.json(makeChapterPage([])),
    ),
    http.get(
      coverUrl(novel.id),
      () =>
        new HttpResponse(new Uint8Array([0x89, 0x50, 0x4e, 0x47]), {
          headers: { "Content-Type": "image/png" },
        }),
    ),
  );
}

async function openEditDialog(novelId: string, title: string) {
  const user = userEvent.setup({ applyAccept: false });
  renderApp({ route: `/novels/${novelId}` });
  await screen.findByRole("heading", { level: 2, name: title });
  await user.click(screen.getByRole("button", { name: "Edit metadata" }));
  const dialog = await screen.findByRole("dialog", { name: "Edit novel" });
  return { user, dialog };
}

beforeEach(() => {
  server.use(http.get(PATHS_URL, () => HttpResponse.json(TEST_PATHS)));
});

describe("edit novel", () => {
  it("saves metadata, EPUB filename, and auto-update settings", async () => {
    const novel = makeNovel({
      id: "edit",
      title: "Original Title",
      author: "Original Author",
      description: "Old description.",
      language: "en",
    });
    let patch: NovelPatch | undefined;
    const updated = makeNovel({
      ...novel,
      title: "Edited Title",
      author: "New Author",
      description: "Updated description.",
      language: "pt-BR",
      epub_filename: "Edited Book.epub",
      auto_update: false,
      auto_apply_updates: true,
      check_interval_minutes: 720,
      updated_at: "2027-01-31T12:03:00Z",
    });
    serveDetail(novel);
    server.use(
      http.patch(novelUrl(novel.id), async ({ request }) => {
        patch = (await request.json()) as NovelPatch;
        return HttpResponse.json(updated);
      }),
    );

    const { user, dialog } = await openEditDialog(novel.id, "Original Title");

    const titleInput = within(dialog).getByLabelText("Title");
    await user.clear(titleInput);
    await user.type(titleInput, "Edited Title");
    const authorInput = within(dialog).getByLabelText("Author");
    await user.clear(authorInput);
    await user.type(authorInput, "New Author");
    const description = within(dialog).getByLabelText("Description");
    await user.clear(description);
    await user.type(description, "  Updated description.  ");
    const language = within(dialog).getByLabelText("Language");
    await user.clear(language);
    await user.type(language, "pt-BR");
    await user.type(
      within(dialog).getByLabelText("EPUB filename"),
      "  Edited Book  ",
    );
    await user.selectOptions(
      within(dialog).getByLabelText("Check interval"),
      "720",
    );
    await user.click(
      within(dialog).getByRole("checkbox", { name: /Auto-update/ }),
    );
    await user.click(
      within(dialog).getByRole("checkbox", { name: /Auto-apply updates/ }),
    );
    await user.click(
      within(dialog).getByRole("button", { name: "Save changes" }),
    );

    expect(await screen.findByText("Metadata saved.")).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { level: 2, name: "Edited Title" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(patch).toEqual({
      title: "Edited Title",
      author: "New Author",
      description: "Updated description.",
      language: "pt-BR",
      epub_filename: "Edited Book",
      auto_update: false,
      auto_apply_updates: true,
      check_interval_minutes: 720,
    });
  });

  it("validates cover uploads and follows local > source precedence", async () => {
    const novel = makeNovel({
      id: "cover",
      title: "Cover Book",
      cover_url: "https://novelight.net/covers/cover.png",
      cover_path: "novels/cover/cover-source.png",
      cover_origin: "source",
      updated_at: "2027-01-31T12:00:00Z",
    });
    let uploads = 0;
    let uploadType: string | null = null;
    let uploadBytes = 0;
    const local = makeNovel({
      ...novel,
      cover_path: "novels/cover/cover-local.jpg",
      cover_origin: "local",
      updated_at: "2027-01-31T12:03:00Z",
    });
    const refreshed = makeNovel({
      ...novel,
      cover_path: "novels/cover/cover-source.png",
      cover_origin: "source",
      updated_at: "2027-01-31T12:04:00Z",
    });
    serveDetail(novel);
    server.use(
      http.put(`${novelUrl(novel.id)}/cover/local`, async ({ request }) => {
        uploads += 1;
        uploadType = request.headers.get("content-type");
        uploadBytes = (await request.arrayBuffer()).byteLength;
        return HttpResponse.json(local);
      }),
      http.post(`${novelUrl(novel.id)}/cover/refresh`, () =>
        HttpResponse.json(refreshed),
      ),
      http.delete(`${novelUrl(novel.id)}/cover/local`, () =>
        HttpResponse.json(novel),
      ),
    );

    const { user, dialog } = await openEditDialog(novel.id, "Cover Book");
    expect(within(dialog).getByText("Source cover")).toBeInTheDocument();

    await user.upload(
      within(dialog).getByLabelText("Cover image file"),
      new File(["not an image"], "cover.gif", { type: "image/gif" }),
    );

    expect(
      await within(dialog).findByText("Choose a JPEG, PNG, or WebP image."),
    ).toBeInTheDocument();
    expect(uploads).toBe(0);

    await user.upload(
      within(dialog).getByLabelText("Cover image file"),
      new File(["jpeg-bytes"], "cover.jpg", { type: "image/jpeg" }),
    );

    expect(await screen.findByText("Cover updated.")).toBeInTheDocument();
    expect(within(dialog).getByText("Local override")).toBeInTheDocument();
    expect(uploads).toBe(1);
    expect(uploadType).toBe("image/jpeg");
    expect(uploadBytes).toBeGreaterThan(0);

    await user.click(
      within(dialog).getByRole("button", { name: "Remove override" }),
    );

    expect(
      await screen.findByText("Cover override removed."),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Source cover")).toBeInTheDocument();

    await user.click(
      within(dialog).getByRole("button", { name: "Refresh from source" }),
    );

    expect(
      await screen.findByText("Cover refreshed from source."),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Source cover")).toBeInTheDocument();
  });

  it("stores and resets an EPUB stylesheet override", async () => {
    const novel = makeNovel({ id: "css", title: "Styled Book" });
    let cssContent: string | undefined;
    let resets = 0;
    const styled = makeNovel({
      ...novel,
      css_path: "novels/css/styles/override.css",
      updated_at: "2027-01-31T12:03:00Z",
    });
    serveDetail(novel);
    server.use(
      http.put(`${novelUrl(novel.id)}/css`, async ({ request }) => {
        cssContent = ((await request.json()) as { content: string }).content;
        return HttpResponse.json(styled);
      }),
      http.delete(`${novelUrl(novel.id)}/css`, () => {
        resets += 1;
        return HttpResponse.json(novel);
      }),
    );

    const { user, dialog } = await openEditDialog(novel.id, "Styled Book");
    expect(within(dialog).getByText("Bundled stylesheet")).toBeInTheDocument();

    await user.upload(
      within(dialog).getByLabelText("Stylesheet file"),
      new File(["body { font-family: serif; }"], "custom.css", {
        type: "text/css",
      }),
    );

    expect(await screen.findByText("Stylesheet saved.")).toBeInTheDocument();
    expect(within(dialog).getByText("Custom stylesheet")).toBeInTheDocument();
    expect(cssContent).toBe("body { font-family: serif; }");

    await user.click(
      within(dialog).getByRole("button", { name: "Reset to default" }),
    );

    expect(await screen.findByText("Stylesheet reset.")).toBeInTheDocument();
    expect(within(dialog).getByText("Bundled stylesheet")).toBeInTheDocument();
    expect(resets).toBe(1);
  });
});
