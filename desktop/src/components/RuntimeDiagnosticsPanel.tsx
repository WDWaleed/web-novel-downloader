import { useQueryClient } from "@tanstack/react-query";
import { Download, LoaderCircle } from "lucide-react";
import { useState } from "react";

import {
  queryKeys,
  startChromiumInstall,
  useDiagnosticsQuery,
} from "../api/queries";
import { browserChannelLabel, pandocSourceLabel } from "../lib/runtime";

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

/**
 * Settings panel for the EPUB engine and browser runtime: Pandoc version and
 * source, detected Chrome/Edge channels, and the pinned Playwright Chromium
 * revision with a managed install when no system browser is available.
 */
export function RuntimeDiagnosticsPanel() {
  const queryClient = useQueryClient();
  const diagnosticsQuery = useDiagnosticsQuery();
  const [starting, setStarting] = useState(false);
  const [installError, setInstallError] = useState<string | null>(null);

  const diagnostics = diagnosticsQuery.data;
  const chromium = diagnostics?.browser.chromium;
  const install = chromium?.install;
  const installing = install?.state === "installing";
  const canInstall = Boolean(
    diagnostics &&
      (diagnostics.browser.needs_chromium || chromium?.mismatch),
  );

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

  function chromiumSummary(): string {
    if (!chromium) {
      return "Unknown";
    }
    if (chromium.installed) {
      return `Revision ${chromium.expected_revision} installed`;
    }
    if (chromium.mismatch) {
      return `Revision ${chromium.installed_revision} installed; revision ${chromium.expected_revision} required`;
    }
    return chromium.expected_revision
      ? `Not installed (revision ${chromium.expected_revision} required)`
      : "Not installed";
  }

  return (
    <section className="panel">
      <p className="eyebrow">Runtime</p>
      <h2 className="panel-title">EPUB engine and browsers</h2>
      <p className="panel-copy">
        Pandoc builds EPUBs. Browser sources use an installed Chrome or Edge
        and fall back to the pinned Playwright Chromium.
      </p>
      {diagnosticsQuery.isPending ? (
        <p className="profile-notice">Checking runtime…</p>
      ) : null}
      {diagnosticsQuery.error ? (
        <p className="form-error" role="alert">
          {errorMessage(diagnosticsQuery.error)}
        </p>
      ) : null}
      {diagnostics ? (
        <>
          <dl className="detail-list">
            <div>
              <dt>Pandoc</dt>
              <dd>
                {diagnostics.pandoc.available
                  ? `Pandoc ${diagnostics.pandoc.version} (${pandocSourceLabel(diagnostics.pandoc.source)})`
                  : "Unavailable — EPUB generation is disabled"}
              </dd>
            </div>
            {diagnostics.pandoc.path ? (
              <div>
                <dt>Pandoc path</dt>
                <dd className="break-all">{diagnostics.pandoc.path}</dd>
              </div>
            ) : null}
            <div>
              <dt>Installed browsers</dt>
              <dd>
                {diagnostics.browser.channels.length > 0
                  ? diagnostics.browser.channels
                      .map(browserChannelLabel)
                      .join(", ")
                  : "Neither Chrome nor Edge was found"}
              </dd>
            </div>
            <div>
              <dt>Playwright Chromium</dt>
              <dd>{chromiumSummary()}</dd>
            </div>
          </dl>
          {!diagnostics.epub_available ? (
            <p className="profile-result is-warning" role="alert">
              EPUB generation is unavailable:{" "}
              {diagnostics.pandoc.error ?? "Pandoc 3.x was not found."}
            </p>
          ) : null}
          {chromium?.mismatch ? (
            <p className="profile-result is-warning">
              Installed Chromium revision {chromium.installed_revision} does not
              match the revision Playwright expects (
              {chromium.expected_revision}).
            </p>
          ) : null}
          {canInstall ? (
            <div className="runtime-install">
              <button
                type="button"
                className="button-secondary"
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
                  : chromium?.expected_revision
                    ? `Install Chromium (revision ${chromium.expected_revision})`
                    : "Install Chromium"}
              </button>
            </div>
          ) : null}
          {install && install.state !== "idle" ? (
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
            <p className="form-error" role="alert">
              {installError}
            </p>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
