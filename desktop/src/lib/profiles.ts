/** Source labels and profile support shared by the challenge and settings UI. */

const SOURCE_LABELS: Record<string, string> = {
  fenrirealm: "Fenrir Realm",
  novelight: "Novelight",
  royalroad: "Royal Road",
};

export function profileSourceLabel(source: string | null | undefined): string {
  if (!source) {
    return "This source";
  }
  return SOURCE_LABELS[source] ?? source;
}

/** Only Fenrir Realm and Royal Road keep a persistent browser profile. */
export function isProfileSource(source: string | null | undefined): boolean {
  return source === "fenrirealm" || source === "royalroad";
}
