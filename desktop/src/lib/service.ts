import { invoke } from "@tauri-apps/api/core";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { useEffect, useState } from "react";

export type ServiceStatus =
  | "starting"
  | "ready"
  | "restarting"
  | "stopping"
  | "stopped"
  | "failed";

export interface ServiceError {
  code: string;
  message: string;
  retryable: boolean;
  details?: unknown;
}

export interface ServiceEndpointInfo {
  baseUrl: string;
  version: string;
}

export interface ServiceStatusInfo {
  status: ServiceStatus;
  endpoint: ServiceEndpointInfo | null;
  error: ServiceError | null;
  restartCount: number;
  logPath: string;
}

export interface ServiceEndpoint {
  baseUrl: string;
  token: string;
  version: string;
}

export function getServiceStatus(): Promise<ServiceStatusInfo> {
  return invoke<ServiceStatusInfo>("service_status");
}

export function getServiceEndpoint(): Promise<ServiceEndpoint> {
  return invoke<ServiceEndpoint>("service_endpoint");
}

export function restartService(): Promise<ServiceStatusInfo> {
  return invoke<ServiceStatusInfo>("restart_service");
}

export interface ServiceStatusState {
  status: ServiceStatusInfo | null;
  bridgeError: string | null;
}

/** Subscribe to supervisor status and fetch the initial snapshot. */
export function useServiceStatus(): ServiceStatusState {
  const [status, setStatus] = useState<ServiceStatusInfo | null>(null);
  const [bridgeError, setBridgeError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let unlisten: UnlistenFn | undefined;

    void (async () => {
      try {
        unlisten = await listen<ServiceStatusInfo>("service-status", (event) => {
          if (active) {
            setStatus(event.payload);
          }
        });
        const initial = await getServiceStatus();
        if (active) {
          setStatus(initial);
          setBridgeError(null);
        }
      } catch (error) {
        if (active) {
          setBridgeError(error instanceof Error ? error.message : String(error));
        }
      }
    })();

    return () => {
      active = false;
      unlisten?.();
    };
  }, []);

  return { status, bridgeError };
}
