import { describe, expect, it } from "vitest";

import type { JobEvent, ServiceEvent } from "../api/types";
import {
  applyJobEventToPatch,
  applyServiceEventPatches,
  combineEventPatches,
  describeCurrentStep,
  describeLogEntry,
  formatJobElapsed,
  formatJobEta,
  formatLogTime,
  jobLogEntryFromPersisted,
  jobLogEntryFromServiceEvent,
  jobTypeLabel,
  mergeActivityJob,
  mergeJobLog,
  patchFromLog,
  type JobLogEntry,
} from "../lib/job-activity";
import { makeJob, makeJobEvent } from "./fixtures";

function serviceEvent(
  overrides: Partial<ServiceEvent> = {},
): ServiceEvent {
  return {
    id: 1,
    ts: "2026-12-16T12:00:00Z",
    type: "job_event",
    novel_id: "novel-1",
    job_id: "job-1",
    data: {},
    ...overrides,
  };
}

function persisted(
  sequence: number,
  message: string,
  data: Record<string, unknown> = {},
  overrides: Partial<JobEvent> = {},
): JobLogEntry {
  return jobLogEntryFromPersisted(
    makeJobEvent({
      id: 100 + sequence,
      message,
      data: { sequence, ...data },
      ...overrides,
    }),
    "job-1",
  );
}

function live(
  serviceEventId: number,
  sequence: number,
  event: string,
  data: Record<string, unknown> = {},
  timestamp = "2026-12-16T12:00:00Z",
): JobLogEntry {
  const entry = jobLogEntryFromServiceEvent(
    serviceEvent({
      id: serviceEventId,
      ts: timestamp,
      data: {
        event,
        sequence,
        data,
        timestamp,
      },
    }),
  );
  if (!entry) {
    throw new Error("Expected a live log entry");
  }
  return entry;
}

describe("job activity log", () => {
  it("maps live job events and ignores unrelated service events", () => {
    expect(
      jobLogEntryFromServiceEvent(
        serviceEvent({ type: "job_started", job_id: "job-1" }),
      ),
    ).toBeNull();
    expect(
      jobLogEntryFromServiceEvent(
        serviceEvent({ type: "job_event", job_id: null }),
      ),
    ).toBeNull();

    const entry = jobLogEntryFromServiceEvent(
      serviceEvent({
        id: 9,
        job_id: "job-1",
        data: {
          event: "chapter_failed",
          sequence: 4,
          timestamp: "2026-12-16T12:00:04Z",
          data: {
            chapter_id: "c2",
            ordinal: 2,
            title: "Two",
            error: { message: "timeout" },
          },
        },
      }),
    );

    expect(entry).toMatchObject({
      key: "sse-9-4",
      sequence: 4,
      event: "chapter_failed",
      timestamp: "2026-12-16T12:00:04Z",
      level: "error",
      persistedId: null,
    });
    expect(entry && describeLogEntry(entry)).toBe(
      "Failed chapter 2: Two — timeout",
    );
  });

  it("orders merged live and persisted entries by sequence and dedupes them", () => {
    const first = persisted(1, "job_started", { mode: "download" });
    const second = persisted(2, "chapter_started", {
      ordinal: 1,
      title: "One",
    });
    const duplicateSecond = live(
      50,
      2,
      "chapter_started",
      { ordinal: 1, title: "One (live)" },
      "2026-12-16T12:00:05Z",
    );
    const third = persisted(3, "chapter_saved", {
      ordinal: 1,
      title: "One",
    });
    const fourth = live(52, 4, "chapter_started", {
      ordinal: 2,
      title: "Two",
    });

    const merged = mergeJobLog([fourth, duplicateSecond], [third, first, second]);

    expect(merged.map((entry) => entry.sequence)).toEqual([1, 2, 3, 4]);
    expect(merged.map((entry) => entry.event)).toEqual([
      "job_started",
      "chapter_started",
      "chapter_saved",
      "chapter_started",
    ]);
    expect(merged[1].persistedId).toBe(102);
    expect(merged[1].key).toBe("job-1:persisted-102");
    expect(merged[3].persistedId).toBeNull();
    expect(merged[3].key).toBe("sse-52-4");
  });

  it("replays entries in order and rejects out-of-order patches", () => {
    const entries = [
      live(5, 4, "job_progress", {
        completed: 3,
        total: 4,
        saved: 2,
        cached: 1,
        failed: 0,
      }),
      live(1, 1, "job_started", { mode: "download_selection" }),
      live(2, 2, "chapter_started", {
        ordinal: 3,
        title: "Third",
        chapter_id: "c3",
      }),
      live(3, 3, "chapter_saved", {
        ordinal: 3,
        title: "Third",
        chapter_id: "c3",
        path: "novels/1/chapters/3.xhtml",
      }),
      live(6, 3, "chapter_saved", { ordinal: 3, title: "Stale duplicate" }),
    ];

    const patch = patchFromLog(entries);

    expect(patch).toMatchObject({
      lastSequence: 4,
      completed: 3,
      total: 4,
      progress: 75,
      stats: { saved: 2, cached: 1, failed: 0 },
      currentChapter: {
        ordinal: 3,
        title: "Third",
        state: "saved",
        chapterId: "c3",
      },
      lastEvent: { name: "job_progress" },
    });

    const applied = applyJobEventToPatch(
      {},
      live(1, 2, "chapter_started", { ordinal: 1, title: "One" }),
    );
    const ignored = applyJobEventToPatch(
      applied,
      live(2, 1, "chapter_started", { ordinal: 0, title: "Old" }),
    );
    expect(ignored).toBe(applied);
    expect(ignored.currentChapter?.ordinal).toBe(1);
  });

  it("patches status events without regressing running or terminal jobs", () => {
    const queued = applyServiceEventPatches(
      {},
      serviceEvent({ ts: "2026-12-16T12:00:00Z", type: "job_queued" }),
    );
    expect(queued["job-1"]).toMatchObject({ status: "queued" });

    const started = applyServiceEventPatches(
      queued,
      serviceEvent({ ts: "2026-12-16T12:00:01Z", type: "job_started" }),
    );
    expect(started["job-1"]).toMatchObject({
      status: "running",
      started_at: "2026-12-16T12:00:01Z",
    });

    const lateQueued = applyServiceEventPatches(
      started,
      serviceEvent({ type: "job_queued" }),
    );
    expect(lateQueued).toBe(started);

    const finished = applyServiceEventPatches(
      started,
      serviceEvent({
        ts: "2026-12-16T12:01:00Z",
        type: "job_finished",
        data: {
          type: "download",
          status: "cancelled",
          message: "cancelled before it started",
        },
      }),
    );
    expect(finished["job-1"]).toMatchObject({
      status: "cancelled",
      finished_at: "2026-12-16T12:01:00Z",
      cancel_requested: false,
      message: "cancelled before it started",
    });

    const lateStarted = applyServiceEventPatches(
      finished,
      serviceEvent({ ts: "2026-12-16T12:02:00Z", type: "job_started" }),
    );
    expect(lateStarted).toBe(finished);
    expect(
      applyServiceEventPatches(finished, serviceEvent({ job_id: null })),
    ).toBe(finished);
  });

  it("combines patches and merges terminal status without stale progress", () => {
    const statusPatches = applyServiceEventPatches(
      {},
      serviceEvent({ ts: "2026-12-16T12:00:01Z", type: "job_started" }),
    );
    const terminalStatus = applyServiceEventPatches(
      statusPatches,
      serviceEvent({
        ts: "2026-12-16T12:02:00Z",
        type: "job_finished",
        data: { type: "download", status: "succeeded", message: null },
      }),
    );
    const eventPatch = patchFromLog([
      persisted(1, "job_started", { mode: "download_selection" }),
      persisted(2, "chapter_saved", { ordinal: 1, title: "One" }),
      persisted(3, "job_progress", {
        completed: 1,
        total: 1,
        saved: 1,
        cached: 0,
        failed: 0,
      }),
    ]);

    const terminal = mergeActivityJob(
      makeJob({
        type: "download",
        status: "running",
        completed: 0,
        total: 1,
        progress: 0,
      }),
      terminalStatus["job-1"],
      eventPatch,
    );

    expect(terminal.status).toBe("succeeded");
    expect(terminal.progress).toBe(100);
    expect(terminal.currentChapter).toBeNull();
    expect(terminal.stats).toEqual({ saved: 1, cached: 0, failed: 0 });
    expect(describeCurrentStep(terminal)).toBe(
      "1 saved, 0 cached, 0 failed.",
    );

    const staleEventPatch = {
      completions: 0,
      completed: 5,
      total: 10,
      progress: 50,
    };
    const newerJob = makeJob({
      status: "running",
      completed: 8,
      total: 10,
      progress: 80,
    });
    const merged = mergeActivityJob(newerJob, undefined, staleEventPatch);
    expect(merged.completed).toBe(8);
    expect(merged.progress).toBe(80);

    const newerEventPatch = {
      completed: 9,
      total: 10,
      progress: 90,
    };
    const newerMerge = mergeActivityJob(
      newerJob,
      { status: "queued" },
      newerEventPatch,
    );
    expect(newerMerge.status).toBe("running");
    expect(newerMerge.completed).toBe(9);
    expect(newerMerge.progress).toBe(90);

    const combined = combineEventPatches(
      { lastSequence: 2, completed: 1, total: 4, progress: 25 },
      { lastSequence: 5, completed: 3, total: 4, progress: 75, stats: { saved: 3, cached: 0, failed: 0 } },
    );
    expect(combined).toMatchObject({
      lastSequence: 5,
      completed: 3,
      progress: 75,
    });
  });

  it("describes queued, running, cancelling, and failed jobs", () => {
    const queued = mergeActivityJob(
      makeJob({
        status: "queued",
        created_at: "2026-12-16T12:00:00Z",
      }),
    );
    expect(describeCurrentStep(queued)).toBe("Waiting to start.");
    expect(formatJobElapsed(queued, Date.parse("2026-12-16T12:00:05Z"))).toBe(
      "5s",
    );
    expect(formatJobEta(queued, Date.parse("2026-12-16T12:00:05Z"))).toBe(
      "Waiting",
    );

    const started = mergeActivityJob(
      makeJob({
        type: "download",
        status: "running",
        started_at: "2026-12-16T12:00:00Z",
        total: 100,
        completed: 25,
        progress: 25,
      }),
    );
    const now = Date.parse("2026-12-16T12:01:40Z");
    expect(formatJobElapsed(started, now)).toBe("1m 40s");
    expect(formatJobEta(started, now)).toBe("~5m 00s");
    expect(describeCurrentStep(started)).toBe("Preparing download…");

    const cancelling = mergeActivityJob(
      makeJob({
        type: "download",
        status: "running",
        cancel_requested: true,
        started_at: "2026-12-16T12:00:00Z",
      }),
      { cancel_requested: true },
      {
        currentChapter: {
          ordinal: 12,
          title: "Twelve",
          state: "started",
          chapterId: "c12",
          error: null,
        },
      },
    );
    expect(describeCurrentStep(cancelling)).toBe(
      "Cancelling after chapter 12: Twelve",
    );
    expect(formatJobEta(cancelling, now)).toBe(
      "Stopping after current chapter",
    );

    const failed = mergeActivityJob(
      makeJob({
        type: "download",
        status: "failed",
        error: { code: "network_error", message: "connection reset" },
      }),
    );
    expect(describeCurrentStep(failed)).toBe("connection reset");
  });

  it("formats log entries and times for every chapter event type", () => {
    expect(describeLogEntry(persisted(1, "job_started"))).toBe("Job started");
    expect(
      describeLogEntry(
        persisted(2, "index_resolved", {
          total: 100,
          new: 3,
          removed: 1,
          reordered: 0,
        }),
      ),
    ).toBe("Resolved 100 chapters");
    expect(
      describeLogEntry(
        persisted(3, "index_resolved", {
          new: 3,
          removed: 1,
          reordered: 2,
        }),
      ),
    ).toBe("Index diff: 3 new, 1 removed, 2 reordered");
    expect(
      describeLogEntry(
        persisted(4, "chapter_started", { ordinal: 4, title: "Four" }),
      ),
    ).toBe("Downloading chapter 4: Four");
    expect(
      describeLogEntry(
        persisted(5, "chapter_skipped", { ordinal: 4, title: "Four" }),
      ),
    ).toBe("Using cached chapter 4: Four");
    expect(
      describeLogEntry(
        persisted(6, "job_progress", { completed: 4, total: 10 }),
      ),
    ).toBe("Progress: 4 of 10 chapters");
    expect(
      describeLogEntry(
        persisted(7, "job_completed", {
          saved: 3,
          cached: 1,
          failed: 0,
        }),
      ),
    ).toBe("Job completed: 3 saved, 1 cached, 0 failed");
    expect(
      describeLogEntry(
        persisted(8, "job_completed", { status: "up_to_date" }),
      ),
    ).toBe("Job completed (up to date)");
    expect(
      describeLogEntry(
        persisted(9, "job_failed", {
          error: { message: "checksum mismatch" },
        }),
      ),
    ).toBe("Job failed: checksum mismatch");
    expect(
      describeLogEntry(persisted(10, "job_cancelled", { saved: 2, cached: 0, failed: 0 })),
    ).toBe("Job cancelled: 2 saved, 0 cached, 0 failed");
    expect(formatLogTime("not-a-date")).toBe("--:--:--");
    expect(
      formatLogTime("2026-12-16T12:00:00Z"),
    ).toMatch(/^\d{2}:\d{2}:\d{2}$/);
  });

  it("labels retry jobs and applies terminal failure errors from service events", () => {
    expect(jobTypeLabel("retry")).toBe("Retry chapters");

    const retryJob = mergeActivityJob(
      makeJob({ type: "retry", status: "running" }),
      undefined,
      { lastEvent: { name: "job_started", data: {} } },
    );
    expect(describeCurrentStep(retryJob)).toBe("Retrying failed chapters…");

    const error = {
      code: "challenge_required",
      message: "The source requires browser verification.",
      retryable: true,
      details: {
        diagnostics: {
          job_id: "job-1",
          source: "novelight",
          url: "https://novelight.net/novel/42/chapter/2",
          code: "challenge_required",
          log_path: "C:\\logs\\service.log",
        },
      },
    };
    const patches = applyServiceEventPatches(
      {},
      serviceEvent({
        id: 2,
        type: "job_finished",
        data: { status: "failed", message: null, error },
      }),
    );
    expect(patches["job-1"].error).toEqual(error);

    const merged = mergeActivityJob(
      makeJob({ status: "running", started_at: "2026-12-16T12:00:00Z" }),
      patches["job-1"],
    );
    expect(merged.status).toBe("failed");
    expect(merged.error).toEqual(error);
    expect(describeCurrentStep(merged)).toBe(
      "The source requires browser verification.",
    );
  });
});
