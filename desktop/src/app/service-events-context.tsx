import { createContext, useContext } from "react";

import type { EventStreamSnapshot } from "../api/events";
import type { ServiceEvent } from "../api/types";

export type ServiceEventListener = (event: ServiceEvent) => void;

export interface ServiceEventsValue {
  snapshot: EventStreamSnapshot;
  subscribe: (listener: ServiceEventListener) => () => void;
}

const INITIAL_VALUE: ServiceEventsValue = {
  snapshot: { mode: "connecting", lastEventId: 0, error: null },
  subscribe: () => () => {},
};

export const ServiceEventsContext =
  createContext<ServiceEventsValue>(INITIAL_VALUE);

export function useServiceEvents(): ServiceEventsValue {
  return useContext(ServiceEventsContext);
}
