import {
  CircleAlert,
  LoaderCircle,
  Lock,
  RefreshCw,
  Search,
  SearchX,
} from "lucide-react";
import {
  useEffect,
  useRef,
  useState,
  type UIEvent,
} from "react";

import type { Chapter, ChapterPage, Novel } from "../api/types";
import { EmptyState } from "./EmptyState";
import { Skeleton } from "./Skeleton";
import {
  formatBytes,
  formatDateTime,
  formatRelativeTime,
  pluralize,
} from "../lib/format";
import {
  CHAPTER_STATE_ORDER,
  chapterStateMeta,
} from "../lib/novel-display";

const ROW_HEIGHT = 44;
const OVERSCAN = 6;
const FALLBACK_VIEWPORT_ROWS = 14;

function chapterLabel(chapter: Chapter): string {
  return chapter.volume > 0
    ? `Vol. ${chapter.volume} · ${chapter.chapter_number}`
    : chapter.chapter_number || "—";
}

function useVirtualRows(count: number, resetKey: string) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(
    ROW_HEIGHT * FALLBACK_VIEWPORT_ROWS,
  );

  useEffect(() => {
    const node = scrollRef.current;
    if (!node) {
      return;
    }
    const measure = () => {
      setViewportHeight(node.clientHeight || ROW_HEIGHT * FALLBACK_VIEWPORT_ROWS);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    setScrollTop(0);
    if (scrollRef.current) {
      scrollRef.current.scrollTop = 0;
    }
  }, [resetKey]);

  const rawStart = Math.max(0, Math.floor(scrollTop / ROW_HEIGHT) - OVERSCAN);
  const start = Math.min(count, rawStart);
  const end = Math.min(
    count,
    start + Math.ceil(viewportHeight / ROW_HEIGHT) + OVERSCAN * 2,
  );

  function onScroll(event: UIEvent<HTMLDivElement>) {
    setScrollTop(event.currentTarget.scrollTop);
  }

  return {
    scrollRef,
    start,
    end,
    topPad: start * ROW_HEIGHT,
    bottomPad: (count - end) * ROW_HEIGHT,
    onScroll,
  };
}

export function ChapterPanel({
  novel,
  chapters,
  isPending,
  isError,
  errorMessage,
  onRetry,
}: {
  novel: Novel;
  chapters: ChapterPage | undefined;
  isPending: boolean;
  isError: boolean;
  errorMessage?: string;
  onRetry: () => void;
}) {
  const [search, setSearch] = useState("");
  const [stateFilter, setStateFilter] = useState("all");

  const allChapters = chapters?.items ?? [];
  const counts = chapters?.counts ?? {};
  const total = chapters?.total ?? allChapters.length;
  const query = search.trim().toLocaleLowerCase();
  const filtered = allChapters.filter((chapter) => {
    if (stateFilter !== "all" && chapter.state !== stateFilter) {
      return false;
    }
    return !query || chapter.title.toLocaleLowerCase().includes(query);
  });
  const filterActive = stateFilter !== "all" || query.length > 0;

  const virtual = useVirtualRows(
    filtered.length,
    `${query}\u0000${stateFilter}`,
  );
  const visible = filtered.slice(virtual.start, virtual.end);

  function clearFilters() {
    setSearch("");
    setStateFilter("all");
  }

  return (
    <section
      className="panel chapter-panel"
      aria-labelledby="chapter-panel-title"
    >
      <div className="chapter-panel-heading">
        <div>
          <p className="eyebrow">Chapters</p>
          <h2 id="chapter-panel-title" className="panel-title">
            Chapter list
          </h2>
          <p className="chapter-panel-copy">
            {total > 0
              ? `${counts.complete ?? 0} of ${total} ${pluralize(
                  total,
                  "chapter",
                )} downloaded`
              : "No chapters are indexed for this novel yet."}
          </p>
        </div>

        <div className="chapter-controls">
          <label className="chapter-search">
            <span className="sr-only">Search chapters</span>
            <Search aria-hidden="true" />
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search chapter titles"
              aria-label="Search chapters"
              autoComplete="off"
            />
          </label>

          <label className="chapter-filter">
            <span className="sr-only">Filter by state</span>
            <select
              value={stateFilter}
              onChange={(event) => setStateFilter(event.target.value)}
              aria-label="Filter by state"
            >
              <option value="all">All states ({total})</option>
              {CHAPTER_STATE_ORDER.map((state) => {
                const meta = chapterStateMeta(state);
                return (
                  <option key={state} value={state}>
                    {meta.label} ({counts[state] ?? 0})
                  </option>
                );
              })}
            </select>
          </label>
        </div>
      </div>

      {filterActive ? (
        <div className="chapter-filter-summary" aria-live="polite">
          <span>
            {filtered.length} of {total} {pluralize(total, "chapter")}
          </span>
          <button
            type="button"
            className="chapter-clear"
            onClick={clearFilters}
          >
            Clear filters
          </button>
        </div>
      ) : null}

      {isPending ? (
        <ChapterSkeleton />
      ) : isError ? (
        <div className="chapter-state" role="alert">
          <EmptyState
            icon={CircleAlert}
            title="Could not load chapters"
            description={errorMessage ?? "The local service did not respond."}
            action={
              <button
                type="button"
                className="button-secondary"
                onClick={onRetry}
              >
                <RefreshCw aria-hidden="true" />
                Retry
              </button>
            }
          />
        </div>
      ) : total === 0 ? (
        <div className="chapter-state">
          <EmptyState
            icon={LoaderCircle}
            title="No chapters yet"
            description="Check the source for an index, or start a download for a source that exposes chapters sequentially."
          />
        </div>
      ) : filtered.length === 0 ? (
        <div className="chapter-state">
          <EmptyState
            icon={SearchX}
            title="No chapters match"
            description="Try a different title or state filter."
            action={
              <button
                type="button"
                className="button-secondary"
                onClick={clearFilters}
              >
                Clear filters
              </button>
            }
          />
        </div>
      ) : (
        <div className="chapter-table-scroll">
          <div
            className="chapter-table"
            role="table"
            aria-label={`Chapters in ${novel.title}`}
            aria-rowcount={filtered.length + 1}
            aria-colcount={7}
          >
            <div className="chapter-table-head" role="rowgroup">
              <div className="chapter-row chapter-row--head" role="row">
                <span className="chapter-cell" role="columnheader">
                  #
                </span>
                <span className="chapter-cell" role="columnheader">
                  Vol / Ch
                </span>
                <span className="chapter-cell" role="columnheader">
                  Title
                </span>
                <span className="chapter-cell" role="columnheader">
                  State
                </span>
                <span className="chapter-cell" role="columnheader">
                  Size
                </span>
                <span className="chapter-cell" role="columnheader">
                  Downloaded
                </span>
                <span className="chapter-cell" role="columnheader">
                  Error
                </span>
              </div>
            </div>

            <div
              className="chapter-table-body"
              role="rowgroup"
              ref={virtual.scrollRef}
              onScroll={virtual.onScroll}
            >
              <div style={{ height: virtual.topPad }} aria-hidden="true" />
              {visible.map((chapter, index) => {
                const meta = chapterStateMeta(chapter.state);
                return (
                  <div
                    key={chapter.id}
                    className="chapter-row"
                    role="row"
                    aria-rowindex={virtual.start + index + 2}
                  >
                    <span className="chapter-cell chapter-cell--ordinal" role="cell">
                      {chapter.ordinal}
                    </span>
                    <span
                      className="chapter-cell chapter-cell--number"
                      role="cell"
                      title={chapterLabel(chapter)}
                    >
                      {chapterLabel(chapter)}
                    </span>
                    <span className="chapter-cell chapter-cell--title" role="cell">
                      <span className="chapter-title" title={chapter.title}>
                        {chapter.title || "Untitled chapter"}
                      </span>
                      {chapter.is_locked ? (
                        <Lock
                          className="chapter-lock"
                          aria-label="Locked chapter"
                        />
                      ) : null}
                    </span>
                    <span className="chapter-cell" role="cell">
                      <span className={`badge badge--${meta.tone}`}>
                        {meta.label}
                      </span>
                    </span>
                    <span className="chapter-cell chapter-cell--muted" role="cell">
                      {formatBytes(chapter.byte_size)}
                    </span>
                    <span
                      className="chapter-cell chapter-cell--muted"
                      role="cell"
                      title={formatDateTime(chapter.downloaded_at)}
                    >
                      {chapter.downloaded_at
                        ? formatRelativeTime(chapter.downloaded_at)
                        : "—"}
                    </span>
                    <span
                      className={`chapter-cell chapter-cell--error ${
                        chapter.error ? "chapter-cell--danger" : ""
                      }`.trim()}
                      role="cell"
                      title={chapter.error ?? undefined}
                    >
                      {chapter.error || "—"}
                    </span>
                  </div>
                );
              })}
              <div style={{ height: virtual.bottomPad }} aria-hidden="true" />
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

function ChapterSkeleton() {
  return (
    <div className="chapter-skeleton" aria-busy="true">
      <p className="sr-only">Loading chapters</p>
      {Array.from({ length: 6 }, (_, index) => (
        <div key={index} className="chapter-row chapter-row--skeleton">
          {Array.from({ length: 7 }, (_, cell) => (
            <span key={cell} className="chapter-cell">
              <Skeleton
                className={cell === 2 ? "skeleton-line--wide" : undefined}
              />
            </span>
          ))}
        </div>
      ))}
    </div>
  );
}
