import * as Tooltip from "@radix-ui/react-tooltip";
import { useRef, useState } from "react";
import { Outlet } from "react-router";

import { BrowserProvisioningPrompt } from "../components/BrowserProvisioningPrompt";
import { ShortcutsDialog } from "../components/ShortcutsDialog";
import { Sidebar } from "../components/Sidebar";
import { TopBar } from "../components/TopBar";
import { UpdateAvailableDialog } from "../components/UpdateAvailableDialog";
import { ServiceGate } from "./ServiceGate";
import { useServiceStatusContext } from "./service-context";
import { AppUpdateProvider } from "./update-context";

export function AppShell() {
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const shortcutsTriggerRef = useRef<HTMLButtonElement>(null);
  const { bridgeError } = useServiceStatusContext();

  return (
    <AppUpdateProvider>
      <Tooltip.Provider delayDuration={350}>
      <a
        className="skip-link"
        href="#main-content"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById("main-content")?.focus();
        }}
      >
        Skip to content
      </a>

      <div className="app-frame">
        <Sidebar />
        <div className="app-column">
          <TopBar
            onOpenShortcuts={() => setShortcutsOpen(true)}
            shortcutsTriggerRef={shortcutsTriggerRef}
          />
          <main id="main-content" tabIndex={-1} className="app-main">
            {bridgeError ? (
              <div className="preview-banner" role="status">
                Desktop bridge unavailable. The interface is running in browser
                preview, so local service data is disabled.
              </div>
            ) : null}
            <ServiceGate>
              <Outlet />
              <BrowserProvisioningPrompt />
            </ServiceGate>
          </main>
        </div>
      </div>

      <ShortcutsDialog
        open={shortcutsOpen}
        onOpenChange={setShortcutsOpen}
        returnFocusRef={shortcutsTriggerRef}
      />
      <UpdateAvailableDialog />
      </Tooltip.Provider>
    </AppUpdateProvider>
  );
}
