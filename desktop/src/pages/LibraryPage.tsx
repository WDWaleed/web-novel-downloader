import { BookMarked, LibraryBig, RefreshCw, Tags } from "lucide-react";

import { EmptyState } from "../components/EmptyState";

export function LibraryPage() {
  return (
    <div className="page-grid">
      <section className="panel">
        <EmptyState
          icon={LibraryBig}
          title="Your library is empty"
          description="Novels you add will appear here with covers, chapter counts, update status, and the last time they were checked."
        />
      </section>

      <aside className="panel">
        <p className="eyebrow">Library foundation</p>
        <h2 className="panel-title">What lands here</h2>
        <ul className="feature-list">
          <li>
            <span className="feature-icon">
              <BookMarked aria-hidden="true" />
            </span>
            <div>
              <strong>One local shelf</strong>
              <p>Novelight and Royal Road entries share one library.</p>
            </div>
          </li>
          <li>
            <span className="feature-icon">
              <RefreshCw aria-hidden="true" />
            </span>
            <div>
              <strong>Update checks</strong>
              <p>Scheduled checks flag new chapters without opening a browser.</p>
            </div>
          </li>
          <li>
            <span className="feature-icon">
              <Tags aria-hidden="true" />
            </span>
            <div>
              <strong>Fast filtering</strong>
              <p>Search and filter by source, status, and recent updates.</p>
            </div>
          </li>
        </ul>
      </aside>
    </div>
  );
}
