import type { Job } from "../api/types";
import {
  jobErrorFor,
  type JobDiagnostics,
  type JobErrorInfo,
} from "./job-error";
import { parseFailedChapters, type FailedChapterEntry } from "./update-check";

export type RetryAction = "retry-failed" | "resume" | "retry";

type RetryableJob = Pick<Job, "status" | "novel_id"> & {
  error?: unknown;
  result?: unknown;
  lastEvent?: { name: string; data: Record<string, unknown> } | null;
};

/** Read only real source chapter IDs from a job's failed chapter list. */
export function failedChapterIdsForJob(job: {
  result?: unknown;
}): string[] {
  if (!job.result || typeof job.result !== "object") {
    return [];
  }
  const result = job.result as Record<string, unknown>;
  const ids: string[] = [];
  for (const entry of parseFailedChapters(result.failed_chapters)) {
    const id = entry.explicitId?.trim();
    if (id && !ids.includes(id)) {
      ids.push(id);
    }
  }
  return ids;
}

export function failedChaptersForJob(job: {
  result?: unknown;
}): FailedChapterEntry[] {
  if (!job.result || typeof job.result !== "object") {
    return [];
  }
  const result = job.result as Record<string, unknown>;
  return parseFailedChapters(result.failed_chapters);
}

export function challengeChapterForJob(job: {
  result?: unknown;
}): FailedChapterEntry | null {
  return (
    failedChaptersForJob(job).find(
      (entry) => entry.errorCode === "challenge_required",
    ) ?? null
  );
}

/**
 * Decide how a finished job can be recovered:
 * - partial jobs retry only their failed chapter IDs;
 * - cancelled or restart-interrupted jobs resume the same type and payload;
 * - other failed jobs retry after the cause is addressed.
 */
export function retryActionForJob(job: RetryableJob): RetryAction | null {
  if (!job.novel_id) {
    return null;
  }
  if (job.status === "partial") {
    return "retry-failed";
  }
  if (job.status === "cancelled") {
    return "resume";
  }
  if (job.status === "failed") {
    const error = jobErrorFor(job);
    return error?.code === "job_interrupted" ? "resume" : "retry";
  }
  return null;
}

export function retryActionLabel(action: RetryAction): string {
  switch (action) {
    case "retry-failed":
      return "Retry failed";
    case "resume":
      return "Resume";
    case "retry":
      return "Retry";
  }
}

export function challengeForJob(job: RetryableJob): JobErrorInfo | null {
  const error = jobErrorFor(job);
  return error?.code === "challenge_required" ? error : null;
}

/** Safe allowlisted diagnostics from the job error or its failed chapters. */
export function diagnosticsForJob(job: {
  error?: unknown;
  result?: unknown;
  lastEvent?: { name: string; data: Record<string, unknown> } | null;
}): JobDiagnostics | null {
  const fromError = jobErrorFor(job)?.diagnostics;
  if (fromError) {
    return fromError;
  }
  for (const chapter of failedChaptersForJob(job)) {
    if (chapter.diagnostics) {
      return chapter.diagnostics;
    }
  }
  return null;
}
