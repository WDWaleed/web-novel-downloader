import * as Dialog from "@radix-ui/react-dialog";
import {
  CircleAlert,
  Hammer,
  LoaderCircle,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";

import type { Job, Novel } from "../api/types";
import { pluralize } from "../lib/format";
import { jobErrorFor } from "../lib/job-error";
import {
  parseFailedChapters,
  updateResultForNovel,
} from "../lib/update-check";
import { JobDiagnosticsPanel } from "./JobDiagnosticsPanel";

interface UpdateConfirmDialogProps {
  open: boolean;
  novel: Novel;
  busy: boolean;
  error: string | null;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
}

function knownNewChapterCount(novel: Novel): number | null {
  const result = updateResultForNovel(novel);
  if (!result) {
    return null;
  }
  return Math.max(result.counts.new, result.newChapters.length);
}

/**
 * Confirm a delta update before queueing it. The sheet explains that only new
 * or incomplete chapters are downloaded and that the EPUB is recompiled from
 * all existing plus new chapters, keeping the previous EPUB if anything fails.
 */
export function UpdateConfirmDialog({
  open,
  novel,
  busy,
  error,
  onOpenChange,
  onConfirm,
}: UpdateConfirmDialogProps) {
  const newCount = knownNewChapterCount(novel);
  const estimate =
    newCount === null
      ? "Source diff + EPUB rebuild"
      : newCount > 0
        ? `${newCount} ${pluralize(newCount, "chapter")} to download + 1 EPUB rebuild`
        : "Source diff + 1 EPUB rebuild";

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!busy) {
          onOpenChange(next);
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content update-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                Update {novel.title}?
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                Check the source for new chapters, skip chapters that are
                already complete, and rebuild the EPUB.
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                className="icon-button"
                aria-label="Close"
                disabled={busy}
              >
                <X aria-hidden="true" />
              </button>
            </Dialog.Close>
          </div>

          <dl className="update-summary">
            <div>
              <dt>New chapters</dt>
              <dd>
                {newCount === null
                  ? "Checked against the source first"
                  : newCount > 0
                    ? `${newCount} new ${pluralize(newCount, "chapter")}`
                    : "None expected since the last check"}
              </dd>
            </div>
            <div>
              <dt>Estimated work</dt>
              <dd>{estimate}</dd>
            </div>
            <div>
              <dt>Rebuild rule</dt>
              <dd>
                <strong>All existing + new</strong> chapters are rebuilt in
                ordinal order, including retained removed chapters.
              </dd>
            </div>
          </dl>

          <div className="cancel-keep-note">
            <strong>Your current EPUB stays safe.</strong>
            <span>
              The EPUB is rebuilt after the downloads finish. If any new
              chapter fails, the previous EPUB is kept and the job is marked
              partial.
            </span>
          </div>

          {error ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{error}</p>
            </div>
          ) : null}

          <div className="dialog-actions">
            <Dialog.Close asChild>
              <button
                type="button"
                className="button-secondary"
                disabled={busy}
              >
                Cancel
              </button>
            </Dialog.Close>
            <button
              type="button"
              className="button-primary"
              onClick={onConfirm}
              disabled={busy}
            >
              {busy ? (
                <>
                  <LoaderCircle className="spin" aria-hidden="true" />
                  Starting…
                </>
              ) : (
                <>
                  <RefreshCw aria-hidden="true" />
                  Start update
                </>
              )}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function resultRecord(job: Job): Record<string, unknown> {
  return job.result && typeof job.result === "object" ? job.result : {};
}

interface UpdatePartialDialogProps {
  job: Job | null;
  busyAction: "retry" | "rebuild" | null;
  error: string | null;
  onClose: () => void;
  onRetryFailed: () => void;
  onRebuildAnyway: () => void;
}

/**
 * Offer recovery choices after a partial update. The previous EPUB is kept
 * until the user retries the failed chapters or explicitly rebuilds anyway
 * from the chapters that are already complete on disk.
 */
export function UpdatePartialDialog({
  job,
  busyAction,
  error,
  onClose,
  onRetryFailed,
  onRebuildAnyway,
}: UpdatePartialDialogProps) {
  if (!job) {
    return null;
  }
  const result = resultRecord(job);
  const failedChapters = parseFailedChapters(result.failed_chapters);
  const failedCount =
    typeof result.failed === "number"
      ? result.failed
      : failedChapters.length;
  const failedLabel = `${failedCount} new ${pluralize(failedCount, "chapter")}`;
  const retained =
    typeof result.retained_epub === "string" && result.retained_epub.length > 0;
  const isRetry = job.type === "retry";
  const diagnostics =
    jobErrorFor(job)?.diagnostics ??
    failedChapters.find((chapter) => chapter.diagnostics)?.diagnostics ??
    null;
  const challenge =
    jobErrorFor(job)?.code === "challenge_required" ||
    failedChapters.some((chapter) => chapter.errorCode === "challenge_required");

  return (
    <Dialog.Root
      open
      onOpenChange={(next) => {
        if (!next && !busyAction) {
          onClose();
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content update-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                {isRetry ? "Retry partially failed" : "Update partially failed"}
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                {failedLabel} could not be downloaded. The job was marked
                partial and{" "}
                {retained
                  ? "the previous EPUB was kept."
                  : "no EPUB was replaced."}
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                className="icon-button"
                aria-label="Close"
                disabled={Boolean(busyAction)}
              >
                <X aria-hidden="true" />
              </button>
            </Dialog.Close>
          </div>

          {failedChapters.length > 0 ? (
            <ul className="update-failed-list">
              {failedChapters.map((chapter) => (
                <li key={chapter.chapterId}>
                  <span>
                    {chapter.ordinal !== null
                      ? `#${chapter.ordinal} — ${chapter.title}`
                      : chapter.title}
                  </span>
                  {chapter.errorMessage ? (
                    <small>{chapter.errorMessage}</small>
                  ) : null}
                  {chapter.errorCode ? (
                    <code className="update-failed-code">
                      {chapter.errorCode}
                    </code>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}

          {challenge ? (
            <div className="update-challenge-note" role="alert">
              <ShieldAlert aria-hidden="true" />
              <div>
                <strong>Browser verification required</strong>
                <p>
                  The source asked for a browser verification. Complete it in a
                  browser, then retry the failed chapters. CAPTCHAs are never
                  solved automatically.
                </p>
              </div>
            </div>
          ) : null}

          <JobDiagnosticsPanel diagnostics={diagnostics} />

          <div className="cancel-keep-note">
            <strong>Chapters that already saved stay in the library.</strong>
            <span>
              Retry failed downloads only the missing chapters and rebuilds the
              EPUB. Rebuild anyway recompiles all complete local chapters
              immediately, including the ones just saved.
            </span>
          </div>

          {error ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{error}</p>
            </div>
          ) : null}

          <div className="dialog-actions">
            <Dialog.Close asChild>
              <button
                type="button"
                className="button-secondary"
                disabled={Boolean(busyAction)}
              >
                Close
              </button>
            </Dialog.Close>
            <button
              type="button"
              className="button-secondary"
              onClick={onRebuildAnyway}
              disabled={Boolean(busyAction)}
            >
              {busyAction === "rebuild" ? (
                <>
                  <LoaderCircle className="spin" aria-hidden="true" />
                  Rebuilding…
                </>
              ) : (
                <>
                  <Hammer aria-hidden="true" />
                  Rebuild anyway
                </>
              )}
            </button>
            <button
              type="button"
              className="button-primary"
              onClick={onRetryFailed}
              disabled={Boolean(busyAction)}
            >
              {busyAction === "retry" ? (
                <>
                  <LoaderCircle className="spin" aria-hidden="true" />
                  Retrying…
                </>
              ) : (
                <>
                  <RefreshCw aria-hidden="true" />
                  Retry failed
                </>
              )}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
