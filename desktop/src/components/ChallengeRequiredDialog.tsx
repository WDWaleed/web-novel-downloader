import * as Dialog from "@radix-ui/react-dialog";
import { CircleAlert, LoaderCircle, RefreshCw, ShieldAlert, X } from "lucide-react";

import type { JobErrorInfo } from "../lib/job-error";
import { JobDiagnosticsPanel } from "./JobDiagnosticsPanel";

export interface ChallengeState {
  jobId: string;
  error: JobErrorInfo;
}

/**
 * Hand off a `challenge_required` failure to the human-in-the-loop browser
 * verification flow. This build explains the requirement and lets the user
 * retry after verifying in their browser; the guided visible-browser flow
 * lands in M9.4. CAPTCHAs are never solved or automated here.
 */
export function ChallengeRequiredDialog({
  challenge,
  novelTitle,
  busy,
  actionError,
  onClose,
  onRetry,
}: {
  challenge: ChallengeState | null;
  novelTitle: string;
  busy: boolean;
  actionError: string | null;
  onClose: () => void;
  onRetry: () => void;
}) {
  if (!challenge) {
    return null;
  }
  const { error } = challenge;
  const chapterLabel =
    error.chapterOrdinal !== null
      ? `#${error.chapterOrdinal}${error.chapterTitle ? ` — ${error.chapterTitle}` : ""}`
      : error.chapterTitle;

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
        <Dialog.Content className="dialog-content update-dialog challenge-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                Browser verification required
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                The source stopped {novelTitle} because it requires a browser
                verification before it will continue.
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

          <div className="update-challenge-note" role="alert">
            <ShieldAlert aria-hidden="true" />
            <div>
              <strong>{error.message}</strong>
              <p>
                WNDownloader never solves CAPTCHAs automatically. Complete the
                source verification in a browser, then retry. A guided
                visible-browser flow will open from this dialog in the browser
                challenge update.
              </p>
              {chapterLabel ? (
                <p className="challenge-chapter">Stopped at {chapterLabel}</p>
              ) : null}
              {error.code ? (
                <p className="update-error-code">
                  <code>{error.code}</code>
                </p>
              ) : null}
            </div>
          </div>

          <JobDiagnosticsPanel diagnostics={error.diagnostics} />

          {actionError ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{actionError}</p>
            </div>
          ) : null}

          <div className="dialog-actions">
            <Dialog.Close asChild>
              <button
                type="button"
                className="button-secondary"
                disabled={busy}
              >
                Close
              </button>
            </Dialog.Close>
            <button
              type="button"
              className="button-primary"
              onClick={onRetry}
              disabled={busy}
            >
              {busy ? (
                <>
                  <LoaderCircle className="spin" aria-hidden="true" />
                  Retrying…
                </>
              ) : (
                <>
                  <RefreshCw aria-hidden="true" />
                  Retry when verified
                </>
              )}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
