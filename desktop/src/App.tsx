import { QueryClientProvider } from "@tanstack/react-query";
import { createHashRouter, RouterProvider } from "react-router";

import { AppErrorBoundary } from "./components/AppErrorBoundary";
import { ServiceEventsBridge } from "./app/ServiceEventsBridge";
import { ServiceStatusProvider } from "./app/service-context";
import { routes } from "./app/routes";
import { queryClient } from "./api/query-client";
import { useServiceStatus } from "./lib/service";

const router = createHashRouter(routes);

export default function App() {
  const service = useServiceStatus();

  return (
    <QueryClientProvider client={queryClient}>
      <AppErrorBoundary>
        <ServiceStatusProvider value={service}>
          <ServiceEventsBridge>
            <RouterProvider router={router} />
          </ServiceEventsBridge>
        </ServiceStatusProvider>
      </AppErrorBoundary>
    </QueryClientProvider>
  );
}
