import * as Dialog from "@radix-ui/react-dialog";
import {
  CircleAlert,
  Globe,
  LoaderCircle,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { closeProfileBrowser, openProfileBrowser } from "../api/queries";
import type { JobErrorInfo } from "../lib/job-error";
import { isProfileSource, profileSourceLabel } from "../lib/profiles";
import { JobDiagnosticsPanel } from "./JobDiagnosticsPanel";

export interface ChallengeState {
  jobId: string;
  error: JobErrorInfo;
}

/** Seconds the user has to finish verification before the browser closes. */
export const CHALLENGE_TIMEOUT_SECONDS = 300;

type Stage = "idle" | "opening" | "waiting" | "closing" | "retrying" | "timeout";

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function formatRemaining(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(safe / 60);
  const rest = safe % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

/**
 * Hand a `challenge_required` failure to the human-in-the-loop browser flow.
 *
 * The dialog explains that a visible browser opens on the source's own page,
 * waits while the user completes the verification, and closes that browser
 * before retrying the job. It never opens a browser on its own and never
 * solves or automates CAPTCHAs.
 */
export function ChallengeRequiredDialog({
  challenge,
  novelTitle,
  busy,
  actionError,
  onClose,
  onRetry,
  timeoutSeconds = CHALLENGE_TIMEOUT_SECONDS,
}: {
  challenge: ChallengeState | null;
  novelTitle: string;
  busy: boolean;
  actionError: string | null;
  onClose: () => void;
  onRetry: () => Promise<boolean>;
  timeoutSeconds?: number;
}) {
  const [stage, setStage] = useState<Stage>("idle");
  const [browserError, setBrowserError] = useState<string | null>(null);
  const [remaining, setRemaining] = useState(timeoutSeconds);
  const closingRef = useRef(false);
  const challengeId = challenge?.jobId ?? null;

  useEffect(() => {
    setStage("idle");
    setBrowserError(null);
    setRemaining(timeoutSeconds);
    closingRef.current = false;
  }, [challengeId, timeoutSeconds]);

  const source = challenge?.error.diagnostics?.source?.toLowerCase() ?? null;
  const supportsProfile = isProfileSource(source);
  const sourceLabel = profileSourceLabel(source);

  useEffect(() => {
    if (stage !== "waiting") {
      return;
    }
    const timer = window.setInterval(() => {
      setRemaining((value) => Math.max(0, value - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [stage]);

  const closeBrowserQuietly = useCallback(async () => {
    if (!source || !isProfileSource(source)) {
      return;
    }
    try {
      await closeProfileBrowser(source);
    } catch {
      // Closing is best effort; the user can still retry or reopen.
    }
  }, [source]);

  const handleTimeout = useCallback(async () => {
    if (closingRef.current) {
      return;
    }
    closingRef.current = true;
    setStage("closing");
    await closeBrowserQuietly();
    setStage("timeout");
  }, [closeBrowserQuietly]);

  useEffect(() => {
    if (stage === "waiting" && remaining <= 0) {
      void handleTimeout();
    }
  }, [stage, remaining, handleTimeout]);

  if (!challenge) {
    return null;
  }

  const { error } = challenge;
  const chapterLabel =
    error.chapterOrdinal !== null
      ? `#${error.chapterOrdinal}${error.chapterTitle ? ` — ${error.chapterTitle}` : ""}`
      : error.chapterTitle;
  const waiting =
    stage === "waiting" || stage === "closing" || stage === "retrying";
  const activeBusy =
    busy ||
    stage === "opening" ||
    stage === "closing" ||
    stage === "retrying";

  async function handleOpenBrowser() {
    if (!source || !isProfileSource(source) || activeBusy) {
      return;
    }
    setBrowserError(null);
    closingRef.current = false;
    setStage("opening");
    try {
      const profile = await openProfileBrowser(source);
      if (profile.browser_open) {
        setRemaining(timeoutSeconds);
        setStage("waiting");
      } else {
        setStage("idle");
        setBrowserError(
          "The browser closed before verification could start. Open it again.",
        );
      }
    } catch (caught) {
      setStage("idle");
      setBrowserError(errorMessage(caught));
    }
  }

  async function handleDoneRetry() {
    if (stage === "closing" || stage === "retrying") {
      return;
    }
    setBrowserError(null);
    setStage("retrying");
    await closeBrowserQuietly();
    const ok = await onRetry();
    if (!ok) {
      closingRef.current = false;
      setStage("idle");
    }
  }

  async function handleRetryOnly() {
    if (stage === "closing" || stage === "retrying" || busy) {
      return;
    }
    await onRetry();
  }

  async function handleCloseRequest() {
    if (activeBusy) {
      return;
    }
    if (stage === "waiting") {
      setStage("closing");
      await closeBrowserQuietly();
    }
    setStage("idle");
    onClose();
  }

  return (
    <Dialog.Root
      open
      onOpenChange={(next) => {
        if (!next) {
          void handleCloseRequest();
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
            <button
              type="button"
              className="icon-button"
              aria-label="Close"
              disabled={activeBusy}
              onClick={() => void handleCloseRequest()}
            >
              <X aria-hidden="true" />
            </button>
          </div>

          <div className="update-challenge-note" role="alert">
            <ShieldAlert aria-hidden="true" />
            <div>
              <strong>{error.message}</strong>
              <p>
                WNDownloader never solves CAPTCHAs automatically.{" "}
                {supportsProfile
                  ? `Open the visible ${sourceLabel} browser, complete the verification there yourself, then choose I'm done, retry.`
                  : "Complete the verification in your browser, then retry."}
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

          {supportsProfile && waiting ? (
            <div className="challenge-browser-note" role="status">
              <strong>
                {stage === "waiting"
                  ? "Browser open — complete the verification in the browser window."
                  : "Closing the browser…"}
              </strong>
              <p>
                The browser closes when you choose I&apos;m done, retry or
                Cancel. Time remaining: {formatRemaining(remaining)}.
              </p>
            </div>
          ) : null}

          {stage === "timeout" ? (
            <div className="challenge-browser-note" role="status">
              <strong>
                The browser was closed after the verification timed out.
              </strong>
              <p>
                Open the browser again to finish the verification, or retry if
                you already completed it.
              </p>
            </div>
          ) : null}

          <JobDiagnosticsPanel diagnostics={error.diagnostics} />

          {browserError ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{browserError}</p>
            </div>
          ) : null}

          {actionError ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{actionError}</p>
            </div>
          ) : null}

          <div className="dialog-actions">
            {waiting ? (
              <>
                <button
                  type="button"
                  className="button-secondary"
                  onClick={() => void handleCloseRequest()}
                  disabled={stage === "closing"}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className="button-primary"
                  onClick={() => void handleDoneRetry()}
                  disabled={stage === "closing" || busy}
                >
                  {busy || stage === "retrying" ? (
                    <>
                      <LoaderCircle className="spin" aria-hidden="true" />
                      Retrying…
                    </>
                  ) : (
                    <>
                      <RefreshCw aria-hidden="true" />
                      I&apos;m done, retry
                    </>
                  )}
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  className="button-secondary"
                  onClick={() => void handleCloseRequest()}
                  disabled={activeBusy}
                >
                  Close
                </button>
                <button
                  type="button"
                  className={
                    supportsProfile ? "button-secondary" : "button-primary"
                  }
                  onClick={() => void handleRetryOnly()}
                  disabled={activeBusy}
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
                {supportsProfile ? (
                  <button
                    type="button"
                    className="button-primary"
                    onClick={() => void handleOpenBrowser()}
                    disabled={activeBusy}
                  >
                    {stage === "opening" ? (
                      <>
                        <LoaderCircle className="spin" aria-hidden="true" />
                        Opening browser…
                      </>
                    ) : (
                      <>
                        <Globe aria-hidden="true" />
                        Open browser
                      </>
                    )}
                  </button>
                ) : null}
              </>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
