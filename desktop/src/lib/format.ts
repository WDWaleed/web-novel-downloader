const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

const DATE_FORMAT = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
});

/** Human-readable elapsed time for library and chapter timestamps. */
export function formatRelativeTime(
  value: string | null,
  now = Date.now(),
): string {
  if (!value) {
    return "Never";
  }
  const timestamp = Date.parse(value);
  if (Number.isNaN(timestamp)) {
    return "Unknown";
  }

  const elapsed = Math.max(0, now - timestamp);
  if (elapsed < MINUTE) {
    return "just now";
  }
  if (elapsed < HOUR) {
    return `${Math.max(1, Math.round(elapsed / MINUTE))}m ago`;
  }
  if (elapsed < DAY) {
    return `${Math.max(1, Math.round(elapsed / HOUR))}h ago`;
  }
  if (elapsed < 7 * DAY) {
    return `${Math.max(1, Math.round(elapsed / DAY))}d ago`;
  }
  return DATE_FORMAT.format(timestamp);
}

/** Full timestamp for tooltips, or a dash when the value is absent. */
export function formatDateTime(value: string | null): string {
  if (!value) {
    return "—";
  }
  const timestamp = Date.parse(value);
  if (Number.isNaN(timestamp)) {
    return value;
  }
  return new Intl.DateTimeFormat("en-US", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(timestamp);
}

export function pluralize(
  count: number,
  singular: string,
  plural = `${singular}s`,
): string {
  return count === 1 ? singular : plural;
}

/** Compact file size for chapter rows and EPUB facts. */
export function formatBytes(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value) || value < 0) {
    return "—";
  }
  if (value < 1024) {
    return `${Math.round(value)} B`;
  }

  const units = ["KB", "MB", "GB", "TB"];
  let amount = value / 1024;
  let unit = 0;
  while (amount >= 1024 && unit < units.length - 1) {
    amount /= 1024;
    unit += 1;
  }
  const digits = amount >= 100 ? 0 : amount >= 10 ? 1 : 2;
  return `${amount.toFixed(digits)} ${units[unit]}`;
}

/** Two-letter typographic fallback used when a cover is unavailable. */
export function titleInitials(title: string): string {
  const words = title.trim().split(/\s+/).filter(Boolean);
  return (
    words
      .slice(0, 2)
      .map((word) => word[0])
      .join("")
      .toUpperCase() || "?"
  );
}
