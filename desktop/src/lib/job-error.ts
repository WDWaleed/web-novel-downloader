/**
 * Safe, allowlisted parsing of job errors and support diagnostics.
 *
 * Service errors can carry arbitrary nested details; the UI renders only the
 * documented diagnostic fields and never cookies, headers, or chapter prose.
 */
export interface JobDiagnostics {
  jobId: string | null;
  source: string | null;
  url: string | null;
  code: string | null;
  logPath: string | null;
}

export interface JobErrorInfo {
  code: string | null;
  message: string;
  retryable: boolean;
  diagnostics: JobDiagnostics | null;
  chapterId: string | null;
  chapterOrdinal: number | null;
  chapterTitle: string | null;
}

type UnknownRecord = Record<string, unknown>;

function isRecord(value: unknown): value is UnknownRecord {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function stringValue(value: unknown): string | null {
  return typeof value === "string" && value.trim().length > 0
    ? value.trim()
    : null;
}

function numberValue(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/** Parse only the five allowlisted support fields from a diagnostics block. */
export function parseJobDiagnostics(value: unknown): JobDiagnostics | null {
  if (!isRecord(value)) {
    return null;
  }
  const diagnostics: JobDiagnostics = {
    jobId: stringValue(value.job_id),
    source: stringValue(value.source),
    url: stringValue(value.url),
    code: stringValue(value.code),
    logPath: stringValue(value.log_path),
  };
  const hasValue = Object.values(diagnostics).some((item) => item !== null);
  return hasValue ? diagnostics : null;
}

export function parseJobError(value: unknown): JobErrorInfo | null {
  if (typeof value === "string" && value.trim().length > 0) {
    return {
      code: null,
      message: value.trim(),
      retryable: false,
      diagnostics: null,
      chapterId: null,
      chapterOrdinal: null,
      chapterTitle: null,
    };
  }
  if (!isRecord(value)) {
    return null;
  }
  const details = isRecord(value.details) ? value.details : null;
  const diagnostics = parseJobDiagnostics(details?.diagnostics);
  return {
    code: stringValue(value.code),
    message: stringValue(value.message) ?? "The job failed.",
    retryable: value.retryable === true,
    diagnostics,
    chapterId: stringValue(details?.chapter_id),
    chapterOrdinal: numberValue(details?.ordinal),
    chapterTitle: stringValue(details?.title),
  };
}

/**
 * Read an error from the persisted job row or, for live jobs, from the
 * terminal `job_failed` engine event.
 */
export function jobErrorFor(job: {
  error?: unknown;
  lastEvent?: { name: string; data: Record<string, unknown> } | null;
}): JobErrorInfo | null {
  const fromJob = parseJobError(job.error);
  if (fromJob) {
    return fromJob;
  }
  if (job.lastEvent?.name === "job_failed") {
    return parseJobError(job.lastEvent.data.error);
  }
  return null;
}

export function isChallengeError(error: JobErrorInfo | null): boolean {
  return error?.code === "challenge_required";
}
