/** Helpers for resolving library EPUB paths for native Tauri actions. */

/** True for Windows drive, UNC, or device-prefixed absolute paths. */
export function isAbsolutePath(path: string): boolean {
  return (
    /^[A-Za-z]:[\\/]/.test(path) ||
    /^\\\\[^\\/]/.test(path) ||
    /^\\\\[?.]\\/.test(path)
  );
}

/**
 * Resolve a library-relative path against an absolute library root.
 *
 * The service stores EPUB paths relative to `library_root` (for example
 * `novels/<id>/<slug>.epub`). Native commands require an absolute path, so
 * relative values are joined to the root while absolute overrides pass
 * through unchanged.
 */
export function resolveLibraryPath(
  root: string | undefined,
  path: string,
): string | null {
  if (!path.trim()) {
    return null;
  }
  if (isAbsolutePath(path)) {
    return path;
  }
  if (!root) {
    return null;
  }
  const separator = root.includes("\\") ? "\\" : "/";
  const trimmedRoot = root.replace(/[\\/]+$/, "");
  const relative = path
    .replace(/^[\\/]+/, "")
    .replace(/[\\/]+/g, separator);
  return relative ? `${trimmedRoot}${separator}${relative}` : trimmedRoot;
}

/** Pick a safe default filename for the native Save dialog. */
export function epubCopyName(path: string): string {
  const name = path.split(/[\\/]/).pop()?.trim() || "novel.epub";
  return name.toLowerCase().endsWith(".epub") ? name : `${name}.epub`;
}
