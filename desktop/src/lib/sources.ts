import type { LibrarySource } from "../api/queries";

export const SOURCE_LABELS: Record<LibrarySource, string> = {
  novelight: "Novelight",
  fenrirealm: "Fenrir Realm",
  royalroad: "Royal Road",
};

/** Display label for a source name, tolerating future server values. */
export function sourceLabel(source: string): string {
  return SOURCE_LABELS[source as LibrarySource] ?? source;
}

/** Mirror the service-side host detection so the form can hint the parser. */
export function detectSourceFromUrl(value: string): LibrarySource | null {
  let host: string;
  try {
    host = new URL(value.trim()).hostname.toLowerCase();
  } catch {
    return null;
  }

  if (host === "novelight.net" || host.endsWith(".novelight.net")) {
    return "novelight";
  }
  if (host === "fenrirealm.com" || host.endsWith(".fenrirealm.com")) {
    return "fenrirealm";
  }
  if (host === "royalroad.com" || host.endsWith(".royalroad.com")) {
    return "royalroad";
  }
  return null;
}
