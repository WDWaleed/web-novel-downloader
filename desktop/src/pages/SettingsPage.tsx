import { Moon, RefreshCw, Sun } from "lucide-react";
import { useState } from "react";

import { useServiceStatusContext } from "../app/service-context";
import { AppUpdatePanel } from "../components/AppUpdatePanel";
import { BrowserProfilesPanel } from "../components/BrowserProfilesPanel";
import { DiagnosticsActions } from "../components/DiagnosticsActions";
import { RuntimeDiagnosticsPanel } from "../components/RuntimeDiagnosticsPanel";
import { restartService } from "../lib/service";
import { useTheme } from "../lib/theme";

const STATUS_LABELS = {
  starting: "Starting",
  ready: "Ready",
  restarting: "Restarting",
  stopping: "Stopping",
  stopped: "Stopped",
  failed: "Unavailable",
} as const;

export function SettingsPage() {
  const { theme, setTheme } = useTheme();
  const { status, bridgeError } = useServiceStatusContext();
  const [restarting, setRestarting] = useState(false);
  const [restartError, setRestartError] = useState<string | null>(null);

  async function handleRestart() {
    setRestarting(true);
    setRestartError(null);
    try {
      await restartService();
    } catch (error) {
      setRestartError(
        error instanceof Error ? error.message : String(error),
      );
    } finally {
      setRestarting(false);
    }
  }

  return (
    <div className="page-grid">
      <div className="stack">
        <section className="panel">
          <p className="eyebrow">Appearance</p>
          <h2 className="panel-title">Theme</h2>
          <p className="panel-copy">
            Choose the palette used across the shell. The preference stays on
            this device.
          </p>
          <div className="theme-options" role="group" aria-label="Theme">
            <button
              type="button"
              className="theme-option"
              aria-pressed={theme === "dark"}
              onClick={() => setTheme("dark")}
            >
              <Moon aria-hidden="true" />
              Dark
            </button>
            <button
              type="button"
              className="theme-option"
              aria-pressed={theme === "light"}
              onClick={() => setTheme("light")}
            >
              <Sun aria-hidden="true" />
              Light
            </button>
          </div>
        </section>

        <section className="panel">
          <p className="eyebrow">Runtime</p>
          <h2 className="panel-title">Local service</h2>
          <dl className="detail-list">
            <div>
              <dt>Status</dt>
              <dd>
                {bridgeError
                  ? "Preview mode"
                  : status
                    ? STATUS_LABELS[status.status]
                    : "Connecting"}
              </dd>
            </div>
            <div>
              <dt>Endpoint</dt>
              <dd className="break-all">
                {status?.endpoint?.baseUrl ?? "Not connected"}
              </dd>
            </div>
            <div>
              <dt>Service version</dt>
              <dd>{status?.endpoint?.version ?? "Unknown"}</dd>
            </div>
            <div>
              <dt>Log file</dt>
              <dd className="break-all">
                {status?.logPath ?? "Unavailable"}
              </dd>
            </div>
          </dl>
          <button
            type="button"
            className="button-secondary"
            onClick={handleRestart}
            disabled={bridgeError !== null || restarting}
          >
            <RefreshCw
              aria-hidden="true"
              className={restarting ? "animate-spin" : undefined}
            />
            {restarting ? "Restarting…" : "Restart service"}
          </button>
          {restartError ? (
            <p className="form-error" role="alert">
              {restartError}
            </p>
          ) : null}
          {!bridgeError && status?.logPath ? (
            <DiagnosticsActions logPath={status.logPath} />
          ) : null}
        </section>

        <AppUpdatePanel />

        <RuntimeDiagnosticsPanel />

        <BrowserProfilesPanel />
      </div>

      <aside className="panel">
        <p className="eyebrow">Roadmap</p>
        <h2 className="panel-title">More settings later</h2>
        <p className="panel-copy">
          Tray integration, OS notifications, and quiet hours are deferred to
          v2.1+. Download defaults and storage controls arrive with later
          milestones.
        </p>
      </aside>
    </div>
  );
}
