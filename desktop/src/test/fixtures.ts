import type { ServiceStatusInfo, ServiceStatusState } from "../lib/service";

export const READY_STATUS: ServiceStatusInfo = {
  status: "ready",
  endpoint: {
    baseUrl: "http://127.0.0.1:54321",
    version: "2.0.0-alpha.2",
  },
  error: null,
  restartCount: 0,
  logPath:
    "C:\\Users\\Test\\AppData\\Local\\WNDownloader\\logs\\desktop.log",
};

export const READY_SERVICE: ServiceStatusState = {
  status: READY_STATUS,
  bridgeError: null,
};

export function failedService(message = "The Python service exited."): ServiceStatusState {
  return {
    status: {
      ...READY_STATUS,
      status: "failed",
      endpoint: null,
      error: {
        code: "service_crashed",
        message,
        retryable: true,
      },
    },
    bridgeError: null,
  };
}
