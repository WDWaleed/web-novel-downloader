import { QueryClient } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiFetch } from "../api/client";
import { invalidateForEvent, invalidationScopes } from "../api/events";
import { getJobWithEvents, queryKeys } from "../api/queries";
import { retryDelay, shouldRetry } from "../api/query-client";
import type { ServiceEvent } from "../api/types";
import { makeJob, makeJobDetail, makeJobEvent } from "./fixtures";
import { server } from "./msw";

const ENDPOINT = "http://127.0.0.1:54321";

const mocks = vi.hoisted(() => ({
  getServiceEndpoint: vi.fn(),
}));

vi.mock("../lib/service", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/service")>();
  return { ...actual, getServiceEndpoint: mocks.getServiceEndpoint };
});

beforeEach(() => {
  mocks.getServiceEndpoint.mockResolvedValue({
    baseUrl: ENDPOINT,
    token: "test-token",
    version: "2.0.0-alpha.2",
  });
});

function testClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: shouldRetry, retryDelay: 0 },
      mutations: { retry: false },
    },
  });
}

function event(
  overrides: Partial<ServiceEvent> = {},
): ServiceEvent {
  return {
    id: 1,
    ts: "2027-01-24T12:00:00+00:00",
    type: "job_finished",
    novel_id: null,
    job_id: null,
    data: {},
    ...overrides,
  };
}

describe("query retry policy", () => {
  it("never retries a 4xx contract failure", async () => {
    let calls = 0;
    server.use(
      http.get(`${ENDPOINT}/api/health`, () => {
        calls += 1;
        return HttpResponse.json(
          { code: "not_found", message: "missing", retryable: false },
          { status: 404 },
        );
      }),
    );

    const client = testClient();
    await expect(
      client.fetchQuery({
        queryKey: ["retry-404"],
        queryFn: () => apiFetch("/api/health"),
      }),
    ).rejects.toMatchObject({ status: 404 });
    expect(calls).toBe(1);
  });

  it("retries transient 5xx failures and then succeeds", async () => {
    let calls = 0;
    server.use(
      http.get(`${ENDPOINT}/api/health`, () => {
        calls += 1;
        if (calls < 3) {
          return HttpResponse.json(
            { code: "internal_error", message: "boom", retryable: true },
            { status: 500 },
          );
        }
        return HttpResponse.json({ status: "ok" });
      }),
    );

    const client = testClient();
    const result = await client.fetchQuery({
      queryKey: ["retry-500"],
      queryFn: () => apiFetch<{ status: string }>("/api/health"),
    });

    expect(result).toEqual({ status: "ok" });
    expect(calls).toBe(3);
  });

  it("classifies errors and caps the delay", () => {
    expect(shouldRetry(0, new ApiError("bad", { code: "bad", status: 400, retryable: false }))).toBe(false);
    expect(shouldRetry(0, new ApiError("down", { code: "down", status: 503, retryable: true }))).toBe(true);
    expect(shouldRetry(0, new Error("offline"))).toBe(true);
    expect(shouldRetry(2, new Error("offline"))).toBe(false);
    expect(retryDelay(0)).toBe(1000);
    expect(retryDelay(10)).toBe(8000);
  });
});

describe("event-driven invalidation", () => {
  it("refreshes the library, novel, chapters, job, and jobs after completion", async () => {
    const client = new QueryClient();
    client.setQueryData(queryKeys.library({}), { items: [] });
    client.setQueryData(queryKeys.novel("novel-1"), { id: "novel-1" });
    client.setQueryData(queryKeys.chapters("novel-1", {}), { items: [] });
    client.setQueryData(queryKeys.jobs({}), { items: [] });
    client.setQueryData(queryKeys.job("job-1", {}), { id: "job-1" });
    client.setQueryData(queryKeys.health, { status: "ok" });

    await invalidateForEvent(
      client,
      event({ novel_id: "novel-1", job_id: "job-1" }),
    );

    expect(
      client.getQueryState(queryKeys.library({}))?.isInvalidated,
    ).toBe(true);
    expect(
      client.getQueryState(queryKeys.novel("novel-1"))?.isInvalidated,
    ).toBe(true);
    expect(
      client.getQueryState(queryKeys.chapters("novel-1", {}))?.isInvalidated,
    ).toBe(true);
    expect(client.getQueryState(queryKeys.jobs({}))?.isInvalidated).toBe(true);
    expect(
      client.getQueryState(queryKeys.job("job-1", {}))?.isInvalidated,
    ).toBe(true);
    expect(client.getQueryState(queryKeys.health)?.isInvalidated).toBe(false);
  });

  it("refreshes only the job detail for per-chapter events", () => {
    const scopes = invalidationScopes(
      event({ type: "job_event", job_id: "job-1" }),
    );

    expect(scopes).toEqual([queryKeys.jobRoot("job-1")]);
  });

  it("ignores unknown event types", () => {
    expect(invalidationScopes(event({ type: "mystery" }))).toEqual([]);
  });
});

describe("job history pagination", () => {
  it("follows after_id until a short page and concatenates events", async () => {
    const job = makeJob({ id: "job-1", status: "running" });
    const firstPage = Array.from({ length: 500 }, (_, index) =>
      makeJobEvent({
        id: index + 1,
        message: "job_progress",
        data: { sequence: index + 1, completed: index, total: 502 },
      }),
    );
    const secondPage = [
      makeJobEvent({
        id: 501,
        message: "job_progress",
        data: { sequence: 501, completed: 500, total: 502 },
      }),
      makeJobEvent({
        id: 502,
        message: "job_completed",
        data: { sequence: 502, saved: 500, cached: 2, failed: 0 },
      }),
    ];
    const requests: URL[] = [];
    server.use(
      http.get(`${ENDPOINT}/api/jobs/job-1`, ({ request }) => {
        const url = new URL(request.url);
        requests.push(url);
        const events =
          url.searchParams.get("after_id") === "0" ? firstPage : secondPage;
        return HttpResponse.json(makeJobDetail(job, events));
      }),
    );

    const detail = await getJobWithEvents("job-1");

    expect(requests).toHaveLength(2);
    expect(requests.map((url) => url.searchParams.get("after_id"))).toEqual([
      "0",
      "500",
    ]);
    expect(requests.map((url) => url.searchParams.get("limit"))).toEqual([
      "500",
      "500",
    ]);
    expect(detail.events).toHaveLength(502);
    expect(detail.events[0].id).toBe(1);
    expect(detail.events[501].id).toBe(502);
    expect(detail.id).toBe("job-1");
  });
});
