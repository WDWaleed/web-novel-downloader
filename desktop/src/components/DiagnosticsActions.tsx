import { Copy, FolderOpen } from "lucide-react";
import { useState } from "react";

import { copyDiagnostics, revealPath } from "../lib/diagnostics";

type BusyAction = "logs" | "copy" | null;

/** Shared crash-screen and settings actions for support diagnostics. */
export function DiagnosticsActions({ logPath }: { logPath: string }) {
  const [busy, setBusy] = useState<BusyAction>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function openLogs() {
    setBusy("logs");
    setNotice(null);
    setError(null);
    try {
      await revealPath(logPath);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(null);
    }
  }

  async function copyReport() {
    setBusy("copy");
    setNotice(null);
    setError(null);
    try {
      await copyDiagnostics();
      setNotice("Diagnostics copied to the clipboard.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      <div className="service-actions">
        <button
          type="button"
          className="button-secondary"
          onClick={openLogs}
          disabled={busy !== null}
        >
          <FolderOpen aria-hidden="true" />
          Open logs
        </button>
        <button
          type="button"
          className="button-secondary"
          onClick={copyReport}
          disabled={busy !== null}
        >
          <Copy aria-hidden="true" />
          {busy === "copy" ? "Copying…" : "Copy diagnostics"}
        </button>
      </div>
      {notice ? (
        <p className="form-note" role="status">
          {notice}
        </p>
      ) : null}
      {error ? (
        <p className="form-error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
