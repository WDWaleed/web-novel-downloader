import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, vi } from "vitest";

import { server } from "./msw";
import { SERVICE_ENDPOINT, SERVICE_TOKEN } from "./fixtures";

// The desktop bridge is absent in jsdom. Answer the one command the API client
// needs so page tests exercise real fetch/MSW paths instead of module mocks.
Object.defineProperty(window, "__TAURI_INTERNALS__", {
  configurable: true,
  value: {
    invoke: async (command: string) => {
      if (command === "service_endpoint") {
        return {
          baseUrl: SERVICE_ENDPOINT,
          token: SERVICE_TOKEN,
          version: "2.0.0-alpha.2",
        };
      }
      throw new Error(`Unexpected Tauri command in tests: ${command}`);
    },
  },
});

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}

vi.stubGlobal("ResizeObserver", ResizeObserverStub);

Object.defineProperty(window.HTMLElement.prototype, "scrollIntoView", {
  configurable: true,
  value: () => {},
});

beforeAll(() => {
  server.listen({ onUnhandledFrame: "error" });
});

afterEach(() => {
  cleanup();
  server.resetHandlers();
  window.localStorage.clear();
  window.sessionStorage.clear();
  document.documentElement.dataset.theme = "dark";
});

afterAll(() => {
  server.close();
});
