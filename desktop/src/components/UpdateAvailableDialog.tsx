import * as Dialog from "@radix-ui/react-dialog";
import { CircleAlert, Download, LoaderCircle, X } from "lucide-react";

import { useAppUpdate } from "../app/update-context";
import { formatUpdateDate } from "../lib/updater";
import { UpdateProgress } from "./UpdateProgress";

/**
 * Prompt shown when a launch or manual check finds a newer signed release.
 * Displays the release notes, download progress, and install/restart action.
 */
export function UpdateAvailableDialog() {
  const { state, installUpdate, dismissDialog } = useAppUpdate();
  const { phase, version, currentVersion, date, notes, message, progress } =
    state;
  const installing =
    phase === "downloading" || phase === "verifying" || phase === "installing";
  const open =
    state.dialogOpen &&
    Boolean(version) &&
    (phase === "available" || installing || phase === "error");
  if (!open || !version) {
    return null;
  }

  const released = formatUpdateDate(date);
  const installLabel =
    phase === "downloading"
      ? "Downloading…"
      : phase === "verifying"
        ? "Verifying…"
        : phase === "installing"
          ? "Installing…"
          : phase === "error"
            ? "Retry download"
            : "Download and install";

  return (
    <Dialog.Root
      open
      onOpenChange={(next) => {
        if (!next && !installing) {
          dismissDialog();
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content update-dialog app-update-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                Update available
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                WNDownloader {version} is available. You are running{" "}
                {currentVersion ?? "an older version"}.
              </Dialog.Description>
            </div>
            <button
              type="button"
              className="icon-button"
              aria-label="Close"
              disabled={installing}
              onClick={dismissDialog}
            >
              <X aria-hidden="true" />
            </button>
          </div>

          {released ? (
            <p className="update-released">Released {released}</p>
          ) : null}

          <div className="update-notes" aria-label="Release notes">
            {notes?.trim()
              ? notes
              : "No release notes were provided for this version."}
          </div>

          {installing ? (
            <UpdateProgress phase={phase} progress={progress} />
          ) : null}

          {phase === "error" && message ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{message}</p>
            </div>
          ) : null}

          <div className="dialog-actions">
            <button
              type="button"
              className="button-secondary"
              onClick={dismissDialog}
              disabled={installing}
            >
              Later
            </button>
            <button
              type="button"
              className="button-primary"
              onClick={() => void installUpdate()}
              disabled={installing}
            >
              {installing ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <Download aria-hidden="true" />
              )}
              {installLabel}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
