import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { JobDiagnosticsPanel } from "../components/JobDiagnosticsPanel";

const mocks = vi.hoisted(() => ({
  invoke: vi.fn(),
}));

vi.mock("@tauri-apps/api/core", () => ({ invoke: mocks.invoke }));

const DIAGNOSTICS = {
  jobId: "job-1",
  source: "novelight",
  url: "https://novelight.net/novel/42/chapter/2",
  code: "challenge_required",
  logPath: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\service.log",
};

describe("JobDiagnosticsPanel", () => {
  it("renders safe support fields and opens the log file", async () => {
    mocks.invoke.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<JobDiagnosticsPanel diagnostics={DIAGNOSTICS} />);

    const group = screen.getByRole("group", { name: "Failure diagnostics" });
    expect(group).toHaveTextContent("job-1");
    expect(group).toHaveTextContent("novelight");
    expect(group).toHaveTextContent(DIAGNOSTICS.url);
    expect(group).toHaveTextContent("challenge_required");
    expect(group).toHaveTextContent(DIAGNOSTICS.logPath);

    await user.click(screen.getByRole("button", { name: "Open log" }));
    expect(mocks.invoke).toHaveBeenCalledWith("open_path", {
      path: DIAGNOSTICS.logPath,
    });
  });

  it("renders nothing without diagnostics and reports open failures", async () => {
    mocks.invoke.mockRejectedValue(new Error("Log file is unavailable."));
    const user = userEvent.setup();
    const { container } = render(<JobDiagnosticsPanel diagnostics={null} />);
    expect(container).toBeEmptyDOMElement();

    render(<JobDiagnosticsPanel diagnostics={DIAGNOSTICS} />);
    await user.click(screen.getByRole("button", { name: "Open log" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Log file is unavailable.",
    );
  });
});
