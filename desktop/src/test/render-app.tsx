import { render } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import type { ReactElement } from "react";

import { routes } from "../app/routes";
import { ServiceStatusProvider } from "../app/service-context";
import type { ServiceStatusState } from "../lib/service";
import { ThemeProvider } from "../lib/theme";
import { READY_SERVICE } from "./fixtures";

export function renderWithProviders(
  ui: ReactElement,
  service: ServiceStatusState = READY_SERVICE,
) {
  return render(
    <ThemeProvider initialTheme="dark">
      <ServiceStatusProvider value={service}>{ui}</ServiceStatusProvider>
    </ThemeProvider>,
  );
}

export function renderApp({
  route = "/",
  service = READY_SERVICE,
}: {
  route?: string;
  service?: ServiceStatusState;
} = {}) {
  const router = createMemoryRouter(routes, { initialEntries: [route] });
  const result = renderWithProviders(<RouterProvider router={router} />, service);
  return { router, ...result };
}
