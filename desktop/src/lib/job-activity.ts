import type { Job, JobEvent, ServiceEvent } from "../api/types";

export type ChapterEventState = "started" | "saved" | "skipped" | "failed";

export interface CurrentChapter {
  ordinal: number | null;
  title: string;
  state: ChapterEventState;
  chapterId: string | null;
  error: string | null;
}

export interface JobStats {
  saved: number;
  cached: number;
  failed: number;
}

export interface JobLastEvent {
  name: string;
  data: Record<string, unknown>;
}

export interface JobLogEntry {
  key: string;
  sequence: number | null;
  event: string;
  timestamp: string;
  level: "info" | "error";
  data: Record<string, unknown>;
  persistedId: number | null;
}

export interface JobStatusPatch {
  status?: string;
  progress?: number;
  message?: string | null;
  error?: Job["error"];
  cancel_requested?: boolean;
  started_at?: string | null;
  finished_at?: string | null;
}

export interface JobEventPatch {
  lastSequence?: number;
  progress?: number;
  completed?: number;
  total?: number;
  currentChapter?: CurrentChapter;
  stats?: JobStats;
  lastEvent?: JobLastEvent;
}

export interface ActivityJob extends Job {
  currentChapter: CurrentChapter | null;
  stats: JobStats | null;
  lastEvent: JobLastEvent | null;
}

const CHAPTER_STATES: Record<string, ChapterEventState> = {
  chapter_started: "started",
  chapter_saved: "saved",
  chapter_skipped: "skipped",
  chapter_failed: "failed",
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function numberField(
  data: Record<string, unknown>,
  key: string,
): number | null {
  const value = data[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function stringField(
  data: Record<string, unknown>,
  key: string,
): string | null {
  const value = data[key];
  return typeof value === "string" && value.length > 0 ? value : null;
}

function errorText(value: unknown): string | null {
  if (typeof value === "string" && value.length > 0) {
    return value;
  }
  if (isRecord(value)) {
    const message = value.message;
    if (typeof message === "string" && message.length > 0) {
      return message;
    }
  }
  return null;
}

function statsFromData(data: Record<string, unknown>): JobStats | null {
  const saved = numberField(data, "saved");
  const cached = numberField(data, "cached");
  const failed = numberField(data, "failed");
  if (saved === null || cached === null || failed === null) {
    return null;
  }
  return { saved, cached, failed };
}

function statsFromResult(
  result: Record<string, unknown> | null,
): JobStats | null {
  return result ? statsFromData(result) : null;
}

export function jobTypeLabel(type: string): string {
  switch (type) {
    case "download":
      return "Download";
    case "check":
    case "check_updates":
      return "Update check";
    case "update":
      return "Update";
    case "retry":
      return "Retry chapters";
    case "rebuild":
      return "Rebuild EPUB";
    case "metadata":
      return "Metadata refresh";
    default:
      return type;
  }
}

export function jobStatusMeta(
  status: string,
  cancelRequested = false,
): { label: string; tone: string } {
  switch (status) {
    case "queued":
      return { label: "Queued", tone: "muted" };
    case "running":
      return cancelRequested
        ? { label: "Cancelling", tone: "warning" }
        : { label: "Running", tone: "accent" };
    case "succeeded":
      return { label: "Completed", tone: "success" };
    case "partial":
      return { label: "Partial", tone: "warning" };
    case "failed":
      return { label: "Failed", tone: "danger" };
    case "cancelled":
      return { label: "Cancelled", tone: "muted" };
    default:
      return { label: status, tone: "muted" };
  }
}

export function jobLogEntryFromServiceEvent(
  event: ServiceEvent,
): JobLogEntry | null {
  if (event.type !== "job_event" || !event.job_id) {
    return null;
  }
  const name = stringField(event.data, "event");
  if (!name) {
    return null;
  }
  const data = isRecord(event.data.data) ? event.data.data : {};
  const sequence = numberField(event.data, "sequence");
  const timestamp =
    stringField(event.data, "timestamp") ?? event.ts;
  return {
    key: `sse-${event.id}-${sequence ?? name}`,
    sequence,
    event: name,
    timestamp,
    level:
      name === "chapter_failed" || name === "job_failed" ? "error" : "info",
    data,
    persistedId: null,
  };
}

export function jobLogEntryFromPersisted(
  event: JobEvent,
  jobId: string,
): JobLogEntry {
  return {
    key: `${jobId}:persisted-${event.id}`,
    sequence: numberField(event.data, "sequence"),
    event: event.message,
    timestamp: event.ts,
    level: event.level === "error" ? "error" : "info",
    data: event.data,
    persistedId: event.id,
  };
}

function logIdentity(entry: JobLogEntry): string {
  if (entry.sequence !== null) {
    return `seq:${entry.sequence}`;
  }
  return `persisted:${entry.persistedId ?? entry.key}`;
}

const TERMINAL_STATUSES = new Set([
  "succeeded",
  "failed",
  "cancelled",
  "partial",
]);

export function isTerminalJobStatus(status: string): boolean {
  return TERMINAL_STATUSES.has(status);
}

function compareLogEntries(left: JobLogEntry, right: JobLogEntry): number {
  if (
    left.sequence !== null &&
    right.sequence !== null &&
    left.sequence !== right.sequence
  ) {
    return left.sequence - right.sequence;
  }
  const leftTime = Date.parse(left.timestamp);
  const rightTime = Date.parse(right.timestamp);
  if (
    Number.isFinite(leftTime) &&
    Number.isFinite(rightTime) &&
    leftTime !== rightTime
  ) {
    return leftTime - rightTime;
  }
  if (left.sequence !== null && right.sequence === null) {
    return -1;
  }
  if (left.sequence === null && right.sequence !== null) {
    return 1;
  }
  if (
    left.persistedId !== null &&
    right.persistedId !== null &&
    left.persistedId !== right.persistedId
  ) {
    return left.persistedId - right.persistedId;
  }
  return left.key.localeCompare(right.key);
}

function preferLogEntry(
  previous: JobLogEntry,
  next: JobLogEntry,
): JobLogEntry {
  if (previous.persistedId === null && next.persistedId !== null) {
    return next;
  }
  return previous;
}

/**
 * Merge live SSE job events with persisted history, deduplicating by the
 * backend sequence and always returning chronological order. A late or
 * replayed frame therefore never duplicates or reorders the log.
 */
export function mergeJobLog(
  existing: JobLogEntry[],
  incoming: JobLogEntry | JobLogEntry[],
): JobLogEntry[] {
  const incomingList = Array.isArray(incoming) ? incoming : [incoming];
  if (incomingList.length === 0) {
    return existing;
  }
  const byIdentity = new Map<string, JobLogEntry>();
  const add = (entry: JobLogEntry) => {
    const identity = logIdentity(entry);
    const previous = byIdentity.get(identity);
    byIdentity.set(
      identity,
      previous ? preferLogEntry(previous, entry) : entry,
    );
  };
  for (const entry of existing) {
    add(entry);
  }
  for (const entry of incomingList) {
    add(entry);
  }
  return Array.from(byIdentity.values()).sort(compareLogEntries);
}

export function applyJobEventToPatch(
  patch: JobEventPatch,
  entry: JobLogEntry,
): JobEventPatch {
  if (
    entry.sequence !== null &&
    patch.lastSequence !== undefined &&
    entry.sequence <= patch.lastSequence
  ) {
    return patch;
  }
  const sequence =
    entry.sequence !== null ? entry.sequence : patch.lastSequence;
  const next: JobEventPatch = {
    ...patch,
    ...(sequence !== undefined ? { lastSequence: sequence } : {}),
    lastEvent: { name: entry.event, data: entry.data },
  };

  if (entry.event === "job_progress") {
    const completed = numberField(entry.data, "completed");
    const total = numberField(entry.data, "total");
    if (completed !== null && total !== null) {
      next.completed = completed;
      next.total = total;
      next.progress =
        total > 0
          ? Math.min(100, Math.max(0, (completed / total) * 100))
          : 0;
      const stats = statsFromData(entry.data);
      if (stats) {
        next.stats = stats;
      }
    }
    return next;
  }

  if (entry.event === "job_completed" || entry.event === "job_cancelled") {
    const stats = statsFromData(entry.data);
    if (stats) {
      next.stats = stats;
    }
    return next;
  }

  const chapterState = CHAPTER_STATES[entry.event];
  if (chapterState) {
    const ordinal = numberField(entry.data, "ordinal");
    const title =
      stringField(entry.data, "title") ??
      (ordinal !== null ? `Chapter ${ordinal}` : "Unknown chapter");
    next.currentChapter = {
      ordinal,
      title,
      state: chapterState,
      chapterId: stringField(entry.data, "chapter_id"),
      error: errorText(entry.data.error),
    };
  }
  return next;
}

/** Derive progress and current-chapter state from a merged chronological log. */
export function patchFromLog(entries: JobLogEntry[]): JobEventPatch {
  let patch: JobEventPatch = {};
  for (const entry of mergeJobLog([], entries)) {
    patch = applyJobEventToPatch(patch, entry);
  }
  return patch;
}

export function applyServiceEventPatches(
  state: Record<string, JobStatusPatch>,
  event: ServiceEvent,
): Record<string, JobStatusPatch> {
  const jobId = event.job_id;
  if (!jobId) {
    return state;
  }
  const current = state[jobId] ?? {};
  if (event.type === "job_queued") {
    if (current.status === "queued") {
      return state;
    }
    if (current.status !== undefined && current.status !== "queued") {
      return state;
    }
    return { ...state, [jobId]: { ...current, status: "queued" } };
  }
  if (event.type === "job_started") {
    if (isTerminalJobStatus(current.status ?? "")) {
      return state;
    }
    return {
      ...state,
      [jobId]: {
        ...current,
        status: "running",
        started_at: current.started_at ?? event.ts,
      },
    };
  }
  if (event.type === "job_finished") {
    const status = stringField(event.data, "status") ?? "succeeded";
    const message = stringField(event.data, "message");
    const next: JobStatusPatch = {
      ...current,
      status,
      finished_at: event.ts,
      cancel_requested: false,
    };
    if (message !== null) {
      next.message = message;
    }
    if (isRecord(event.data.error)) {
      next.error = event.data.error;
    }
    if (status === "succeeded") {
      next.progress = 100;
    }
    return { ...state, [jobId]: next };
  }
  return state;
}

export function combineEventPatches(
  left: JobEventPatch | undefined,
  right: JobEventPatch | undefined,
): JobEventPatch | undefined {
  if (!left) {
    return right;
  }
  if (!right) {
    return left;
  }
  const leftSequence = left.lastSequence ?? -1;
  const rightSequence = right.lastSequence ?? -1;
  const primary = rightSequence >= leftSequence ? right : left;
  const fallback = primary === right ? left : right;
  return {
    lastSequence: primary.lastSequence ?? fallback.lastSequence,
    progress: primary.progress ?? fallback.progress,
    completed: primary.completed ?? fallback.completed,
    total: primary.total ?? fallback.total,
    currentChapter: primary.currentChapter ?? fallback.currentChapter,
    stats: primary.stats ?? fallback.stats,
    lastEvent: primary.lastEvent ?? fallback.lastEvent,
  };
}

export function mergeActivityJob(
  job: Job,
  statusPatch?: JobStatusPatch,
  eventPatch?: JobEventPatch,
): ActivityJob {
  const patchedStatus = statusPatch?.status;
  let status = job.status;
  if (isTerminalJobStatus(job.status)) {
    status = job.status;
  } else if (patchedStatus && isTerminalJobStatus(patchedStatus)) {
    status = patchedStatus;
  } else if (job.status === "running" || patchedStatus === "running") {
    status = "running";
  } else if (patchedStatus) {
    status = patchedStatus;
  }

  const eventCompleted = eventPatch?.completed;
  const useEventProgress =
    eventCompleted !== undefined && eventCompleted >= job.completed;
  const completed = useEventProgress ? eventCompleted : job.completed;
  const total = useEventProgress
    ? (eventPatch?.total ?? job.total)
    : job.total;
  const rawProgress =
    statusPatch?.progress ??
    (useEventProgress ? eventPatch?.progress : undefined) ??
    job.progress;

  const resultStats = statsFromResult(job.result);
  const stats =
    isTerminalJobStatus(job.status) && resultStats
      ? resultStats
      : (eventPatch?.stats ?? resultStats);

  return {
    ...job,
    status,
    progress: Math.min(100, Math.max(0, rawProgress)),
    completed,
    total,
    message:
      statusPatch?.message !== undefined
        ? statusPatch.message
        : job.message,
    error:
      statusPatch?.error !== undefined
        ? statusPatch.error
        : job.error,
    cancel_requested:
      statusPatch?.cancel_requested ?? job.cancel_requested,
    started_at:
      statusPatch?.started_at !== undefined
        ? statusPatch.started_at
        : job.started_at,
    finished_at:
      statusPatch?.finished_at !== undefined
        ? statusPatch.finished_at
        : job.finished_at,
    currentChapter: isTerminalJobStatus(status)
      ? null
      : (eventPatch?.currentChapter ?? null),
    stats,
    lastEvent: eventPatch?.lastEvent ?? null,
  };
}

function initialStep(type: string): string {
  switch (type) {
    case "check":
      return "Checking the source for updates…";
    case "download":
      return "Preparing download…";
    case "update":
      return "Preparing update…";
    case "retry":
      return "Retrying failed chapters…";
    case "rebuild":
      return "Building EPUB from saved chapters…";
    case "metadata":
      return "Refreshing metadata from the source…";
    default:
      return "Working…";
  }
}

function chapterLine(chapter: CurrentChapter): string {
  const label =
    chapter.ordinal !== null ? `chapter ${chapter.ordinal}` : "chapter";
  switch (chapter.state) {
    case "started":
      return `Downloading ${label}: ${chapter.title}`;
    case "saved":
      return `Saved ${label}: ${chapter.title}`;
    case "skipped":
      return `Cached ${label}: ${chapter.title}`;
    case "failed":
      return chapter.error
        ? `Failed ${label}: ${chapter.title} — ${chapter.error}`
        : `Failed ${label}: ${chapter.title}`;
  }
}

function jobFailure(job: ActivityJob): string | null {
  if (isRecord(job.error)) {
    const error = errorText(job.error);
    if (error) {
      return error;
    }
  }
  if (job.lastEvent?.name === "job_failed") {
    return errorText(job.lastEvent.data.error);
  }
  return null;
}

export function hasMeaningfulCounts(job: ActivityJob): boolean {
  if (!job.stats) {
    return false;
  }
  return (
    job.stats.saved + job.stats.cached + job.stats.failed > 0 ||
    job.total > 0
  );
}

function outcomeStep(
  stats: JobStats | null,
  fallback: string,
): string {
  if (!stats) {
    return fallback;
  }
  return `${stats.saved} saved, ${stats.cached} cached, ${stats.failed} failed.`;
}

function resultStatusStep(job: ActivityJob): string | null {
  if (!isRecord(job.result)) {
    return null;
  }
  const status = stringField(job.result, "status");
  if (!status) {
    return null;
  }
  switch (status) {
    case "up_to_date":
      return "Already up to date.";
    case "complete":
      return "Job completed.";
    case "partial":
      return "Finished with some failed chapters.";
    case "cancelled":
      return "Cancelled; completed chapters already saved were kept.";
    default:
      return status.replace(/_/g, " ");
  }
}

function terminalStep(job: ActivityJob, fallback: string): string {
  if (job.message) {
    return job.message;
  }
  if (job.type === "rebuild") {
    return "EPUB rebuilt from saved chapters.";
  }
  if (job.type === "metadata") {
    return "Metadata refreshed from the source.";
  }
  if (hasMeaningfulCounts(job)) {
    return outcomeStep(job.stats, fallback);
  }
  return resultStatusStep(job) ?? fallback;
}

export function describeCurrentStep(job: ActivityJob): string {
  if (job.status === "queued") {
    return "Waiting to start.";
  }
  if (job.status === "failed") {
    return jobFailure(job) ?? job.message ?? "The job failed.";
  }
  if (job.status === "cancelled") {
    if (job.message && job.message.includes("before it started")) {
      return "Cancelled before it started.";
    }
    return "Cancelled; completed chapters already saved were kept.";
  }
  if (job.status === "succeeded") {
    return terminalStep(job, "Job completed.");
  }
  if (job.status === "partial") {
    return terminalStep(job, "Finished with some failed chapters.");
  }

  const last = job.lastEvent;
  if (last?.name === "job_completed") {
    return "Finishing up…";
  }
  if (last?.name === "job_cancelled") {
    return "Stopping; completed chapters already saved will be kept.";
  }
  if (last?.name === "job_failed") {
    const error = errorText(last.data.error);
    return error ? `Job failed: ${error}` : "Job failed";
  }
  if (job.cancel_requested) {
    if (job.currentChapter) {
      const label =
        job.currentChapter.ordinal !== null
          ? `chapter ${job.currentChapter.ordinal}`
          : "the current chapter";
      return `Cancelling after ${label}: ${job.currentChapter.title}`;
    }
    return "Cancelling after the current chapter…";
  }
  if (job.currentChapter) {
    return chapterLine(job.currentChapter);
  }
  if (last?.name === "job_started") {
    return initialStep(job.type);
  }
  if (last?.name === "index_resolved") {
    const total = numberField(last.data, "total");
    return total !== null
      ? `Resolved ${total} chapters in the index`
      : "Resolved chapter index";
  }
  if (job.message) {
    return job.message;
  }
  return initialStep(job.type);
}

function chapterLogLabel(data: Record<string, unknown>): string {
  const ordinal = numberField(data, "ordinal");
  const title = stringField(data, "title");
  if (ordinal !== null && title) {
    return `chapter ${ordinal}: ${title}`;
  }
  if (title) {
    return `chapter: ${title}`;
  }
  if (ordinal !== null) {
    return `chapter ${ordinal}`;
  }
  return "chapter";
}

function outcomeSummary(label: string, data: Record<string, unknown>): string {
  const saved = numberField(data, "saved");
  const cached = numberField(data, "cached");
  const failed = numberField(data, "failed");
  if (saved !== null && cached !== null && failed !== null) {
    return `${label}: ${saved} saved, ${cached} cached, ${failed} failed`;
  }
  const status = stringField(data, "status");
  if (status) {
    return `${label} (${status.replace(/_/g, " ")})`;
  }
  return label;
}

export function describeLogEntry(entry: JobLogEntry): string {
  const data = entry.data;
  switch (entry.event) {
    case "job_started":
      return "Job started";
    case "index_resolved": {
      const total = numberField(data, "total");
      const selected = numberField(data, "selected");
      if (total !== null) {
        return selected !== null
          ? `Resolved ${total} chapters (${selected} selected)`
          : `Resolved ${total} chapters`;
      }
      const added = numberField(data, "new");
      const removed = numberField(data, "removed");
      const reordered = numberField(data, "reordered");
      if (added !== null || removed !== null || reordered !== null) {
        return `Index diff: ${added ?? 0} new, ${removed ?? 0} removed, ${reordered ?? 0} reordered`;
      }
      return "Resolved chapter index";
    }
    case "chapter_started":
      return `Downloading ${chapterLogLabel(data)}`;
    case "chapter_saved":
      return `Saved ${chapterLogLabel(data)}`;
    case "chapter_skipped":
      return `Using cached ${chapterLogLabel(data)}`;
    case "chapter_failed": {
      const error = errorText(data.error);
      return `Failed ${chapterLogLabel(data)}${error ? ` — ${error}` : ""}`;
    }
    case "job_progress": {
      const completed = numberField(data, "completed");
      const total = numberField(data, "total");
      if (completed !== null && total !== null) {
        return `Progress: ${completed} of ${total} chapters`;
      }
      return "Progress updated";
    }
    case "job_completed":
      return outcomeSummary("Job completed", data);
    case "job_cancelled":
      return outcomeSummary("Job cancelled", data);
    case "job_failed": {
      const error = errorText(data.error);
      return error ? `Job failed: ${error}` : "Job failed";
    }
    default:
      return entry.event.replace(/_/g, " ");
  }
}

const LOG_TIME_FORMAT = new Intl.DateTimeFormat("en-US", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

export function formatLogTime(value: string): string {
  const timestamp = Date.parse(value);
  if (Number.isNaN(timestamp)) {
    return "--:--:--";
  }
  return LOG_TIME_FORMAT.format(timestamp);
}

function parseTimestamp(value: string | null): number | null {
  if (!value) {
    return null;
  }
  const timestamp = Date.parse(value);
  return Number.isNaN(timestamp) ? null : timestamp;
}

export function elapsedMs(job: Job, now: number): number | null {
  const start =
    parseTimestamp(job.started_at) ?? parseTimestamp(job.created_at);
  if (start === null) {
    return null;
  }
  if (job.status === "queued" || job.status === "running") {
    return Math.max(0, now - start);
  }
  const end = parseTimestamp(job.finished_at) ?? now;
  return Math.max(0, end - start);
}

export function estimateEtaMs(job: Job, now: number): number | null {
  if (
    job.status !== "running" ||
    job.cancel_requested ||
    job.total <= 0 ||
    job.completed <= 0 ||
    job.completed >= job.total
  ) {
    return null;
  }
  const start = parseTimestamp(job.started_at);
  if (start === null) {
    return null;
  }
  const elapsed = now - start;
  if (elapsed <= 0) {
    return null;
  }
  const rate = job.completed / elapsed;
  if (!Number.isFinite(rate) || rate <= 0) {
    return null;
  }
  return (job.total - job.completed) / rate;
}

function formatSeconds(totalSeconds: number): string {
  if (totalSeconds < 60) {
    return `${totalSeconds}s`;
  }
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  if (minutes < 60) {
    return `${minutes}m ${String(seconds).padStart(2, "0")}s`;
  }
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  return `${hours}h ${String(remainder).padStart(2, "0")}m`;
}

export function formatElapsed(ms: number): string {
  return formatSeconds(Math.max(0, Math.floor(ms / 1000)));
}

export function formatEta(ms: number): string {
  return formatSeconds(Math.max(1, Math.ceil(ms / 1000)));
}

export function formatJobElapsed(job: Job, now: number): string {
  const elapsed = elapsedMs(job, now);
  return elapsed === null ? "—" : formatElapsed(elapsed);
}

export function formatJobEta(job: Job, now: number): string {
  if (job.status === "queued") {
    return "Waiting";
  }
  if (job.status !== "running") {
    return "—";
  }
  if (job.cancel_requested) {
    return "Stopping after current chapter";
  }
  if (job.total <= 0) {
    return "—";
  }
  if (job.completed >= job.total) {
    return "Finishing…";
  }
  if (job.completed <= 0) {
    return "Estimating…";
  }
  const eta = estimateEtaMs(job, now);
  return eta === null ? "Estimating…" : `~${formatEta(eta)}`;
}
