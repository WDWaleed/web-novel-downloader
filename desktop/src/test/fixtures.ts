import type { LibraryPage, Novel, NovelPreview } from "../api/types";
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
