import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, apiFetch } from "../api/client";
import { getLibrary } from "../api/queries";
import { server } from "./msw";

const ENDPOINT = "http://127.0.0.1:54321";

const mocks = vi.hoisted(() => ({
  getServiceEndpoint: vi.fn(),
}));

vi.mock("../lib/service", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/service")>();
  return { ...actual, getServiceEndpoint: mocks.getServiceEndpoint };
});

beforeEach(() => {
  mocks.getServiceEndpoint.mockResolvedValue({
    baseUrl: ENDPOINT,
    token: "test-token",
    version: "2.0.0-alpha.2",
  });
});

describe("api client", () => {
  it("attaches the bearer token and decodes JSON", async () => {
    server.use(
      http.get(`${ENDPOINT}/api/health`, ({ request }) => {
        expect(request.headers.get("authorization")).toBe("Bearer test-token");
        return HttpResponse.json({ status: "ok", version: "2.0.0-alpha.2" });
      }),
    );

    await expect(apiFetch("/api/health")).resolves.toEqual({
      status: "ok",
      version: "2.0.0-alpha.2",
    });
  });

  it("serializes library filters as a query string", async () => {
    let captured: URLSearchParams | undefined;
    server.use(
      http.get(`${ENDPOINT}/api/library`, ({ request }) => {
        captured = new URL(request.url).searchParams;
        return HttpResponse.json({
          items: [],
          total: 0,
          limit: 10,
          offset: 5,
          counts: {},
          sources: {},
        });
      }),
    );

    await getLibrary({
      q: "dune messiah",
      source: "royalroad",
      status: "updates_available",
      sort: "title",
      limit: 10,
      offset: 5,
    });

    expect(captured?.get("q")).toBe("dune messiah");
    expect(captured?.get("source")).toBe("royalroad");
    expect(captured?.get("status")).toBe("updates_available");
    expect(captured?.get("sort")).toBe("title");
    expect(captured?.get("limit")).toBe("10");
    expect(captured?.get("offset")).toBe("5");
  });

  it("surfaces an auth failure with the service error envelope", async () => {
    server.use(
      http.get(`${ENDPOINT}/api/health`, () =>
        HttpResponse.json(
          {
            code: "unauthorized",
            message: "A valid bearer token is required.",
            retryable: false,
          },
          { status: 401 },
        ),
      ),
    );

    const failure = await apiFetch("/api/health").catch((error) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({
      code: "unauthorized",
      status: 401,
      retryable: false,
    });
  });

  it("normalizes network loss as a retryable transport error", async () => {
    server.use(
      http.get(`${ENDPOINT}/api/health`, () => HttpResponse.error()),
    );

    const failure = await apiFetch("/api/health").catch((error) => error);

    expect(failure).toBeInstanceOf(ApiError);
    expect(failure).toMatchObject({
      code: "network_error",
      status: 0,
      retryable: true,
    });
  });

  it("reports a missing desktop bridge before attempting a request", async () => {
    mocks.getServiceEndpoint.mockRejectedValueOnce(new Error("no tauri"));

    await expect(apiFetch("/api/health")).rejects.toMatchObject({
      code: "bridge_unavailable",
      retryable: false,
    });
  });

  it("rejects malformed JSON without crashing the caller", async () => {
    server.use(
      http.get(
        `${ENDPOINT}/api/health`,
        () =>
          new HttpResponse("not-json", {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
      ),
    );

    await expect(apiFetch("/api/health")).rejects.toMatchObject({
      code: "invalid_response",
      status: 200,
      retryable: false,
    });
  });
});
