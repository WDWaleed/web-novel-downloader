import * as Dialog from "@radix-ui/react-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Download, LoaderCircle } from "lucide-react";
import { useState } from "react";

import {
  queryKeys,
  startChromiumInstall,
  useDiagnosticsQuery,
} from "../api/queries";

const DISMISS_KEY = "wndownloader.browser-prompt-dismissed";

function readDismissed(): string | null {
  try {
    return window.sessionStorage.getItem(DISMISS_KEY);
  } catch {
    return null;
  }
}

function writeDismissed(value: string): void {
  try {
    window.sessionStorage.setItem(DISMISS_KEY, value);
  } catch {
    // Session storage can be unavailable in locked-down webviews.
  }
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/**
 * First-run prompt shown only when neither Chrome nor Edge is installed and
 * the pinned Playwright Chromium is missing. The user can install the pinned
 * Chromium build (whose revision is verified by the service) or dismiss it
 * for this session; Settings keeps the controls available either way.
 */
export function BrowserProvisioningPrompt() {
  const queryClient = useQueryClient();
  const diagnosticsQuery = useDiagnosticsQuery();
  const [dismissed, setDismissed] = useState<string | null>(() =>
    readDismissed(),
  );
  const [starting, setStarting] = useState(false);
  const [installError, setInstallError] = useState<string | null>(null);

  const diagnostics = diagnosticsQuery.data;
  if (!diagnostics) {
    return null;
  }
  const chromium = diagnostics.browser.chromium;
  const expected = chromium.expected_revision ?? "unknown";
  const install = chromium.install;
  const installing = install.state === "installing";
  if (!diagnostics.browser.needs_chromium || dismissed === expected) {
    return null;
  }

  function dismiss() {
    writeDismissed(expected);
    setDismissed(expected);
  }

  async function handleInstall() {
    if (starting || installing) {
      return;
    }
    setStarting(true);
    setInstallError(null);
    try {
      await startChromiumInstall();
      await queryClient.invalidateQueries({ queryKey: queryKeys.diagnostics });
    } catch (caught) {
      setInstallError(errorMessage(caught));
    } finally {
      setStarting(false);
    }
  }

  return (
    <Dialog.Root
      open
      onOpenChange={(next) => {
        if (!next && !installing) {
          dismiss();
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="dialog-overlay" />
        <Dialog.Content className="dialog-content runtime-prompt-dialog">
          <div className="dialog-heading">
            <div>
              <Dialog.Title className="dialog-title">
                Install a browser for browser sources?
              </Dialog.Title>
              <Dialog.Description className="dialog-description">
                No Chrome or Edge installation was found on this PC. Fenrir
                Realm and Royal Road open a browser for verification and
                profile setup.
              </Dialog.Description>
            </div>
          </div>

          <p className="panel-copy">
            WNDownloader can run the pinned Playwright Chromium download
            (revision {expected}, about 150 MB) and verify the installed
            revision. You can also install Chrome or Edge yourself and restart
            the service.
          </p>

          {install.state !== "idle" ? (
            <p
              className={
                install.state === "succeeded"
                  ? "profile-result is-ok"
                  : install.state === "failed"
                    ? "profile-result is-warning"
                    : "profile-result"
              }
              role={install.state === "failed" ? "alert" : "status"}
            >
              {install.message}
            </p>
          ) : null}

          {installError ? (
            <div className="add-error" role="alert">
              <CircleAlert aria-hidden="true" />
              <p>{installError}</p>
            </div>
          ) : null}

          <div className="dialog-actions">
            <button
              type="button"
              className="button-secondary"
              onClick={dismiss}
              disabled={installing}
            >
              Not now
            </button>
            <button
              type="button"
              className="button-primary"
              onClick={() => void handleInstall()}
              disabled={starting || installing}
            >
              {installing ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <Download aria-hidden="true" />
              )}
              {installing
                ? "Installing Chromium…"
                : install.state === "failed"
                  ? "Retry install"
                  : "Install Chromium"}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
