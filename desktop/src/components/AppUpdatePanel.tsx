import { Download, RefreshCw } from "lucide-react";

import { useAppUpdate } from "../app/update-context";
import { formatUpdateDate } from "../lib/updater";
import { UpdateProgress } from "./UpdateProgress";

function statusText(
  phase: string,
  currentVersion: string | null,
  version: string | null,
  message: string | null,
): string {
  switch (phase) {
    case "checking":
      return "Checking for updates…";
    case "up_to_date":
      return message ?? "WNDownloader is up to date.";
    case "available":
      return version
        ? `Version ${version} is available.`
        : "An update is available.";
    case "downloading":
      return "Downloading the update…";
    case "verifying":
      return "Verifying the update signature…";
    case "installing":
      return "Installing the update…";
    case "error":
      return "The update check failed.";
    case "unavailable":
      return "Updates are unavailable in this build.";
    default:
      return currentVersion
        ? "Not checked yet."
        : "Updates are checked on launch.";
  }
}

/**
 * Settings panel for application updates: current version, manual check,
 * release notes, download progress, and the install/restart action.
 */
export function AppUpdatePanel() {
  const { state, checkForUpdates, installUpdate } = useAppUpdate();
  const { phase, currentVersion, version, date, notes, message, progress } =
    state;
  const checking = phase === "checking";
  const installing =
    phase === "downloading" || phase === "verifying" || phase === "installing";
  const released = formatUpdateDate(date);
  const showAvailable = phase === "available" && Boolean(version);

  return (
    <section className="panel">
      <p className="eyebrow">Application</p>
      <h2 className="panel-title">App updates</h2>
      <p className="panel-copy">
        WNDownloader checks GitHub Releases on launch and at most once every 24
        hours. Updates must carry a valid signature before they are installed.
      </p>

      <dl className="detail-list">
        <div>
          <dt>Current version</dt>
          <dd>{currentVersion ?? "Unknown"}</dd>
        </div>
        <div>
          <dt>Status</dt>
          <dd>{statusText(phase, currentVersion, version, message)}</dd>
        </div>
      </dl>

      <button
        type="button"
        className="button-secondary"
        onClick={() => void checkForUpdates(true)}
        disabled={checking || installing}
      >
        <RefreshCw
          aria-hidden="true"
          className={checking ? "spin" : undefined}
        />
        {checking ? "Checking for updates…" : "Check for updates"}
      </button>

      {showAvailable && version ? (
        <div className="update-available">
          <p className="profile-result is-ok">
            Version {version} is available
            {released ? ` (released ${released})` : ""}.
          </p>
          <div className="update-notes" aria-label="Release notes">
            {notes?.trim()
              ? notes
              : "No release notes were provided for this version."}
          </div>
          <button
            type="button"
            className="button-primary"
            onClick={() => void installUpdate()}
          >
            <Download aria-hidden="true" />
            Download and install
          </button>
        </div>
      ) : null}

      {installing ? (
        <UpdateProgress phase={phase} progress={progress} />
      ) : null}

      {phase === "error" && message ? (
        <p className="form-error" role="alert">
          {message}
        </p>
      ) : null}

      {phase === "unavailable" && message ? (
        <p className="profile-notice">{message}</p>
      ) : null}
    </section>
  );
}
