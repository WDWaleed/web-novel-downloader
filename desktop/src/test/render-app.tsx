import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { RouterProvider, createMemoryRouter } from "react-router";
import type { ReactElement } from "react";

import { routes } from "../app/routes";
import { ServiceStatusProvider } from "../app/service-context";
import type { ServiceStatusState } from "../lib/service";
import { ThemeProvider } from "../lib/theme";
import { READY_SERVICE } from "./fixtures";

export function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: Infinity },
      mutations: { retry: false },
    },
  });
}

export function renderWithProviders(
  ui: ReactElement,
  service: ServiceStatusState = READY_SERVICE,
  queryClient: QueryClient = createTestQueryClient(),
) {
  return render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider initialTheme="dark">
        <ServiceStatusProvider value={service}>{ui}</ServiceStatusProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

export function renderApp({
  route = "/",
  service = READY_SERVICE,
  queryClient = createTestQueryClient(),
}: {
  route?: string;
  service?: ServiceStatusState;
  queryClient?: QueryClient;
} = {}) {
  const router = createMemoryRouter(routes, { initialEntries: [route] });
  const result = renderWithProviders(
    <RouterProvider router={router} />,
    service,
    queryClient,
  );
  return { router, ...result };
}
