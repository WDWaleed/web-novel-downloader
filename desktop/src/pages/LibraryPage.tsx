import { useQueryClient } from "@tanstack/react-query";
import {
  CircleAlert,
  LayoutGrid,
  LibraryBig,
  List as ListIcon,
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
import { formatRelativeTime, pluralize } from "../lib/format";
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

const STATUS_META: Record<
  LibraryStatus,
  { label: string; tone: "success" | "warning" | "danger" | "muted" }
> = {
  up_to_date: { label: "Up to date", tone: "success" },
  updates_available: { label: "Updates available", tone: "warning" },
  check_failed: { label: "Check failed", tone: "danger" },
  unknown: { label: "Not checked", tone: "muted" },
};

const SOURCE_META: Record<string, { label: string; tone: string }> = {
  novelight: { label: "Novelight", tone: "novelight" },
  fenrirealm: { label: "Fenrir Realm", tone: "fenrirealm" },
  royalroad: { label: "Royal Road", tone: "royalroad" },
};

function storedView(): LibraryView {
  try {
    return window.localStorage.getItem(VIEW_STORAGE_KEY) === "list"
      ? "list"
      : "grid";
  } catch {
    return "grid";
  }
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
            {items.map((novel) => (
              <li key={novel.id} className="library-item">
                <Link
                  to={`/novels/${novel.id}`}
                  className={view === "grid" ? "novel-card" : "novel-row"}
                  data-library-item
                  onKeyDown={handleItemKeyDown}
                >
                  <NovelCover
                    novel={novel}
                    className={
                      view === "grid" ? "novel-card-cover" : "novel-row-cover"
                    }
                  />
                  <NovelBody novel={novel} />
                </Link>
              </li>
            ))}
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
  const status = STATUS_META[novel.status as LibraryStatus] ?? STATUS_META.unknown;
  const source = SOURCE_META[novel.source] ?? {
    label: novel.source,
    tone: "muted",
  };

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
          title={`${complete} complete of ${novel.chapter_count} chapters`}
        >
          {complete} / {novel.chapter_count} chapters
        </span>
        {failed > 0 ? (
          <span className="novel-stat novel-stat--danger">
            {failed} failed
          </span>
        ) : null}
      </div>
      <div className="novel-footer">
        <span className={`badge badge--${status.tone}`}>{status.label}</span>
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
