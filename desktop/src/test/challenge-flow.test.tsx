import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import { ChallengeRequiredDialog } from "../components/ChallengeRequiredDialog";
import type { JobErrorInfo } from "../lib/job-error";
import {
  SERVICE_ENDPOINT,
  TEST_PATHS,
  makeChapter,
  makeChapterPage,
  makeJob,
  makeJobDetail,
  makeNovel,
  makeProfile,
} from "./fixtures";
import { server } from "./msw";
import { renderApp, renderWithProviders } from "./render-app";

const FULL_CAPABILITIES = {
  has_index: true,
  has_stable_ids: true,
  supports_diff_update: true,
  supports_build_only: true,
  supports_list_only: true,
  update_note: null,
};

function challengeError(source = "royalroad"): JobErrorInfo {
  return {
    code: "challenge_required",
    message: "The source requires browser verification.",
    retryable: true,
    diagnostics: {
      jobId: "job-challenge",
      source,
      url: "https://www.royalroad.com/fiction/204902/argent-wings/chapter/1/prologue",
      code: "challenge_required",
      logPath: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\service.log",
    },
    chapterId: "ch-1",
    chapterOrdinal: 1,
    chapterTitle: "Prologue",
  };
}

function serveRoyalRoadChallenge() {
  const novel = makeNovel({
    id: "rr-saga",
    source: "royalroad",
    source_url: "https://www.royalroad.com/fiction/204902/argent-wings",
    title: "Royal Road Saga",
    chapter_count: 1,
    counts: { complete: 1 },
    status: "updates_available",
    capabilities: FULL_CAPABILITIES,
  });
  const chapters = [makeChapter({ id: 1, ordinal: 1, title: "Prologue" })];
  server.use(
    http.get(`${SERVICE_ENDPOINT}/api/novels/rr-saga`, () =>
      HttpResponse.json(novel),
    ),
    http.get(`${SERVICE_ENDPOINT}/api/novels/rr-saga/chapters`, () =>
      HttpResponse.json(
        makeChapterPage(chapters, {
          total: chapters.length,
          limit: 500,
          offset: 0,
          counts: novel.counts,
        }),
      ),
    ),
    http.get(`${SERVICE_ENDPOINT}/api/system/paths`, () =>
      HttpResponse.json(TEST_PATHS),
    ),
  );
  const challengeJob = makeJob({
    id: "job-challenge",
    type: "update",
    status: "failed",
    novel_id: novel.id,
    message: "Browser verification required.",
    error: {
      code: "challenge_required",
      message: "The source requires browser verification.",
      retryable: true,
      details: {
        chapter_id: "ch-1",
        ordinal: 1,
        title: "Prologue",
        diagnostics: {
          job_id: "job-challenge",
          source: "royalroad",
          url: "https://www.royalroad.com/fiction/204902/argent-wings/chapter/1/prologue",
          code: "challenge_required",
          log_path:
            "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\service.log",
        },
      },
    },
  });
  const resumedJob = makeJob({
    id: "job-after-verify",
    type: "update",
    status: "running",
    novel_id: novel.id,
    started_at: new Date().toISOString(),
  });
  server.use(
    http.get(`${SERVICE_ENDPOINT}/api/jobs/${challengeJob.id}`, () =>
      HttpResponse.json(makeJobDetail(challengeJob, [])),
    ),
    http.get(`${SERVICE_ENDPOINT}/api/jobs/${resumedJob.id}`, () =>
      HttpResponse.json(makeJobDetail(resumedJob, [])),
    ),
  );
  return { novel, challengeJob, resumedJob };
}

async function openChallengeDialog(): Promise<HTMLElement> {
  const user = userEvent.setup();
  renderApp({ route: "/novels/rr-saga" });
  await screen.findByRole("heading", { level: 2, name: "Royal Road Saga" });
  await user.click(screen.getByRole("button", { name: "Update" }));
  const confirm = await screen.findByRole("dialog", {
    name: "Update Royal Road Saga?",
  });
  await user.click(
    within(confirm).getByRole("button", { name: "Start update" }),
  );
  return screen.findByRole("dialog", {
    name: "Browser verification required",
  });
}

describe("guided browser challenge flow", () => {
  it("opens the visible browser, waits for the user, then closes it and retries", async () => {
    const user = userEvent.setup();
    const { novel, challengeJob, resumedJob } = serveRoyalRoadChallenge();
    const calls: string[] = [];
    server.use(
      http.post(`${SERVICE_ENDPOINT}/api/novels/rr-saga/update`, () => {
        calls.push("update");
        return HttpResponse.json(
          makeJob({
            id: challengeJob.id,
            type: "update",
            status: "queued",
            novel_id: novel.id,
          }),
          { status: 202 },
        );
      }),
      http.post(`${SERVICE_ENDPOINT}/api/profiles/royalroad/open`, () => {
        calls.push("open");
        return HttpResponse.json(
          makeProfile({
            source: "royalroad",
            exists: true,
            browser_open: true,
            browser_state: "open",
            opened_at: "2027-02-24T12:00:00Z",
            browser_url:
              "https://www.royalroad.com/fiction/204902/argent-wings",
          }),
        );
      }),
      http.post(`${SERVICE_ENDPOINT}/api/profiles/royalroad/close`, () => {
        calls.push("close");
        return HttpResponse.json(
          makeProfile({ source: "royalroad", exists: true }),
        );
      }),
      http.post(
        `${SERVICE_ENDPOINT}/api/jobs/${challengeJob.id}/retry`,
        () => {
          calls.push("retry");
          return HttpResponse.json(
            makeJob({
              id: resumedJob.id,
              type: "update",
              status: "queued",
              novel_id: novel.id,
            }),
            { status: 202 },
          );
        },
      ),
    );

    const dialog = await openChallengeDialog();

    expect(
      within(dialog).getByText(/never solves CAPTCHAs automatically/),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText(/Open the visible Royal Road browser/),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: "Open browser" }),
    ).toBeEnabled();
    expect(
      within(dialog).getByRole("button", { name: "Retry when verified" }),
    ).toBeEnabled();

    await user.click(
      within(dialog).getByRole("button", { name: "Open browser" }),
    );

    expect(
      await within(dialog).findByText(
        "Browser open — complete the verification in the browser window.",
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/Time remaining: 5:00/)).toBeInTheDocument();
    const done = within(dialog).getByRole("button", {
      name: "I'm done, retry",
    });
    expect(done).toBeEnabled();

    await user.click(done);

    expect(await screen.findByText("Retry queued.")).toBeInTheDocument();
    await waitFor(() =>
      expect(calls).toEqual(["update", "open", "close", "retry"]),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: "Browser verification required" }),
      ).not.toBeInTheDocument(),
    );
  });

  it("closes the browser and the dialog when the user cancels while waiting", async () => {
    const user = userEvent.setup();
    const { novel, challengeJob } = serveRoyalRoadChallenge();
    const calls: string[] = [];
    server.use(
      http.post(`${SERVICE_ENDPOINT}/api/novels/rr-saga/update`, () =>
        HttpResponse.json(
          makeJob({
            id: challengeJob.id,
            type: "update",
            status: "queued",
            novel_id: novel.id,
          }),
          { status: 202 },
        ),
      ),
      http.post(`${SERVICE_ENDPOINT}/api/profiles/royalroad/open`, () => {
        calls.push("open");
        return HttpResponse.json(
          makeProfile({
            source: "royalroad",
            exists: true,
            browser_open: true,
            browser_state: "open",
            opened_at: "2027-02-24T12:00:00Z",
            browser_url:
              "https://www.royalroad.com/fiction/204902/argent-wings",
          }),
        );
      }),
      http.post(`${SERVICE_ENDPOINT}/api/profiles/royalroad/close`, () => {
        calls.push("close");
        return HttpResponse.json(
          makeProfile({ source: "royalroad", exists: true }),
        );
      }),
      http.post(`${SERVICE_ENDPOINT}/api/jobs/${challengeJob.id}/retry`, () => {
        calls.push("retry");
        return HttpResponse.json(
          makeJob({ id: "unexpected", status: "queued" }),
          { status: 202 },
        );
      }),
    );

    const dialog = await openChallengeDialog();
    await user.click(
      within(dialog).getByRole("button", { name: "Open browser" }),
    );
    await within(dialog).findByText(
      "Browser open — complete the verification in the browser window.",
    );

    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(calls).toEqual(["open", "close"]));
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: "Browser verification required" }),
      ).not.toBeInTheDocument(),
    );
  });

  it("shows a browser launch failure and lets the user try again", async () => {
    const user = userEvent.setup();
    const { novel, challengeJob } = serveRoyalRoadChallenge();
    server.use(
      http.post(`${SERVICE_ENDPOINT}/api/novels/rr-saga/update`, () =>
        HttpResponse.json(
          makeJob({
            id: challengeJob.id,
            type: "update",
            status: "queued",
            novel_id: novel.id,
          }),
          { status: 202 },
        ),
      ),
      http.post(`${SERVICE_ENDPOINT}/api/profiles/royalroad/open`, () =>
        HttpResponse.json(
          {
            code: "browser_error",
            message:
              "could not open the royalroad browser: playwright browser missing.",
            retryable: true,
          },
          { status: 503 },
        ),
      ),
    );

    const dialog = await openChallengeDialog();
    await user.click(
      within(dialog).getByRole("button", { name: "Open browser" }),
    );

    expect(
      await within(dialog).findByText(/playwright browser missing/),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: "Open browser" }),
    ).toBeEnabled();
  });

  it("closes the browser and shows a timeout notice when the user does not finish", async () => {
    const user = userEvent.setup();
    const calls: string[] = [];
    server.use(
      http.post(`${SERVICE_ENDPOINT}/api/profiles/royalroad/open`, () => {
        calls.push("open");
        return HttpResponse.json(
          makeProfile({
            source: "royalroad",
            exists: true,
            browser_open: true,
            browser_state: "open",
            opened_at: "2027-02-24T12:00:00Z",
            browser_url:
              "https://www.royalroad.com/fiction/204902/argent-wings",
          }),
        );
      }),
      http.post(`${SERVICE_ENDPOINT}/api/profiles/royalroad/close`, () => {
        calls.push("close");
        return HttpResponse.json(
          makeProfile({ source: "royalroad", exists: true }),
        );
      }),
    );

    renderWithProviders(
      <ChallengeRequiredDialog
        challenge={{ jobId: "job-challenge", error: challengeError() }}
        novelTitle="Royal Road Saga"
        busy={false}
        actionError={null}
        onClose={() => undefined}
        onRetry={async () => true}
        timeoutSeconds={1}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Open browser" }));
    expect(
      await screen.findByText(
        "Browser open — complete the verification in the browser window.",
      ),
    ).toBeInTheDocument();

    expect(
      await screen.findByText(
        "The browser was closed after the verification timed out.",
        {},
        { timeout: 4000 },
      ),
    ).toBeInTheDocument();
    expect(calls).toEqual(["open", "close"]);
    expect(screen.getByRole("button", { name: "Open browser" })).toBeEnabled();
  });

  it("falls back to manual retry when the source has no browser profile", async () => {
    const user = userEvent.setup();
    let retried = 0;
    renderWithProviders(
      <ChallengeRequiredDialog
        challenge={{ jobId: "job-novelight", error: challengeError("novelight") }}
        novelTitle="Novelight Saga"
        busy={false}
        actionError={null}
        onClose={() => undefined}
        onRetry={async () => {
          retried += 1;
          return true;
        }}
      />,
    );

    expect(
      screen.queryByRole("button", { name: "Open browser" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText(/Complete the verification in your browser, then retry/),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "Retry when verified" }),
    );
    expect(retried).toBe(1);
  });
});
