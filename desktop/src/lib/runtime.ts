/** Display labels shared by the runtime diagnostics panel and prompt. */

export function pandocSourceLabel(source: string | null | undefined): string {
  switch (source) {
    case "bundled":
      return "bundled";
    case "explicit":
      return "override";
    case "path":
      return "PATH";
    case "system":
      return "system install";
    default:
      return "unknown source";
  }
}

export function browserChannelLabel(channel: string): string {
  switch (channel) {
    case "chrome":
      return "Chrome";
    case "msedge":
      return "Edge";
    case "chromium":
      return "Chromium";
    default:
      return channel;
  }
}
