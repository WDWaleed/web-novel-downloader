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
  LoaderCircle,
  Pencil,
  RefreshCw,
} from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import {
  checkNovel,
  downloadNovel,
  queryKeys,
  rebuildNovel,
  updateNovel,
  useAllChaptersQuery,
  useNovelQuery,
  usePathsQuery,
} from "../api/queries";
import type { Novel } from "../api/types";
import { ChapterPanel } from "../components/ChapterPanel";
import { EditNovelDialog } from "../components/EditNovelDialog";
import { EmptyState } from "../components/EmptyState";
import { NovelCover } from "../components/NovelCover";
import { Skeleton } from "../components/Skeleton";
import { UpdateCheckPanel } from "../components/UpdateCheckPanel";
import { openPath, revealPath } from "../lib/diagnostics";
import {
  formatDateTime,
  formatRelativeTime,
  pluralize,
} from "../lib/format";
import { sourceMeta, statusMeta } from "../lib/novel-display";
import { supportsUpdateChecks } from "../lib/update-check";

type ActionKind = "check" | "download" | "update" | "rebuild" | "open" | "reveal";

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
  const failed = item.counts.failed ?? 0;
  const missing = total === null ? 0 : Math.max(0, total - complete);
  const busy = pending !== null;
  const canCheck = !busy && canDiff;
  const canUpdate = !busy && canDiff && total !== null && total > 0;
  const canDownload =
    !busy && (total === null || total === 0 || missing > 0 || failed > 0);
  const canRebuild = !busy && complete > 0;
  const canOpen = !busy && Boolean(item.epub_path);
  const canReveal = !busy && Boolean(paths.data?.novels_root);

  async function queueJob(
    kind: ActionKind,
    label: string,
    action: () => Promise<{ id: string }>,
  ) {
    if (busy) {
      return;
    }
    setPending(kind);
    setNotice(null);
    try {
      const job = await action();
      setNotice({
        tone: "success",
        text: `${label} queued.`,
        jobId: job.id,
      });
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.novelRoot(item.id),
        }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.chaptersRoot(item.id),
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.libraryRoot }),
        queryClient.invalidateQueries({ queryKey: queryKeys.jobsRoot }),
      ]);
    } catch (caught) {
      setNotice({ tone: "danger", text: errorMessage(caught) });
    } finally {
      setPending(null);
    }
  }

  async function handleOpenEpub() {
    if (!item.epub_path || busy) {
      return;
    }
    setPending("open");
    setNotice(null);
    try {
      await openPath(item.epub_path);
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
                {item.epub_path
                  ? `${fileName(item.epub_path)}${
                      item.epub_updated_at
                        ? ` · ${formatRelativeTime(item.epub_updated_at)}`
                        : ""
                    }`
                  : "Not built yet"}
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
            <button
              type="button"
              className="button-secondary"
              onClick={() =>
                void queueJob("update", "Update", () =>
                  updateNovel(item.id, { build: true }),
                )
              }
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
                void queueJob("rebuild", "Rebuild", () =>
                  rebuildNovel(item.id, { build: true }),
                )
              }
              disabled={!canRebuild}
              title={
                canRebuild
                  ? "Rebuild the EPUB from downloaded chapters."
                  : "Download at least one chapter before rebuilding."
              }
            >
              {pending === "rebuild" ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <Hammer aria-hidden="true" />
              )}
              Rebuild
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={() => void handleOpenEpub()}
              disabled={!canOpen}
              title={
                item.epub_path
                  ? item.epub_path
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
