import type { RouteObject } from "react-router";

import { ActivityPage } from "../pages/ActivityPage";
import { LibraryPage } from "../pages/LibraryPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { NovelDetailPage } from "../pages/NovelDetailPage";
import { SettingsPage } from "../pages/SettingsPage";
import { AppShell } from "./AppShell";
import { RouteErrorPage } from "./RouteErrorPage";
import type { RouteHandle } from "./route-handle";

function handle(title: string, description: string): RouteHandle {
  return { title, description };
}

export const routes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    errorElement: <RouteErrorPage />,
    children: [
      {
        index: true,
        element: <LibraryPage />,
        handle: handle(
          "Library",
          "Your local collection, chapter counts, and update state.",
        ),
      },
      {
        path: "novels/:novelId",
        element: <NovelDetailPage />,
        handle: handle(
          "Novel details",
          "Metadata, chapters, and download controls.",
        ),
      },
      {
        path: "activity",
        element: <ActivityPage />,
        handle: handle(
          "Activity",
          "Downloads, update checks, exports, and service events.",
        ),
      },
      {
        path: "settings",
        element: <SettingsPage />,
        handle: handle(
          "Settings",
          "Appearance, runtime details, and local service controls.",
        ),
      },
      {
        path: "*",
        element: <NotFoundPage />,
        handle: handle("Not found", "That route does not exist."),
      },
    ],
  },
];
