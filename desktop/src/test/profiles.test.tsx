import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Profile, ProfileTestResult } from "../api/types";
import {
  SERVICE_ENDPOINT,
  makeProfile,
  makeProfiles,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

const PROFILES_URL = `${SERVICE_ENDPOINT}/api/profiles`;

function rowFor(sourceLabel: string): HTMLElement {
  const heading = screen.getByRole("heading", { level: 3, name: sourceLabel });
  const row = heading.closest("li");
  if (!row) {
    throw new Error(`no profile row for ${sourceLabel}`);
  }
  return row;
}

function profilesPayload(profiles: Profile[]) {
  return { profiles };
}

describe("browser profiles in settings", () => {
  it("lists the Fenrir Realm and Royal Road profiles with their paths and state", async () => {
    const profiles = makeProfiles().profiles.map((profile) =>
      profile.source === "fenrirealm"
        ? { ...profile, exists: true }
        : profile,
    );
    server.use(
      http.get(PROFILES_URL, () => HttpResponse.json(profilesPayload(profiles))),
    );

    renderApp({ route: "/settings" });

    expect(
      await screen.findByRole("heading", {
        level: 2,
        name: "Source verification profiles",
      }),
    ).toBeInTheDocument();
    expect(
      await screen.findByRole("heading", { level: 3, name: "Fenrir Realm" }),
    ).toBeInTheDocument();
    const fenrir = rowFor("Fenrir Realm");
    expect(
      within(fenrir).getByText(
        "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\profiles\\fenrirealm",
      ),
    ).toBeInTheDocument();
    expect(within(fenrir).getByText("Profile saved")).toBeInTheDocument();
    expect(
      within(fenrir).getByRole("button", { name: "Reset profile" }),
    ).toBeEnabled();

    const royal = rowFor("Royal Road");
    expect(
      within(royal).getByText(
        "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\profiles\\royalroad",
      ),
    ).toBeInTheDocument();
    expect(within(royal).getByText("Not created yet")).toBeInTheDocument();
    expect(
      within(royal).getByRole("button", { name: "Reset profile" }),
    ).toBeDisabled();

    expect(
      screen.queryByRole("heading", { level: 3, name: "Novelight" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(/never shared between sources/),
    ).toBeInTheDocument();
  });

  it("opens and closes a source profile browser from settings", async () => {
    const user = userEvent.setup();
    let royalroad = makeProfile({
      source: "royalroad",
      exists: true,
      path: "C:\\Profiles\\royalroad",
    });
    server.use(
      http.get(PROFILES_URL, () =>
        HttpResponse.json(
          profilesPayload([
            makeProfile({ source: "fenrirealm", exists: false }),
            royalroad,
          ]),
        ),
      ),
      http.post(`${PROFILES_URL}/royalroad/open`, () => {
        royalroad = {
          ...royalroad,
          browser_open: true,
          browser_state: "open",
          opened_at: "2027-02-24T12:00:00Z",
          browser_url: royalroad.login_url,
        };
        return HttpResponse.json(royalroad);
      }),
      http.post(`${PROFILES_URL}/royalroad/close`, () => {
        royalroad = {
          ...royalroad,
          browser_open: false,
          browser_state: null,
          browser_url: null,
        };
        return HttpResponse.json(royalroad);
      }),
    );

    renderApp({ route: "/settings" });
    await screen.findByRole("heading", { level: 3, name: "Royal Road" });

    await user.click(
      within(rowFor("Royal Road")).getByRole("button", { name: "Open browser" }),
    );

    expect(
      await screen.findByText(/Royal Road browser opened/),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(within(rowFor("Royal Road")).getByText("Browser open")).toBeInTheDocument(),
    );
    const openRow = rowFor("Royal Road");
    expect(
      within(openRow).getByRole("button", { name: "Test profile" }),
    ).toBeDisabled();
    expect(
      within(openRow).queryByRole("button", { name: "Open browser" }),
    ).not.toBeInTheDocument();

    await user.click(
      within(openRow).getByRole("button", { name: "Close browser" }),
    );

    expect(
      await screen.findByText(/Royal Road browser closed/),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(
        within(rowFor("Royal Road")).getByRole("button", {
          name: "Open browser",
        }),
      ).toBeEnabled(),
    );
  });

  it("tests a profile and reports challenge and success results", async () => {
    const user = userEvent.setup();
    let result: ProfileTestResult = {
      source: "royalroad",
      path: "C:\\Profiles\\royalroad",
      ok: false,
      status: "challenge_required",
      message: "The source still shows a browser challenge.",
      checked_at: "2027-02-24T12:00:00Z",
    };
    server.use(
      http.get(PROFILES_URL, () =>
        HttpResponse.json(
          profilesPayload([
            makeProfile({ source: "fenrirealm", exists: false }),
            makeProfile({
              source: "royalroad",
              exists: true,
              path: "C:\\Profiles\\royalroad",
            }),
          ]),
        ),
      ),
      http.post(`${PROFILES_URL}/royalroad/test`, () =>
        HttpResponse.json(result),
      ),
    );

    renderApp({ route: "/settings" });
    await screen.findByRole("heading", { level: 3, name: "Royal Road" });

    await user.click(
      within(rowFor("Royal Road")).getByRole("button", { name: "Test profile" }),
    );
    expect(
      await screen.findByText(
        "Verification needed — The source still shows a browser challenge.",
      ),
    ).toBeInTheDocument();

    result = {
      source: "royalroad",
      path: "C:\\Profiles\\royalroad",
      ok: true,
      status: "ok",
      message: "The source page loaded without a browser challenge.",
      checked_at: "2027-02-24T12:00:00Z",
    };
    await user.click(
      within(rowFor("Royal Road")).getByRole("button", { name: "Test profile" }),
    );
    expect(
      await screen.findByText(
        "Profile OK — The source page loaded without a browser challenge.",
      ),
    ).toBeInTheDocument();
  });

  it("resets a profile only after explicit confirmation and leaves the other source intact", async () => {
    const user = userEvent.setup();
    let profiles = [
      makeProfile({
        source: "fenrirealm",
        exists: true,
        path: "C:\\Profiles\\fenrir",
      }),
      makeProfile({
        source: "royalroad",
        exists: true,
        path: "C:\\Profiles\\royalroad",
      }),
    ];
    const resetBodies: unknown[] = [];
    server.use(
      http.get(PROFILES_URL, () => HttpResponse.json(profilesPayload(profiles))),
      http.post(`${PROFILES_URL}/royalroad/reset`, async ({ request }) => {
        resetBodies.push(await request.json());
        profiles = profiles.map((profile) =>
          profile.source === "royalroad"
            ? { ...profile, exists: false }
            : profile,
        );
        return HttpResponse.json({
          source: "royalroad",
          path: "C:\\Profiles\\royalroad",
          exists: false,
          removed: true,
        });
      }),
    );

    renderApp({ route: "/settings" });
    await screen.findByRole("heading", { level: 3, name: "Royal Road" });

    await user.click(
      within(rowFor("Royal Road")).getByRole("button", { name: "Reset profile" }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: "Reset the Royal Road browser profile?",
    });
    expect(within(dialog).getByText("C:\\Profiles\\royalroad")).toBeInTheDocument();
    expect(
      within(dialog).getByText(/Only the Royal Road profile is deleted/),
    ).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(
      screen.queryByRole("dialog", {
        name: "Reset the Royal Road browser profile?",
      }),
    ).not.toBeInTheDocument();
    expect(resetBodies).toHaveLength(0);

    await user.click(
      within(rowFor("Royal Road")).getByRole("button", { name: "Reset profile" }),
    );
    const confirm = await screen.findByRole("dialog", {
      name: "Reset the Royal Road browser profile?",
    });
    await user.click(
      within(confirm).getByRole("button", { name: "Reset profile" }),
    );

    expect(
      await screen.findByText("Royal Road browser profile removed."),
    ).toBeInTheDocument();
    await waitFor(() => expect(resetBodies).toEqual([{ confirm: true }]));
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", {
          name: "Reset the Royal Road browser profile?",
        }),
      ).not.toBeInTheDocument(),
    );
    await waitFor(() =>
      expect(
        within(rowFor("Royal Road")).getByText("Not created yet"),
      ).toBeInTheDocument(),
    );
    expect(within(rowFor("Fenrir Realm")).getByText("Profile saved")).toBeInTheDocument();
  });

  it("keeps the reset dialog open and shows an API error", async () => {
    const user = userEvent.setup();
    server.use(
      http.get(PROFILES_URL, () =>
        HttpResponse.json(
          profilesPayload([
            makeProfile({
              source: "royalroad",
              exists: true,
              path: "C:\\Profiles\\royalroad",
            }),
          ]),
        ),
      ),
      http.post(`${PROFILES_URL}/royalroad/reset`, () =>
        HttpResponse.json(
          {
            code: "conflict",
            message:
              "Close the royalroad browser before resetting its profile.",
            retryable: false,
          },
          { status: 409 },
        ),
      ),
    );

    renderApp({ route: "/settings" });
    await screen.findByRole("heading", { level: 3, name: "Royal Road" });
    await user.click(
      within(rowFor("Royal Road")).getByRole("button", { name: "Reset profile" }),
    );
    const dialog = await screen.findByRole("dialog", {
      name: "Reset the Royal Road browser profile?",
    });
    await user.click(
      within(dialog).getByRole("button", { name: "Reset profile" }),
    );

    expect(
      await within(dialog).findByText(
        "Close the royalroad browser before resetting its profile.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("dialog", {
        name: "Reset the Royal Road browser profile?",
      }),
    ).toBeInTheDocument();
  });

  it("shows a profile load error with Retry", async () => {
    const user = userEvent.setup();
    let fail = true;
    server.use(
      http.get(PROFILES_URL, () =>
        fail
          ? HttpResponse.json(
              {
                code: "internal_error",
                message: "profiles unavailable",
                retryable: true,
              },
              { status: 500 },
            )
          : HttpResponse.json(makeProfiles()),
      ),
    );

    renderApp({ route: "/settings" });
    expect(await screen.findByText("profiles unavailable")).toBeInTheDocument();

    fail = false;
    const panel = screen
      .getByRole("heading", { level: 2, name: "Source verification profiles" })
      .closest("section");
    if (!panel) {
      throw new Error("profiles panel not found");
    }
    await user.click(within(panel).getByRole("button", { name: "Retry" }));
    expect(
      await screen.findByRole("heading", { level: 3, name: "Royal Road" }),
    ).toBeInTheDocument();
  });
});
