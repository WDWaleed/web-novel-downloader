import { FileText, LoaderCircle } from "lucide-react";
import { useState } from "react";

import { openPath } from "../lib/diagnostics";
import type { JobDiagnostics } from "../lib/job-error";

function valueOrDash(value: string | null): string {
  return value ?? "Unavailable";
}

/**
 * Render the allowlisted support diagnostics attached to a failed job.
 * Paths and URLs are shown as plain text; only the log file can be opened.
 */
export function JobDiagnosticsPanel({
  diagnostics,
  className,
}: {
  diagnostics: JobDiagnostics | null;
  className?: string;
}) {
  const [opening, setOpening] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!diagnostics) {
    return null;
  }

  async function openLog() {
    if (!diagnostics?.logPath || opening) {
      return;
    }
    setOpening(true);
    setError(null);
    try {
      await openPath(diagnostics.logPath);
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : "The service log could not be opened.",
      );
    } finally {
      setOpening(false);
    }
  }

  return (
    <div
      className={`job-diagnostics${className ? ` ${className}` : ""}`}
      role="group"
      aria-label="Failure diagnostics"
    >
      <dl className="job-diagnostics-list">
        <div>
          <dt>Job ID</dt>
          <dd>
            <code>{valueOrDash(diagnostics.jobId)}</code>
          </dd>
        </div>
        <div>
          <dt>Source</dt>
          <dd>{valueOrDash(diagnostics.source)}</dd>
        </div>
        <div>
          <dt>Failing URL</dt>
          <dd>
            <code>{valueOrDash(diagnostics.url)}</code>
          </dd>
        </div>
        <div>
          <dt>Error code</dt>
          <dd>
            <code>{valueOrDash(diagnostics.code)}</code>
          </dd>
        </div>
        <div>
          <dt>Log path</dt>
          <dd>
            <code>{valueOrDash(diagnostics.logPath)}</code>
          </dd>
        </div>
      </dl>
      {diagnostics.logPath ? (
        <div className="job-diagnostics-actions">
          <button
            type="button"
            className="button-secondary"
            onClick={() => void openLog()}
            disabled={opening}
          >
            {opening ? (
              <LoaderCircle className="spin" aria-hidden="true" />
            ) : (
              <FileText aria-hidden="true" />
            )}
            {opening ? "Opening…" : "Open log"}
          </button>
        </div>
      ) : null}
      {error ? (
        <p className="job-diagnostics-error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
