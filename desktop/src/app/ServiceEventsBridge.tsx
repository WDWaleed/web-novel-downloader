import {
  useCallback,
  useMemo,
  useRef,
  type ReactNode,
} from "react";

import { useServiceEventStream } from "../api/events";
import type { ServiceEvent } from "../api/types";
import type { ServiceEventStreamOptions } from "../api/events";
import {
  ServiceEventsContext,
  type ServiceEventListener,
} from "./service-events-context";
import { useServiceStatusContext } from "./service-context";

/**
 * Keep the query cache live while the sidecar is ready and fan raw service
 * events out to screens such as Activity. The stream restarts from the
 * persisted event log after a service restart, so no change is missed between
 * the supervisor handshake and the first SSE frame.
 */
export function ServiceEventsBridge({
  children,
  streamOptions,
}: {
  children?: ReactNode;
  streamOptions?: ServiceEventStreamOptions;
}) {
  const { status, bridgeError } = useServiceStatusContext();
  const enabled = !bridgeError && status?.status === "ready";
  const listenersRef = useRef<Set<ServiceEventListener>>(new Set());

  const subscribe = useCallback((listener: ServiceEventListener) => {
    listenersRef.current.add(listener);
    return () => {
      listenersRef.current.delete(listener);
    };
  }, []);

  const handleEvent = useCallback((event: ServiceEvent) => {
    for (const listener of Array.from(listenersRef.current)) {
      listener(event);
    }
  }, []);

  const snapshot = useServiceEventStream(enabled, {
    ...streamOptions,
    onEvent: handleEvent,
  });
  const value = useMemo(
    () => ({ snapshot, subscribe }),
    [snapshot, subscribe],
  );

  if (children === undefined) {
    return null;
  }
  return (
    <ServiceEventsContext.Provider value={value}>
      {children}
    </ServiceEventsContext.Provider>
  );
}
