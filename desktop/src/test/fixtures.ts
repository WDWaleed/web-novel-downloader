import type {
  Chapter,
  ChapterPage,
  Diagnostics,
  Job,
  JobDetail,
  JobEvent,
  JobPage,
  LibraryPage,
  Novel,
  NovelPreview,
  Paths,
  Profile,
  ProfileList,
} from "../api/types";
import type { ServiceStatusInfo, ServiceStatusState } from "../lib/service";

export const SERVICE_ENDPOINT = "http://127.0.0.1:54321";
export const SERVICE_TOKEN = "test-token";

export const READY_STATUS: ServiceStatusInfo = {
  status: "ready",
  endpoint: {
    baseUrl: SERVICE_ENDPOINT,
    version: "2.0.0-alpha.2",
  },
  error: null,
  restartCount: 0,
  logPath:
    "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\desktop.log",
};

export const READY_SERVICE: ServiceStatusState = {
  status: READY_STATUS,
  bridgeError: null,
};

export function failedService(message = "The Python service exited."): ServiceStatusState {
  return {
    status: {
      ...READY_STATUS,
      status: "failed",
      endpoint: null,
      error: {
        code: "service_crashed",
        message,
        retryable: true,
      },
    },
    bridgeError: null,
  };
}

const STATUS_KEYS = [
  "unknown",
  "up_to_date",
  "updates_available",
  "check_failed",
] as const;
const SOURCE_KEYS = ["novelight", "fenrirealm", "royalroad"] as const;

/** Build a complete API-shaped novel so tests only override what they assert. */
export function makeNovel(overrides: Partial<Novel> = {}): Novel {
  const id = overrides.id ?? "novel-1";
  return {
    id,
    source: "novelight",
    source_novel_id: "42",
    source_url: "https://novelight.net/novel/42",
    title: "Fixture Novel",
    author: "Fixture Author",
    description: "A novel used by desktop tests.",
    language: "en",
    slug: `fixture-${id}`,
    cover_url: null,
    cover_path: null,
    cover_origin: null,
    epub_filename: null,
    css_path: null,
    status: "unknown",
    auto_update: true,
    auto_apply_updates: false,
    check_interval_minutes: 1440,
    last_checked_at: null,
    next_check_at: null,
    last_update_result: null,
    chapter_count: 0,
    counts: {},
    epub_path: null,
    epub_size_bytes: null,
    epub_chapter_count: null,
    epub_updated_at: null,
    export_mode: "epub",
    export_formats: "epub",
    metadata: {},
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}

/** Compose a library response with status and source counts from its items. */
export function makeLibrary(
  items: Novel[],
  overrides: Partial<LibraryPage> = {},
): LibraryPage {
  const counts: Record<string, number> = Object.fromEntries(
    STATUS_KEYS.map((key) => [key, 0]),
  );
  const sources: Record<string, number> = Object.fromEntries(
    SOURCE_KEYS.map((key) => [key, 0]),
  );
  for (const item of items) {
    counts[item.status] = (counts[item.status] ?? 0) + 1;
    sources[item.source] = (sources[item.source] ?? 0) + 1;
  }

  return {
    limit: 60,
    offset: 0,
    ...overrides,
    items,
    total: overrides.total ?? items.length,
    counts: { ...counts, ...overrides.counts },
    sources: { ...sources, ...overrides.sources },
  };
}

export const EMPTY_LIBRARY = makeLibrary([]);

export const TEST_PATHS: Paths = {
  data_dir: "C:\\Users\\Test\\AppData\\Local\\WNDownloader",
  database_path:
    "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\library.db",
  library_root: "C:\\Users\\Test\\Documents\\WNDownloader",
  log_dir: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs",
  novels_root:
    "C:\\Users\\Test\\Documents\\WNDownloader\\novels",
  resources_dir:
    "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\resources",
  styles_path:
    "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\resources\\style.css",
};

const CHAPTER_STATES = [
  "pending",
  "queued",
  "downloading",
  "complete",
  "failed",
  "missing",
  "removed",
] as const;

/** Build a complete API-shaped chapter for detail-page tests. */
export function makeChapter(overrides: Partial<Chapter> = {}): Chapter {
  const ordinal = overrides.ordinal ?? 1;
  const id = overrides.id ?? ordinal;
  return {
    id,
    novel_id: "novel-1",
    source_chapter_id: `chapter-${id}`,
    source_url: `https://example.test/novel/1/chapter/${id}`,
    ordinal,
    volume: 0,
    chapter_number: String(ordinal),
    title: `Chapter ${ordinal}`,
    state: "complete",
    is_locked: false,
    file_path: `novels/novel-1/chapters/${id}.xhtml`,
    content_hash: null,
    byte_size: 4096,
    downloaded_at: "2026-12-10T10:00:00Z",
    error: null,
    ...overrides,
  };
}

/** Compose a chapter page, deriving state counts unless overridden. */
export function makeChapterPage(
  items: Chapter[],
  overrides: Partial<ChapterPage> = {},
): ChapterPage {
  const counts: Record<string, number> = Object.fromEntries(
    CHAPTER_STATES.map((state) => [state, 0]),
  );
  for (const item of items) {
    counts[item.state] = (counts[item.state] ?? 0) + 1;
  }

  return {
    limit: 500,
    offset: 0,
    ...overrides,
    items,
    total: overrides.total ?? items.length,
    counts: { ...counts, ...overrides.counts },
  };
}

/** Build a complete API-shaped job returned by action endpoints. */
export function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    id: "job-1",
    type: "check",
    status: "queued",
    priority: 0,
    novel_id: "novel-1",
    payload: {},
    progress: 0,
    completed: 0,
    total: 0,
    message: null,
    error: null,
    result: null,
    cancel_requested: false,
    created_at: "2026-12-16T12:00:00Z",
    started_at: null,
    finished_at: null,
    ...overrides,
  };
}

/** Compose a job list page, defaulting the total to its item count. */
export function makeJobPage(
  items: Job[],
  overrides: Partial<JobPage> = {},
): JobPage {
  return {
    limit: 50,
    offset: 0,
    ...overrides,
    items,
    total: overrides.total ?? items.length,
  };
}

/** Compose a job detail response with its persisted event log. */
export function makeJobDetail(
  job: Job,
  events: JobEvent[] = [],
): JobDetail {
  return { ...job, events };
}

/** Build a persisted per-job event row for Activity log tests. */
export function makeJobEvent(overrides: Partial<JobEvent> = {}): JobEvent {
  return {
    id: 1,
    ts: "2026-12-16T12:00:00Z",
    level: "info",
    message: "job_started",
    data: { sequence: 1 },
    ...overrides,
  };
}

/** Build an API-shaped stored update result for check/badge tests. */
export function makeUpdateResult(
  overrides: Record<string, unknown> = {},
): Record<string, unknown> {
  const status =
    typeof overrides.status === "string" ? overrides.status : "up_to_date";
  const baseCounts = {
    new: 0,
    removed: 0,
    reordered: 0,
    reactivated: 0,
    unchanged: 0,
    remote: 0,
    local: 0,
  };
  const overrideCounts =
    typeof overrides.counts === "object" && overrides.counts !== null
      ? (overrides.counts as Record<string, unknown>)
      : {};
  return {
    status,
    up_to_date: status === "up_to_date",
    checked_at: "2026-12-16T12:00:00Z",
    next_check_at: "2026-12-17T12:03:00Z",
    new: [],
    removed: [],
    reordered: [],
    reactivated: [],
    unchanged: [],
    ...overrides,
    counts: { ...baseCounts, ...overrideCounts },
  };
}

/** Build a complete preview response for add-flow tests. */
export function makePreview(
  overrides: Partial<NovelPreview> = {},
): NovelPreview {
  return {
    preview_token: "preview-token",
    expires_at: "2026-12-15T12:10:00Z",
    source: "novelight",
    source_novel_id: "42",
    source_url: "https://novelight.net/novel/42",
    title: "Fixture Novel",
    author: "Fixture Author",
    description: "A novel used by desktop tests.",
    cover_url: null,
    language: "en",
    slug: "fixture-novel",
    chapter_count: 3,
    capabilities: {
      has_index: true,
      has_stable_ids: true,
      supports_diff_update: true,
      supports_build_only: true,
      supports_list_only: true,
      update_note: null,
    },
    duplicate: null,
    ...overrides,
  };
}

const PROFILE_LOGIN_URLS: Record<string, string> = {
  fenrirealm: "https://fenrirealm.com/series/absolute-regression",
  royalroad: "https://www.royalroad.com/fiction/204902/argent-wings",
};

/** Build one browser-profile entry for settings and challenge tests. */
export function makeProfile(overrides: Partial<Profile> = {}): Profile {
  const source = overrides.source ?? "royalroad";
  return {
    source,
    supports_profile: true,
    path: `C:\\Users\\Test\\AppData\\Local\\WNDownloader\\profiles\\${source}`,
    exists: false,
    browser_open: false,
    browser_state: null,
    browser_url: null,
    opened_at: null,
    login_url: PROFILE_LOGIN_URLS[source] ?? null,
    timeout_seconds: 60,
    error: null,
    ...overrides,
  };
}

/** Build the complete `/api/profiles` payload for the three known sources. */
export function makeProfiles(): ProfileList {
  return {
    profiles: [
      makeProfile({
        source: "novelight",
        supports_profile: false,
        path: null,
        login_url: null,
        timeout_seconds: null,
      }),
      makeProfile({
        source: "fenrirealm",
        path: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\profiles\\fenrirealm",
        timeout_seconds: 30,
      }),
      makeProfile({
        source: "royalroad",
        path: "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\profiles\\royalroad",
      }),
    ],
  };
}

export interface DiagnosticsOverrides {
  pandoc?: Partial<Diagnostics["pandoc"]>;
  browser?: Partial<Omit<Diagnostics["browser"], "chromium">> & {
    chromium?: Partial<Diagnostics["browser"]["chromium"]>;
  };
  epub_available?: boolean;
}

/** Build a healthy runtime diagnostics payload for settings and prompt tests. */
export function makeDiagnostics(
  overrides: DiagnosticsOverrides = {},
): Diagnostics {
  const base: Diagnostics = {
    pandoc: {
      available: true,
      version: "3.8.3",
      path: "C:\\Program Files\\WNDownloader\\resources\\pandoc\\pandoc.exe",
      source: "bundled",
      expected_major: 3,
      bundled_version: "3.8.3",
      error: null,
    },
    browser: {
      chrome: {
        available: true,
        path: "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
      },
      edge: {
        available: true,
        path: "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
      },
      channels: ["chrome", "msedge"],
      selected_channel: "chrome",
      chromium: {
        installed: true,
        expected_revision: "1248",
        installed_revision: "1248",
        path: "C:\\Users\\Test\\AppData\\Local\\ms-playwright\\chromium-1248",
        mismatch: false,
        browsers_dir: "C:\\Users\\Test\\AppData\\Local\\ms-playwright",
        install: {
          state: "idle",
          message: null,
          started_at: null,
          finished_at: null,
          expected_revision: "1248",
          installed_revision: null,
          error: null,
        },
      },
      ready: true,
      needs_chromium: false,
    },
    epub_available: true,
  };
  return {
    ...base,
    ...overrides,
    pandoc: { ...base.pandoc, ...overrides.pandoc },
    browser: {
      ...base.browser,
      ...overrides.browser,
      chromium: {
        ...base.browser.chromium,
        ...overrides.browser?.chromium,
      },
    },
  };
}
