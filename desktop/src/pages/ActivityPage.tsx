import { useQueryClient } from "@tanstack/react-query";
import {
  ChevronDown,
  CircleAlert,
  CircleX,
  Download,
  FileText,
  History,
  ListTree,
  LoaderCircle,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";

import type { EventStreamMode } from "../api/events";
import {
  queryKeys,
  retryJob,
  useJobHistoryQuery,
  useJobsQuery,
  useLibraryQuery,
  type JobFilters,
  type LibraryFilters,
} from "../api/queries";
import type { Job, JobPage } from "../api/types";
import { useServiceEvents } from "../app/service-events-context";
import { CancelJobDialog } from "../components/CancelJobDialog";
import { ChallengeRequiredDialog } from "../components/ChallengeRequiredDialog";
import { EmptyState } from "../components/EmptyState";
import { JobDiagnosticsPanel } from "../components/JobDiagnosticsPanel";
import { Skeleton } from "../components/Skeleton";
import { pluralize } from "../lib/format";
import type { JobErrorInfo } from "../lib/job-error";
import {
  challengeForJob,
  diagnosticsForJob,
  failedChapterIdsForJob,
  retryActionForJob,
  retryActionLabel,
  type RetryAction,
} from "../lib/recovery";
import {
  applyJobEventToPatch,
  applyServiceEventPatches,
  combineEventPatches,
  describeCurrentStep,
  describeLogEntry,
  formatJobElapsed,
  formatJobEta,
  formatLogTime,
  hasMeaningfulCounts,
  jobLogEntryFromPersisted,
  jobLogEntryFromServiceEvent,
  jobStatusMeta,
  jobTypeLabel,
  mergeActivityJob,
  mergeJobLog,
  patchFromLog,
  type ActivityJob,
  type JobEventPatch,
  type JobLogEntry,
  type JobStatusPatch,
} from "../lib/job-activity";

const JOB_FILTERS: JobFilters = { limit: 200 };
const NOVEL_FILTERS: LibraryFilters = { limit: 200, sort: "updated" };
const EMPTY_JOBS: Job[] = [];
const EMPTY_ENTRIES: JobLogEntry[] = [];
const MAX_LIVE_LOG_ENTRIES = 2_000;

interface StreamMeta {
  label: string;
  detail: string;
  tone: string;
  dot: string;
}

const STREAM_META: Record<EventStreamMode, StreamMeta> = {
  streaming: {
    label: "Live updates",
    detail: "Receiving job progress over the event stream.",
    tone: "success",
    dot: "status-dot--ready",
  },
  polling: {
    label: "Polling fallback",
    detail: "The stream is unavailable, so progress is polled instead.",
    tone: "warning",
    dot: "status-dot--pending",
  },
  connecting: {
    label: "Connecting to event stream",
    detail: "Opening the stream and replaying recent events.",
    tone: "muted",
    dot: "status-dot--pending",
  },
  offline: {
    label: "Event stream offline",
    detail: "The local event stream is unreachable; retrying automatically.",
    tone: "danger",
    dot: "status-dot--failed",
  },
};

function timestampOrder(value: string | null): number {
  if (!value) {
    return 0;
  }
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

function logElementId(jobId: string): string {
  return `job-log-${jobId.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
}

function JobTypeIcon({ type }: { type: string }) {
  if (type === "download") {
    return <Download aria-hidden="true" />;
  }
  if (type === "check" || type === "check_updates" || type === "update") {
    return <RefreshCw aria-hidden="true" />;
  }
  if (type === "retry") {
    return <RotateCcw aria-hidden="true" />;
  }
  return <FileText aria-hidden="true" />;
}

function errorMessage(caught: unknown): string {
  if (caught instanceof Error) {
    return caught.message;
  }
  return "The local service did not respond.";
}

export function ActivityPage() {
  const queryClient = useQueryClient();
  const jobsQuery = useJobsQuery(JOB_FILTERS);
  const libraryQuery = useLibraryQuery(NOVEL_FILTERS);
  const { snapshot, subscribe } = useServiceEvents();

  const [statusPatches, setStatusPatches] = useState<
    Record<string, JobStatusPatch>
  >({});
  const [eventPatches, setEventPatches] = useState<
    Record<string, JobEventPatch>
  >({});
  const [liveLogs, setLiveLogs] = useState<Record<string, JobLogEntry[]>>({});
  const [expandedJobId, setExpandedJobId] = useState<string | null>(null);
  const [cancelTarget, setCancelTarget] = useState<{
    job: ActivityJob;
    novelTitle: string;
  } | null>(null);
  const [notice, setNotice] = useState<{
    tone: "success" | "danger";
    text: string;
  } | null>(null);
  const [retryingJobId, setRetryingJobId] = useState<string | null>(null);
  const [challengeTarget, setChallengeTarget] = useState<{
    job: ActivityJob;
    novelTitle: string;
    error: JobErrorInfo;
  } | null>(null);
  const [challengeError, setChallengeError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    return subscribe((event) => {
      setStatusPatches((current) => {
        const next = applyServiceEventPatches(current, event);
        return next === current ? current : next;
      });

      if (event.type !== "job_event" || !event.job_id) {
        return;
      }
      const jobId = event.job_id;
      const entry = jobLogEntryFromServiceEvent(event);
      if (!entry) {
        return;
      }

      setEventPatches((current) => {
        const previous = current[jobId] ?? {};
        const next = applyJobEventToPatch(previous, entry);
        if (next === previous) {
          return current;
        }
        return { ...current, [jobId]: next };
      });

      setLiveLogs((current) => {
        const previous = current[jobId] ?? EMPTY_ENTRIES;
        const merged = mergeJobLog(previous, entry);
        const next =
          merged.length > MAX_LIVE_LOG_ENTRIES
            ? merged.slice(merged.length - MAX_LIVE_LOG_ENTRIES)
            : merged;
        return { ...current, [jobId]: next };
      });
    });
  }, [subscribe]);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const history = useJobHistoryQuery(expandedJobId ?? undefined);

  useEffect(() => {
    if (
      expandedJobId &&
      jobsQuery.data &&
      !jobsQuery.data.items.some((job) => job.id === expandedJobId)
    ) {
      setExpandedJobId(null);
    }
  }, [expandedJobId, jobsQuery.data]);

  const novelTitles = useMemo(
    () =>
      new Map(
        (libraryQuery.data?.items ?? []).map((novel) => [
          novel.id,
          novel.title,
        ]),
      ),
    [libraryQuery.data],
  );

  const persistedEntries = useMemo(
    () =>
      history.data
        ? history.data.events.map((event) =>
            jobLogEntryFromPersisted(event, history.data.id),
          )
        : EMPTY_ENTRIES,
    [history.data],
  );
  const expandedLiveEntries = expandedJobId
    ? (liveLogs[expandedJobId] ?? EMPTY_ENTRIES)
    : EMPTY_ENTRIES;
  const expandedLog = useMemo(
    () =>
      expandedJobId
        ? mergeJobLog(persistedEntries, expandedLiveEntries)
        : EMPTY_ENTRIES,
    [expandedJobId, persistedEntries, expandedLiveEntries],
  );
  const expandedPatch = useMemo(
    () => (expandedJobId ? patchFromLog(expandedLog) : undefined),
    [expandedJobId, expandedLog],
  );

  const jobs = useMemo(() => {
    const raw = jobsQuery.data?.items ?? EMPTY_JOBS;
    return raw.map((job) => {
      const livePatch = eventPatches[job.id];
      const historyPatch =
        expandedJobId === job.id ? expandedPatch : undefined;
      return mergeActivityJob(
        job,
        statusPatches[job.id],
        combineEventPatches(livePatch, historyPatch),
      );
    });
  }, [
    jobsQuery.data,
    eventPatches,
    statusPatches,
    expandedJobId,
    expandedPatch,
  ]);

  const activeJobs = jobs
    .filter((job) => job.status === "running")
    .sort(
      (left, right) =>
        timestampOrder(left.started_at ?? left.created_at) -
          timestampOrder(right.started_at ?? right.created_at) ||
        left.id.localeCompare(right.id),
    );
  const queuedJobs = jobs
    .filter((job) => job.status === "queued")
    .sort(
      (left, right) =>
        left.priority - right.priority ||
        timestampOrder(left.created_at) - timestampOrder(right.created_at) ||
        left.id.localeCompare(right.id),
    );
  const recentJobs = jobs
    .filter((job) => job.status !== "running" && job.status !== "queued")
    .sort(
      (left, right) =>
        timestampOrder(right.finished_at ?? right.created_at) -
          timestampOrder(left.finished_at ?? left.created_at) ||
        left.id.localeCompare(right.id),
    );

  function novelLabel(novelId: string | null): string {
    if (!novelId) {
      return "All novels";
    }
    return novelTitles.get(novelId) ?? `Novel ${novelId}`;
  }

  function handleCancelled(updated: Job) {
    const target = cancelTarget;
    setCancelTarget(null);
    setStatusPatches((current) => {
      const previous = current[updated.id] ?? {};
      return {
        ...current,
        [updated.id]: {
          ...previous,
          status: updated.status,
          message: updated.message,
          cancel_requested: updated.cancel_requested,
          finished_at: updated.finished_at ?? previous.finished_at,
        },
      };
    });
    queryClient.setQueriesData<JobPage>(
      { queryKey: queryKeys.jobsRoot },
      (current) => {
        if (!current) {
          return current;
        }
        return {
          ...current,
          items: current.items.map((item) =>
            item.id === updated.id ? updated : item,
          ),
        };
      },
    );
    void queryClient.invalidateQueries({ queryKey: queryKeys.jobsRoot });
    if (target) {
      const label = jobTypeLabel(updated.type).toLowerCase();
      setNotice({
        tone: "success",
        text:
          updated.status === "cancelled"
            ? `Cancelled ${label} for ${target.novelTitle}. Completed chapters already saved were kept.`
            : `Cancellation requested for ${target.novelTitle}. The job will stop at the next chapter boundary; completed chapters already saved are kept.`,
      });
    }
  }

  function toggleLog(jobId: string) {
    setExpandedJobId((current) => (current === jobId ? null : jobId));
  }

  function openCancel(job: ActivityJob) {
    setNotice(null);
    setCancelTarget({ job, novelTitle: novelLabel(job.novel_id) });
  }

  async function handleRetryJob(
    job: ActivityJob,
    novelTitle: string,
    action: RetryAction | null,
  ): Promise<string | null> {
    if (retryingJobId) {
      return null;
    }
    setRetryingJobId(job.id);
    setNotice(null);
    try {
      const failedIds = failedChapterIdsForJob(job);
      const queued = await retryJob(
        job.id,
        action === "retry-failed" && failedIds.length > 0
          ? { chapter_ids: failedIds, build: true }
          : {},
      );
      const label = action === "resume" ? "Resume" : "Retry";
      setNotice({
        tone: "success",
        text: `${label} queued for ${novelTitle}. New job ${queued.id}.`,
      });
      void queryClient.invalidateQueries({ queryKey: queryKeys.jobsRoot });
      void queryClient.invalidateQueries({ queryKey: queryKeys.libraryRoot });
      if (job.novel_id) {
        void queryClient.invalidateQueries({
          queryKey: queryKeys.novelRoot(job.novel_id),
        });
        void queryClient.invalidateQueries({
          queryKey: queryKeys.chaptersRoot(job.novel_id),
        });
      }
      return null;
    } catch (caught) {
      const message = errorMessage(caught);
      setNotice({ tone: "danger", text: message });
      return message;
    } finally {
      setRetryingJobId(null);
    }
  }

  function openChallenge(job: ActivityJob, novelTitle: string) {
    const error = challengeForJob(job);
    if (!error) {
      return;
    }
    setNotice(null);
    setChallengeError(null);
    setChallengeTarget({ job, novelTitle, error });
  }

  async function handleChallengeRetry(): Promise<boolean> {
    if (!challengeTarget || retryingJobId) {
      return false;
    }
    setChallengeError(null);
    const error = await handleRetryJob(
      challengeTarget.job,
      challengeTarget.novelTitle,
      "retry",
    );
    if (error === null) {
      setChallengeTarget(null);
      return true;
    }
    setChallengeError(error);
    return false;
  }

  const streamMeta = STREAM_META[snapshot.mode];
  const logState = expandedJobId
    ? {
        id: logElementId(expandedJobId),
        entries: expandedLog,
        loading: history.isLoading,
        error: history.isError
          ? errorMessage(history.error)
          : null,
        onRetry: () => void history.refetch(),
      }
    : null;

  const renderSection = (
    key: string,
    title: string,
    eyebrow: string,
    tone: string,
    sectionJobs: ActivityJob[],
    empty: string,
  ) => (
    <section
      key={key}
      className="panel activity-section"
      aria-labelledby={`activity-${key}-title`}
    >
      <div className="activity-section-heading">
        <div>
          <p className="eyebrow">{eyebrow}</p>
          <h2 id={`activity-${key}-title`} className="panel-title">
            {title}
          </h2>
        </div>
        <span className={`badge badge--${tone}`}>{sectionJobs.length}</span>
      </div>
      {sectionJobs.length === 0 ? (
        <p className="activity-section-empty">{empty}</p>
      ) : (
        <ul className="activity-job-list">
          {sectionJobs.map((job, index) => (
            <JobCard
              key={job.id}
              job={job}
              novelTitle={novelLabel(job.novel_id)}
              now={now}
              queuePosition={key === "queued" ? index + 1 : null}
              expanded={expandedJobId === job.id}
              logId={logElementId(job.id)}
              log={expandedJobId === job.id ? logState : null}
              onToggleLog={() => toggleLog(job.id)}
              onCancel={() => openCancel(job)}
              retrying={retryingJobId === job.id}
              retryBusy={retryingJobId !== null}
              onRetry={(action) =>
                void handleRetryJob(job, novelLabel(job.novel_id), action)
              }
              onReviewChallenge={() =>
                openChallenge(job, novelLabel(job.novel_id))
              }
            />
          ))}
        </ul>
      )}
    </section>
  );

  return (
    <div className="activity-page">
      <section className="panel activity-stream-panel" aria-label="Event stream">
        <div className="activity-stream-copy">
          <p className="eyebrow">Event stream</p>
          <h2 className="panel-title">Live job progress</h2>
          <p className="panel-copy">
            Progress, current chapter, and per-chapter logs update as the local
            service reports new events. If SSE disconnects, the app polls for
            the same events automatically.
          </p>
        </div>
        <div className="activity-stream-status" role="status" aria-live="polite">
          <span className={`badge badge--${streamMeta.tone}`}>
            <span
              className={`activity-stream-dot ${streamMeta.dot}`}
              aria-hidden="true"
            />
            {streamMeta.label}
          </span>
          <p className="activity-stream-detail">
            {snapshot.error ? snapshot.error.message : streamMeta.detail}
          </p>
        </div>
      </section>

      {notice ? (
        <div
          className={`activity-notice activity-notice--${notice.tone}`}
          role="status"
        >
          {notice.text}
        </div>
      ) : null}

      {jobsQuery.isPending ? (
        <ActivitySkeleton />
      ) : jobsQuery.isError ? (
        <section className="panel activity-state" role="alert">
          <EmptyState
            icon={CircleAlert}
            title="Could not load activity"
            description={errorMessage(jobsQuery.error)}
            action={
              <button
                type="button"
                className="button-primary"
                onClick={() => void jobsQuery.refetch()}
              >
                <RefreshCw aria-hidden="true" />
                Retry
              </button>
            }
          />
        </section>
      ) : jobs.length === 0 ? (
        <section className="panel activity-state">
          <EmptyState
            icon={History}
            title="No activity yet"
            description="Queued and recent downloads, update checks, exports, and EPUB rebuilds will appear here."
            action={
              <Link className="button-secondary" to="/">
                Browse library
              </Link>
            }
          />
        </section>
      ) : (
        <div className="activity-sections">
          {renderSection(
            "active",
            "Active",
            "Running now",
            "accent",
            activeJobs,
            "No jobs are running right now.",
          )}
          {renderSection(
            "queued",
            "Queued",
            "Waiting for the worker",
            "muted",
            queuedJobs,
            "The queue is empty.",
          )}
          {renderSection(
            "recent",
            "Recent",
            "Completed and stopped jobs",
            "muted",
            recentJobs,
            "Finished jobs will appear here.",
          )}
        </div>
      )}

      <CancelJobDialog
        job={cancelTarget?.job ?? null}
        novelTitle={cancelTarget?.novelTitle ?? ""}
        onClose={() => setCancelTarget(null)}
        onCancelled={handleCancelled}
      />

      <ChallengeRequiredDialog
        challenge={
          challengeTarget
            ? {
                jobId: challengeTarget.job.id,
                error: challengeTarget.error,
              }
            : null
        }
        novelTitle={challengeTarget?.novelTitle ?? ""}
        busy={
          challengeTarget !== null && retryingJobId === challengeTarget.job.id
        }
        actionError={challengeError}
        onClose={() => {
          if (!retryingJobId) {
            setChallengeTarget(null);
            setChallengeError(null);
          }
        }}
        onRetry={() => handleChallengeRetry()}
      />
    </div>
  );
}

interface JobLogState {
  id: string;
  entries: JobLogEntry[];
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

function JobCard({
  job,
  novelTitle,
  now,
  queuePosition,
  expanded,
  logId,
  log,
  onToggleLog,
  onCancel,
  retrying,
  retryBusy,
  onRetry,
  onReviewChallenge,
}: {
  job: ActivityJob;
  novelTitle: string;
  now: number;
  queuePosition: number | null;
  expanded: boolean;
  logId: string;
  log: JobLogState | null;
  onToggleLog: () => void;
  onCancel: () => void;
  retrying: boolean;
  retryBusy: boolean;
  onRetry: (action: RetryAction | null) => void;
  onReviewChallenge: () => void;
}) {
  const typeLabel = jobTypeLabel(job.type);
  const status = jobStatusMeta(job.status, job.cancel_requested);
  const step = describeCurrentStep(job);
  const progress = Math.round(Math.min(100, Math.max(0, job.progress)));
  const cancellable =
    (job.status === "running" || job.status === "queued") &&
    !job.cancel_requested;
  const cancelling = job.status === "running" && job.cancel_requested;
  const challenge = challengeForJob(job);
  const retryAction = challenge ? null : retryActionForJob(job);
  const diagnostics = diagnosticsForJob(job);
  const chapters =
    job.total > 0
      ? `${job.completed} / ${job.total}`
      : job.status === "queued"
        ? "Waiting"
        : job.type === "check"
          ? "Indexing"
          : "—";

  return (
    <li className="activity-job" data-job-id={job.id} data-job-status={job.status}>
      <article
        className="activity-job-card"
        aria-label={`${typeLabel} for ${novelTitle}`}
      >
        <div className="activity-job-head">
          <div className="activity-job-heading">
            <div className="activity-job-badges">
              <span className="badge badge--accent">
                <JobTypeIcon type={job.type} />
                {typeLabel}
              </span>
              <span className={`badge badge--${status.tone}`}>
                {status.label}
              </span>
              {queuePosition !== null ? (
                <span className="badge badge--muted">
                  Queue #{queuePosition}
                </span>
              ) : null}
            </div>
            <h3 className="activity-job-title">
              {job.novel_id ? (
                <Link to={`/novels/${job.novel_id}`}>{novelTitle}</Link>
              ) : (
                novelTitle
              )}
            </h3>
          </div>

          <div className="activity-job-actions">
            {cancellable || cancelling ? (
              <button
                type="button"
                className="button-secondary activity-cancel-button"
                onClick={onCancel}
                disabled={!cancellable}
                aria-label={
                  cancellable
                    ? `Cancel ${typeLabel} for ${novelTitle}`
                    : undefined
                }
              >
                {cancelling ? (
                  <LoaderCircle className="spin" aria-hidden="true" />
                ) : (
                  <CircleX aria-hidden="true" />
                )}
                {cancelling ? "Cancelling…" : "Cancel"}
              </button>
            ) : null}
            {challenge ? (
              <button
                type="button"
                className="button-secondary activity-challenge-button"
                onClick={onReviewChallenge}
              >
                <ShieldAlert aria-hidden="true" />
                Verify in browser
              </button>
            ) : retryAction ? (
              <button
                type="button"
                className="button-secondary activity-retry-button"
                onClick={() => onRetry(retryAction)}
                disabled={retryBusy}
                aria-label={`${retryActionLabel(retryAction)} ${typeLabel} for ${novelTitle}`}
              >
                {retrying ? (
                  <LoaderCircle className="spin" aria-hidden="true" />
                ) : (
                  <RotateCcw aria-hidden="true" />
                )}
                {retrying ? "Retrying…" : retryActionLabel(retryAction)}
              </button>
            ) : null}
            <button
              type="button"
              className="button-secondary activity-log-toggle"
              aria-expanded={expanded}
              aria-controls={logId}
              onClick={onToggleLog}
            >
              <ListTree aria-hidden="true" />
              {expanded ? "Hide log" : "Show log"}
              <ChevronDown
                className={
                  expanded
                    ? "activity-chevron activity-chevron--open"
                    : "activity-chevron"
                }
                aria-hidden="true"
              />
            </button>
          </div>
        </div>

        <p className="activity-job-step">{step}</p>

        {challenge ? (
          <div className="activity-challenge-note" role="alert">
            <ShieldAlert aria-hidden="true" />
            <p>
              Browser verification required. Complete the source verification
              in a browser, then retry. CAPTCHAs are never solved automatically.
            </p>
          </div>
        ) : null}

        {diagnostics ? (
          <JobDiagnosticsPanel
            diagnostics={diagnostics}
            className="job-diagnostics--card"
          />
        ) : null}

        <div className="activity-progress-row">
          <div
            className="activity-progress"
            role="progressbar"
            aria-label={`${typeLabel} progress for ${novelTitle}`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={progress}
          >
            <span
              className={`activity-progress-fill${
                job.status === "failed" ? " activity-progress-fill--danger" : ""
              }`}
              style={{ width: `${progress}%` }}
            />
          </div>
          <span className="activity-progress-value">{progress}%</span>
        </div>

        <dl className="activity-job-stats">
          <div>
            <dt>Chapters</dt>
            <dd>{chapters}</dd>
          </div>
          <div>
            <dt>Elapsed</dt>
            <dd>{formatJobElapsed(job, now)}</dd>
          </div>
          <div>
            <dt>ETA</dt>
            <dd>{formatJobEta(job, now)}</dd>
          </div>
          {hasMeaningfulCounts(job) && job.stats ? (
            <div>
              <dt>Outcome</dt>
              <dd>
                {job.stats.saved} saved · {job.stats.cached} cached ·{" "}
                {job.stats.failed} failed
              </dd>
            </div>
          ) : null}
        </dl>

        {expanded && log ? <JobLogPanel {...log} /> : null}
      </article>
    </li>
  );
}

function JobLogPanel({
  id,
  entries,
  loading,
  error,
  onRetry,
}: JobLogState) {
  return (
    <section className="activity-log" id={id} aria-label="Chapter log">
      <div className="activity-log-head">
        <div>
          <h4 className="activity-log-title">Chapter log</h4>
          <p className="activity-log-copy">
            Live and persisted events in order, deduplicated by sequence.
          </p>
        </div>
        <span className="badge badge--muted">
          {entries.length} {pluralize(entries.length, "event")}
        </span>
      </div>

      {error ? (
        <div className="activity-log-error" role="alert">
          <p>{error}</p>
          <button type="button" className="button-secondary" onClick={onRetry}>
            <RefreshCw aria-hidden="true" />
            Retry
          </button>
        </div>
      ) : null}

      {loading && entries.length === 0 ? (
        <div className="activity-log-loading" role="status">
          <LoaderCircle className="spin" aria-hidden="true" />
          Loading chapter log…
        </div>
      ) : entries.length === 0 && !error ? (
        <p className="activity-log-empty">No events recorded yet.</p>
      ) : entries.length > 0 ? (
        <ol className="activity-log-list">
          {entries.map((entry) => (
            <li
              key={entry.key}
              className={`activity-log-entry${
                entry.level === "error" ? " activity-log-entry--error" : ""
              }`}
              data-sequence={entry.sequence ?? undefined}
            >
              <time className="activity-log-time" dateTime={entry.timestamp}>
                {formatLogTime(entry.timestamp)}
              </time>
              <span className="activity-log-message">
                {describeLogEntry(entry)}
              </span>
            </li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}

function ActivitySkeleton() {
  return (
    <div className="activity-sections" aria-hidden="true">
      <section className="panel activity-section">
        <div className="skeleton-stack">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-28 w-full" />
          <Skeleton className="h-28 w-full" />
        </div>
      </section>
    </div>
  );
}
