import { createContext, useContext, type ReactNode } from "react";

import type { ServiceStatusState } from "../lib/service";

const ServiceStatusContext = createContext<ServiceStatusState | null>(null);

export function ServiceStatusProvider({
  value,
  children,
}: {
  value: ServiceStatusState;
  children: ReactNode;
}) {
  return (
    <ServiceStatusContext.Provider value={value}>
      {children}
    </ServiceStatusContext.Provider>
  );
}

export function useServiceStatusContext(): ServiceStatusState {
  const value = useContext(ServiceStatusContext);
  if (!value) {
    throw new Error(
      "useServiceStatusContext must be used inside ServiceStatusProvider",
    );
  }
  return value;
}
