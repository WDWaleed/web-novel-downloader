import { CircleAlert, LoaderCircle, RefreshCw } from "lucide-react";

import type { Novel } from "../api/types";
import { JobDiagnosticsPanel } from "./JobDiagnosticsPanel";
import {
  hasDiffPreview,
  hasUpdateChanges,
  isManualDownloadOnly,
  manualDownloadNote,
  newChapterReference,
  removedChapterReference,
  reorderedChapterMove,
  updateResultForNovel,
  type UpdateCheckResult,
} from "../lib/update-check";

/**
 * Render the new/reordered/removed counts from a stored update result.
 * Library cards hide zero counts; the detail panel shows the full tally so an
 * up-to-date check visibly reports 0/0/0 without changing any library badge.
 */
export function UpdateCountBadges({
  result,
  showZero = false,
}: {
  result: UpdateCheckResult;
  showZero?: boolean;
}) {
  const counts = result.counts;
  const items = [
    {
      key: "new",
      count: counts.new,
      label: "new",
      tone: counts.new > 0 ? "warning" : "muted",
    },
    {
      key: "reordered",
      count: counts.reordered,
      label: "reordered",
      tone: counts.reordered > 0 ? "warning" : "muted",
    },
    {
      key: "removed",
      count: counts.removed,
      label: "removed",
      tone: counts.removed > 0 ? "danger" : "muted",
    },
  ];

  return (
    <span className="update-counts" aria-label="Update counts">
      {items
        .filter((item) => showZero || item.count > 0)
        .map((item) => (
          <span
            key={item.key}
            className={`badge badge--${item.tone}`}
          >
            {item.count} {item.label}
          </span>
        ))}
      {counts.reactivated > 0 ? (
        <span className="badge badge--accent">
          {counts.reactivated} reactivated
        </span>
      ) : null}
      {showZero && counts.unchanged > 0 ? (
        <span className="badge badge--muted">
          {counts.unchanged} unchanged
        </span>
      ) : null}
    </span>
  );
}

function ChapterDiffPreview({ result }: { result: UpdateCheckResult }) {
  if (!hasDiffPreview(result)) {
    return null;
  }

  return (
    <div className="update-diff" aria-label="Chapter diff preview">
      {result.newChapters.length > 0 ? (
        <section className="update-diff-group" aria-labelledby="update-diff-new">
          <div className="update-diff-heading">
            <h3 id="update-diff-new">New chapters</h3>
            <span className="badge badge--warning">
              {result.newChapters.length}
            </span>
          </div>
          <ul className="update-diff-list">
            {result.newChapters.map((entry, index) => {
              const reference = newChapterReference(entry);
              return (
                <li key={`new-${entry.chapterId}-${index}`}>
                  {reference ? (
                    <span className="update-diff-ref">{reference}</span>
                  ) : null}
                  <span className="update-diff-title">{entry.title}</span>
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      {result.reorderedChapters.length > 0 ? (
        <section
          className="update-diff-group"
          aria-labelledby="update-diff-reordered"
        >
          <div className="update-diff-heading">
            <h3 id="update-diff-reordered">Reordered chapters</h3>
            <span className="badge badge--warning">
              {result.reorderedChapters.length}
            </span>
          </div>
          <ul className="update-diff-list">
            {result.reorderedChapters.map((entry, index) => {
              const move = reorderedChapterMove(entry);
              return (
                <li key={`reordered-${entry.chapterId}-${index}`}>
                  <span className="update-diff-title">{entry.title}</span>
                  {move ? (
                    <span className="update-diff-ref">{move}</span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      {result.removedChapters.length > 0 ? (
        <section
          className="update-diff-group"
          aria-labelledby="update-diff-removed"
        >
          <div className="update-diff-heading">
            <h3 id="update-diff-removed">Removed chapters</h3>
            <span className="badge badge--danger">
              {result.removedChapters.length}
            </span>
          </div>
          <ul className="update-diff-list update-diff-list--removed">
            {result.removedChapters.map((entry, index) => {
              const reference = removedChapterReference(entry);
              return (
                <li key={`removed-${entry.chapterId}-${index}`}>
                  {reference ? (
                    <span className="update-diff-ref">{reference}</span>
                  ) : null}
                  <span className="update-diff-title">{entry.title}</span>
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}

      {result.reactivated.length > 0 ? (
        <section
          className="update-diff-group"
          aria-labelledby="update-diff-reactivated"
        >
          <div className="update-diff-heading">
            <h3 id="update-diff-reactivated">Reactivated chapters</h3>
            <span className="badge badge--accent">
              {result.reactivated.length}
            </span>
          </div>
          <ul className="update-diff-list">
            {result.reactivated.map((chapterId, index) => (
              <li key={`reactivated-${chapterId}-${index}`}>
                <code>{chapterId}</code>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

export function UpdateCheckPanel({
  novel,
  onRetry,
  retrying = false,
  retryDisabled = false,
}: {
  novel: Novel;
  onRetry?: () => void;
  retrying?: boolean;
  retryDisabled?: boolean;
}) {
  const headingId = "update-check-title";

  if (isManualDownloadOnly(novel)) {
    return (
      <section
        className="panel update-panel update-panel--manual"
        aria-labelledby={headingId}
      >
        <div className="update-panel-heading">
          <div>
            <p className="eyebrow">Updates</p>
            <h2 id={headingId} className="panel-title">
              Update check
            </h2>
          </div>
          <span className="badge badge--muted">Manual download only</span>
        </div>
        <p className="panel-copy">{manualDownloadNote(novel)}</p>
      </section>
    );
  }

  const result = updateResultForNovel(novel);

  return (
    <section className="panel update-panel" aria-labelledby={headingId}>
      <div className="update-panel-heading">
        <div>
          <p className="eyebrow">Updates</p>
          <h2 id={headingId} className="panel-title">
            Update check
          </h2>
        </div>
      </div>

      {result?.error ? (
        <div className="update-error" role="alert">
          <div className="update-error-copy">
            <CircleAlert aria-hidden="true" />
            <div>
              <strong>Last check failed</strong>
              <p>{result.error.message}</p>
              {result.error.code ? (
                <p className="update-error-code">
                  <code>{result.error.code}</code>
                </p>
              ) : null}
              {result.error.code === "challenge_required" ? (
                <p className="update-error-note">
                  Browser verification is required before this source can be
                  read. Complete the verification in a browser, then retry.
                  CAPTCHAs are never solved automatically.
                </p>
              ) : null}
              <JobDiagnosticsPanel
                diagnostics={result.error.diagnostics}
                className="job-diagnostics--inline"
              />
            </div>
          </div>
          {onRetry ? (
            <button
              type="button"
              className="button-secondary"
              onClick={onRetry}
              disabled={retrying || retryDisabled}
              title="Queue another update check."
            >
              {retrying ? (
                <LoaderCircle className="spin" aria-hidden="true" />
              ) : (
                <RefreshCw aria-hidden="true" />
              )}
              Retry
            </button>
          ) : null}
        </div>
      ) : null}

      {result && !result.error ? (
        <div className="update-result">
          <UpdateCountBadges result={result} showZero />
          <p className="update-summary">
            {hasUpdateChanges(result)
              ? "Changes were found in the source chapter index."
              : "No chapter changes found."}
          </p>
          <ChapterDiffPreview result={result} />
        </div>
      ) : null}

      {!result ? (
        <p className="panel-copy">
          No update check has run yet. Use Check now to compare the source
          index with your library.
        </p>
      ) : null}
    </section>
  );
}
