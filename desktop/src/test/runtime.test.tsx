import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import type { Diagnostics } from "../api/types";
import {
  EMPTY_LIBRARY,
  SERVICE_ENDPOINT,
  makeDiagnostics,
  makeJobPage,
  makeProfiles,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

const DIAGNOSTICS_URL = `${SERVICE_ENDPOINT}/api/system/diagnostics`;
const INSTALL_URL = `${SERVICE_ENDPOINT}/api/system/browsers/chromium/install`;

beforeEach(() => {
  server.use(
    http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
      HttpResponse.json(EMPTY_LIBRARY),
    ),
    http.get(`${SERVICE_ENDPOINT}/api/jobs`, () =>
      HttpResponse.json(makeJobPage([])),
    ),
    http.get(`${SERVICE_ENDPOINT}/api/profiles`, () =>
      HttpResponse.json(makeProfiles()),
    ),
  );
});

function shellHandlers() {
  return [
    http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
      HttpResponse.json(EMPTY_LIBRARY),
    ),
    http.get(`${SERVICE_ENDPOINT}/api/jobs`, () =>
      HttpResponse.json(makeJobPage([])),
    ),
    http.get(`${SERVICE_ENDPOINT}/api/profiles`, () =>
      HttpResponse.json(makeProfiles()),
    ),
  ];
}

function diagnosticsWithoutBrowsers({
  chromium = {},
  pandoc = {},
}: {
  chromium?: Partial<Diagnostics["browser"]["chromium"]>;
  pandoc?: Partial<Diagnostics["pandoc"]>;
} = {}): Diagnostics {
  return makeDiagnostics({
    pandoc,
    browser: {
      chrome: { available: false, path: null },
      edge: { available: false, path: null },
      channels: [],
      selected_channel: null,
      ready: false,
      needs_chromium: true,
      chromium: {
        installed: false,
        installed_revision: null,
        path: null,
        mismatch: false,
        ...chromium,
      },
    },
  });
}

function settingsPanel(): HTMLElement {
  const heading = screen.getByRole("heading", {
    level: 2,
    name: "EPUB engine and browsers",
  });
  const panel = heading.closest("section");
  if (!panel) {
    throw new Error("no runtime diagnostics panel");
  }
  return panel;
}

describe("runtime diagnostics in settings", () => {
  it("shows the Pandoc version and source plus detected browsers", async () => {
    renderApp({ route: "/settings" });

    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "EPUB engine and browsers",
      }),
    ).toBeInTheDocument();
    const panel = settingsPanel();
    expect(await within(panel).findByText("Pandoc 3.8.3 (bundled)")).toBeInTheDocument();
    expect(
      within(panel).getByText(
        "C:\\Program Files\\WNDownloader\\resources\\pandoc\\pandoc.exe",
      ),
    ).toBeInTheDocument();
    expect(within(panel).getByText("Chrome, Edge")).toBeInTheDocument();
    expect(within(panel).getByText("Revision 1248 installed")).toBeInTheDocument();
    expect(
      within(panel).queryByRole("button", { name: /Install Chromium/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", {
        name: "Install a browser for browser sources?",
      }),
    ).not.toBeInTheDocument();
  });

  it("explains when Pandoc is unavailable and EPUB generation is disabled", async () => {
    server.use(
      http.get(DIAGNOSTICS_URL, () =>
        HttpResponse.json(
          makeDiagnostics({
            pandoc: {
              available: false,
              version: null,
              path: null,
              source: null,
              error:
                "Pandoc 3.x was not found. Bundle it with `python scripts/provision_pandoc.py` or install Pandoc 3.x.",
            },
            epub_available: false,
          }),
        ),
      ),
    );

    renderApp({ route: "/settings" });

    const panel = settingsPanel();
    expect(
      await within(panel).findByText("Unavailable — EPUB generation is disabled"),
    ).toBeInTheDocument();
    expect(
      within(panel).getByRole("alert"),
    ).toHaveTextContent("EPUB generation is unavailable");
    expect(
      within(panel).queryByText("Pandoc path"),
    ).not.toBeInTheDocument();
  });

  it("warns about a Chromium revision mismatch and offers a reinstall", async () => {
    server.use(
      http.get(DIAGNOSTICS_URL, () =>
        HttpResponse.json(
          makeDiagnostics({
            browser: {
              chromium: {
                installed: false,
                installed_revision: "1259",
                path: null,
                mismatch: true,
              },
            },
          }),
        ),
      ),
    );

    renderApp({ route: "/settings" });

    const panel = settingsPanel();
    expect(
      await within(panel).findByText(
        "Revision 1259 installed; revision 1248 required",
      ),
    ).toBeInTheDocument();
    expect(
      within(panel).getByText(/does not match the revision Playwright expects/),
    ).toBeInTheDocument();
    expect(
      within(panel).getByRole("button", {
        name: "Install Chromium (revision 1248)",
      }),
    ).toBeEnabled();
  });

  it("installs Chromium from settings and shows the verified revision", async () => {
    const user = userEvent.setup();
    let current = diagnosticsWithoutBrowsers();
    let posts = 0;
    server.use(
      ...shellHandlers(),
      http.get(DIAGNOSTICS_URL, () => HttpResponse.json(current)),
      http.post(INSTALL_URL, () => {
        posts += 1;
        current = makeDiagnostics({
          browser: {
            channels: [],
            selected_channel: null,
            ready: true,
            needs_chromium: false,
            chromium: {
              installed: true,
              installed_revision: "1248",
              path: "C:\\Users\\Test\\AppData\\Local\\ms-playwright\\chromium-1248",
              mismatch: false,
              install: {
                state: "succeeded",
                message: "Chromium revision 1248 installed and verified.",
                started_at: "2027-03-03T12:00:00Z",
                finished_at: "2027-03-03T12:01:00Z",
                expected_revision: "1248",
                installed_revision: "1248",
                error: null,
              },
            },
          },
        });
        return HttpResponse.json(current.browser.chromium.install, {
          status: 202,
        });
      }),
    );

    renderApp({ route: "/settings" });

    // Dismiss the first-run prompt so only the settings panel is under test.
    const prompt = await screen.findByRole("dialog", {
      name: "Install a browser for browser sources?",
    });
    await user.click(within(prompt).getByRole("button", { name: "Not now" }));

    const panel = settingsPanel();
    await user.click(
      await within(panel).findByRole("button", {
        name: "Install Chromium (revision 1248)",
      }),
    );

    expect(
      await within(panel).findByText(
        "Chromium revision 1248 installed and verified.",
      ),
    ).toBeInTheDocument();
    expect(within(panel).getByText("Revision 1248 installed")).toBeInTheDocument();
    expect(
      within(panel).queryByRole("button", { name: /Install Chromium/ }),
    ).not.toBeInTheDocument();
    expect(posts).toBe(1);
  });

  it("shows an install failure and keeps the retry action available", async () => {
    const user = userEvent.setup();
    const failed: Diagnostics = diagnosticsWithoutBrowsers({
      chromium: {
        install: {
          state: "failed",
          message:
            "Chromium install failed: Playwright Chromium install failed (exit 1): network error",
          started_at: "2027-03-03T12:00:00Z",
          finished_at: "2027-03-03T12:00:10Z",
          expected_revision: "1248",
          installed_revision: null,
          error:
            "Playwright Chromium install failed (exit 1): network error",
        },
      },
    });
    let current = diagnosticsWithoutBrowsers();
    server.use(
      ...shellHandlers(),
      http.get(DIAGNOSTICS_URL, () => HttpResponse.json(current)),
      http.post(INSTALL_URL, () => {
        current = failed;
        return HttpResponse.json(failed.browser.chromium.install, {
          status: 202,
        });
      }),
    );

    renderApp({ route: "/settings" });
    const prompt = await screen.findByRole("dialog", {
      name: "Install a browser for browser sources?",
    });
    await user.click(within(prompt).getByRole("button", { name: "Not now" }));

    const panel = settingsPanel();
    await user.click(
      await within(panel).findByRole("button", {
        name: "Install Chromium (revision 1248)",
      }),
    );

    expect(
      await within(panel).findByRole("alert"),
    ).toHaveTextContent("Chromium install failed");
    expect(
      within(panel).getByRole("button", {
        name: "Install Chromium (revision 1248)",
      }),
    ).toBeEnabled();
  });
});

describe("first-run browser prompt", () => {
  it("appears only when neither Chrome, Edge, nor the pinned Chromium is available", async () => {
    server.use(...shellHandlers());
    const healthy = renderApp();
    expect(await screen.findByText("Your library is empty")).toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", {
        name: "Install a browser for browser sources?",
      }),
    ).not.toBeInTheDocument();
    healthy.unmount();

    server.use(
      http.get(DIAGNOSTICS_URL, () =>
        HttpResponse.json(diagnosticsWithoutBrowsers()),
      ),
    );
    renderApp();

    const dialog = await screen.findByRole("dialog", {
      name: "Install a browser for browser sources?",
    });
    expect(
      within(dialog).getByText(/revision 1248, about 150 MB/),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: "Install Chromium" }),
    ).toBeEnabled();
  });

  it("dismisses for the session and does not prompt again", async () => {
    const user = userEvent.setup();
    server.use(
      ...shellHandlers(),
      http.get(DIAGNOSTICS_URL, () =>
        HttpResponse.json(diagnosticsWithoutBrowsers()),
      ),
    );

    const first = renderApp();
    const dialog = await screen.findByRole("dialog", {
      name: "Install a browser for browser sources?",
    });
    await user.click(within(dialog).getByRole("button", { name: "Not now" }));

    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", {
          name: "Install a browser for browser sources?",
        }),
      ).not.toBeInTheDocument(),
    );
    first.unmount();

    renderApp();
    expect(await screen.findByText("Your library is empty")).toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", {
        name: "Install a browser for browser sources?",
      }),
    ).not.toBeInTheDocument();
  });

  it("runs the pinned Chromium install, shows progress, and closes after verification", async () => {
    const user = userEvent.setup();
    let stage: "idle" | "installing" | "succeeded" = "idle";
    const installing = diagnosticsWithoutBrowsers({
      chromium: {
        install: {
          state: "installing",
          message: "Installing Playwright Chromium revision 1248...",
          started_at: "2027-03-03T12:00:00Z",
          finished_at: null,
          expected_revision: "1248",
          installed_revision: null,
          error: null,
        },
      },
    });
    const succeeded = makeDiagnostics({
      browser: {
        channels: [],
        selected_channel: null,
        ready: true,
        needs_chromium: false,
        chromium: {
          installed: true,
          installed_revision: "1248",
          path: "C:\\Users\\Test\\AppData\\Local\\ms-playwright\\chromium-1248",
          mismatch: false,
          install: {
            state: "succeeded",
            message: "Chromium revision 1248 installed and verified.",
            started_at: "2027-03-03T12:00:00Z",
            finished_at: "2027-03-03T12:01:00Z",
            expected_revision: "1248",
            installed_revision: "1248",
            error: null,
          },
        },
      },
    });
    server.use(
      http.get(DIAGNOSTICS_URL, () => {
        if (stage === "succeeded") {
          return HttpResponse.json(succeeded);
        }
        return HttpResponse.json(
          stage === "installing" ? installing : diagnosticsWithoutBrowsers(),
        );
      }),
      http.post(INSTALL_URL, () => {
        stage = "installing";
        return HttpResponse.json(installing.browser.chromium.install, {
          status: 202,
        });
      }),
    );

    renderApp();
    const dialog = await screen.findByRole("dialog", {
      name: "Install a browser for browser sources?",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Install Chromium" }),
    );

    expect(
      await within(dialog).findByText(
        "Installing Playwright Chromium revision 1248...",
      ),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: "Installing Chromium…" }),
    ).toBeDisabled();

    stage = "succeeded";
    await waitFor(
      () =>
        expect(
          screen.queryByRole("dialog", {
            name: "Install a browser for browser sources?",
          }),
        ).not.toBeInTheDocument(),
      { timeout: 4000 },
    );
  });

  it("shows an install failure in the prompt and offers a retry", async () => {
    const user = userEvent.setup();
    const failed = diagnosticsWithoutBrowsers({
      chromium: {
        install: {
          state: "failed",
          message:
            "Chromium install failed: Playwright Chromium install failed (exit 1): network error",
          started_at: "2027-03-03T12:00:00Z",
          finished_at: "2027-03-03T12:00:10Z",
          expected_revision: "1248",
          installed_revision: null,
          error:
            "Playwright Chromium install failed (exit 1): network error",
        },
      },
    });
    let current = diagnosticsWithoutBrowsers();
    server.use(
      http.get(DIAGNOSTICS_URL, () => HttpResponse.json(current)),
      http.post(INSTALL_URL, () => {
        current = failed;
        return HttpResponse.json(failed.browser.chromium.install, {
          status: 202,
        });
      }),
    );

    renderApp();
    const dialog = await screen.findByRole("dialog", {
      name: "Install a browser for browser sources?",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Install Chromium" }),
    );

    expect(
      await within(dialog).findByRole("alert"),
    ).toHaveTextContent("Chromium install failed");
    expect(
      within(dialog).getByRole("button", { name: "Retry install" }),
    ).toBeEnabled();
  });
});
