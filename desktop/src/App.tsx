import { useServiceStatus } from "./lib/service";

function StatusDot({ tone }: { tone: string }) {
  return <span className={`status-dot status-dot--${tone}`} aria-hidden="true" />;
}

function App() {
  const { status, bridgeError } = useServiceStatus();
  const tone =
    status?.status === "ready"
      ? "ready"
      : status?.status === "failed"
        ? "failed"
        : "pending";

  return (
    <main className="placeholder">
      <p className="eyebrow">WNDownloader desktop</p>
      <h1>Shell foundation</h1>
      <p className="lede">
        The Tauri shell is running. The library, activity, and settings screens
        arrive with the next frontend milestones.
      </p>

      <section className="service-card" aria-live="polite">
        <div className="service-row">
          <StatusDot tone={tone} />
          <strong>
            {bridgeError
              ? "Service bridge unavailable"
              : status
                ? `Service ${status.status}`
                : "Checking service"}
          </strong>
        </div>
        {status?.endpoint ? (
          <p className="service-meta">
            {status.endpoint.baseUrl} · v{status.endpoint.version}
          </p>
        ) : null}
        {status?.error ? (
          <p className="service-error">
            {status.error.code}: {status.error.message}
          </p>
        ) : null}
        {bridgeError ? (
          <p className="service-error">
            Browser preview has no Tauri bridge. Start the app with
            <code> npm run tauri dev</code>.
          </p>
        ) : null}
      </section>
    </main>
  );
}

export default App;
