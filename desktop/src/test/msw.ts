import { setupServer } from "msw/node";

/**
 * Shared MSW server for the desktop test suite. Individual tests register
 * their handlers with `server.use(...)`; anything unexpected fails loudly.
 */
export const server = setupServer();
