import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";

import type { Job, JobEvent, ServiceEvent } from "../api/types";
import {
  SERVICE_ENDPOINT,
  makeJob,
  makeJobDetail,
  makeJobEvent,
  makeJobPage,
  makeLibrary,
  makeNovel,
} from "./fixtures";
import { server } from "./msw";
import { renderApp } from "./render-app";

const encoder = new TextEncoder();

function sseFrame(event: ServiceEvent): string {
  return `id: ${event.id}\nevent: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`;
}

function serveEventStream({
  fail = false,
}: {
  fail?: boolean;
} = {}) {
  const controllers: ReadableStreamDefaultController<Uint8Array>[] = [];
  const pollBatches: ServiceEvent[][] = [];
  let connections = 0;
  let pollCalls = 0;
  const pollAfterIds: number[] = [];

  server.use(
    http.get(`${SERVICE_ENDPOINT}/api/events`, ({ request }) => {
      const url = new URL(request.url);
      if (url.searchParams.has("poll")) {
        pollCalls += 1;
        const afterId = Number(url.searchParams.get("after_id") ?? 0);
        pollAfterIds.push(afterId);
        const events = pollBatches.shift() ?? [];
        const lastId = events.at(-1)?.id ?? afterId;
        return HttpResponse.json({ events, last_id: lastId });
      }

      connections += 1;
      if (fail) {
        return HttpResponse.error();
      }
      const stream = new ReadableStream<Uint8Array>({
        start(controller) {
          controllers.push(controller);
          // Mimic the service's initial `: ping` so the response headers are
          // flushed even before the first real event is emitted.
          controller.enqueue(encoder.encode(": connected\n\n"));
        },
      });
      return new Response(stream, {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    }),
  );

  return {
    connections: () => connections,
    pollCalls: () => pollCalls,
    pollAfterIds: () => pollAfterIds,
    queuePoll(events: ServiceEvent[]) {
      pollBatches.push(events);
    },
    push(...events: ServiceEvent[]) {
      const chunk = encoder.encode(events.map(sseFrame).join(""));
      for (const controller of controllers) {
        try {
          controller.enqueue(chunk);
        } catch {
          // The stream may have been aborted after the test finished.
        }
      }
    },
  };
}

function createEmit(jobId: string, novelId = "novel-1") {
  let id = 0;
  return {
    engine(
      event: string,
      sequence: number,
      data: Record<string, unknown>,
      timestamp = new Date().toISOString(),
    ): ServiceEvent {
      return {
        id: ++id,
        ts: timestamp,
        type: "job_event",
        novel_id: novelId,
        job_id: jobId,
        data: { event, sequence, data, timestamp },
      };
    },
    service(type: string, data: Record<string, unknown>): ServiceEvent {
      const timestamp = new Date().toISOString();
      return {
        id: ++id,
        ts: timestamp,
        type,
        novel_id: novelId,
        job_id: jobId,
        data,
      };
    },
  };
}

function serveActivity(jobs: Job[]) {
  server.use(
    http.get(`${SERVICE_ENDPOINT}/api/jobs`, () =>
      HttpResponse.json(makeJobPage(jobs)),
    ),
    http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
      HttpResponse.json(
        makeLibrary([makeNovel({ id: "novel-1", title: "Fixture Novel" })]),
      ),
    ),
  );
}

function jobCard(sectionName: string, cardName: string) {
  return within(screen.getByRole("region", { name: sectionName })).getByRole(
    "article",
    { name: cardName },
  );
}

function metricValue(card: HTMLElement, label: string): string {
  const labelNode = within(card).getByText(label);
  return labelNode.nextElementSibling?.textContent ?? "";
}

describe("activity screen", () => {
  it("streams a fake 100-chapter job smoothly and cancels at a chapter boundary", async () => {
    const startedAt = new Date(Date.now() - 10_000).toISOString();
    let currentJob = makeJob({
      id: "job-100",
      type: "download",
      status: "running",
      novel_id: "novel-1",
      total: 100,
      completed: 0,
      progress: 0,
      started_at: startedAt,
    });
    let cancelCalls = 0;

    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/jobs`, () =>
        HttpResponse.json(makeJobPage([currentJob])),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
        HttpResponse.json(
          makeLibrary([makeNovel({ id: "novel-1", title: "Fixture Novel" })]),
        ),
      ),
      http.post(`${SERVICE_ENDPOINT}/api/jobs/job-100/cancel`, () => {
        cancelCalls += 1;
        currentJob = {
          ...currentJob,
          cancel_requested: true,
        };
        return HttpResponse.json(currentJob, { status: 202 });
      }),
    );
    const stream = serveEventStream();
    const user = userEvent.setup();
    renderApp({
      route: "/activity",
      withEventStream: true,
      streamOptions: { retryBaseMs: 2, retryMaxMs: 5, fallbackAfter: 5 },
    });

    await screen.findByText("Live updates");
    await waitFor(() => expect(stream.connections()).toBeGreaterThan(0));

    const card = await waitFor(() =>
      jobCard("Active", "Download for Fixture Novel"),
    );
    expect(within(card).getByRole("link", { name: "Fixture Novel" })).toHaveAttribute(
      "href",
      "/novels/novel-1",
    );
    const progress = within(card).getByRole("progressbar", {
      name: "Download progress for Fixture Novel",
    });
    expect(progress).toHaveAttribute("aria-valuenow", "0");
    expect(within(card).getByText("Preparing download…")).toBeInTheDocument();
    expect(within(card).getByText("0 / 100")).toBeInTheDocument();

    const emit = createEmit("job-100");
    let sequence = 0;
    let saved = 0;
    let cached = 0;
    const failed = 0;
    let pending: ServiceEvent[] = [];
    const flush = () => {
      if (pending.length > 0) {
        stream.push(...pending);
        pending = [];
      }
    };
    const chapterData = (ordinal: number) => ({
      chapter_id: `c${ordinal}`,
      ordinal,
      title: `Chapter ${ordinal}`,
    });
    const pushChapters = (from: number, to: number) => {
      for (let ordinal = from; ordinal <= to; ordinal += 1) {
        if (ordinal === 20) {
          cached += 1;
          pending.push(
            emit.engine("chapter_skipped", ++sequence, {
              ...chapterData(ordinal),
              path: `chapters/${ordinal}.xhtml`,
              reason: "cached",
            }),
          );
        } else {
          pending.push(
            emit.engine("chapter_started", ++sequence, chapterData(ordinal)),
            emit.engine("chapter_saved", ++sequence, {
              ...chapterData(ordinal),
              path: `chapters/${ordinal}.xhtml`,
            }),
          );
          saved += 1;
        }
        pending.push(
          emit.engine("job_progress", ++sequence, {
            completed: ordinal,
            total: 100,
            saved,
            cached,
            failed,
          }),
        );
      }
      flush();
    };

    stream.push(
      emit.engine("job_started", ++sequence, { mode: "download_selection" }),
      emit.engine("index_resolved", ++sequence, { total: 100, selected: 100 }),
    );
    await within(card).findByText("Resolved 100 chapters in the index");

    pushChapters(1, 10);
    await waitFor(() =>
      expect(progress).toHaveAttribute("aria-valuenow", "10"),
    );
    expect(within(card).getByText("Saved chapter 10: Chapter 10")).toBeInTheDocument();
    expect(within(card).getByText("10 / 100")).toBeInTheDocument();
    expect(within(card).getByText("10 saved · 0 cached · 0 failed")).toBeInTheDocument();
    expect(metricValue(card, "Elapsed")).toMatch(/^\d+s$/);
    expect(metricValue(card, "ETA")).toMatch(/^~\d/);

    pending.push(
      emit.engine("chapter_started", ++sequence, chapterData(11)),
    );
    flush();
    await within(card).findByText("Downloading chapter 11: Chapter 11");
    expect(progress).toHaveAttribute("aria-valuenow", "10");

    saved += 1;
    stream.push(
      emit.engine("chapter_saved", ++sequence, {
        ...chapterData(11),
        path: "chapters/11.xhtml",
      }),
      emit.engine("job_progress", ++sequence, {
        completed: 11,
        total: 100,
        saved,
        cached,
        failed,
      }),
    );
    await waitFor(() =>
      expect(progress).toHaveAttribute("aria-valuenow", "11"),
    );

    pushChapters(12, 26);
    await waitFor(() =>
      expect(progress).toHaveAttribute("aria-valuenow", "26"),
    );
    expect(within(card).getByText("Saved chapter 26: Chapter 26")).toBeInTheDocument();
    expect(within(card).getByText("26 / 100")).toBeInTheDocument();
    expect(within(card).getByText("25 saved · 1 cached · 0 failed")).toBeInTheDocument();
    expect(metricValue(card, "ETA")).toMatch(/^~\d/);

    await user.click(
      within(card).getByRole("button", {
        name: "Cancel Download for Fixture Novel",
      }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Cancel job?" });
    expect(
      within(dialog).getByText(/Completed chapters already saved are kept/),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Completed chapters stay saved.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Keep running" })).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Cancel job" }));
    await waitFor(() => expect(cancelCalls).toBe(1));
    expect(
      await screen.findByText(
        /Cancellation requested for Fixture Novel\. The job will stop at the next chapter boundary/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const cancellingButton = await within(card).findByRole("button", {
      name: /Cancelling/,
    });
    expect(cancellingButton).toBeDisabled();
    expect(within(card).getByText("Cancelling", { selector: ".badge" })).toBeInTheDocument();
    expect(
      within(card).getByText("Cancelling after chapter 26: Chapter 26"),
    ).toBeInTheDocument();
    expect(metricValue(card, "ETA")).toBe("Stopping after current chapter");

    currentJob = makeJob({
      ...currentJob,
      status: "cancelled",
      cancel_requested: false,
      finished_at: new Date().toISOString(),
      completed: 26,
      progress: 26,
      total: 100,
      result: { status: "cancelled", saved: 25, cached: 1, failed: 0 },
    });
    stream.push(
      emit.engine("job_cancelled", ++sequence, {
        mode: "download_selection",
        status: "cancelled",
        saved: 25,
        cached: 1,
        failed: 0,
        epub_path: null,
        retained_epub: null,
        reason: null,
      }),
      emit.service("job_finished", {
        type: "download",
        status: "cancelled",
        message: null,
      }),
    );

    const recentCard = await waitFor(() =>
      jobCard("Recent", "Download for Fixture Novel"),
    );
    expect(within(recentCard).getByText("Cancelled", { selector: ".badge" })).toBeInTheDocument();
    expect(
      within(recentCard).getByText(
        "Cancelled; completed chapters already saved were kept.",
      ),
    ).toBeInTheDocument();
    expect(
      within(recentCard).getByText("25 saved · 1 cached · 0 failed"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Active" }),
    ).toHaveTextContent("No jobs are running right now.");
  });

  it("orders queued jobs, shows running metrics, and summarizes recent outcomes", async () => {
    const startedAt = new Date(Date.now() - 20_000).toISOString();
    const running = makeJob({
      id: "run-1",
      type: "rebuild",
      status: "running",
      novel_id: "novel-1",
      total: 50,
      completed: 12,
      progress: 24,
      started_at: startedAt,
    });
    const queuedLow = makeJob({
      id: "q-b",
      type: "update",
      status: "queued",
      priority: 5,
      created_at: "2026-12-16T11:00:00Z",
    });
    const queuedHighLate = makeJob({
      id: "q-a",
      type: "check",
      status: "queued",
      priority: 0,
      created_at: "2026-12-16T12:05:00Z",
    });
    const queuedHighEarly = makeJob({
      id: "q-c",
      type: "download",
      status: "queued",
      priority: 0,
      created_at: "2026-12-16T11:30:00Z",
    });
    const done = makeJob({
      id: "done-1",
      type: "download",
      status: "succeeded",
      total: 5,
      completed: 5,
      progress: 100,
      started_at: "2026-12-16T12:08:55Z",
      finished_at: "2026-12-16T12:10:00Z",
      created_at: "2026-12-16T12:08:50Z",
      result: { status: "complete", saved: 4, cached: 1, failed: 0 },
    });
    const failedJob = makeJob({
      id: "fail-1",
      type: "metadata",
      status: "failed",
      created_at: "2026-12-16T12:08:00Z",
      started_at: "2026-12-16T12:08:10Z",
      finished_at: "2026-12-16T12:09:00Z",
      error: { code: "network_error", message: "connection reset" },
    });
    const cancelled = makeJob({
      id: "cancel-1",
      type: "check",
      status: "cancelled",
      message: "cancelled before it started",
      created_at: "2026-12-16T12:07:00Z",
      finished_at: "2026-12-16T12:08:30Z",
    });
    serveActivity([
      running,
      queuedLow,
      queuedHighLate,
      queuedHighEarly,
      done,
      failedJob,
      cancelled,
    ]);

    renderApp({ route: "/activity" });

    const activeSection = await screen.findByRole("region", { name: "Active" });
    expect(within(activeSection).getByText("Rebuild EPUB")).toBeInTheDocument();
    const activeCard = within(activeSection).getByRole("article", {
      name: "Rebuild EPUB for Fixture Novel",
    });
    expect(within(activeCard).getByText("Building EPUB from saved chapters…")).toBeInTheDocument();
    expect(within(activeCard).getByText("Running", { selector: ".badge" })).toBeInTheDocument();
    expect(
      within(activeCard).getByRole("progressbar", {
        name: "Rebuild EPUB progress for Fixture Novel",
      }),
    ).toHaveAttribute("aria-valuenow", "24");
    expect(within(activeCard).getByText("12 / 50")).toBeInTheDocument();
    expect(metricValue(activeCard, "Elapsed")).toMatch(/^\d+s$/);
    expect(metricValue(activeCard, "ETA")).toMatch(/^~\d/);

    const queuedSection = screen.getByRole("region", { name: "Queued" });
    const queuedItems = within(queuedSection).getAllByRole("listitem");
    expect(queuedItems.map((item) => item.getAttribute("data-job-id"))).toEqual([
      "q-c",
      "q-a",
      "q-b",
    ]);
    expect(within(queuedSection).getByText("Queue #1")).toBeInTheDocument();
    expect(within(queuedSection).getByText("Queue #2")).toBeInTheDocument();
    expect(within(queuedSection).getByText("Queue #3")).toBeInTheDocument();
    const queuedCard = within(queuedSection).getByRole("article", {
      name: "Download for Fixture Novel",
    });
    expect(within(queuedCard).getByText("Waiting to start.")).toBeInTheDocument();
    expect(metricValue(queuedCard, "ETA")).toBe("Waiting");
    expect(
      within(queuedCard).getByRole("button", {
        name: "Cancel Download for Fixture Novel",
      }),
    ).toBeInTheDocument();

    const recentSection = screen.getByRole("region", { name: "Recent" });
    const recentItems = within(recentSection).getAllByRole("listitem");
    expect(recentItems.map((item) => item.getAttribute("data-job-id"))).toEqual([
      "done-1",
      "fail-1",
      "cancel-1",
    ]);
    const doneCard = within(recentSection).getByRole("article", {
      name: "Download for Fixture Novel",
    });
    expect(within(doneCard).getByText("Completed", { selector: ".badge" })).toBeInTheDocument();
    expect(within(doneCard).getByText("4 saved, 1 cached, 0 failed.")).toBeInTheDocument();
    expect(within(doneCard).getByText("4 saved · 1 cached · 0 failed")).toBeInTheDocument();
    expect(
      within(doneCard).getByRole("progressbar", {
        name: "Download progress for Fixture Novel",
      }),
    ).toHaveAttribute("aria-valuenow", "100");
    expect(within(doneCard).getByText("5 / 5")).toBeInTheDocument();
    expect(metricValue(doneCard, "Elapsed")).toBe("1m 05s");
    expect(metricValue(doneCard, "ETA")).toBe("—");

    const failedCard = within(recentSection).getByRole("article", {
      name: "Metadata refresh for Fixture Novel",
    });
    expect(within(failedCard).getByText("Failed", { selector: ".badge" })).toBeInTheDocument();
    expect(within(failedCard).getByText("connection reset")).toBeInTheDocument();
    expect(within(failedCard).queryByText("Outcome")).not.toBeInTheDocument();

    const cancelledCard = within(recentSection).getByRole("article", {
      name: "Update check for Fixture Novel",
    });
    expect(within(cancelledCard).getByText("Cancelled", { selector: ".badge" })).toBeInTheDocument();
    expect(within(cancelledCard).getByText("Cancelled before it started.")).toBeInTheDocument();
    expect(
      within(cancelledCard).queryByRole("button", { name: /Cancel/ }),
    ).not.toBeInTheDocument();
  });

  it("merges persisted history with live chapter events without refetch loops", async () => {
    const job = makeJob({
      id: "job-log",
      type: "download",
      status: "running",
      total: 2,
      completed: 1,
      progress: 50,
      started_at: new Date(Date.now() - 5_000).toISOString(),
    });
    const history: JobEvent[] = [
      makeJobEvent({
        id: 10,
        ts: "2026-12-16T12:00:01Z",
        message: "job_started",
        data: { sequence: 1, mode: "download_selection" },
      }),
      makeJobEvent({
        id: 11,
        ts: "2026-12-16T12:00:02Z",
        message: "index_resolved",
        data: { sequence: 2, total: 2, selected: 2 },
      }),
      makeJobEvent({
        id: 12,
        ts: "2026-12-16T12:00:03Z",
        message: "chapter_started",
        data: { sequence: 3, chapter_id: "c1", ordinal: 1, title: "One" },
      }),
      makeJobEvent({
        id: 13,
        ts: "2026-12-16T12:00:04Z",
        message: "chapter_saved",
        data: {
          sequence: 4,
          chapter_id: "c1",
          ordinal: 1,
          title: "One",
          path: "chapters/1.xhtml",
        },
      }),
      makeJobEvent({
        id: 14,
        ts: "2026-12-16T12:00:05Z",
        message: "job_progress",
        data: {
          sequence: 5,
          completed: 1,
          total: 2,
          saved: 1,
          cached: 0,
          failed: 0,
        },
      }),
      makeJobEvent({
        id: 15,
        ts: "2026-12-16T12:00:06Z",
        message: "chapter_started",
        data: { sequence: 6, chapter_id: "c2", ordinal: 2, title: "Two" },
      }),
    ];
    const historyRequests: URL[] = [];
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/jobs`, () =>
        HttpResponse.json(makeJobPage([job])),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
        HttpResponse.json(
          makeLibrary([makeNovel({ id: "novel-1", title: "Fixture Novel" })]),
        ),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/jobs/job-log`, ({ request }) => {
        historyRequests.push(new URL(request.url));
        return HttpResponse.json(makeJobDetail(job, history));
      }),
    );
    const stream = serveEventStream();
    const user = userEvent.setup();
    renderApp({
      route: "/activity",
      withEventStream: true,
      streamOptions: { retryBaseMs: 2, retryMaxMs: 5, fallbackAfter: 5 },
    });
    await screen.findByText("Live updates");
    await waitFor(() => expect(stream.connections()).toBeGreaterThan(0));

    const card = await waitFor(() =>
      jobCard("Active", "Download for Fixture Novel"),
    );
    const emit = createEmit("job-log");
    stream.push(
      emit.engine("job_progress", 5, {
        completed: 1,
        total: 2,
        saved: 1,
        cached: 0,
        failed: 0,
      }),
      emit.engine("chapter_started", 6, {
        chapter_id: "c2",
        ordinal: 2,
        title: "Two",
      }),
    );
    await within(card).findByText("Downloading chapter 2: Two");

    const toggle = within(card).getByRole("button", { name: "Show log" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    await waitFor(() => expect(toggle).toHaveAttribute("aria-expanded", "true"));

    const log = await screen.findByRole("region", { name: "Chapter log" });
    await waitFor(() =>
      expect(within(log).getByText("6 events")).toBeInTheDocument(),
    );
    expect(historyRequests).toHaveLength(1);
    expect(historyRequests[0].searchParams.get("after_id")).toBe("0");
    expect(historyRequests[0].searchParams.get("limit")).toBe("500");
    const items = within(log).getAllByRole("listitem");
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringContaining("Job started"),
      expect.stringContaining("Resolved 2 chapters (2 selected)"),
      expect.stringContaining("Downloading chapter 1: One"),
      expect.stringContaining("Saved chapter 1: One"),
      expect.stringContaining("Progress: 1 of 2 chapters"),
      expect.stringContaining("Downloading chapter 2: Two"),
    ]);
    expect(
      within(log).getAllByText("Downloading chapter 2: Two"),
    ).toHaveLength(1);

    stream.push(
      emit.engine("chapter_saved", 7, {
        chapter_id: "c2",
        ordinal: 2,
        title: "Two",
        path: "chapters/2.xhtml",
      }),
      emit.engine("job_progress", 8, {
        completed: 2,
        total: 2,
        saved: 2,
        cached: 0,
        failed: 0,
      }),
    );
    await waitFor(() =>
      expect(within(log).getByText("8 events")).toBeInTheDocument(),
    );
    expect(within(log).getByText("Saved chapter 2: Two")).toBeInTheDocument();
    expect(within(log).getByText("Progress: 2 of 2 chapters")).toBeInTheDocument();
    expect(
      within(log).getAllByText("Progress: 2 of 2 chapters"),
    ).toHaveLength(1);
    expect(historyRequests).toHaveLength(1);
    expect(
      within(card).getByText("Saved chapter 2: Two", {
        selector: ".activity-job-step",
      }),
    ).toBeInTheDocument();
    expect(within(card).getByText("Finishing…")).toBeInTheDocument();

    const hide = within(card).getByRole("button", { name: "Hide log" });
    expect(hide).toHaveAttribute("aria-expanded", "true");
    await user.click(hide);
    await waitFor(() =>
      expect(
        screen.queryByRole("region", { name: "Chapter log" }),
      ).not.toBeInTheDocument(),
    );
    expect(hide).toHaveAttribute("aria-expanded", "false");
  });

  it("falls back to polling and applies polled job progress", async () => {
    const job = makeJob({
      id: "job-poll",
      type: "download",
      status: "running",
      total: 10,
      completed: 0,
      progress: 0,
      started_at: new Date(Date.now() - 8_000).toISOString(),
    });
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/jobs`, () =>
        HttpResponse.json(makeJobPage([job])),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
        HttpResponse.json(
          makeLibrary([makeNovel({ id: "novel-1", title: "Fixture Novel" })]),
        ),
      ),
    );
    const stream = serveEventStream({ fail: true });
    const emit = createEmit("job-poll");
    stream.queuePoll([
      emit.engine("job_progress", 2, {
        completed: 4,
        total: 10,
        saved: 4,
        cached: 0,
        failed: 0,
      }),
    ]);

    renderApp({
      route: "/activity",
      withEventStream: true,
      streamOptions: {
        fallbackAfter: 1,
        retryBaseMs: 1,
        retryMaxMs: 2,
        pollIntervalMs: 20,
      },
    });

    expect(await screen.findByText("Polling fallback")).toBeInTheDocument();
    const card = await waitFor(() =>
      within(screen.getByRole("region", { name: "Active" })).getByRole(
        "article",
        { name: "Download for Fixture Novel" },
      ),
    );
    const progress = within(card).getByRole("progressbar", {
      name: "Download progress for Fixture Novel",
    });
    await waitFor(() =>
      expect(progress).toHaveAttribute("aria-valuenow", "40"),
    );
    expect(within(card).getByText("4 / 10")).toBeInTheDocument();
    expect(within(card).getByText("4 saved · 0 cached · 0 failed")).toBeInTheDocument();
    await waitFor(() => expect(stream.pollCalls()).toBeGreaterThanOrEqual(1));
    expect(stream.pollAfterIds()[0]).toBe(0);
  });

  it("cancels a queued job before it starts and keeps the notice", async () => {
    let currentJob = makeJob({
      id: "job-q",
      type: "download",
      status: "queued",
      novel_id: "novel-1",
      created_at: new Date().toISOString(),
    });
    let cancelCalls = 0;
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/jobs`, () =>
        HttpResponse.json(makeJobPage([currentJob])),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
        HttpResponse.json(
          makeLibrary([makeNovel({ id: "novel-1", title: "Fixture Novel" })]),
        ),
      ),
      http.post(`${SERVICE_ENDPOINT}/api/jobs/job-q/cancel`, () => {
        cancelCalls += 1;
        currentJob = {
          ...currentJob,
          status: "cancelled",
          message: "cancelled before it started",
          finished_at: new Date().toISOString(),
        };
        return HttpResponse.json(currentJob);
      }),
    );
    const user = userEvent.setup();
    renderApp({ route: "/activity" });

    const queuedCard = await waitFor(() =>
      jobCard("Queued", "Download for Fixture Novel"),
    );
    await user.click(
      within(queuedCard).getByRole("button", {
        name: "Cancel Download for Fixture Novel",
      }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Cancel job?" });
    expect(within(dialog).getByText(/still waiting in the queue/)).toBeInTheDocument();
    expect(
      within(dialog).getByText(/Completed chapters already saved are kept/),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Queued jobs stop before downloading anything.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Keep queued" })).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Cancel job" }));
    await waitFor(() => expect(cancelCalls).toBe(1));
    expect(
      await screen.findByText(
        "Cancelled download for Fixture Novel. Completed chapters already saved were kept.",
      ),
    ).toBeInTheDocument();
    const recentCard = await waitFor(() =>
      jobCard("Recent", "Download for Fixture Novel"),
    );
    expect(within(recentCard).getByText("Cancelled", { selector: ".badge" })).toBeInTheDocument();
    expect(within(recentCard).getByText("Cancelled before it started.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Queued" })).toHaveTextContent(
      "The queue is empty.",
    );
  });

  it("keeps the cancel dialog open and shows API errors", async () => {
    const job = makeJob({
      id: "job-err",
      type: "download",
      status: "running",
      started_at: new Date(Date.now() - 4_000).toISOString(),
      total: 3,
      completed: 1,
      progress: 33,
    });
    let cancelCalls = 0;
    server.use(
      http.get(`${SERVICE_ENDPOINT}/api/jobs`, () =>
        HttpResponse.json(makeJobPage([job])),
      ),
      http.get(`${SERVICE_ENDPOINT}/api/library`, () =>
        HttpResponse.json(
          makeLibrary([makeNovel({ id: "novel-1", title: "Fixture Novel" })]),
        ),
      ),
      http.post(`${SERVICE_ENDPOINT}/api/jobs/job-err/cancel`, () => {
        cancelCalls += 1;
        return HttpResponse.json(
          {
            code: "conflict",
            message: "The job already finished.",
            retryable: false,
          },
          { status: 409 },
        );
      }),
    );
    const user = userEvent.setup();
    renderApp({ route: "/activity" });

    const card = await waitFor(() =>
      jobCard("Active", "Download for Fixture Novel"),
    );
    await user.click(
      within(card).getByRole("button", {
        name: "Cancel Download for Fixture Novel",
      }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Cancel job?" });
    await user.click(within(dialog).getByRole("button", { name: "Cancel job" }));

    const alert = await within(dialog).findByRole("alert");
    expect(alert).toHaveTextContent("The job already finished.");
    expect(cancelCalls).toBe(1);
    expect(screen.getByRole("dialog", { name: "Cancel job?" })).toBeInTheDocument();
    const retryButton = within(dialog).getByRole("button", { name: "Cancel job" });
    expect(retryButton).toBeEnabled();
    expect(within(card).getByText("Running", { selector: ".badge" })).toBeInTheDocument();
    expect(screen.queryByText(/Cancellation requested/)).not.toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Keep running" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Cancel job?" })).not.toBeInTheDocument(),
    );
  });

  it("resumes interrupted jobs, retries only failed chapter IDs, and shows diagnostics", async () => {
    const diagnostics = {
      job_id: "partial-1",
      source: "novelight",
      url: "https://novelight.net/novel/42/chapter/5",
      code: "source_error",
      log_path: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\service.log",
    };
    const cancelled = makeJob({
      id: "cancel-1",
      type: "check",
      status: "cancelled",
      message: "cancelled before it started",
      created_at: "2026-12-16T12:07:00Z",
      finished_at: "2026-12-16T12:08:30Z",
    });
    const partial = makeJob({
      id: "partial-1",
      type: "update",
      status: "partial",
      novel_id: "novel-1",
      created_at: "2026-12-16T12:09:00Z",
      finished_at: "2026-12-16T12:10:00Z",
      result: {
        status: "partial",
        failed: 1,
        retained_epub: "C:\\Library\\novels\\novel-1\\Fixture Novel.epub",
        failed_chapters: [
          {
            chapter_id: "ch-5",
            ordinal: 5,
            title: "Chapter 5",
            error: {
              code: "source_error",
              message: "chapter failed",
              retryable: true,
              details: { diagnostics },
            },
          },
        ],
      },
    });
    const interrupted = makeJob({
      id: "interrupted-1",
      type: "download",
      status: "failed",
      novel_id: "novel-1",
      created_at: "2026-12-16T12:11:00Z",
      finished_at: "2026-12-16T12:12:00Z",
      message: "interrupted by service restart",
      error: {
        code: "job_interrupted",
        message: "interrupted by service restart",
        retryable: true,
      },
    });
    serveActivity([cancelled, partial, interrupted]);
    const retryCalls: Array<{ id: string; body: unknown }> = [];
    server.use(
      http.post(
        `${SERVICE_ENDPOINT}/api/jobs/cancel-1/retry`,
        async ({ request }) => {
          retryCalls.push({ id: "cancel-1", body: await request.json() });
          return HttpResponse.json(
            makeJob({
              id: "job-resume",
              type: "check",
              status: "queued",
              novel_id: "novel-1",
            }),
            { status: 202 },
          );
        },
      ),
      http.post(
        `${SERVICE_ENDPOINT}/api/jobs/partial-1/retry`,
        async ({ request }) => {
          retryCalls.push({ id: "partial-1", body: await request.json() });
          return HttpResponse.json(
            makeJob({
              id: "job-retry-failed",
              type: "retry",
              status: "queued",
              novel_id: "novel-1",
            }),
            { status: 202 },
          );
        },
      ),
    );
    const user = userEvent.setup();
    renderApp({ route: "/activity" });

    const cancelledCard = await waitFor(() =>
      jobCard("Recent", "Update check for Fixture Novel"),
    );
    await user.click(
      within(cancelledCard).getByRole("button", {
        name: "Resume Update check for Fixture Novel",
      }),
    );
    expect(
      await screen.findByText(
        "Resume queued for Fixture Novel. New job job-resume.",
      ),
    ).toBeInTheDocument();
    expect(retryCalls[0]).toEqual({ id: "cancel-1", body: {} });

    const partialCard = jobCard("Recent", "Update for Fixture Novel");
    expect(within(partialCard).getByText("partial-1")).toBeInTheDocument();
    expect(within(partialCard).getByText("source_error")).toBeInTheDocument();
    expect(
      within(partialCard).getByText(
        "https://novelight.net/novel/42/chapter/5",
      ),
    ).toBeInTheDocument();
    expect(
      within(partialCard).getByRole("button", { name: "Open log" }),
    ).toBeInTheDocument();
    await user.click(
      within(partialCard).getByRole("button", {
        name: "Retry failed Update for Fixture Novel",
      }),
    );
    expect(
      await screen.findByText(
        "Retry queued for Fixture Novel. New job job-retry-failed.",
      ),
    ).toBeInTheDocument();
    expect(retryCalls[1]).toEqual({
      id: "partial-1",
      body: { chapter_ids: ["ch-5"], build: true },
    });

    const interruptedCard = jobCard("Recent", "Download for Fixture Novel");
    expect(
      within(interruptedCard).getByRole("button", {
        name: "Resume Download for Fixture Novel",
      }),
    ).toBeInTheDocument();
  });

  it("routes a challenge_required job through browser verification and retries after confirmation", async () => {
    const diagnostics = {
      job_id: "challenge-job",
      source: "fenrirealm",
      url: "https://fenrirealm.com/novel/42/chapter/3",
      code: "challenge_required",
      log_path: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\service.log",
    };
    const challengeJob = makeJob({
      id: "challenge-job",
      type: "download",
      status: "failed",
      novel_id: "novel-1",
      created_at: "2026-12-16T12:13:00Z",
      finished_at: "2026-12-16T12:14:00Z",
      message: "Browser verification required.",
      error: {
        code: "challenge_required",
        message: "The source requires browser verification.",
        retryable: true,
        details: {
          chapter_id: "ch-3",
          ordinal: 3,
          title: "Chapter 3",
          diagnostics,
        },
      },
    });
    serveActivity([challengeJob]);
    const retryCalls: unknown[] = [];
    server.use(
      http.post(
        `${SERVICE_ENDPOINT}/api/jobs/challenge-job/retry`,
        async ({ request }) => {
          retryCalls.push(await request.json());
          return HttpResponse.json(
            makeJob({
              id: "job-challenge-resume",
              type: "download",
              status: "queued",
              novel_id: "novel-1",
            }),
            { status: 202 },
          );
        },
      ),
    );
    const user = userEvent.setup();
    renderApp({ route: "/activity" });

    const card = await waitFor(() =>
      jobCard("Recent", "Download for Fixture Novel"),
    );
    expect(
      within(card).getByText(/Browser verification required/),
    ).toBeInTheDocument();
    expect(
      within(card).queryByRole("button", { name: /Retry Download/ }),
    ).not.toBeInTheDocument();
    await user.click(
      within(card).getByRole("button", { name: "Verify in browser" }),
    );

    const dialog = await screen.findByRole("dialog", {
      name: "Browser verification required",
    });
    expect(
      within(dialog).getByText("The source requires browser verification."),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText(/never solves CAPTCHAs automatically/),
    ).toBeInTheDocument();
    const diagnosticsGroup = within(dialog).getByRole("group", {
      name: "Failure diagnostics",
    });
    expect(within(diagnosticsGroup).getByText("challenge-job")).toBeInTheDocument();
    expect(within(diagnosticsGroup).getByText("fenrirealm")).toBeInTheDocument();
    expect(
      within(diagnosticsGroup).getByText("challenge_required"),
    ).toBeInTheDocument();
    expect(
      within(diagnosticsGroup).getByText(
        "https://fenrirealm.com/novel/42/chapter/3",
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Stopped at #3 — Chapter 3")).toBeInTheDocument();

    await user.click(
      within(dialog).getByRole("button", { name: "Retry when verified" }),
    );

    expect(
      await screen.findByText(
        "Retry queued for Fixture Novel. New job job-challenge-resume.",
      ),
    ).toBeInTheDocument();
    await waitFor(() => expect(retryCalls).toHaveLength(1));
    expect(retryCalls[0]).toEqual({});
    await waitFor(() =>
      expect(
        screen.queryByRole("dialog", { name: "Browser verification required" }),
      ).not.toBeInTheDocument(),
    );
  });
});
