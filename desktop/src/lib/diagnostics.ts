import { invoke } from "@tauri-apps/api/core";

export interface DiagnosticsError {
  code: string;
  message: string;
  retryable: boolean;
  details?: unknown;
}

export interface Diagnostics {
  appVersion: string;
  serviceVersion: string | null;
  serviceStatus: string;
  serviceError: DiagnosticsError | null;
  dataDir: string;
  logDir: string;
  desktopLogPath: string;
  operatingSystem: string;
  restarts: number;
}

export function getDiagnostics(): Promise<Diagnostics> {
  return invoke<Diagnostics>("app_diagnostics");
}

/** Open a file or folder with its default Windows application. */
export function openPath(path: string): Promise<void> {
  return invoke("open_path", { path });
}

/** Show a file in Explorer, or open a folder. */
export function revealPath(path: string): Promise<void> {
  return invoke("reveal_path", { path });
}

/**
 * Save a copy of the stored EPUB using the native Windows Save dialog.
 * Resolves to the chosen absolute path, or null when the user cancels.
 */
export function saveEpubCopy(
  source: string,
  suggestedName?: string,
): Promise<string | null> {
  return invoke<string | null>("save_epub_copy", {
    source,
    suggested: suggestedName ?? null,
  });
}

export function formatDiagnostics(
  diagnostics: Diagnostics,
  generatedAt: Date = new Date(),
): string {
  const lines = [
    "WNDownloader diagnostics",
    `Generated: ${generatedAt.toISOString()}`,
    `App version: ${diagnostics.appVersion}`,
    `Service version: ${diagnostics.serviceVersion ?? "unavailable"}`,
    `Service status: ${diagnostics.serviceStatus}`,
    `Service restarts: ${diagnostics.restarts}`,
    `Operating system: ${diagnostics.operatingSystem}`,
    `Data directory: ${diagnostics.dataDir}`,
    `Log directory: ${diagnostics.logDir}`,
    `Desktop log: ${diagnostics.desktopLogPath}`,
  ];
  if (diagnostics.serviceError) {
    lines.push(
      `Service error: ${diagnostics.serviceError.code}: ${diagnostics.serviceError.message}`,
    );
  }
  return lines.join("\n");
}

async function writeClipboard(text: string): Promise<void> {
  if (
    navigator.clipboard &&
    typeof navigator.clipboard.writeText === "function"
  ) {
    await navigator.clipboard.writeText(text);
    return;
  }

  // WebView2 may expose no async clipboard permission in tests or older hosts.
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.appendChild(area);
  try {
    area.select();
    if (!document.execCommand("copy")) {
      throw new Error("The clipboard is unavailable.");
    }
  } finally {
    area.remove();
  }
}

export async function copyDiagnostics(): Promise<string> {
  const text = formatDiagnostics(await getDiagnostics());
  await writeClipboard(text);
  return text;
}
