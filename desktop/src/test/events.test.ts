import { describe, expect, it, vi } from "vitest";

import { ServiceEventStream, parseSseFrames } from "../api/events";
import type { ServiceEvent } from "../api/types";

const encoder = new TextEncoder();

function event(overrides: Partial<ServiceEvent> = {}): ServiceEvent {
  return {
    id: 1,
    ts: "2027-01-24T12:00:00+00:00",
    type: "job_event",
    novel_id: null,
    job_id: null,
    data: {},
    ...overrides,
  };
}

function streamFrom(frames: string[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const frame of frames) {
        controller.enqueue(encoder.encode(frame));
      }
      controller.close();
    },
  });
}

function sseResponse(frames: string[]): Response {
  return new Response(streamFrom(frames), {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

describe("SSE parsing", () => {
  it("keeps a partial frame until the next chunk arrives", () => {
    const payload = JSON.stringify(event({ id: 3 }));
    const first = parseSseFrames(
      `retry: 1000\n\nid: 3\nevent: job_event\ndata: ${payload.slice(0, 12)}`,
    );

    expect(first.frames).toHaveLength(0);
    expect(first.rest).toContain("id: 3");

    const second = parseSseFrames(
      `${first.rest}${payload.slice(12)}\n\n`,
    );

    expect(second.frames).toHaveLength(1);
    expect(second.frames[0].id).toBe(3);
    expect(second.frames[0].event).toBe("job_event");
    expect(JSON.parse(second.frames[0].data).id).toBe(3);
  });

  it("ignores comments and supports CRLF and multi-line data", () => {
    const parsed = parseSseFrames(
      ": ping\r\n\r\nid: 5\r\ndata: {\"a\":\r\ndata: 1}\r\n\r\n",
    );

    expect(parsed.frames).toHaveLength(1);
    expect(parsed.frames[0].id).toBe(5);
    expect(JSON.parse(parsed.frames[0].data)).toEqual({ a: 1 });
  });
});

describe("service event stream", () => {
  it("delivers events and reconnects from the last seen id", async () => {
    const payload = event({ id: 4, type: "library_changed", novel_id: "n1" });
    const secondStream = { close: () => {} };

    const fetchStream = vi.fn(async (path: string) => {
      if (path === "/api/events?after_id=0") {
        return sseResponse([
          `id: 4\nevent: library_changed\ndata: ${JSON.stringify(payload)}\n\n`,
        ]);
      }
      return new Response(
        new ReadableStream<Uint8Array>({
          start(controller) {
            secondStream.close = () => controller.close();
          },
        }),
        { status: 200 },
      );
    });

    const received: ServiceEvent[] = [];
    const stream = new ServiceEventStream({
      fetchStream,
      retryBaseMs: 1,
      retryMaxMs: 1,
      onEvent: (next) => received.push(next),
    });

    stream.start();
    await vi.waitFor(() => expect(received).toHaveLength(1));
    expect(received[0].id).toBe(4);
    expect(stream.current.mode).toBe("streaming");

    await vi.waitFor(() => expect(fetchStream).toHaveBeenCalledTimes(2));
    expect(fetchStream.mock.calls[1][0]).toBe("/api/events?after_id=4");

    stream.stop();
    secondStream.close();
  });

  it("falls back to polling after repeated stream failures", async () => {
    const fetchStream = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    let polls = 0;
    const fetchBatch = vi.fn(async (_afterId: number) => {
      polls += 1;
      return {
        events: polls === 1 ? [event({ id: 7 })] : [],
        last_id: 7,
      };
    });

    const received: ServiceEvent[] = [];
    const stream = new ServiceEventStream({
      fetchStream,
      fetchBatch,
      fallbackAfter: 2,
      retryBaseMs: 1,
      retryMaxMs: 1,
      pollIntervalMs: 1,
      onEvent: (next) => received.push(next),
    });

    stream.start();
    await vi.waitFor(() => expect(received).toHaveLength(1));
    expect(received[0].id).toBe(7);
    expect(stream.current.mode).toBe("polling");

    await vi.waitFor(() =>
      expect(fetchBatch.mock.calls.length).toBeGreaterThanOrEqual(2),
    );
    expect(fetchBatch.mock.calls[1][0]).toBe(7);

    stream.stop();
  });

  it("reports offline when polling also fails", async () => {
    const fetchStream = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    const fetchBatch = vi.fn(async () => {
      throw new TypeError("offline");
    });

    const stream = new ServiceEventStream({
      fetchStream,
      fetchBatch,
      fallbackAfter: 1,
      retryBaseMs: 1,
      retryMaxMs: 1,
      pollIntervalMs: 1,
    });

    stream.start();
    await vi.waitFor(() => expect(stream.current.mode).toBe("offline"));
    expect(stream.current.error?.code).toBe("network_error");

    stream.stop();
  });

  it("stops without scheduling another connection", async () => {
    const fetchStream = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    const stream = new ServiceEventStream({
      fetchStream,
      retryBaseMs: 1,
      retryMaxMs: 1,
    });

    stream.start();
    await vi.waitFor(() => expect(fetchStream).toHaveBeenCalledTimes(1));
    stream.stop();

    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(fetchStream).toHaveBeenCalledTimes(1);
  });
});
