import { RefreshCw, ServerCrash } from "lucide-react";
import { useState, type ReactNode } from "react";

import { DiagnosticsActions } from "../components/DiagnosticsActions";
import { restartService, type ServiceStatusInfo } from "../lib/service";
import { Skeleton } from "../components/Skeleton";
import { useServiceStatusContext } from "./service-context";

export function ServiceGate({ children }: { children: ReactNode }) {
  const { status, bridgeError } = useServiceStatusContext();

  // Browser previews have no Tauri bridge. Keep the UI explorable and let the
  // shell show a preview banner instead of blocking every route.
  if (bridgeError) {
    return <>{children}</>;
  }
  if (!status) {
    return <ServiceStarting label="Connecting to the local service" />;
  }

  switch (status.status) {
    case "ready":
      return <>{children}</>;
    case "starting":
      return <ServiceStarting label="Starting the local service" />;
    case "restarting":
      return <ServiceStarting label="Restarting the local service" />;
    case "stopping":
      return <ServiceStarting label="Stopping the local service" />;
    default:
      return <ServiceUnavailable status={status} />;
  }
}

function ServiceStarting({ label }: { label: string }) {
  return (
    <div className="service-screen" role="status" aria-live="polite">
      <div className="panel service-card">
        <p className="eyebrow">Desktop service</p>
        <h2 className="service-title">{label}</h2>
        <p className="service-copy">
          The interface becomes available as soon as the local Python service
          reports ready.
        </p>
        <div className="skeleton-stack">
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-3 w-1/2" />
          <Skeleton className="h-24 w-full" />
        </div>
      </div>
    </div>
  );
}

function ServiceUnavailable({ status }: { status: ServiceStatusInfo }) {
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const message =
    status.error?.message ?? "The local service is not running.";

  async function retry() {
    setBusy(true);
    setActionError(null);
    try {
      await restartService();
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : String(error),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="service-screen">
      <div className="panel service-card" role="alert">
        <span className="service-icon service-icon--danger">
          <ServerCrash aria-hidden="true" />
        </span>
        <p className="eyebrow">Desktop service</p>
        <h2 className="service-title">Local service unavailable</h2>
        <p className="service-copy">{message}</p>
        {status.error ? (
          <p className="service-code">
            <code>{status.error.code}</code>
          </p>
        ) : null}
        <div className="service-actions">
          <button
            type="button"
            className="button-primary"
            onClick={retry}
            disabled={busy}
          >
            <RefreshCw
              aria-hidden="true"
              className={busy ? "animate-spin" : undefined}
            />
            {busy ? "Retrying…" : "Retry"}
          </button>
        </div>
        {actionError ? (
          <p className="form-error" role="alert">
            {actionError}
          </p>
        ) : null}
        <DiagnosticsActions logPath={status.logPath} />
        <p className="service-footnote">
          Log file: <code>{status.logPath}</code>
        </p>
      </div>
    </div>
  );
}
