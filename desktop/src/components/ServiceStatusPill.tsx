import { useServiceStatusContext } from "../app/service-context";
import type { ServiceStatus } from "../lib/service";

const LABELS: Record<ServiceStatus, string> = {
  starting: "Starting service…",
  ready: "Service ready",
  restarting: "Restarting service…",
  stopping: "Stopping service…",
  stopped: "Service stopped",
  failed: "Service offline",
};

export function ServiceStatusPill() {
  const { status, bridgeError } = useServiceStatusContext();

  const tone = bridgeError
    ? "pending"
    : !status
      ? "pending"
      : status.status === "ready"
        ? "ready"
        : status.status === "failed" || status.status === "stopped"
          ? "failed"
          : "pending";

  const label = bridgeError
    ? "Preview mode"
    : status
      ? LABELS[status.status]
      : "Connecting…";

  const title = bridgeError
    ? "The Tauri bridge is unavailable in a browser preview."
    : status?.endpoint
      ? `${status.endpoint.baseUrl} · v${status.endpoint.version}`
      : "Waiting for the local service handshake.";

  return (
    <span
      className={`status-pill status-pill--${tone}`}
      role="status"
      aria-live="polite"
      title={title}
    >
      <span className={`status-dot status-dot--${tone}`} aria-hidden="true" />
      {label}
    </span>
  );
}
