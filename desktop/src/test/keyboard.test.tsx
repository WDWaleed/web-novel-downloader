import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import { EMPTY_LIBRARY, SERVICE_ENDPOINT } from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

beforeEach(() => {
  server.use(
    http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
      HttpResponse.json(EMPTY_LIBRARY),
    ),
  );
});

describe("keyboard navigation", () => {
  it("tabs to the primary navigation and activates a route with Enter", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/activity" });

    await user.tab();
    expect(
      screen.getByRole("link", { name: "Skip to content" }),
    ).toHaveFocus();

    await user.tab();
    const library = screen.getByRole("link", { name: "Library" });
    expect(library).toHaveFocus();

    await user.keyboard("{Enter}");

    expect(
      screen.getByRole("heading", { level: 1, name: "Library" }),
    ).toBeInTheDocument();
    expect(library).toHaveAttribute("aria-current", "page");
  });

  it("toggles the theme from the keyboard", async () => {
    const user = userEvent.setup();
    renderApp();

    const toggle = screen.getByRole("button", {
      name: "Switch to light theme",
    });
    toggle.focus();
    await user.keyboard("{Enter}");

    expect(document.documentElement.dataset.theme).toBe("light");
    expect(
      screen.getByRole("button", { name: "Switch to dark theme" }),
    ).toBeInTheDocument();
  });

  it("opens shortcuts from the menu and returns focus to the trigger", async () => {
    const user = userEvent.setup();
    renderApp();

    const trigger = screen.getByRole("button", { name: "More options" });
    await user.click(trigger);
    await user.click(
      await screen.findByRole("menuitem", { name: "Keyboard shortcuts" }),
    );

    expect(
      screen.getByRole("dialog", { name: "Keyboard shortcuts" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Close" })).toHaveFocus();

    await user.keyboard("{Escape}");

    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    expect(trigger).toHaveFocus();
  });
});
