import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { renderApp } from "./render-app";

describe("app shell", () => {
  it("renders the library route", () => {
    renderApp();

    expect(
      screen.getByRole("heading", { level: 1, name: "Library" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Your library is empty")).toBeInTheDocument();
  });

  it.each([
    ["/activity", "Activity", "No activity yet"],
    ["/settings", "Settings", "More settings soon"],
    ["/novels/42", "Novel details", "Chapters and downloads"],
    ["/missing", "Not found", "Page not found"],
  ])("renders %s", (route, title, content) => {
    renderApp({ route });

    expect(
      screen.getByRole("heading", { level: 1, name: title }),
    ).toBeInTheDocument();
    expect(screen.getByText(content)).toBeInTheDocument();
  });

  it("navigates between primary routes", async () => {
    const user = userEvent.setup();
    renderApp();

    await user.click(screen.getByRole("link", { name: "Activity" }));
    expect(
      screen.getByRole("heading", { level: 1, name: "Activity" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "Settings" }));
    expect(
      screen.getByRole("heading", { level: 1, name: "Settings" }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "Library" }));
    expect(
      screen.getByRole("heading", { level: 1, name: "Library" }),
    ).toBeInTheDocument();
  });

  it("switches the theme from settings", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/settings" });

    expect(document.documentElement.dataset.theme).toBe("dark");

    await user.click(screen.getByRole("button", { name: "Light" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(
      screen.getByRole("button", { name: "Light" }),
    ).toHaveAttribute("aria-pressed", "true");

    await user.click(screen.getByRole("button", { name: "Dark" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("shows the service unavailable screen when the service has failed", () => {
    renderApp({
      service: {
        status: {
          status: "failed",
          endpoint: null,
          error: {
            code: "service_crashed",
            message: "The service exited.",
            retryable: true,
          },
          restartCount: 1,
          logPath: "C:\\logs\\desktop.log",
        },
        bridgeError: null,
      },
    });

    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Local service unavailable",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("The service exited.")).toBeInTheDocument();
  });
});
