import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  formatBytes,
  formatUpdateDate,
  updatePercent,
  type UpdateCheckResult,
  type UpdateProgress,
} from "../lib/updater";
import {
  EMPTY_LIBRARY,
  SERVICE_ENDPOINT,
  makeJobPage,
  makeProfiles,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

const mocks = vi.hoisted(() => ({
  invoke: vi.fn(),
  listen: vi.fn(),
  unlisten: vi.fn(),
  progressHandler: null as null | ((event: { payload: UpdateProgress }) => void),
}));

vi.mock("@tauri-apps/api/core", () => ({ invoke: mocks.invoke }));
vi.mock("@tauri-apps/api/event", () => ({ listen: mocks.listen }));

const AVAILABLE: UpdateCheckResult = {
  status: "available",
  currentVersion: "2.0.0-beta.1",
  version: "2.0.0-rc.1",
  date: "2027-03-04T00:00:00Z",
  notes: "## Highlights\n- Faster EPUB rebuilds\n- Fixed cover sync",
  checkedAt: "2027-03-03T12:00:00Z",
};

const THROTTLED: UpdateCheckResult = {
  status: "throttled",
  currentVersion: "2.0.0-beta.1",
  nextCheckAt: "2027-03-04T12:00:00Z",
};

const UP_TO_DATE: UpdateCheckResult = {
  status: "upToDate",
  currentVersion: "2.0.0-beta.1",
  checkedAt: "2027-03-03T12:00:00Z",
};

const UNAVAILABLE: UpdateCheckResult = {
  status: "unavailable",
  currentVersion: "2.0.0-beta.1",
  message: "Updates are disabled in development builds.",
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function routeInvoke(
  handlers: Record<string, (args?: Record<string, unknown>) => unknown>,
) {
  mocks.invoke.mockImplementation(
    async (command: string, args?: Record<string, unknown>) => {
      const handler = handlers[command];
      if (!handler) {
        throw new Error(`Unexpected Tauri command in tests: ${command}`);
      }
      return handler(args);
    },
  );
}

function updatePanel(): HTMLElement {
  const heading = screen.getByRole("heading", { level: 2, name: "App updates" });
  const panel = heading.closest("section");
  if (!panel) {
    throw new Error("no app update panel");
  }
  return panel;
}

async function waitForManualCheck(panel: HTMLElement) {
  await waitFor(() =>
    expect(
      within(panel).getByRole("button", { name: "Check for updates" }),
    ).toBeEnabled(),
  );
}

beforeEach(() => {
  mocks.invoke.mockReset();
  mocks.listen.mockReset();
  mocks.unlisten.mockReset();
  mocks.progressHandler = null;
  mocks.listen.mockImplementation(
    async (
      _event: string,
      handler: (event: { payload: UpdateProgress }) => void,
    ) => {
      mocks.progressHandler = handler;
      return mocks.unlisten;
    },
  );
  server.use(
    // Keep the shell's own requests quiet; only the updater commands are
    // exercised here.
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

describe("app update launch flow", () => {
  it("opens the update dialog with release notes when a launch check finds an update", async () => {
    const user = userEvent.setup();
    routeInvoke({ check_for_update: () => AVAILABLE });

    renderApp();

    const dialog = await screen.findByRole("dialog", {
      name: "Update available",
    });
    expect(
      within(dialog).getByText(
        "WNDownloader 2.0.0-rc.1 is available. You are running 2.0.0-beta.1.",
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/Faster EPUB rebuilds/)).toBeInTheDocument();
    expect(within(dialog).getByText(/Fixed cover sync/)).toBeInTheDocument();
    expect(within(dialog).getByText("Released Mar 4, 2027")).toBeInTheDocument();
    expect(mocks.invoke).toHaveBeenCalledWith("check_for_update", {
      manual: false,
    });

    await user.click(within(dialog).getByRole("button", { name: "Later" }));
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: "Update available" }),
      ).not.toBeInTheDocument(),
    );
  });

  it("stays silent when the launch check is throttled or finds nothing", async () => {
    routeInvoke({ check_for_update: () => THROTTLED });

    renderApp({ route: "/settings" });

    expect(await screen.findByText("2.0.0-beta.1")).toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", { name: "Update available" }),
    ).not.toBeInTheDocument();
  });

  it("does not surface a launch check failure", async () => {
    routeInvoke({
      check_for_update: () => {
        throw new Error("Could not reach the update server.");
      },
    });

    renderApp({ route: "/settings" });

    expect(
      await screen.findByRole("heading", { level: 2, name: "App updates" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", { name: "Update available" }),
    ).not.toBeInTheDocument();
  });
});

describe("app updates in settings", () => {
  it("checks manually and reports when the app is up to date", async () => {
    const user = userEvent.setup();
    routeInvoke({
      check_for_update: (args) => (args?.manual ? UP_TO_DATE : THROTTLED),
    });

    renderApp({ route: "/settings" });

    const panel = updatePanel();
    await waitForManualCheck(panel);
    expect(
      await within(panel).findByText("2.0.0-beta.1"),
    ).toBeInTheDocument();
    await user.click(
      within(panel).getByRole("button", { name: "Check for updates" }),
    );

    expect(
      await within(panel).findByText("WNDownloader is up to date."),
    ).toBeInTheDocument();
    expect(mocks.invoke).toHaveBeenCalledWith("check_for_update", {
      manual: true,
    });
  });

  it("shows the available version and release notes after a manual check", async () => {
    const user = userEvent.setup();
    routeInvoke({
      check_for_update: (args) => (args?.manual ? AVAILABLE : THROTTLED),
    });

    renderApp({ route: "/settings" });

    const panel = updatePanel();
    await waitForManualCheck(panel);
    await user.click(
      within(panel).getByRole("button", { name: "Check for updates" }),
    );

    const dialog = await screen.findByRole("dialog", {
      name: "Update available",
    });
    expect(
      within(panel).getByText(
        "Version 2.0.0-rc.1 is available (released Mar 4, 2027).",
      ),
    ).toBeInTheDocument();
    expect(within(panel).getByText(/Faster EPUB rebuilds/)).toBeInTheDocument();
    // The modal dialog marks the background inert until it is dismissed.
    await user.click(within(dialog).getByRole("button", { name: "Later" }));
    expect(
      await within(panel).findByRole("button", { name: "Download and install" }),
    ).toBeEnabled();
  });

  it("shows the unavailable message in development builds", async () => {
    routeInvoke({ check_for_update: () => UNAVAILABLE });

    renderApp({ route: "/settings" });

    const panel = updatePanel();
    expect(
      await within(panel).findByText(
        "Updates are disabled in development builds.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("dialog", { name: "Update available" }),
    ).not.toBeInTheDocument();
  });

  it("reports a manual check failure in settings", async () => {
    const user = userEvent.setup();
    routeInvoke({
      check_for_update: (args) => {
        if (args?.manual) {
          throw new Error("Could not check for updates: network down");
        }
        throw new Error("launch failure stays silent");
      },
    });

    renderApp({ route: "/settings" });

    const panel = updatePanel();
    await waitForManualCheck(panel);
    await user.click(
      within(panel).getByRole("button", { name: "Check for updates" }),
    );

    expect(await within(panel).findByRole("alert")).toHaveTextContent(
      "Could not check for updates: network down",
    );
    expect(
      screen.queryByRole("dialog", { name: "Update available" }),
    ).not.toBeInTheDocument();
  });
});

describe("app update download and install", () => {
  it("shows download progress, verifies, and switches to installing", async () => {
    const user = userEvent.setup();
    const install = deferred<void>();
    routeInvoke({
      check_for_update: () => AVAILABLE,
      install_update: () => install.promise,
    });

    renderApp();
    const dialog = await screen.findByRole("dialog", {
      name: "Update available",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Download and install" }),
    );

    expect(
      await within(dialog).findByText("Starting download…"),
    ).toBeInTheDocument();
    expect(mocks.listen).toHaveBeenCalledWith(
      "update-progress",
      expect.any(Function),
    );
    expect(mocks.invoke).toHaveBeenCalledWith("install_update", {
      version: "2.0.0-rc.1",
    });

    act(() => {
      mocks.progressHandler?.({
        payload: { phase: "downloading", downloaded: 512, total: 1024 },
      });
    });
    expect(
      await within(dialog).findByText(
        "Downloading update… 50% (512 B of 1.0 KB)",
      ),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("progressbar", { name: "Update progress" }),
    ).toHaveAttribute("aria-valuenow", "50");
    expect(
      within(dialog).getByRole("button", { name: "Downloading…" }),
    ).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: "Later" })).toBeDisabled();

    act(() => {
      mocks.progressHandler?.({
        payload: { phase: "verifying", downloaded: 1024, total: 1024 },
      });
    });
    expect(
      await within(dialog).findByText("Verifying the update signature…"),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("progressbar", { name: "Update progress" }),
    ).toHaveAttribute("aria-valuenow", "100");

    await act(async () => {
      install.resolve(undefined);
    });
    expect(
      await within(dialog).findByText(
        "Installing the update. WNDownloader will restart automatically.",
      ),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: "Installing…" }),
    ).toBeDisabled();
    expect(mocks.unlisten).toHaveBeenCalled();
  });

  it("reports a rejected signature and offers a retry", async () => {
    const user = userEvent.setup();
    const retry = deferred<void>();
    let attempts = 0;
    routeInvoke({
      check_for_update: () => AVAILABLE,
      install_update: () => {
        attempts += 1;
        if (attempts === 1) {
          return Promise.reject(
            new Error(
              "The update package failed signature verification and was not installed: signature verification failed",
            ),
          );
        }
        return retry.promise;
      },
    });

    renderApp();
    const dialog = await screen.findByRole("dialog", {
      name: "Update available",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Download and install" }),
    );

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "The update package failed signature verification and was not installed",
    );
    const retryButton = within(dialog).getByRole("button", {
      name: "Retry download",
    });
    expect(retryButton).toBeEnabled();

    await user.click(retryButton);
    expect(attempts).toBe(2);
    expect(
      await within(dialog).findByText("Starting download…"),
    ).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();

    await act(async () => {
      retry.resolve(undefined);
    });
    expect(mocks.unlisten).toHaveBeenCalled();
  });

  it("keeps the downloaded update visible in settings after dismissing the dialog", async () => {
    const user = userEvent.setup();
    routeInvoke({
      check_for_update: (args) => (args?.manual ? AVAILABLE : THROTTLED),
    });

    renderApp({ route: "/settings" });
    const panel = updatePanel();
    await waitForManualCheck(panel);
    await user.click(
      within(panel).getByRole("button", { name: "Check for updates" }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: "Update available",
    });
    await user.click(within(dialog).getByRole("button", { name: "Later" }));

    expect(
      await within(panel).findByText(
        "Version 2.0.0-rc.1 is available (released Mar 4, 2027).",
      ),
    ).toBeInTheDocument();
    expect(
      within(panel).getByRole("button", { name: "Download and install" }),
    ).toBeEnabled();
  });
});

describe("update formatting helpers", () => {
  it("computes progress percentages safely", () => {
    expect(updatePercent(null)).toBe(0);
    expect(
      updatePercent({ phase: "downloading", downloaded: 10, total: null }),
    ).toBe(0);
    expect(
      updatePercent({ phase: "downloading", downloaded: 256, total: 1024 }),
    ).toBe(25);
    expect(
      updatePercent({ phase: "downloading", downloaded: 2048, total: 1024 }),
    ).toBe(100);
  });

  it("formats byte counts", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1024)).toBe("1.0 KB");
    expect(formatBytes(15 * 1024 * 1024)).toBe("15 MB");
  });

  it("formats release dates and tolerates invalid values", () => {
    expect(formatUpdateDate(null)).toBeNull();
    expect(formatUpdateDate("2027-03-04T00:00:00Z")).toBe("Mar 4, 2027");
    expect(formatUpdateDate("not a date")).toBe("not a date");
  });
});
