import type { LibraryStatus } from "../api/queries";
import { sourceLabel } from "./sources";

export type BadgeTone =
  | "success"
  | "warning"
  | "danger"
  | "muted"
  | "accent"
  | "novelight"
  | "fenrirealm"
  | "royalroad";

export const STATUS_META: Record<
  LibraryStatus,
  { label: string; tone: BadgeTone }
> = {
  up_to_date: { label: "Up to date", tone: "success" },
  updates_available: { label: "Updates available", tone: "warning" },
  check_failed: { label: "Check failed", tone: "danger" },
  unknown: { label: "Not checked", tone: "muted" },
};

const SOURCE_TONES: Record<string, BadgeTone> = {
  novelight: "novelight",
  fenrirealm: "fenrirealm",
  royalroad: "royalroad",
};

export function statusMeta(status: string): {
  label: string;
  tone: BadgeTone;
} {
  return STATUS_META[status as LibraryStatus] ?? STATUS_META.unknown;
}

export function sourceMeta(source: string): {
  label: string;
  tone: BadgeTone;
} {
  return {
    label: sourceLabel(source),
    tone: SOURCE_TONES[source] ?? "muted",
  };
}

export const CHAPTER_STATE_ORDER = [
  "pending",
  "queued",
  "downloading",
  "complete",
  "failed",
  "missing",
  "removed",
] as const;

export type ChapterState = (typeof CHAPTER_STATE_ORDER)[number];

const CHAPTER_STATE_META: Record<
  ChapterState,
  { label: string; tone: BadgeTone }
> = {
  pending: { label: "Pending", tone: "muted" },
  queued: { label: "Queued", tone: "accent" },
  downloading: { label: "Downloading", tone: "accent" },
  complete: { label: "Complete", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  missing: { label: "Missing", tone: "warning" },
  removed: { label: "Removed", tone: "muted" },
};

export function chapterStateMeta(state: string): {
  label: string;
  tone: BadgeTone;
} {
  return (
    CHAPTER_STATE_META[state as ChapterState] ?? {
      label: state.charAt(0).toUpperCase() + state.slice(1),
      tone: "muted",
    }
  );
}
