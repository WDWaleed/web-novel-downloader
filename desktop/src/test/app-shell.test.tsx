import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import {
  EMPTY_LIBRARY,
  SERVICE_ENDPOINT,
  TEST_PATHS,
  makeChapterPage,
  makeJobPage,
  makeNovel,
  makeProfiles,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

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

describe("app shell", () => {
  it("renders the library route", async () => {
    renderApp();

    expect(
      screen.getByRole("heading", { level: 1, name: "Library" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Your library is empty")).toBeInTheDocument();
  });

  it.each([
    ["/activity", "Activity", "No activity yet"],
    ["/settings", "Settings", "More settings later"],
    ["/missing", "Not found", "Page not found"],
  ])("renders %s", async (route, title, content) => {
    renderApp({ route });

    expect(
      screen.getByRole("heading", { level: 1, name: title }),
    ).toBeInTheDocument();
    expect(await screen.findByText(content)).toBeInTheDocument();
  });

  it("renders the novel detail route", async () => {
    const novel = makeNovel({ id: "42", title: "Route Novel" });
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/novels/42`, () =>
        HttpResponse.json(novel),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/novels/42/chapters`, () =>
        HttpResponse.json(makeChapterPage([])),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/system/paths`, () =>
        HttpResponse.json(TEST_PATHS),
      ),
    );

    renderApp({ route: "/novels/42" });

    expect(
      screen.getByRole("heading", { level: 1, name: "Novel details" }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { level: 2, name: "Route Novel" }),
    ).toBeInTheDocument();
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
