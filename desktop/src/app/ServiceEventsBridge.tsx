import { useServiceEventStream } from "../api/events";
import { useServiceStatusContext } from "./service-context";

/**
 * Keep the query cache live while the sidecar is ready. The stream restarts
 * from the persisted event log after a service restart, so no change is missed
 * between the supervisor handshake and the first SSE frame.
 */
export function ServiceEventsBridge() {
  const { status, bridgeError } = useServiceStatusContext();
  const enabled = !bridgeError && status?.status === "ready";
  useServiceEventStream(enabled);
  return null;
}
