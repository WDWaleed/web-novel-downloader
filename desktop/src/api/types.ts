import type { components } from "./schema";

type Schemas = components["schemas"];

export type Capabilities = Schemas["CapabilitiesOut"];
export type Novel = Schemas["NovelOut"];
export type LibraryPage = Schemas["LibraryOut"];
export type Chapter = Schemas["ChapterOut"];
export type ChapterPage = Schemas["ChapterListOut"];
export type Job = Schemas["JobOut"];
export type JobPage = Schemas["JobListOut"];
export type JobDetail = Schemas["JobDetailOut"];
export type JobEvent = Schemas["JobEventOut"];
export type ServiceEvent = Schemas["EventOut"];
export type EventPage = Schemas["EventListOut"];
export type Paths = Schemas["PathsOut"];
export type NovelPreview = Schemas["NovelPreviewOut"];
export type PreviewRequest = Schemas["PreviewRequest"];
export type AddNovelRequest = Schemas["AddNovelRequest"];
export type NovelPatch = Schemas["NovelPatch"];
export type DownloadOptions = Partial<Schemas["DownloadRequest"]>;
export type UpdateOptions = Partial<Schemas["UpdateRequest"]>;
export type RetryRequest = Schemas["RetryRequest"];
export type RetryOptions = Partial<RetryRequest>;
export type RebuildOptions = Partial<Schemas["RebuildRequest"]>;
export type DeleteNovelResult = Schemas["DeleteNovelOut"];
export type Health = Record<string, string>;
