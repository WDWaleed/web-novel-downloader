import { useMatches } from "react-router";
import type { RefObject } from "react";

import type { RouteHandle } from "../app/route-handle";
import { MoreMenu } from "./MoreMenu";
import { ServiceStatusPill } from "./ServiceStatusPill";
import { ThemeToggle } from "./ThemeToggle";

function isRouteHandle(handle: unknown): handle is RouteHandle {
  return (
    typeof handle === "object" &&
    handle !== null &&
    "title" in handle &&
    typeof (handle as RouteHandle).title === "string"
  );
}

export function TopBar({
  onOpenShortcuts,
  shortcutsTriggerRef,
}: {
  onOpenShortcuts: () => void;
  shortcutsTriggerRef: RefObject<HTMLButtonElement | null>;
}) {
  const matches = useMatches();
  const handle = [...matches]
    .reverse()
    .map((match) => match.handle)
    .find(isRouteHandle);

  const title = handle?.title ?? "WNDownloader";
  const description = handle?.description;

  return (
    <header className="topbar">
      <div className="min-w-0">
        <p className="eyebrow">WNDownloader</p>
        <h1 className="topbar-title">{title}</h1>
        {description ? (
          <p className="topbar-description">{description}</p>
        ) : null}
      </div>
      <div className="topbar-actions">
        <ServiceStatusPill />
        <ThemeToggle />
        <MoreMenu
          onOpenShortcuts={onOpenShortcuts}
          triggerRef={shortcutsTriggerRef}
        />
      </div>
    </header>
  );
}
