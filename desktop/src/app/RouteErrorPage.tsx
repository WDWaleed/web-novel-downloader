import { useEffect } from "react";
import { isRouteErrorResponse, useRouteError } from "react-router";

import { ErrorFallback } from "../components/ErrorFallback";

export function RouteErrorPage() {
  const error = useRouteError();

  useEffect(() => {
    console.error("Route error", error);
  }, [error]);

  const normalized = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : error;

  return <ErrorFallback error={normalized} />;
}
