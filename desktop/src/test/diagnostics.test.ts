import { describe, expect, it, vi } from "vitest";

import {
  copyDiagnostics,
  formatDiagnostics,
  openPath,
  revealPath,
  saveEpubCopy,
  type Diagnostics,
} from "../lib/diagnostics";

const mocks = vi.hoisted(() => ({
  invoke: vi.fn(),
}));

vi.mock("@tauri-apps/api/core", () => ({ invoke: mocks.invoke }));

const DIAGNOSTICS: Diagnostics = {
  appVersion: "2.0.0-alpha.2",
  serviceVersion: "2.0.0-alpha.2",
  serviceStatus: "failed",
  serviceError: {
    code: "service_crashed",
    message: "The Python service exited.",
    retryable: true,
  },
  dataDir: "C:\\Users\\Test\\AppData\\Local\\WNDownloader",
  logDir: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs",
  desktopLogPath:
    "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\desktop.log",
  operatingSystem: "windows x86_64",
  restarts: 2,
};

describe("diagnostics", () => {
  it("formats versions, paths, and the last service error", () => {
    const text = formatDiagnostics(
      DIAGNOSTICS,
      new Date("2027-01-24T12:04:00Z"),
    );

    expect(text).toContain("Generated: 2027-01-24T12:04:00.000Z");
    expect(text).toContain("App version: 2.0.0-alpha.2");
    expect(text).toContain("Service version: 2.0.0-alpha.2");
    expect(text).toContain("Service status: failed");
    expect(text).toContain("Service restarts: 2");
    expect(text).toContain(`Data directory: ${DIAGNOSTICS.dataDir}`);
    expect(text).toContain(`Desktop log: ${DIAGNOSTICS.desktopLogPath}`);
    expect(text).toContain(
      "Service error: service_crashed: The Python service exited.",
    );
  });

  it("marks a missing service version as unavailable", () => {
    const text = formatDiagnostics(
      { ...DIAGNOSTICS, serviceVersion: null, serviceError: null },
      new Date("2027-01-24T12:04:00Z"),
    );

    expect(text).toContain("Service version: unavailable");
    expect(text).not.toContain("Service error:");
  });

  it("invokes the native open and reveal commands", async () => {
    mocks.invoke.mockResolvedValue(undefined);

    await openPath("C:\\Books\\novel.epub");
    await revealPath("C:\\Books");

    expect(mocks.invoke).toHaveBeenNthCalledWith(1, "open_path", {
      path: "C:\\Books\\novel.epub",
    });
    expect(mocks.invoke).toHaveBeenNthCalledWith(2, "reveal_path", {
      path: "C:\\Books",
    });
  });

  it("invokes the native save copy command with a suggested name", async () => {
    mocks.invoke.mockResolvedValueOnce("C:\\Books\\Copy.epub");
    mocks.invoke.mockResolvedValueOnce(null);

    expect(
      await saveEpubCopy("C:\\Books\\novel.epub", "Copy.epub"),
    ).toBe("C:\\Books\\Copy.epub");
    expect(await saveEpubCopy("C:\\Books\\novel.epub")).toBeNull();

    expect(mocks.invoke).toHaveBeenNthCalledWith(1, "save_epub_copy", {
      source: "C:\\Books\\novel.epub",
      suggested: "Copy.epub",
    });
    expect(mocks.invoke).toHaveBeenNthCalledWith(2, "save_epub_copy", {
      source: "C:\\Books\\novel.epub",
      suggested: null,
    });
  });

  it("copies the full report to the clipboard", async () => {
    mocks.invoke.mockResolvedValue(DIAGNOSTICS);
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });

    const text = await copyDiagnostics();

    expect(mocks.invoke).toHaveBeenCalledWith("app_diagnostics");
    expect(writeText).toHaveBeenCalledWith(text);
    expect(text).toContain("WNDownloader diagnostics");
  });
});
