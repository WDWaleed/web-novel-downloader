import { getServiceEndpoint } from "../lib/service";

interface ApiErrorOptions {
  code: string;
  status: number;
  retryable: boolean;
  details?: unknown;
  requestId?: string | null;
  cause?: unknown;
}

/** A normalized failure from the local service or its transport. */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly retryable: boolean;
  readonly details?: unknown;
  readonly requestId: string | null;

  constructor(message: string, options: ApiErrorOptions) {
    super(message, { cause: options.cause });
    this.name = "ApiError";
    this.code = options.code;
    this.status = options.status;
    this.retryable = options.retryable;
    this.details = options.details;
    this.requestId = options.requestId ?? null;
  }

  static async fromResponse(response: Response): Promise<ApiError> {
    let payload: unknown = null;
    try {
      payload = await response.json();
    } catch {
      // Fall back to the HTTP status when the body is not JSON.
    }

    const envelope =
      payload && typeof payload === "object"
        ? (payload as Record<string, unknown>)
        : null;
    const code =
      typeof envelope?.code === "string"
        ? envelope.code
        : `http_${response.status}`;
    const message =
      typeof envelope?.message === "string"
        ? envelope.message
        : response.statusText || "The local service rejected the request.";

    return new ApiError(message, {
      code,
      status: response.status,
      retryable:
        typeof envelope?.retryable === "boolean"
          ? envelope.retryable
          : response.status >= 500,
      details: envelope?.details,
      requestId: response.headers.get("x-request-id"),
    });
  }
}

export function isAbortError(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "name" in error &&
    (error as { name?: unknown }).name === "AbortError"
  );
}

export interface ApiRequestOptions {
  method?: string;
  body?: unknown;
  signal?: AbortSignal;
  headers?: HeadersInit;
}

/**
 * Obtain the current loopback endpoint and attach the service bearer token.
 * The endpoint is read for every request so a restarted sidecar (new port and
 * token) is picked up without a stale module-level cache.
 */
export async function authorizedFetch(
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  let endpoint;
  try {
    endpoint = await getServiceEndpoint();
  } catch (error) {
    throw new ApiError("The desktop bridge is unavailable.", {
      code: "bridge_unavailable",
      status: 0,
      retryable: false,
      cause: error,
    });
  }

  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${endpoint.token}`);

  try {
    return await fetch(`${endpoint.baseUrl}${path}`, { ...init, headers });
  } catch (error) {
    if (isAbortError(error)) {
      throw error;
    }
    throw new ApiError("Could not reach the local service.", {
      code: "network_error",
      status: 0,
      retryable: true,
      cause: error,
    });
  }
}

/** Fetch and decode a JSON response, normalizing every failure to ApiError. */
export async function apiFetch<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  let body: BodyInit | undefined;

  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.body);
  }

  const response = await authorizedFetch(path, {
    method: options.method,
    signal: options.signal,
    headers,
    body,
  });
  return decodeResponse<T>(response);
}

/** Send a raw body (such as an image upload) and decode a JSON response. */
export async function apiSend<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await authorizedFetch(path, init);
  return decodeResponse<T>(response);
}

async function decodeResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    throw await ApiError.fromResponse(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  if (!text) {
    return undefined as T;
  }

  try {
    return JSON.parse(text) as T;
  } catch {
    throw new ApiError("The local service returned malformed JSON.", {
      code: "invalid_response",
      status: response.status,
      retryable: false,
      details: { body: text.slice(0, 500) },
      requestId: response.headers.get("x-request-id"),
    });
  }
}

/** Fetch a binary response such as a cover or EPUB. */
export async function apiBlob(
  path: string,
  options: { signal?: AbortSignal } = {},
): Promise<Blob> {
  const response = await authorizedFetch(path, {
    signal: options.signal,
    headers: { Accept: "application/octet-stream" },
  });
  if (!response.ok) {
    throw await ApiError.fromResponse(response);
  }
  return response.blob();
}
