import type { QueryClient } from "@tanstack/react-query";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import { ApiError, authorizedFetch, isAbortError } from "./client";
import { getEvents, queryKeys } from "./queries";
import type { EventPage, ServiceEvent } from "./types";

export type EventStreamMode =
  | "connecting"
  | "streaming"
  | "polling"
  | "offline";

export interface EventStreamSnapshot {
  mode: EventStreamMode;
  lastEventId: number;
  error: ApiError | null;
}

export interface SseFrame {
  id: number | null;
  event: string | null;
  data: string;
}

const INITIAL_SNAPSHOT: EventStreamSnapshot = {
  mode: "connecting",
  lastEventId: 0,
  error: null,
};

/**
 * Split a text buffer into complete SSE frames.
 *
 * The trailing partial frame is returned as `rest` so a chunk boundary in the
 * middle of a line never drops or duplicates an event. Comment-only frames
 * such as the service's `: ping` keep-alives are ignored.
 */
export function parseSseFrames(input: string): {
  frames: SseFrame[];
  rest: string;
} {
  let buffer = input;
  let pendingCR = "";
  if (buffer.endsWith("\r")) {
    // A CRLF split across chunks must not look like an extra blank line.
    pendingCR = "\r";
    buffer = buffer.slice(0, -1);
  }

  const normalized = buffer.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const blocks = normalized.split("\n\n");
  const rest = blocks.pop() ?? "";

  const frames: SseFrame[] = [];
  for (const block of blocks) {
    const frame = parseFrame(block);
    if (frame) {
      frames.push(frame);
    }
  }

  return { frames, rest: rest + pendingCR };
}

function parseFrame(block: string): SseFrame | null {
  let id: number | null = null;
  let event: string | null = null;
  const data: string[] = [];

  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) {
      continue;
    }
    const separator = line.indexOf(":");
    const field = separator === -1 ? line : line.slice(0, separator);
    let value = separator === -1 ? "" : line.slice(separator + 1);
    if (value.startsWith(" ")) {
      value = value.slice(1);
    }

    if (field === "id" && /^\d+$/.test(value)) {
      id = Number(value);
    } else if (field === "event") {
      event = value;
    } else if (field === "data") {
      data.push(value);
    }
  }

  if (data.length === 0) {
    return null;
  }
  return { id, event, data: data.join("\n") };
}

function isServiceEvent(value: unknown): value is ServiceEvent {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const record = value as Record<string, unknown>;
  return (
    typeof record.id === "number" &&
    typeof record.ts === "string" &&
    typeof record.type === "string" &&
    (record.novel_id === null || typeof record.novel_id === "string") &&
    (record.job_id === null || typeof record.job_id === "string") &&
    typeof record.data === "object" &&
    record.data !== null
  );
}

export type InvalidationKey = readonly unknown[];

/**
 * Map a service event to the query-key prefixes whose data it changes.
 *
 * `job_event` fires for every chapter transition, so it only refreshes the one
 * job detail view. Terminal and library events refresh the list views.
 */
export function invalidationScopes(event: ServiceEvent): InvalidationKey[] {
  const scopes: InvalidationKey[] = [];

  switch (event.type) {
    case "library_changed":
      scopes.push(queryKeys.libraryRoot, queryKeys.jobsRoot);
      if (event.novel_id) {
        scopes.push(
          queryKeys.novelRoot(event.novel_id),
          queryKeys.chaptersRoot(event.novel_id),
        );
      }
      break;
    case "job_queued":
    case "job_started":
      scopes.push(queryKeys.jobsRoot);
      if (event.job_id) {
        scopes.push(queryKeys.jobRoot(event.job_id));
      }
      break;
    case "job_event":
      if (event.job_id) {
        scopes.push(queryKeys.jobRoot(event.job_id));
      }
      break;
    case "job_finished":
      scopes.push(queryKeys.libraryRoot, queryKeys.jobsRoot);
      if (event.novel_id) {
        scopes.push(
          queryKeys.novelRoot(event.novel_id),
          queryKeys.chaptersRoot(event.novel_id),
        );
      }
      if (event.job_id) {
        scopes.push(queryKeys.jobRoot(event.job_id));
      }
      break;
    default:
      break;
  }

  return scopes;
}

export async function invalidateForEvent(
  queryClient: QueryClient,
  event: ServiceEvent,
): Promise<void> {
  await Promise.all(
    invalidationScopes(event).map((queryKey) =>
      queryClient.invalidateQueries({ queryKey }),
    ),
  );
}

export interface EventStreamOptions {
  afterId?: number;
  fallbackAfter?: number;
  pollIntervalMs?: number;
  retryBaseMs?: number;
  retryMaxMs?: number;
  fetchStream?: (path: string, init: RequestInit) => Promise<Response>;
  fetchBatch?: (
    afterId: number,
    signal?: AbortSignal,
  ) => Promise<EventPage>;
  onEvent?: (event: ServiceEvent) => void;
  onSnapshot?: (snapshot: EventStreamSnapshot) => void;
}

function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) {
    return error;
  }
  return new ApiError("Could not reach the local service.", {
    code: "network_error",
    status: 0,
    retryable: true,
    cause: error,
  });
}

/**
 * Keep one ordered, reconnecting subscription to the service event stream.
 *
 * SSE is attempted first. After repeated failures the client falls back to
 * polling the JSON events endpoint, and reports `offline` when that also fails
 * so the UI can stop pretending live updates are flowing.
 */
export class ServiceEventStream {
  private readonly fallbackAfter: number;
  private readonly pollIntervalMs: number;
  private readonly retryBaseMs: number;
  private readonly retryMaxMs: number;
  private readonly fetchStream: NonNullable<EventStreamOptions["fetchStream"]>;
  private readonly fetchBatch: NonNullable<EventStreamOptions["fetchBatch"]>;
  private readonly onEvent?: (event: ServiceEvent) => void;
  private readonly onSnapshot?: (snapshot: EventStreamSnapshot) => void;

  private afterId: number;
  private running = false;
  private failures = 0;
  private pollFailures = 0;
  private controller: AbortController | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private wake: (() => void) | null = null;
  private snapshot: EventStreamSnapshot;

  constructor(options: EventStreamOptions = {}) {
    this.afterId = Math.max(0, options.afterId ?? 0);
    this.fallbackAfter = Math.max(1, options.fallbackAfter ?? 3);
    this.pollIntervalMs = Math.max(1, options.pollIntervalMs ?? 3_000);
    this.retryBaseMs = Math.max(1, options.retryBaseMs ?? 1_000);
    this.retryMaxMs = Math.max(
      this.retryBaseMs,
      options.retryMaxMs ?? 30_000,
    );
    this.fetchStream = options.fetchStream ?? authorizedFetch;
    this.fetchBatch =
      options.fetchBatch ?? ((afterId, signal) => getEvents(afterId, signal));
    this.onEvent = options.onEvent;
    this.onSnapshot = options.onSnapshot;
    this.snapshot = { ...INITIAL_SNAPSHOT, lastEventId: this.afterId };
  }

  get current(): EventStreamSnapshot {
    return this.snapshot;
  }

  start(): void {
    if (this.running) {
      return;
    }
    this.running = true;
    this.failures = 0;
    this.pollFailures = 0;
    this.update("connecting", null);
    void this.connect();
  }

  stop(): void {
    this.running = false;
    this.controller?.abort();
    this.controller = null;
    this.cancelWait();
  }

  private update(mode: EventStreamMode, error: ApiError | null): void {
    if (
      this.snapshot.mode === mode &&
      this.snapshot.error === error &&
      this.snapshot.lastEventId === this.afterId
    ) {
      return;
    }
    this.snapshot = { mode, lastEventId: this.afterId, error };
    this.onSnapshot?.(this.snapshot);
  }

  private async connect(): Promise<void> {
    if (!this.running) {
      return;
    }
    this.update("connecting", null);
    const controller = new AbortController();
    this.controller = controller;

    try {
      const response = await this.fetchStream(
        `/api/events?after_id=${this.afterId}`,
        {
          signal: controller.signal,
          headers: { Accept: "text/event-stream" },
        },
      );
      if (!response.ok) {
        throw await ApiError.fromResponse(response);
      }
      if (!response.body) {
        throw new ApiError("The local service did not return an event stream.", {
          code: "stream_unavailable",
          status: 0,
          retryable: true,
        });
      }

      this.failures = 0;
      this.pollFailures = 0;
      this.update("streaming", null);
      await this.consume(response.body);

      if (this.running) {
        this.schedule(() => {
          void this.connect();
        });
      }
    } catch (error) {
      if (!this.running || isAbortError(error)) {
        return;
      }
      this.handleStreamFailure(error);
    } finally {
      if (this.controller === controller) {
        this.controller = null;
      }
    }
  }

  private async consume(body: ReadableStream<Uint8Array>): Promise<void> {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    try {
      while (this.running) {
        const { done, value } = await reader.read();
        if (done) {
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        const { frames, rest } = parseSseFrames(buffer);
        buffer = rest;
        for (const frame of frames) {
          this.dispatchFrame(frame);
        }
      }
    } finally {
      try {
        await reader.cancel();
      } catch {
        // The stream may already be closed or aborted.
      }
      reader.releaseLock();
    }
  }

  private dispatchFrame(frame: SseFrame): void {
    if (frame.id !== null) {
      this.afterId = Math.max(this.afterId, frame.id);
    }
    if (!frame.data) {
      return;
    }

    let payload: unknown;
    try {
      payload = JSON.parse(frame.data);
    } catch {
      return;
    }
    if (!isServiceEvent(payload)) {
      return;
    }

    this.afterId = Math.max(this.afterId, payload.id);
    this.snapshot = { ...this.snapshot, lastEventId: this.afterId };
    this.onEvent?.(payload);
  }

  private handleStreamFailure(error: unknown): void {
    const normalized = toApiError(error);
    this.failures += 1;

    if (this.failures >= this.fallbackAfter) {
      this.update("polling", normalized);
      void this.pollLoop();
      return;
    }

    this.update("connecting", normalized);
    this.schedule(() => {
      void this.connect();
    });
  }

  private async pollLoop(): Promise<void> {
    while (this.running) {
      const controller = new AbortController();
      this.controller = controller;

      try {
        const page = await this.fetchBatch(this.afterId, controller.signal);
        if (!this.running) {
          return;
        }
        this.failures = 0;
        this.pollFailures = 0;
        this.update("polling", null);

        for (const event of page.events) {
          if (!this.running) {
            return;
          }
          this.afterId = Math.max(this.afterId, event.id);
          this.snapshot = { ...this.snapshot, lastEventId: this.afterId };
          this.onEvent?.(event);
        }

        await this.wait(this.pollIntervalMs);
      } catch (error) {
        if (!this.running || isAbortError(error)) {
          return;
        }
        this.pollFailures += 1;
        const normalized = toApiError(error);
        if (this.pollFailures >= this.fallbackAfter) {
          this.update("offline", normalized);
        } else {
          this.update("polling", normalized);
        }
        await this.wait(this.retryDelay());
      } finally {
        if (this.controller === controller) {
          this.controller = null;
        }
      }
    }
  }

  private retryDelay(): number {
    const attempts = Math.max(this.failures, this.pollFailures, 1);
    return Math.min(
      this.retryBaseMs * 2 ** (attempts - 1),
      this.retryMaxMs,
    );
  }

  private schedule(action: () => void): void {
    void this.wait(this.retryDelay()).then(() => {
      if (this.running) {
        action();
      }
    });
  }

  private wait(ms: number): Promise<void> {
    return new Promise((resolve) => {
      this.wake = resolve;
      this.timer = setTimeout(() => {
        this.timer = null;
        this.wake = null;
        resolve();
      }, ms);
    });
  }

  private cancelWait(): void {
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    const wake = this.wake;
    this.wake = null;
    wake?.();
  }
}

export interface ServiceEventStreamOptions {
  onEvent?: (event: ServiceEvent) => void;
  fallbackAfter?: number;
  pollIntervalMs?: number;
  retryBaseMs?: number;
  retryMaxMs?: number;
}

export function useServiceEventStream(
  enabled = true,
  options: ServiceEventStreamOptions = {},
): EventStreamSnapshot {
  const queryClient = useQueryClient();
  const [snapshot, setSnapshot] =
    useState<EventStreamSnapshot>(INITIAL_SNAPSHOT);
  const onEventRef = useRef(options.onEvent);
  onEventRef.current = options.onEvent;
  const { fallbackAfter, pollIntervalMs, retryBaseMs, retryMaxMs } = options;

  useEffect(() => {
    if (!enabled) {
      return;
    }
    setSnapshot(INITIAL_SNAPSHOT);
    const stream = new ServiceEventStream({
      fallbackAfter,
      pollIntervalMs,
      retryBaseMs,
      retryMaxMs,
      onEvent: (event) => {
        onEventRef.current?.(event);
        void invalidateForEvent(queryClient, event);
      },
      onSnapshot: setSnapshot,
    });
    stream.start();
    return () => stream.stop();
  }, [
    enabled,
    queryClient,
    fallbackAfter,
    pollIntervalMs,
    retryBaseMs,
    retryMaxMs,
  ]);

  return snapshot;
}
