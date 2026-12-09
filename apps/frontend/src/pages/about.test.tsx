// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "@/api/client";
import type { SystemHealth } from "@/api/types";
import { HeaderStatus } from "@/components/header-status";
import { AboutPage } from "@/pages/about";

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  api: { systemHealth: vi.fn() },
}));

const health = (components: SystemHealth["components"], overall: SystemHealth["overall"] = "OK"): SystemHealth => ({
  overall,
  components,
});
const comp = (name: string, llm_mode: "live" | "replay" | null, status = "OK", detail: string | null = null) => ({
  name,
  status,
  detail,
  llm_mode,
});

beforeEach(() => vi.mocked(api.systemHealth).mockReset());
afterEach(cleanup);

describe("AboutPage", () => {
  it("renders the component table, replay badge, synthetic statement and limitations", async () => {
    vi.mocked(api.systemHealth).mockResolvedValue(
      health(
        [comp("orchestrator", null), comp("sigint-agent", "replay"), comp("osint-agent", "live", "DOWN", "<b>unreachable</b>")],
        "DEGRADED",
      ),
    );
    render(
      <MemoryRouter>
        <AboutPage />
      </MemoryRouter>,
    );
    const table = await screen.findByTestId("component-table");
    expect(within(table).getByText("sigint-agent")).toBeTruthy();
    expect(within(table).getByText("Down")).toBeTruthy();
    // Data text is rendered as text, never parsed as markup.
    expect(within(table).getByText("<b>unreachable</b>")).toBeTruthy();
    expect(table.querySelector("b")).toBeNull();
    expect(screen.getByTestId("replay-badge").textContent).toBe("MIXED: sigint-agent=replay");
    expect(screen.getByText(/All data in this console is synthetic/)).toBeTruthy();
    expect(screen.getByText("No real data")).toBeTruthy();
    expect(screen.getByText("No production security claims")).toBeTruthy();
    expect(screen.getByText("Single-process orchestrator")).toBeTruthy();
  });

  it("shows no badge when all agents are live", async () => {
    vi.mocked(api.systemHealth).mockResolvedValue(health([comp("sigint-agent", "live")]));
    render(
      <MemoryRouter>
        <AboutPage />
      </MemoryRouter>,
    );
    await screen.findByTestId("component-table");
    expect(screen.queryByTestId("replay-badge")).toBeNull();
  });
});

describe("HeaderStatus", () => {
  it("shows the replay badge and a health chip linking to /about", async () => {
    vi.mocked(api.systemHealth).mockResolvedValue(health([comp("sigint-agent", "replay"), comp("osint-agent", "replay")]));
    render(
      <MemoryRouter>
        <HeaderStatus />
      </MemoryRouter>,
    );
    await waitFor(() => expect(screen.getByTestId("replay-badge").textContent).toBe("REPLAY"));
    expect(screen.getByTestId("health-indicator").getAttribute("href")).toBe("/about");
  });
});
