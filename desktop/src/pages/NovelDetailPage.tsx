import { BookMarked, Download, ListTree } from "lucide-react";
import { Link, useParams } from "react-router";

import { EmptyState } from "../components/EmptyState";

export function NovelDetailPage() {
  const { novelId } = useParams();
  const id = novelId ?? "unknown";

  return (
    <div className="page-grid">
      <section className="panel">
        <EmptyState
          icon={BookMarked}
          title="Novel details"
          description={`Metadata, the chapter list, and download controls for “${id}” will appear once the library data layer is connected.`}
          action={
            <Link className="button-secondary" to="/">
              Back to library
            </Link>
          }
        />
      </section>

      <aside className="panel">
        <p className="eyebrow">Coming next</p>
        <h2 className="panel-title">Chapters and downloads</h2>
        <ul className="feature-list">
          <li>
            <span className="feature-icon">
              <ListTree aria-hidden="true" />
            </span>
            <div>
              <strong>Chapter state</strong>
              <p>Complete, failed, and missing chapters at a glance.</p>
            </div>
          </li>
          <li>
            <span className="feature-icon">
              <Download aria-hidden="true" />
            </span>
            <div>
              <strong>Targeted downloads</strong>
              <p>Retry failures or fetch only the chapters that are missing.</p>
            </div>
          </li>
        </ul>
      </aside>
    </div>
  );
}
