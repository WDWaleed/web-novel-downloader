import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowUpCircle,
  CircleAlert,
  LayoutGrid,
  LibraryBig,
  List as ListIcon,
  LoaderCircle,
  Plus,
  RefreshCw,
  Search,
  SearchX,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { Link } from "react-router";

import {
  checkNovel,
  queryKeys,
  useLibraryQuery,
  type LibraryFilters,
  type LibrarySort,
  type LibrarySource,
  type LibraryStatus,
} from "../api/queries";
import type { Novel } from "../api/types";
import { AddNovelDialog } from "../components/AddNovelDialog";
import { EmptyState } from "../components/EmptyState";
import { NovelCover } from "../components/NovelCover";
import { Skeleton } from "../components/Skeleton";
import { UpdateCountBadges } from "../components/UpdateCheckPanel";
import { formatRelativeTime, pluralize } from "../lib/format";
import { sourceMeta, statusMeta } from "../lib/novel-display";
import {
  hasUpdateChanges,
  isManualDownloadOnly,
  manualDownloadNote,
  updateResultForNovel,
} from "../lib/update-check";
import { useDebouncedValue } from "../lib/use-debounced-value";

const VIEW_STORAGE_KEY = "wndownloader.library.view";
const PAGE_SIZE = 60;

type LibraryView = "grid" | "list";

const SOURCE_OPTIONS: { value: LibrarySource; label: string }[] = [
  { value: "novelight", label: "Novelight" },
  { value: "fenrirealm", label: "Fenrir Realm" },
  { value: "royalroad", label: "Royal Road" },
];

const STATUS_OPTIONS: { value: LibraryStatus; label: string }[] = [
  { value: "up_to_date", label: "Up to date" },
  { value: "updates_available", label: "Updates available" },
  { value: "check_failed", label: "Check failed" },
  { value: "unknown", label: "Not checked" },
];

const SORT_OPTIONS: { value: LibrarySort; label: string }[] = [
  { value: "updated", label: "Recently updated" },
  { value: "created", label: "Recently added" },
  { value: "title", label: "Title A–Z" },
  { value: "checked", label: "Last checked" },
];

function storedView(): LibraryView {
  try {
    return window.localStorage.getItem(VIEW_STORAGE_KEY) === "list"
      ? "list"
      : "grid";
  } catch {
    return "grid";
  }
}

function actionErrorMessage(caught: unknown): string {
  if (caught instanceof Error) {
    return caught.message;
  }
  return "The update check could not be queued.";
}

interface LibraryNotice {
  tone: "success" | "danger";
  text: string;
  jobId?: string;
}

function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return (
    target.isContentEditable ||
    target.tagName === "INPUT" ||
    target.tagName === "TEXTAREA" ||
    target.tagName === "SELECT"
  );
}

export function LibraryPage() {
  const [search, setSearch] = useState("");
  const [source, setSource] = useState<LibrarySource | "">("");
  const [status, setStatus] = useState<LibraryStatus | "">("");
  const [sort, setSort] = useState<LibrarySort>("updated");
  const [view, setView] = useState<LibraryView>(storedView);
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [addOpen, setAddOpen] = useState(false);
  const [checkingIds, setCheckingIds] = useState<Set<string>>(
    () => new Set<string>(),
  );
  const [notice, setNotice] = useState<LibraryNotice | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const queryClient = useQueryClient();

  const debouncedSearch = useDebouncedValue(search.trim(), 200);

  const filters: LibraryFilters = {
    q: debouncedSearch || undefined,
    source: source || undefined,
    status: status || undefined,
    sort,
    limit,
  };
  const library = useLibraryQuery(filters);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (
        event.key !== "/" ||
        event.defaultPrevented ||
        event.metaKey ||
        event.ctrlKey ||
        event.altKey ||
        isEditable(event.target)
      ) {
        return;
      }
      event.preventDefault();
      searchRef.current?.focus();
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const changeView = useCallback((next: LibraryView) => {
    setView(next);
    try {
      window.localStorage.setItem(VIEW_STORAGE_KEY, next);
    } catch {
      // A locked-down webview may reject storage; the in-memory choice stands.
    }
  }, []);

  const clearFilters = useCallback(() => {
    setSearch("");
    setSource("");
    setStatus("");
  }, []);

  const handleAdded = useCallback(() => {
    clearFilters();
    void queryClient.invalidateQueries({ queryKey: queryKeys.libraryRoot });
  }, [clearFilters, queryClient]);

  const handleCheckNow = useCallback(
    async (novel: Novel) => {
      if (isManualDownloadOnly(novel) || checkingIds.has(novel.id)) {
        return;
      }
      setCheckingIds((current) => new Set(current).add(novel.id));
      setNotice(null);
      try {
        const job = await checkNovel(novel.id);
        setNotice({
          tone: "success",
          text: "Check queued.",
          jobId: job.id,
        });
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: queryKeys.libraryRoot }),
          queryClient.invalidateQueries({ queryKey: queryKeys.jobsRoot }),
        ]);
      } catch (caught) {
        setNotice({ tone: "danger", text: actionErrorMessage(caught) });
      } finally {
        setCheckingIds((current) => {
          const next = new Set(current);
          next.delete(novel.id);
          return next;
        });
      }
    },
    [checkingIds, queryClient],
  );

  const handleItemKeyDown = useCallback(
    (event: ReactKeyboardEvent<HTMLAnchorElement>) => {
      if (event.metaKey || event.ctrlKey || event.altKey) {
        return;
      }
      const handled = [
        "ArrowRight",
        "ArrowLeft",
        "ArrowDown",
        "ArrowUp",
        "Home",
        "End",
      ];
      if (!handled.includes(event.key)) {
        return;
      }

      const list = event.currentTarget.closest("[data-library-list]");
      if (!list) {
        return;
      }
      const items = Array.from(
        list.querySelectorAll<HTMLElement>("[data-library-item]"),
      );
      const index = items.indexOf(event.currentTarget);
      if (index === -1) {
        return;
      }

      let next = index;
      if (event.key === "Home") {
        next = 0;
      } else if (event.key === "End") {
        next = items.length - 1;
      } else if (event.key === "ArrowRight" || event.key === "ArrowDown") {
        next = Math.min(items.length - 1, index + 1);
      } else {
        next = Math.max(0, index - 1);
      }

      if (next !== index) {
        event.preventDefault();
        items[next].focus();
      }
    },
    [],
  );

  const items = library.data?.items ?? [];
  const total = library.data?.total ?? 0;
  const counts = library.data?.counts ?? {};
  const sources = library.data?.sources ?? {};
  const updatesAvailable = counts.updates_available ?? 0;
  const failedChecks = counts.check_failed ?? 0;
  const filtersActive = Boolean(search.trim() || source || status);

  return (
    <div className="library-page">
      <section className="panel library-toolbar" aria-label="Library controls">
        <div className="library-toolbar-top">
          <label className="library-search-field">
            <span className="library-label">Search</span>
            <span className="library-search">
              <Search aria-hidden="true" />
              <input
                ref={searchRef}
                type="search"
                autoComplete="off"
                placeholder="Title, author, or slug"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") {
                    setSearch("");
                  }
                }}
              />
              {search ? (
                <button
                  type="button"
                  className="library-search-clear"
                  aria-label="Clear search"
                  onClick={() => setSearch("")}
                >
                  <X aria-hidden="true" />
                </button>
              ) : null}
            </span>
          </label>

          <button
            type="button"
            className="button-primary"
            onClick={() => setAddOpen(true)}
          >
            <Plus aria-hidden="true" />
            Add novel
          </button>
        </div>

        <div className="library-toolbar-filters">
          <label className="library-field">
            <span>Source</span>
            <select
              value={source}
              onChange={(event) =>
                setSource(event.target.value as LibrarySource | "")
              }
            >
              <option value="">All sources</option>
              {SOURCE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label} ({sources[option.value] ?? 0})
                </option>
              ))}
            </select>
          </label>

          <label className="library-field">
            <span>Status</span>
            <select
              value={status}
              onChange={(event) =>
                setStatus(event.target.value as LibraryStatus | "")
              }
            >
              <option value="">All statuses</option>
              {STATUS_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label} ({counts[option.value] ?? 0})
                </option>
              ))}
            </select>
          </label>

          <label className="library-field">
            <span>Sort</span>
            <select
              value={sort}
              onChange={(event) =>
                setSort(event.target.value as LibrarySort)
              }
            >
              {SORT_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>

          <button
            type="button"
            className="button-secondary library-updates-filter"
            aria-pressed={status === "updates_available"}
            onClick={() =>
              setStatus((current) =>
                current === "updates_available" ? "" : "updates_available",
              )
            }
          >
            <ArrowUpCircle aria-hidden="true" />
            Updates available ({updatesAvailable})
          </button>

          <div className="library-view" role="group" aria-label="View">
            <button
              type="button"
              className="library-view-button"
              aria-label="Grid view"
              aria-pressed={view === "grid"}
              onClick={() => changeView("grid")}
            >
              <LayoutGrid aria-hidden="true" />
            </button>
            <button
              type="button"
              className="library-view-button"
              aria-label="List view"
              aria-pressed={view === "list"}
              onClick={() => changeView("list")}
            >
              <ListIcon aria-hidden="true" />
            </button>
          </div>

          <p className="library-hint">
            Press <kbd>/</kbd> to search
          </p>
        </div>
      </section>

      {notice ? (
        <div
          className={`detail-notice library-notice detail-notice--${notice.tone}`}
          role={notice.tone === "danger" ? "alert" : "status"}
        >
          <p>{notice.text}</p>
          {notice.jobId ? <Link to="/activity">View activity</Link> : null}
        </div>
      ) : null}

      {library.data && items.length > 0 ? (
        <div className="library-summary" aria-live="polite">
          <p>
            {library.isFetching
              ? "Refreshing…"
              : `${total} ${pluralize(total, "novel")}`}
          </p>
          <div className="library-summary-badges">
            {updatesAvailable > 0 ? (
              <span className="badge badge--warning">
                {updatesAvailable} {pluralize(updatesAvailable, "update")}
              </span>
            ) : null}
            {failedChecks > 0 ? (
              <span className="badge badge--danger">
                {failedChecks} failed {pluralize(failedChecks, "check")}
              </span>
            ) : null}
          </div>
        </div>
      ) : null}

      {library.isPending ? (
        <LibrarySkeleton view={view} />
      ) : library.isError ? (
        <section className="panel library-state" role="alert">
          <EmptyState
            icon={CircleAlert}
            title="Could not load your library"
            description={
              library.error instanceof Error
                ? library.error.message
                : "The local service did not respond."
            }
            action={
              <button
                type="button"
                className="button-primary"
                onClick={() => void library.refetch()}
              >
                <RefreshCw aria-hidden="true" />
                Retry
              </button>
            }
          />
        </section>
      ) : items.length === 0 ? (
        <section className="panel library-state">
          {filtersActive ? (
            <EmptyState
              icon={SearchX}
              title="No novels match"
              description="Try a different search, source, or status."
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
          ) : (
            <EmptyState
              icon={LibraryBig}
              title="Your library is empty"
              description="Add your first novel to track chapters, updates, and covers in one local shelf."
              action={
                <button
                  type="button"
                  className="button-primary"
                  onClick={() => setAddOpen(true)}
                >
                  <Plus aria-hidden="true" />
                  Add novel
                </button>
              }
            />
          )}
        </section>
      ) : (
        <>
          <ul
            className={view === "grid" ? "library-grid" : "library-list"}
            aria-label="Novels"
            data-library-list
          >
            {items.map((novel) => {
              const manualOnly = isManualDownloadOnly(novel);
              const checking = checkingIds.has(novel.id);
              return (
                <li key={novel.id} className="library-item">
                  <article
                    className={view === "grid" ? "novel-card" : "novel-row"}
                  >
                    <Link
                      to={`/novels/${novel.id}`}
                      className={
                        view === "grid"
                          ? "novel-card-link"
                          : "novel-row-link"
                      }
                      data-library-item
                      onKeyDown={handleItemKeyDown}
                    >
                      <NovelCover
                        novel={novel}
                        className={
                          view === "grid"
                            ? "novel-card-cover"
                            : "novel-row-cover"
                        }
                      />
                      <NovelBody novel={novel} />
                    </Link>
                    <div className="novel-card-actions">
                      <button
                        type="button"
                        className="button-secondary novel-check-button"
                        onClick={() => void handleCheckNow(novel)}
                        disabled={manualOnly || checking}
                        title={
                          manualOnly
                            ? "This source does not support update checks."
                            : checking
                              ? "Queueing update check…"
                              : novel.status === "check_failed"
                                ? "Retry the source check."
                                : "Check the source for new chapters."
                        }
                      >
                        {checking ? (
                          <LoaderCircle
                            className="spin"
                            aria-hidden="true"
                          />
                        ) : (
                          <RefreshCw aria-hidden="true" />
                        )}
                        Check now
                      </button>
                    </div>
                  </article>
                </li>
              );
            })}
          </ul>

          {items.length < total ? (
            <div className="library-more">
              <button
                type="button"
                className="button-secondary"
                onClick={() => setLimit((current) => current + PAGE_SIZE)}
                disabled={library.isFetching}
              >
                Load more
              </button>
            </div>
          ) : null}
        </>
      )}

      <AddNovelDialog
        open={addOpen}
        onOpenChange={setAddOpen}
        onAdded={handleAdded}
      />
    </div>
  );
}

function NovelBody({ novel }: { novel: Novel }) {
  const complete = novel.counts.complete ?? 0;
  const failed = novel.counts.failed ?? 0;
  const status = statusMeta(novel.status);
  const source = sourceMeta(novel.source);
  const total = novel.chapter_count;
  const result = updateResultForNovel(novel);
  const manualOnly = isManualDownloadOnly(novel);
  const checkError =
    !manualOnly && novel.status === "check_failed" ? result?.error : null;
  const showUpdateCounts =
    !manualOnly &&
    result !== null &&
    (novel.status === "updates_available" ||
      result.status === "updates_available") &&
    hasUpdateChanges(result);

  return (
    <div className="novel-body">
      <div className="novel-heading">
        <h3 className="novel-title">{novel.title}</h3>
        <span className={`badge badge--${source.tone}`}>{source.label}</span>
      </div>
      <p className="novel-author">{novel.author || "Unknown author"}</p>
      <div className="novel-stats">
        <span
          className="novel-stat"
          title={
            total === null
              ? `${complete} downloaded; total chapters unknown`
              : `${complete} complete of ${total} chapters`
          }
        >
          {total === null
            ? `${complete} downloaded · total unknown`
            : `${complete} / ${total} chapters`}
        </span>
        {failed > 0 ? (
          <span className="novel-stat novel-stat--danger">
            {failed} failed
          </span>
        ) : null}
      </div>
      {checkError ? (
        <p className="novel-check-error" title={checkError.message}>
          <CircleAlert aria-hidden="true" />
          <span>{checkError.message}</span>
        </p>
      ) : null}
      <div className="novel-footer">
        <span className="novel-badges">
          <span
            className={`badge badge--${status.tone}`}
            title={
              novel.status === "check_failed"
                ? (result?.error?.message ?? undefined)
                : undefined
            }
          >
            {status.label}
          </span>
          {manualOnly ? (
            <span
              className="badge badge--muted"
              title={manualDownloadNote(novel)}
            >
              Manual download only
            </span>
          ) : null}
          {showUpdateCounts && result ? (
            <UpdateCountBadges result={result} />
          ) : null}
        </span>
        <span
          className="novel-checked"
          title={novel.last_checked_at ?? "Never checked"}
        >
          {novel.last_checked_at
            ? `Checked ${formatRelativeTime(novel.last_checked_at)}`
            : "Never checked"}
        </span>
      </div>
    </div>
  );
}

function LibrarySkeleton({ view }: { view: LibraryView }) {
  const count = view === "grid" ? 6 : 5;
  return (
    <div
      className={view === "grid" ? "library-grid" : "library-list"}
      aria-busy="true"
    >
      <p className="sr-only">Loading library</p>
      {Array.from({ length: count }, (_, index) => (
        <div
          key={index}
          className={
            view === "grid"
              ? "novel-card novel-card--skeleton"
              : "novel-row novel-row--skeleton"
          }
        >
          <Skeleton
            className={
              view === "grid" ? "skeleton-cover" : "skeleton-cover-row"
            }
          />
          <div className="novel-body">
            <Skeleton className="h-4 w-3/4" />
            <Skeleton className="h-3 w-1/2" />
            <Skeleton className="h-3 w-2/3" />
          </div>
        </div>
      ))}
    </div>
  );
}
