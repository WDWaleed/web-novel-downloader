import { AlertTriangle, RefreshCw, RotateCcw } from "lucide-react";

export function ErrorFallback({
  error,
  onReset,
}: {
  error: unknown;
  onReset?: () => void;
}) {
  const message =
    error instanceof Error
      ? error.message
      : typeof error === "string"
        ? error
        : "An unexpected error occurred.";

  return (
    <div className="service-screen" role="alert">
      <div className="panel service-card">
        <span className="service-icon service-icon--danger">
          <AlertTriangle aria-hidden="true" />
        </span>
        <p className="eyebrow">Unexpected error</p>
        <h2 className="service-title">Something went wrong</h2>
        <p className="service-copy">
          The interface hit an unexpected error. Your local library was not
          changed.
        </p>
        <pre className="error-details">
          <code>{message}</code>
        </pre>
        <div className="service-actions">
          {onReset ? (
            <button type="button" className="button-primary" onClick={onReset}>
              <RotateCcw aria-hidden="true" />
              Try again
            </button>
          ) : null}
          <button
            type="button"
            className="button-secondary"
            onClick={() => window.location.reload()}
          >
            <RefreshCw aria-hidden="true" />
            Reload window
          </button>
        </div>
      </div>
    </div>
  );
}
