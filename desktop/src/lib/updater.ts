import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";

export type UpdateCheckResult =
  | {
      status: "available";
      currentVersion: string;
      version: string;
      date: string | null;
      notes: string | null;
      checkedAt: string;
    }
  | { status: "upToDate"; currentVersion: string; checkedAt: string }
  | { status: "throttled"; currentVersion: string; nextCheckAt: string }
  | { status: "unavailable"; currentVersion: string; message: string };

export type UpdateProgressPhase = "downloading" | "verifying" | "installing";

export interface UpdateProgress {
  phase: UpdateProgressPhase;
  downloaded: number;
  total: number | null;
}

/** Ask the Rust shell to check GitHub Releases for a newer signed release. */
export function checkForUpdate(manual: boolean): Promise<UpdateCheckResult> {
  return invoke<UpdateCheckResult>("check_for_update", { manual });
}

/**
 * Download, verify, and install the announced update. Progress events are
 * emitted by the Rust shell while the signed installer downloads.
 */
export async function installUpdate(
  version: string,
  onProgress: (progress: UpdateProgress) => void,
): Promise<void> {
  let unlisten: UnlistenFn | undefined;
  try {
    unlisten = await listen<UpdateProgress>("update-progress", (event) => {
      onProgress(event.payload);
    });
    await invoke<void>("install_update", { version });
  } finally {
    unlisten?.();
  }
}

export function updatePercent(progress: UpdateProgress | null): number {
  if (!progress || !progress.total || progress.total <= 0) {
    return 0;
  }
  return Math.min(
    100,
    Math.max(0, Math.round((progress.downloaded / progress.total) * 100)),
  );
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return "0 B";
  }
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const rounded = value >= 10 || unit === 0 ? Math.round(value) : value.toFixed(1);
  return `${rounded} ${units[unit]}`;
}

export function formatUpdateDate(value: string | null): string | null {
  if (!value) {
    return null;
  }
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  return parsed.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}
