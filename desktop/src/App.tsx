import { createHashRouter, RouterProvider } from "react-router";

import { AppErrorBoundary } from "./components/AppErrorBoundary";
import { ServiceStatusProvider } from "./app/service-context";
import { routes } from "./app/routes";
import { useServiceStatus } from "./lib/service";

const router = createHashRouter(routes);

export default function App() {
  const service = useServiceStatus();

  return (
    <AppErrorBoundary>
      <ServiceStatusProvider value={service}>
        <RouterProvider router={router} />
      </ServiceStatusProvider>
    </AppErrorBoundary>
  );
}
