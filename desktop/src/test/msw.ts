import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

import { SERVICE_ENDPOINT, makeDiagnostics } from "./fixtures";

/**
 * Shared MSW server for the desktop test suite. Individual tests register
 * their handlers with `server.use(...)`, which override these defaults; the
 * app shell queries runtime diagnostics on every route, so a healthy default
 * keeps unrelated tests focused on their own surface.
 */
export const server = setupServer(
  http.get(`${SERVICE_ENDPOINT}/api/system/diagnostics`, () =>
    HttpResponse.json(makeDiagnostics()),
  ),
);
