import { useQuery } from "@tanstack/react-query";

import { apiBlob, apiFetch, apiSend } from "./client";
import type {
  AddNovelRequest,
  Chapter,
  ChapterPage,
  ChromiumInstall,
  DeleteNovelResult,
  Diagnostics,
  DownloadOptions,
  EventPage,
  Health,
  Job,
  JobDetail,
  JobEvent,
  JobPage,
  LibraryPage,
  Novel,
  NovelPatch,
  NovelPreview,
  Paths,
  PreviewRequest,
  Profile,
  ProfileList,
  ProfileResetResult,
  ProfileTestResult,
  RebuildOptions,
  RetryOptions,
  UpdateOptions,
} from "./types";

export type LibrarySort = "updated" | "created" | "title" | "checked";
export type LibrarySource = "novelight" | "fenrirealm" | "royalroad";
export type LibraryStatus =
  | "unknown"
  | "up_to_date"
  | "updates_available"
  | "check_failed";

export interface LibraryFilters {
  q?: string;
  source?: LibrarySource;
  status?: LibraryStatus;
  sort?: LibrarySort;
  limit?: number;
  offset?: number;
}

export interface ChapterFilters {
  state?: string[];
  limit?: number;
  offset?: number;
}

export interface JobFilters {
  status?: string;
  novelId?: string;
  limit?: number;
  offset?: number;
}

export interface JobDetailFilters {
  afterId?: number;
  limit?: number;
}

const ROOT = ["wndownloader"] as const;

export const queryKeys = {
  root: ROOT,
  libraryRoot: [...ROOT, "library"] as const,
  library: (filters: LibraryFilters = {}) =>
    [...queryKeys.libraryRoot, filters] as const,
  novelRoot: (novelId: string) => [...ROOT, "novel", novelId] as const,
  novel: (novelId: string) =>
    [...queryKeys.novelRoot(novelId), "detail"] as const,
  chaptersRoot: (novelId: string) =>
    [...ROOT, "chapters", novelId] as const,
  allChapters: (novelId: string) =>
    [...queryKeys.chaptersRoot(novelId), "all"] as const,
  chapters: (novelId: string, filters: ChapterFilters = {}) =>
    [...queryKeys.chaptersRoot(novelId), filters] as const,
  jobsRoot: [...ROOT, "jobs"] as const,
  jobs: (filters: JobFilters = {}) =>
    [...queryKeys.jobsRoot, filters] as const,
  jobRoot: (jobId: string) => [...ROOT, "job", jobId] as const,
  job: (jobId: string, filters: JobDetailFilters = {}) =>
    [...queryKeys.jobRoot(jobId), filters] as const,
  jobHistory: (jobId: string) => [...ROOT, "job-history", jobId] as const,
  cover: (novelId: string, version: string | null) =>
    [...ROOT, "cover", novelId, version] as const,
  settings: [...ROOT, "settings"] as const,
  paths: [...ROOT, "paths"] as const,
  health: [...ROOT, "health"] as const,
  profiles: [...ROOT, "profiles"] as const,
  diagnostics: [...ROOT, "diagnostics"] as const,
};

type QueryValue =
  | string
  | number
  | boolean
  | readonly string[]
  | null
  | undefined;

function queryString(values: Record<string, QueryValue>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === null || value === "") {
      continue;
    }
    if (Array.isArray(value)) {
      for (const item of value) {
        search.append(key, item);
      }
    } else {
      search.set(key, String(value));
    }
  }
  const serialized = search.toString();
  return serialized ? `?${serialized}` : "";
}

function novelPath(novelId: string, suffix = ""): string {
  return `/api/novels/${encodeURIComponent(novelId)}${suffix}`;
}

export function getHealth(signal?: AbortSignal): Promise<Health> {
  return apiFetch<Health>("/api/health", { signal });
}

export function getLibrary(
  filters: LibraryFilters = {},
  signal?: AbortSignal,
): Promise<LibraryPage> {
  return apiFetch<LibraryPage>(
    `/api/library${queryString({
      q: filters.q,
      source: filters.source,
      status: filters.status,
      sort: filters.sort,
      limit: filters.limit,
      offset: filters.offset,
    })}`,
    { signal },
  );
}

export function getNovel(
  novelId: string,
  signal?: AbortSignal,
): Promise<Novel> {
  return apiFetch<Novel>(novelPath(novelId), { signal });
}

export function getChapters(
  novelId: string,
  filters: ChapterFilters = {},
  signal?: AbortSignal,
): Promise<ChapterPage> {
  return apiFetch<ChapterPage>(
    novelPath(
      novelId,
      `/chapters${queryString({
        state: filters.state,
        limit: filters.limit,
        offset: filters.offset,
      })}`,
    ),
    { signal },
  );
}

/**
 * Page through the chapter index until every row is present. Detail search and
 * filters run locally, so one complete snapshot is simpler than mixing server
 * pages with client-side text matching.
 */
export async function getAllChapters(
  novelId: string,
  signal?: AbortSignal,
): Promise<ChapterPage> {
  const pageSize = 500;
  let offset = 0;
  let items: Chapter[] = [];
  let snapshot: ChapterPage | null = null;

  while (true) {
    const page = await getChapters(
      novelId,
      { limit: pageSize, offset },
      signal,
    );
    snapshot ??= page;
    items = items.concat(page.items);
    offset += page.items.length;
    if (page.items.length === 0 || items.length >= page.total) {
      break;
    }
  }

  return {
    items,
    total: snapshot?.total ?? items.length,
    limit: items.length,
    offset: 0,
    counts: snapshot?.counts ?? {},
  };
}

export function getJobs(
  filters: JobFilters = {},
  signal?: AbortSignal,
): Promise<JobPage> {
  return apiFetch<JobPage>(
    `/api/jobs${queryString({
      status: filters.status,
      novel_id: filters.novelId,
      limit: filters.limit,
      offset: filters.offset,
    })}`,
    { signal },
  );
}

export function getJob(
  jobId: string,
  filters: JobDetailFilters = {},
  signal?: AbortSignal,
): Promise<JobDetail> {
  return apiFetch<JobDetail>(
    `/api/jobs/${encodeURIComponent(jobId)}${queryString({
      after_id: filters.afterId,
      limit: filters.limit,
    })}`,
    { signal },
  );
}

/**
 * Load one job with its complete persisted event log.
 *
 * The service caps each page at 500 rows, so long jobs are followed with
 * `after_id` until a short page arrives. The selected Activity log uses its own
 * query key so per-chapter `job_event` invalidations never refetch it in a
 * loop; live SSE frames are merged into this history instead.
 */
export async function getJobWithEvents(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobDetail> {
  const pageSize = 500;
  let afterId = 0;
  let events: JobEvent[] = [];
  let detail: JobDetail | null = null;

  while (true) {
    const page = await getJob(
      jobId,
      { afterId, limit: pageSize },
      signal,
    );
    detail = page;
    events = events.concat(page.events);
    if (page.events.length < pageSize) {
      break;
    }
    const nextAfterId = page.events[page.events.length - 1].id;
    if (nextAfterId <= afterId) {
      break;
    }
    afterId = nextAfterId;
  }

  return { ...(detail as JobDetail), events };
}

export function getEvents(
  afterId = 0,
  signal?: AbortSignal,
): Promise<EventPage> {
  return apiFetch<EventPage>(
    `/api/events${queryString({ poll: true, after_id: afterId })}`,
    { signal },
  );
}

export function getSettings(
  signal?: AbortSignal,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>("/api/settings", { signal });
}

export function patchSettings(
  payload: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  return apiFetch<Record<string, unknown>>("/api/settings", {
    method: "PATCH",
    body: payload,
  });
}

export function getPaths(signal?: AbortSignal): Promise<Paths> {
  return apiFetch<Paths>("/api/system/paths", { signal });
}

export function previewNovel(
  payload: PreviewRequest,
): Promise<NovelPreview> {
  return apiFetch<NovelPreview>("/api/novels/preview", {
    method: "POST",
    body: payload,
  });
}

export function addNovel(
  payload: Partial<AddNovelRequest>,
): Promise<Novel> {
  return apiFetch<Novel>("/api/novels", { method: "POST", body: payload });
}

export function patchNovel(
  novelId: string,
  payload: NovelPatch,
): Promise<Novel> {
  return apiFetch<Novel>(novelPath(novelId), {
    method: "PATCH",
    body: payload,
  });
}

export function deleteNovel(
  novelId: string,
  deleteFiles = false,
): Promise<DeleteNovelResult> {
  return apiFetch<DeleteNovelResult>(
    novelPath(novelId, queryString({ delete_files: deleteFiles })),
    { method: "DELETE" },
  );
}

export function checkNovel(novelId: string): Promise<Job> {
  return apiFetch<Job>(novelPath(novelId, "/check"), { method: "POST" });
}

export function downloadNovel(
  novelId: string,
  options: DownloadOptions = {},
): Promise<Job> {
  return apiFetch<Job>(novelPath(novelId, "/download"), {
    method: "POST",
    body: options,
  });
}

export function updateNovel(
  novelId: string,
  options: UpdateOptions = {},
): Promise<Job> {
  return apiFetch<Job>(novelPath(novelId, "/update"), {
    method: "POST",
    body: options,
  });
}

export function retryNovel(
  novelId: string,
  options: RetryOptions = {},
): Promise<Job> {
  return apiFetch<Job>(novelPath(novelId, "/retry"), {
    method: "POST",
    body: options,
  });
}

export function rebuildNovel(
  novelId: string,
  options: RebuildOptions = {},
): Promise<Job> {
  return apiFetch<Job>(novelPath(novelId, "/rebuild"), {
    method: "POST",
    body: options,
  });
}

export function refreshNovelMetadata(novelId: string): Promise<Job> {
  return apiFetch<Job>(novelPath(novelId, "/metadata"), { method: "POST" });
}

export function uploadNovelCover(
  novelId: string,
  image: Blob,
): Promise<Novel> {
  return apiSend<Novel>(novelPath(novelId, "/cover/local"), {
    method: "PUT",
    headers: { "Content-Type": image.type || "application/octet-stream" },
    body: image,
  });
}

export function removeNovelCoverOverride(novelId: string): Promise<Novel> {
  return apiFetch<Novel>(novelPath(novelId, "/cover/local"), {
    method: "DELETE",
  });
}

export function refreshNovelCover(novelId: string): Promise<Novel> {
  return apiFetch<Novel>(novelPath(novelId, "/cover/refresh"), {
    method: "POST",
  });
}

export function setNovelCss(novelId: string, content: string): Promise<Novel> {
  return apiFetch<Novel>(novelPath(novelId, "/css"), {
    method: "PUT",
    body: { content },
  });
}

export function resetNovelCss(novelId: string): Promise<Novel> {
  return apiFetch<Novel>(novelPath(novelId, "/css"), { method: "DELETE" });
}

export function cancelJob(jobId: string): Promise<Job> {
  return apiFetch<Job>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
}

export function retryJob(
  jobId: string,
  options: RetryOptions = {},
): Promise<Job> {
  return apiFetch<Job>(`/api/jobs/${encodeURIComponent(jobId)}/retry`, {
    method: "POST",
    body: options,
  });
}

export function getNovelCover(
  novelId: string,
  signal?: AbortSignal,
): Promise<Blob> {
  return apiBlob(novelPath(novelId, "/cover"), { signal });
}

export function getNovelEpub(
  novelId: string,
  signal?: AbortSignal,
): Promise<Blob> {
  return apiBlob(novelPath(novelId, "/epub"), { signal });
}

export function useHealthQuery() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: ({ signal }) => getHealth(signal),
  });
}

export function useLibraryQuery(filters: LibraryFilters = {}) {
  return useQuery({
    queryKey: queryKeys.library(filters),
    queryFn: ({ signal }) => getLibrary(filters, signal),
    placeholderData: (previous) => previous,
  });
}

export function useNovelQuery(novelId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.novel(novelId ?? ""),
    queryFn: ({ signal }) => getNovel(novelId as string, signal),
    enabled: Boolean(novelId),
  });
}

export function useChaptersQuery(
  novelId: string | undefined,
  filters: ChapterFilters = {},
) {
  return useQuery({
    queryKey: queryKeys.chapters(novelId ?? "", filters),
    queryFn: ({ signal }) =>
      getChapters(novelId as string, filters, signal),
    enabled: Boolean(novelId),
  });
}

export function useAllChaptersQuery(novelId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.allChapters(novelId ?? ""),
    queryFn: ({ signal }) => getAllChapters(novelId as string, signal),
    enabled: Boolean(novelId),
  });
}

export function useJobsQuery(filters: JobFilters = {}) {
  return useQuery({
    queryKey: queryKeys.jobs(filters),
    queryFn: ({ signal }) => getJobs(filters, signal),
  });
}

export function useJobQuery(
  jobId: string | undefined,
  filters: JobDetailFilters = {},
) {
  return useQuery({
    queryKey: queryKeys.job(jobId ?? "", filters),
    queryFn: ({ signal }) => getJob(jobId as string, filters, signal),
    enabled: Boolean(jobId),
  });
}

export function useJobHistoryQuery(jobId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.jobHistory(jobId ?? ""),
    queryFn: ({ signal }) => getJobWithEvents(jobId as string, signal),
    enabled: Boolean(jobId),
  });
}

export function useSettingsQuery() {
  return useQuery({
    queryKey: queryKeys.settings,
    queryFn: ({ signal }) => getSettings(signal),
  });
}

export function usePathsQuery() {
  return useQuery({
    queryKey: queryKeys.paths,
    queryFn: ({ signal }) => getPaths(signal),
  });
}

function profilePath(source: string, suffix = ""): string {
  return `/api/profiles/${encodeURIComponent(source)}${suffix}`;
}

export function getProfiles(signal?: AbortSignal): Promise<ProfileList> {
  return apiFetch<ProfileList>("/api/profiles", { signal });
}

export function openProfileBrowser(source: string): Promise<Profile> {
  return apiFetch<Profile>(profilePath(source, "/open"), { method: "POST" });
}

export function closeProfileBrowser(source: string): Promise<Profile> {
  return apiFetch<Profile>(profilePath(source, "/close"), { method: "POST" });
}

export function resetProfile(
  source: string,
  confirm: boolean,
): Promise<ProfileResetResult> {
  return apiFetch<ProfileResetResult>(profilePath(source, "/reset"), {
    method: "POST",
    body: { confirm },
  });
}

export function testProfile(source: string): Promise<ProfileTestResult> {
  return apiFetch<ProfileTestResult>(profilePath(source, "/test"), {
    method: "POST",
  });
}

export function useProfilesQuery() {
  return useQuery({
    queryKey: queryKeys.profiles,
    queryFn: ({ signal }) => getProfiles(signal),
    // Poll while a visible profile browser is open so manual window closes
    // show up without a refresh.
    refetchInterval: (query) =>
      query.state.data?.profiles.some((profile) => profile.browser_open)
        ? 2000
        : false,
  });
}

export function getDiagnostics(signal?: AbortSignal): Promise<Diagnostics> {
  return apiFetch<Diagnostics>("/api/system/diagnostics", { signal });
}

export function startChromiumInstall(): Promise<ChromiumInstall> {
  return apiFetch<ChromiumInstall>("/api/system/browsers/chromium/install", {
    method: "POST",
  });
}

export function useDiagnosticsQuery() {
  return useQuery({
    queryKey: queryKeys.diagnostics,
    queryFn: ({ signal }) => getDiagnostics(signal),
    // Poll while the pinned Chromium download runs so progress and the
    // revision verification appear without a manual refresh.
    refetchInterval: (query) =>
      query.state.data?.browser.chromium.install.state === "installing"
        ? 1000
        : false,
  });
}
