import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ServiceGate } from "../app/ServiceGate";
import { ServiceStatusProvider } from "../app/service-context";
import { failedService, READY_SERVICE, READY_STATUS } from "./fixtures";
import { renderWithProviders } from "./render-app";

const mocks = vi.hoisted(() => ({
  restartService: vi.fn(),
}));

vi.mock("../lib/service", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/service")>();
  return { ...actual, restartService: mocks.restartService };
});

describe("service gate", () => {
  beforeEach(() => {
    mocks.restartService.mockResolvedValue(READY_STATUS);
  });

  it("shows children when the service is ready", () => {
    renderWithProviders(
      <ServiceStatusProvider value={READY_SERVICE}>
        <ServiceGate>
          <p>Protected content</p>
        </ServiceGate>
      </ServiceStatusProvider>,
    );

    expect(screen.getByText("Protected content")).toBeInTheDocument();
  });

  it("shows a starting state while the service starts", () => {
    renderWithProviders(
      <ServiceStatusProvider
        value={{
          status: { ...READY_STATUS, status: "starting", endpoint: null },
          bridgeError: null,
        }}
      >
        <ServiceGate>
          <p>Protected content</p>
        </ServiceGate>
      </ServiceStatusProvider>,
    );

    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Starting the local service",
      }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Protected content")).not.toBeInTheDocument();
  });

  it("retries a failed service", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <ServiceStatusProvider value={failedService()}>
        <ServiceGate>
          <p>Protected content</p>
        </ServiceGate>
      </ServiceStatusProvider>,
    );

    expect(
      screen.getByRole("heading", {
        level: 2,
        name: "Local service unavailable",
      }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Retry" }));

    expect(mocks.restartService).toHaveBeenCalledTimes(1);
  });
});
