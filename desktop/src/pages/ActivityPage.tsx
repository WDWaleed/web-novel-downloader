import { Download, FileText, History, RefreshCw } from "lucide-react";

import { EmptyState } from "../components/EmptyState";

export function ActivityPage() {
  return (
    <div className="page-grid">
      <section className="panel">
        <EmptyState
          icon={History}
          title="No activity yet"
          description="Downloads, update checks, exports, and service restarts will appear here as a chronological feed."
        />
      </section>

      <aside className="panel">
        <p className="eyebrow">Activity feed</p>
        <h2 className="panel-title">Tracked events</h2>
        <ul className="feature-list">
          <li>
            <span className="feature-icon">
              <Download aria-hidden="true" />
            </span>
            <div>
              <strong>Downloads</strong>
              <p>Chapter and EPUB progress, failures, and retries.</p>
            </div>
          </li>
          <li>
            <span className="feature-icon">
              <RefreshCw aria-hidden="true" />
            </span>
            <div>
              <strong>Update checks</strong>
              <p>Per-novel results from scheduled and manual checks.</p>
            </div>
          </li>
          <li>
            <span className="feature-icon">
              <FileText aria-hidden="true" />
            </span>
            <div>
              <strong>Exports</strong>
              <p>Where each EPUB was written and when.</p>
            </div>
          </li>
        </ul>
      </aside>
    </div>
  );
}
