import * as Dialog from "@radix-ui/react-dialog";
import { CircleAlert, CircleX, LoaderCircle, X } from "lucide-react";
import { useEffect, useState } from "react";

import { ApiError } from "../api/client";
import { cancelJob } from "../api/queries";
import type { Job } from "../api/types";
import type { ActivityJob } from "../lib/job-activity";
import { jobTypeLabel } from "../lib/job-activity";

function messageFor(caught: unknown): string {
  if (caught instanceof ApiError) {
    return caught.message;
  }
  if (caught instanceof Error) {
    return caught.message;
  }
  return "The cancellation request could not be sent.";
}

/**
 * Confirm cooperative cancellation and explain that already-saved chapters
 * stay in the library. Running jobs stop at a chapter boundary; queued jobs
 * are cancelled before they ever start.
 */
export function CancelJobDialog({
  job,
  novelTitle,
  onClose,
  onCancelled,
}: {
  job: ActivityJob | null;
  novelTitle: string;
  onClose: () => void;
  onCancelled: (updated: Job) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const jobId = job?.id ?? null;

  useEffect(() => {
    if (jobId === null) {
      return;
    }
    setBusy(false);
    setError(null);
  }, [jobId]);

  if (!job) {
    return null;
  }

  const queued = job.status === "queued";
  const typeLabel = jobTypeLabel(job.type);
  const description = queued
    ? `Cancel this ${typeLabel} for ${novelTitle} before it starts? It is still waiting in the queue, so no chapter work begins. Completed chapters already saved are kept.`
    : `Stop this ${typeLabel} for ${novelTitle}? The job stops after the current chapter finishes. Completed chapters already saved are kept; only remaining work is skipped.`;

  async function handleConfirm() {
    if (!job || busy) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const updated = await cancelJob(job.id);
      onCancelled(updated);
    } catch (caught) {
      setError(messageFor(caught));
      setBusy(false);
    }
  }

  return (
    <Dialog.Root
      open
      onOpenChange={(next) => {
        if (!next && !busy) {
          onClose();
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content cancel-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">Cancel job?</Dialog.Title>
              <Dialog.Description className="dialog-description">
                {description}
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

          <div className="cancel-keep-note">
            <strong>Completed chapters stay saved.</strong>
            <span>
              {queued
                ? "Queued jobs stop before downloading anything."
                : "Work stops at the next chapter boundary; the current chapter may finish first."}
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
                {queued ? "Keep queued" : "Keep running"}
              </button>
            </Dialog.Close>
            <button
              type="button"
              className="button-danger"
              onClick={() => void handleConfirm()}
              disabled={busy}
            >
              {busy ? (
                <>
                  <LoaderCircle className="spin" aria-hidden="true" />
                  Cancelling…
                </>
              ) : (
                <>
                  <CircleX aria-hidden="true" />
                  Cancel job
                </>
              )}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
