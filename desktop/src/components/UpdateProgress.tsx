import { formatBytes, updatePercent, type UpdateProgress } from "../lib/updater";

export function updateProgressLabel(
  phase: string,
  progress: UpdateProgress | null,
): string {
  if (phase === "downloading") {
    const percent = updatePercent(progress);
    if (progress?.total) {
      return `Downloading update… ${percent}% (${formatBytes(progress.downloaded)} of ${formatBytes(progress.total)})`;
    }
    if (progress && progress.downloaded > 0) {
      return `Downloading update… ${formatBytes(progress.downloaded)}`;
    }
    return "Starting download…";
  }
  if (phase === "verifying") {
    return "Verifying the update signature…";
  }
  if (phase === "installing") {
    return "Installing the update. WNDownloader will restart automatically.";
  }
  return "";
}

/** Progress bar and status line for a running update download/install. */
export function UpdateProgress({ phase, progress }: {
  phase: string;
  progress: UpdateProgress | null;
}) {
  const percent =
    phase === "downloading" ? updatePercent(progress) : 100;
  return (
    <div className="update-progress-block">
      <div
        className="update-progress"
        role="progressbar"
        aria-label="Update progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
      >
        <span
          className="update-progress-fill"
          style={{ width: `${percent}%` }}
        />
      </div>
      <p className="update-progress-label" role="status">
        {updateProgressLabel(phase, progress)}
      </p>
    </div>
  );
}
