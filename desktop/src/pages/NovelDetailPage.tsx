import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowUpCircle,
  BookOpen,
  CircleAlert,
  Download,
  ExternalLink,
  FolderOpen,
  Hammer,
  ListChecks,
  LoaderCircle,
  Pencil,
  RefreshCw,
  Save,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import {
  checkNovel,
  downloadNovel,
  queryKeys,
  rebuildNovel,
  retryJob,
  retryNovel,
  updateNovel,
  useAllChaptersQuery,
  useJobQuery,
  useNovelQuery,
  usePathsQuery,
} from "../api/queries";
import type { Job, Novel, RebuildOptions } from "../api/types";
import { ChallengeRequiredDialog, type ChallengeState } from "../components/ChallengeRequiredDialog";
import { ChapterPanel } from "../components/ChapterPanel";
import { EditNovelDialog } from "../components/EditNovelDialog";
import { EmptyState } from "../components/EmptyState";
import { JobDiagnosticsPanel } from "../components/JobDiagnosticsPanel";
import { NovelCover } from "../components/NovelCover";
import { RebuildSelectedDialog } from "../components/RebuildSelectedDialog";
import { Skeleton } from "../components/Skeleton";
import { UpdateCheckPanel } from "../components/UpdateCheckPanel";
import {
  UpdateConfirmDialog,
  UpdatePartialDialog,
} from "../components/UpdateDialogs";
import {
  openPath,
  revealPath,
  saveEpubCopy,
} from "../lib/diagnostics";
import { epubCopyName, resolveLibraryPath } from "../lib/epub";
import {
  formatBytes,
  formatDateTime,
  formatRelativeTime,
  pluralize,
} from "../lib/format";
import {
  isChallengeError,
  jobErrorFor,
  type JobDiagnostics,
} from "../lib/job-error";
import { sourceMeta, statusMeta } from "../lib/novel-display";
import {
  diagnosticsForJob,
  failedChapterIdsForJob,
} from "../lib/recovery";
import { supportsUpdateChecks } from "../lib/update-check";

type ActionKind =
  | "check"
  | "download"
  | "update"
  | "retry"
  | "rebuild"
  | "rebuild-selected"
  | "save"
  | "open"
  | "reveal";

interface Notice {
  tone: "success" | "danger";
  text: string;
  jobId?: string;
}

function errorMessage(caught: unknown): string {
  if (caught instanceof ApiError) {
    return caught.message;
  }
  if (caught instanceof Error) {
    return caught.message;
  }
  return "The action could not be completed.";
}

function fileName(path: string): string {
  return path.split(/[\\/]/).pop() || path;
}

function novelDirectory(root: string, novelId: string): string {
  const separator = root.includes("\\") ? "\\" : "/";
  return `${root.replace(/[\\/]+$/, "")}${separator}${novelId}`;
}

function checkInterval(minutes: number): string {
  if (minutes === 1440) {
    return "Daily";
  }
  if (minutes === 10080) {
    return "Weekly";
  }
  if (minutes % 60 === 0) {
    return `Every ${minutes / 60} hours`;
  }
  return `Every ${minutes} minutes`;
}

export function NovelDetailPage() {
  const { novelId } = useParams();
  const queryClient = useQueryClient();
  const novel = useNovelQuery(novelId);
  const chapters = useAllChaptersQuery(novelId);
  const paths = usePathsQuery();
  const [editOpen, setEditOpen] = useState(false);
  const [pending, setPending] = useState<ActionKind | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [updateConfirmOpen, setUpdateConfirmOpen] = useState(false);
  const [updateSubmitting, setUpdateSubmitting] = useState(false);
  const [updateError, setUpdateError] = useState<string | null>(null);
  const [rebuildSelectedOpen, setRebuildSelectedOpen] = useState(false);
  const [rebuildSubmitting, setRebuildSubmitting] = useState(false);
  const [rebuildError, setRebuildError] = useState<string | null>(null);
  const [trackedJobId, setTrackedJobId] = useState<string | null>(null);
  const [trackedRebuildJobId, setTrackedRebuildJobId] = useState<string | null>(
    null,
  );
  const [partialJob, setPartialJob] = useState<Job | null>(null);
  const [partialAction, setPartialAction] = useState<"retry" | "rebuild" | null>(
    null,
  );
  const [partialError, setPartialError] = useState<string | null>(null);
  const [challenge, setChallenge] = useState<ChallengeState | null>(null);
  const [challengeBusy, setChallengeBusy] = useState(false);
  const [challengeError, setChallengeError] = useState<string | null>(null);
  const [lastDiagnostics, setLastDiagnostics] = useState<JobDiagnostics | null>(
    null,
  );
  const trackedJob = useJobQuery(trackedJobId ?? undefined);
  const trackedRebuildJob = useJobQuery(trackedRebuildJobId ?? undefined);

  useEffect(() => {
    const job = trackedJob.data;
    if (!job || !trackedJobId || job.id !== trackedJobId) {
      return;
    }
    const label =
      job.type === "retry"
        ? "Retry"
        : job.type === "download"
          ? "Download"
          : "Update";
    if (job.status === "partial") {
      setPartialJob(job);
      setPartialError(null);
      setTrackedJobId(null);
      setLastDiagnostics(null);
      setNotice({
        tone: "danger",
        text: `${label} partially failed; the previous EPUB was kept.`,
        jobId: job.id,
      });
      if (novelId) {
        void invalidateNovelData(novelId);
      }
      return;
    }
    if (job.status === "succeeded") {
      setNotice({
        tone: "success",
        text:
          job.type === "retry"
            ? "Retry complete."
            : job.result?.status === "up_to_date"
              ? "Update complete — already up to date."
              : `${label} complete.`,
        jobId: job.id,
      });
      setTrackedJobId(null);
      setLastDiagnostics(null);
      if (novelId) {
        void invalidateNovelData(novelId);
      }
      return;
    }
    if (job.status === "failed") {
      const error = jobErrorFor(job);
      if (isChallengeError(error) && error) {
        setChallenge({ jobId: job.id, error });
        setChallengeError(null);
      }
      setNotice({
        tone: "danger",
        text:
          job.message ||
          (isChallengeError(error) && error
            ? error.message
            : `${label} failed.`),
        jobId: job.id,
      });
      setLastDiagnostics(diagnosticsForJob(job));
      setTrackedJobId(null);
      if (novelId) {
        void invalidateNovelData(novelId);
      }
      return;
    }
    if (job.status === "cancelled") {
      setNotice({
        tone: "danger",
        text: `${label} cancelled; completed chapters were kept.`,
        jobId: job.id,
      });
      setTrackedJobId(null);
      setLastDiagnostics(null);
      if (novelId) {
        void invalidateNovelData(novelId);
      }
    }
  }, [trackedJob.data, trackedJobId, novelId]);

  useEffect(() => {
    const job = trackedRebuildJob.data;
    if (!job || !trackedRebuildJobId || job.id !== trackedRebuildJobId) {
      return;
    }
    if (job.status === "succeeded") {
      const result =
        job.result && typeof job.result === "object"
          ? (job.result as Record<string, unknown>)
          : {};
      setLastDiagnostics(null);
      if (result.status === "no_chapters") {
        setNotice({
          tone: "danger",
          text: "No chapters available to rebuild.",
          jobId: job.id,
        });
      } else {
        const chapters =
          typeof result.epub_chapter_count === "number"
            ? ` ${result.epub_chapter_count} ${pluralize(
                result.epub_chapter_count,
                "chapter",
              )} included.`
            : "";
        setNotice({
          tone: "success",
          text: `EPUB rebuilt.${chapters}`,
          jobId: job.id,
        });
      }
      setTrackedRebuildJobId(null);
      if (novelId) {
        void invalidateNovelData(novelId);
      }
      return;
    }
    if (job.status === "failed") {
      setNotice({
        tone: "danger",
        text: job.message || "Rebuild failed; the previous EPUB was kept.",
        jobId: job.id,
      });
      setLastDiagnostics(diagnosticsForJob(job));
      setTrackedRebuildJobId(null);
      if (novelId) {
        void invalidateNovelData(novelId);
      }
      return;
    }
    if (job.status === "cancelled") {
      setNotice({
        tone: "danger",
        text: "Rebuild cancelled; the previous EPUB was kept.",
        jobId: job.id,
      });
      setTrackedRebuildJobId(null);
      setLastDiagnostics(null);
    }
  }, [trackedRebuildJob.data, trackedRebuildJobId, novelId]);

  if (novel.isPending) {
    return (
      <div className="novel-detail-page">
        <DetailSkeleton />
      </div>
    );
  }

  if (novel.isError || !novel.data) {
    const notFound =
      novel.error instanceof ApiError && novel.error.code === "not_found";
    return (
      <div className="novel-detail-page">
        <section className="panel detail-state" role="alert">
          <EmptyState
            icon={CircleAlert}
            title={notFound ? "Novel not found" : "Could not load this novel"}
            description={
              novel.error instanceof Error
                ? novel.error.message
                : "The local service did not return this novel."
            }
            action={
              <div className="detail-state-actions">
                <Link className="button-secondary" to="/">
                  <ArrowLeft aria-hidden="true" />
                  Back to library
                </Link>
                {!notFound ? (
                  <button
                    type="button"
                    className="button-primary"
                    onClick={() => void novel.refetch()}
                  >
                    <RefreshCw aria-hidden="true" />
                    Retry
                  </button>
                ) : null}
              </div>
            }
          />
        </section>
      </div>
    );
  }

  const item = novel.data;
  const status = statusMeta(item.status);
  const source = sourceMeta(item.source);
  const canDiff = supportsUpdateChecks(item);
  const total = item.chapter_count;
  const complete = item.counts.complete ?? 0;
  const removed = item.counts.removed ?? 0;
  const failed = item.counts.failed ?? 0;
  const missing = total === null ? 0 : Math.max(0, total - complete);
  const busy = pending !== null;
  const canCheck = !busy && canDiff;
  const canUpdate = !busy && canDiff && total !== null && total > 0;
  const canDownload =
    !busy && (total === null || total === 0 || missing > 0 || failed > 0);
  const canRebuild = !busy && complete > 0;
  const canRebuildSelected = !busy && (complete > 0 || removed > 0);
  const resolvedEpub = item.epub_path
    ? resolveLibraryPath(paths.data?.library_root, item.epub_path)
    : null;
  const canOpen = !busy && Boolean(resolvedEpub);
  const canSave = !busy && Boolean(resolvedEpub);
  const canReveal = !busy && Boolean(paths.data?.novels_root);

  async function invalidateNovelData(novelId: string) {
    await Promise.all([
      queryClient.invalidateQueries({
        queryKey: queryKeys.novelRoot(novelId),
      }),
      queryClient.invalidateQueries({
        queryKey: queryKeys.chaptersRoot(novelId),
      }),
      queryClient.invalidateQueries({ queryKey: queryKeys.libraryRoot }),
      queryClient.invalidateQueries({ queryKey: queryKeys.jobsRoot }),
    ]);
  }

  async function queueJob(
    kind: ActionKind,
    label: string,
    action: () => Promise<{ id: string }>,
    options: { trackRebuild?: boolean } = {},
  ) {
    if (busy) {
      return;
    }
    setPending(kind);
    setNotice(null);
    setLastDiagnostics(null);
    try {
      const job = await action();
      if (options.trackRebuild) {
        setTrackedRebuildJobId(job.id);
      }
      setNotice({
        tone: "success",
        text: `${label} queued.`,
        jobId: job.id,
      });
      await invalidateNovelData(item.id);
    } catch (caught) {
      setNotice({ tone: "danger", text: errorMessage(caught) });
    } finally {
      setPending(null);
    }
  }

  function openUpdateConfirm() {
    if (busy) {
      return;
    }
    setUpdateError(null);
    setUpdateConfirmOpen(true);
  }

  async function handleConfirmUpdate() {
    if (busy || updateSubmitting) {
      return;
    }
    setUpdateSubmitting(true);
    setUpdateError(null);
    setLastDiagnostics(null);
    try {
      const job = await updateNovel(item.id, { build: true });
      setUpdateConfirmOpen(false);
      setPartialJob(null);
      setPartialError(null);
      setTrackedJobId(job.id);
      setNotice({ tone: "success", text: "Update queued.", jobId: job.id });
      await invalidateNovelData(item.id);
    } catch (caught) {
      setUpdateError(errorMessage(caught));
    } finally {
      setUpdateSubmitting(false);
    }
  }

  async function handleRetryFailedChapters() {
    if (busy) {
      return;
    }
    setPending("retry");
    setNotice(null);
    setLastDiagnostics(null);
    try {
      const job = await retryNovel(item.id, { build: true });
      setTrackedJobId(job.id);
      setNotice({ tone: "success", text: "Retry queued.", jobId: job.id });
      await invalidateNovelData(item.id);
    } catch (caught) {
      setNotice({ tone: "danger", text: errorMessage(caught) });
    } finally {
      setPending(null);
    }
  }

  async function handlePartialAction(kind: "retry" | "rebuild") {
    if (!partialJob || partialAction) {
      return;
    }
    setPartialAction(kind);
    setPartialError(null);
    setLastDiagnostics(null);
    try {
      const failedIds = failedChapterIdsForJob(partialJob);
      const job =
        kind === "retry"
          ? failedIds.length > 0
            ? await retryJob(partialJob.id, {
                chapter_ids: failedIds,
                build: true,
              })
            : await retryNovel(item.id, { build: true })
          : await rebuildNovel(item.id, { build: true });
      setPartialJob(null);
      if (kind === "retry") {
        setTrackedJobId(job.id);
        setNotice({ tone: "success", text: "Retry queued.", jobId: job.id });
      } else {
        setTrackedRebuildJobId(job.id);
        setNotice({ tone: "success", text: "Rebuild queued.", jobId: job.id });
      }
      await invalidateNovelData(item.id);
    } catch (caught) {
      setPartialError(errorMessage(caught));
    } finally {
      setPartialAction(null);
    }
  }

  async function handleChallengeRetry(): Promise<boolean> {
    if (!challenge || challengeBusy) {
      return false;
    }
    setChallengeBusy(true);
    setChallengeError(null);
    setLastDiagnostics(null);
    try {
      const job = await retryJob(challenge.jobId);
      setChallenge(null);
      setTrackedJobId(job.id);
      setNotice({ tone: "success", text: "Retry queued.", jobId: job.id });
      await invalidateNovelData(item.id);
      return true;
    } catch (caught) {
      setChallengeError(errorMessage(caught));
      return false;
    } finally {
      setChallengeBusy(false);
    }
  }

  function openRebuildSelected() {
    if (busy) {
      return;
    }
    setRebuildError(null);
    setRebuildSelectedOpen(true);
  }

  async function handleRebuildSelected(options: RebuildOptions) {
    if (busy || rebuildSubmitting) {
      return;
    }
    setRebuildSubmitting(true);
    setRebuildError(null);
    setLastDiagnostics(null);
    try {
      const job = await rebuildNovel(item.id, options);
      setRebuildSelectedOpen(false);
      setTrackedRebuildJobId(job.id);
      setNotice({ tone: "success", text: "Rebuild queued.", jobId: job.id });
      await invalidateNovelData(item.id);
    } catch (caught) {
      setRebuildError(errorMessage(caught));
    } finally {
      setRebuildSubmitting(false);
    }
  }

  async function handleOpenEpub() {
    if (!resolvedEpub || busy) {
      return;
    }
    setPending("open");
    setNotice(null);
    try {
      await openPath(resolvedEpub);
    } catch (caught) {
      setNotice({ tone: "danger", text: errorMessage(caught) });
    } finally {
      setPending(null);
    }
  }

  async function handleSaveCopy() {
    if (!resolvedEpub || busy) {
      return;
    }
    setPending("save");
    setNotice(null);
    try {
      const destination = await saveEpubCopy(
        resolvedEpub,
        epubCopyName(resolvedEpub),
      );
      if (destination) {
        setNotice({ tone: "success", text: `Saved a copy to ${destination}.` });
      }
    } catch (caught) {
      setNotice({ tone: "danger", text: errorMessage(caught) });
    } finally {
      setPending(null);
    }
  }

  async function handleReveal() {
    const root = paths.data?.novels_root;
    if (!root || busy) {
      return;
    }
    setPending("reveal");
    setNotice(null);
    try {
      await revealPath(novelDirectory(root, item.id));
    } catch (caught) {
      setNotice({ tone: "danger", text: errorMessage(caught) });
    } finally {
      setPending(null);
    }
  }

  function handleSaved(updated: Novel, message = "Metadata saved.") {
    setNotice({ tone: "success", text: message });
    queryClient.setQueryData(queryKeys.novel(updated.id), updated);
    void queryClient.invalidateQueries({ queryKey: queryKeys.libraryRoot });
  }

  return (
    <div className="novel-detail-page">
      <section
        className="panel novel-detail-hero"
        aria-labelledby="novel-detail-title"
      >
        <NovelCover novel={item} className="novel-detail-cover" />

        <div className="novel-detail-main">
          <Link className="detail-back" to="/">
            <ArrowLeft aria-hidden="true" />
            Library
          </Link>

          <div className="novel-detail-heading">
            <div>
              <div className="novel-detail-badges">
                <span className={`badge badge--${source.tone}`}>
                  {source.label}
                </span>
                <span className={`badge badge--${status.tone}`}>
                  {status.label}
                </span>
              </div>
              <h2 id="novel-detail-title" className="novel-detail-title">
                {item.title}
              </h2>
              <p className="novel-detail-author">
                {item.author || "Unknown author"}
              </p>
            </div>
          </div>

          <p className="novel-detail-description">
            {item.description || "No description was provided by the source."}
          </p>

          <dl className="novel-detail-facts">
            <div>
              <dt>Source</dt>
              <dd>
                <a
                  href={item.source_url}
                  target="_blank"
                  rel="noreferrer"
                  className="detail-source-link"
                >
                  {source.label}
                  <ExternalLink aria-hidden="true" />
                </a>
              </dd>
            </div>
            <div>
              <dt>Last checked</dt>
              <dd title={formatDateTime(item.last_checked_at)}>
                {item.last_checked_at
                  ? formatRelativeTime(item.last_checked_at)
                  : "Never"}
              </dd>
            </div>
            <div>
              <dt>Next check</dt>
              <dd>{formatDateTime(item.next_check_at)}</dd>
            </div>
            <div>
              <dt>EPUB</dt>
              <dd title={item.epub_path ?? undefined}>
                {item.epub_path ? (
                  <span className="epub-facts">
                    <span className="epub-facts-name">
                      {fileName(item.epub_path)}
                    </span>
                    <span className="epub-facts-meta">
                      {item.epub_size_bytes !== null
                        ? formatBytes(item.epub_size_bytes)
                        : "Size unknown"}
                      {" · "}
                      {item.epub_chapter_count !== null
                        ? `${item.epub_chapter_count} ${pluralize(
                            item.epub_chapter_count,
                            "chapter",
                          )}`
                        : "Chapter count unknown"}
                      {" · Built "}
                      {item.epub_updated_at
                        ? formatRelativeTime(item.epub_updated_at)
                        : "time unknown"}
                    </span>
                  </span>
                ) : (
                  "Not built yet"
                )}
              </dd>
            </div>
            <div>
              <dt>Auto-update</dt>
              <dd>
                {item.auto_update
                  ? checkInterval(item.check_interval_minutes)
                  : "Off"}
              </dd>
            </div>
          </dl>

          <div className="novel-detail-counts" aria-label="Chapter progress">
            <span className="badge badge--success">
              {complete} complete
            </span>
            {total === null ? (
              <span className="badge badge--muted">
                Total chapters unknown
              </span>
            ) : missing > 0 ? (
              <span className="badge badge--muted">
                {missing} {pluralize(missing, "chapter")} missing
              </span>
            ) : null}
            {failed > 0 ? (
              <span className="badge badge--danger">{failed} failed</span>
            ) : null}
          </div>

          <div className="novel-detail-actions" aria-label="Novel actions">
            <button
              type="button"
              className="button-primary"
              onClick={() =>
                void queueJob("check", "Check", () => checkNovel(item.id))
              }
              disabled={!canCheck}
              title={
                canDiff
                  ? "Check the source for new chapters."
                  : "This source does not support update checks."
              }
            >
              {pending === "check" ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <RefreshCw aria-hidden="true" />
              )}
              Check now
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={() =>
                void queueJob("download", "Download", () =>
                  downloadNovel(item.id, { build: true }),
                )
              }
              disabled={!canDownload}
              title={
                canDownload
                  ? total === null
                    ? "Download chapters sequentially from the source."
                    : "Download chapters that are not complete."
                  : "All indexed chapters are already downloaded."
              }
            >
              {pending === "download" ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <Download aria-hidden="true" />
              )}
              Download missing
            </button>
            {failed > 0 ? (
              <button
                type="button"
                className="button-secondary"
                onClick={() => void handleRetryFailedChapters()}
                disabled={busy}
                title="Retry only failed or missing chapters and rebuild the EPUB."
              >
                {pending === "retry" ? (
                  <LoaderCircle className="spin" aria-hidden="true" />
                ) : (
                  <RefreshCw aria-hidden="true" />
                )}
                Retry failed
              </button>
            ) : null}
            <button
              type="button"
              className="button-secondary"
              onClick={openUpdateConfirm}
              disabled={!canUpdate}
              title={
                canDiff && total !== null && total > 0
                  ? "Check for and download new chapters."
                  : "Updates require update-check support and a known chapter index."
              }
            >
              {pending === "update" ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <ArrowUpCircle aria-hidden="true" />
              )}
              Update
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={() =>
                void queueJob(
                  "rebuild",
                  "Rebuild",
                  () => rebuildNovel(item.id, { build: true }),
                  { trackRebuild: true },
                )
              }
              disabled={!canRebuild}
              title={
                canRebuild
                  ? "Rebuild the EPUB from all complete and retained removed chapters."
                  : "Download at least one chapter before rebuilding."
              }
            >
              {pending === "rebuild" ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <Hammer aria-hidden="true" />
              )}
              Rebuild EPUB
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={openRebuildSelected}
              disabled={!canRebuildSelected}
              title={
                canRebuildSelected
                  ? "Rebuild a chapter range or state into a new EPUB."
                  : "No complete or retained removed chapters are available to rebuild."
              }
            >
              {pending === "rebuild-selected" ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <ListChecks aria-hidden="true" />
              )}
              Rebuild selected
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={() => void handleOpenEpub()}
              disabled={!canOpen}
              title={
                resolvedEpub
                  ? resolvedEpub
                  : "No EPUB has been built for this novel."
              }
            >
              {pending === "open" ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <BookOpen aria-hidden="true" />
              )}
              Open EPUB
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={() => void handleSaveCopy()}
              disabled={!canSave}
              title={
                canSave
                  ? "Save a copy of the current EPUB using the system Save dialog."
                  : "No EPUB has been built for this novel."
              }
            >
              {pending === "save" ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <Save aria-hidden="true" />
              )}
              Save a copy
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={() => void handleReveal()}
              disabled={!canReveal}
              title="Show this novel's folder in Explorer."
            >
              {pending === "reveal" ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <FolderOpen aria-hidden="true" />
              )}
              Reveal files
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={() => setEditOpen(true)}
              disabled={busy}
            >
              <Pencil aria-hidden="true" />
              Edit metadata
            </button>
          </div>

          {notice ? (
            <div
              className={`detail-notice detail-notice--${notice.tone}`}
              role={notice.tone === "danger" ? "alert" : "status"}
            >
              <p>{notice.text}</p>
              {notice.jobId ? (
                <Link to="/activity">View activity</Link>
              ) : null}
            </div>
          ) : null}

          {lastDiagnostics ? (
            <JobDiagnosticsPanel
              diagnostics={lastDiagnostics}
              className="novel-detail-diagnostics"
            />
          ) : null}
        </div>
      </section>

      <UpdateCheckPanel
        novel={item}
        onRetry={() =>
          void queueJob("check", "Check", () => checkNovel(item.id))
        }
        retrying={pending === "check"}
        retryDisabled={busy}
      />

      <ChapterPanel
        novel={item}
        chapters={chapters.data}
        isPending={chapters.isPending}
        isError={chapters.isError}
        errorMessage={
          chapters.error instanceof Error
            ? chapters.error.message
            : undefined
        }
        onRetry={() => void chapters.refetch()}
      />

      <EditNovelDialog
        open={editOpen}
        novel={item}
        onOpenChange={setEditOpen}
        onSaved={handleSaved}
      />

      <UpdateConfirmDialog
        open={updateConfirmOpen}
        novel={item}
        busy={updateSubmitting}
        error={updateError}
        onOpenChange={(open) => {
          if (!updateSubmitting) {
            setUpdateConfirmOpen(open);
            if (!open) {
              setUpdateError(null);
            }
          }
        }}
        onConfirm={() => void handleConfirmUpdate()}
      />

      <UpdatePartialDialog
        job={partialJob}
        busyAction={partialAction}
        error={partialError}
        onClose={() => {
          if (!partialAction) {
            setPartialJob(null);
            setPartialError(null);
          }
        }}
        onRetryFailed={() => void handlePartialAction("retry")}
        onRebuildAnyway={() => void handlePartialAction("rebuild")}
      />

      <ChallengeRequiredDialog
        challenge={challenge}
        novelTitle={item.title}
        busy={challengeBusy}
        actionError={challengeError}
        onClose={() => {
          if (!challengeBusy) {
            setChallenge(null);
            setChallengeError(null);
          }
        }}
        onRetry={() => handleChallengeRetry()}
      />

      <RebuildSelectedDialog
        open={rebuildSelectedOpen}
        novel={item}
        busy={rebuildSubmitting}
        error={rebuildError}
        onOpenChange={(open) => {
          if (!rebuildSubmitting) {
            setRebuildSelectedOpen(open);
            if (!open) {
              setRebuildError(null);
            }
          }
        }}
        onConfirm={(options) => void handleRebuildSelected(options)}
      />
    </div>
  );
}

function DetailSkeleton() {
  return (
    <section className="panel novel-detail-hero" aria-busy="true">
      <p className="sr-only">Loading novel</p>
      <Skeleton className="novel-detail-cover" />
      <div className="novel-detail-main">
        <Skeleton className="h-3 w-24" />
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="h-3 w-1/3" />
        <Skeleton className="h-3 w-full" />
        <Skeleton className="h-3 w-5/6" />
        <div className="novel-detail-actions">
          <Skeleton className="h-9 w-28" />
          <Skeleton className="h-9 w-36" />
          <Skeleton className="h-9 w-24" />
        </div>
      </div>
    </section>
  );
}
