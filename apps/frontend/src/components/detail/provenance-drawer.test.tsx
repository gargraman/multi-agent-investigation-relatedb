// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, api } from "@/api/client";
import type { Provenance } from "@/api/types";
import { ProvenanceDrawer } from "@/components/detail/provenance-drawer";

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  api: { provenance: vi.fn() },
}));

const provenance = vi.mocked(api.provenance);

const TRAIL: Provenance = {
  assessment_id: "asm_1",
  findings: [
    {
      finding_id: "fnd_sig_1",
      source_agent_id: "sigint-agent",
      status: "ACTIVE",
      classification: "DEMO-LOW",
      evidence: [{ evidence_id: "ev-sig-RLY", owner_node_id: "ENT-HANDLE-1", sha256: "c".repeat(64), status: "RETRACTED" }],
    },
    {
      finding_id: "fnd_geo_1",
      source_agent_id: "geoint-agent",
      status: "DISPUTED",
      classification: "DEMO-HIGH",
      evidence: [{ evidence_id: "ev-geo-1", owner_node_id: "ENT-ORG-2", sha256: "d".repeat(64), status: "ACTIVE" }],
    },
  ],
};

beforeEach(() => {
  provenance.mockReset();
  // jsdom has no layout, so scrollIntoView is absent.
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(cleanup);

describe("ProvenanceDrawer", () => {
  it("renders nothing and fetches nothing while closed", () => {
    render(<ProvenanceDrawer assessmentId="asm_1" open={false} onOpenChange={() => {}} />);
    expect(screen.queryByTestId("provenance-drawer")).toBeNull();
    expect(provenance).not.toHaveBeenCalled();
  });

  it("shows assessment, each cited finding and its evidence", async () => {
    provenance.mockResolvedValue(TRAIL);
    render(<ProvenanceDrawer assessmentId="asm_1" open onOpenChange={() => {}} />);

    const drawer = await screen.findByTestId("provenance-drawer");
    expect(provenance).toHaveBeenCalledWith("asm_1", expect.anything());
    await within(drawer).findByText("fnd_sig_1");
    expect(within(drawer).getByText("asm_1")).toBeTruthy();
    const rows = within(drawer).getAllByTestId("provenance-finding");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]!).getByText("sigint-agent")).toBeTruthy();
    expect(within(rows[0]!).getByText("DEMO-LOW")).toBeTruthy();
    expect(within(rows[0]!).getByText("ev-sig-RLY")).toBeTruthy();
    expect(within(rows[0]!).getByText("ENT-HANDLE-1")).toBeTruthy();
    expect(within(rows[0]!).getByText("RETRACTED")).toBeTruthy();
    expect(within(rows[1]!).getByTestId("finding-status").getAttribute("data-status")).toBe("DISPUTED");
    expect(within(rows[1]!).getByText("ACTIVE")).toBeTruthy();
  });

  it("marks and scrolls to the focused finding", async () => {
    provenance.mockResolvedValue(TRAIL);
    render(<ProvenanceDrawer assessmentId="asm_1" open focusFindingId="fnd_geo_1" onOpenChange={() => {}} />);

    const rows = await screen.findAllByTestId("provenance-finding");
    expect(rows[0]!.hasAttribute("data-focused")).toBe(false);
    expect(rows[1]!.getAttribute("data-focused")).toBe("true");
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  it("shows a problem alert on failure and retries", async () => {
    provenance.mockRejectedValueOnce(new ApiError({ type: "about:blank", title: "Not found", status: 404, detail: "no such assessment" }));
    provenance.mockResolvedValue(TRAIL);
    render(<ProvenanceDrawer assessmentId="asm_1" open onOpenChange={() => {}} />);

    const alert = await screen.findByTestId("problem-alert");
    expect(alert.textContent).toContain("no such assessment");
    fireEvent.click(screen.getByRole("button", { name: /retry/i }));
    await waitFor(() => expect(screen.getAllByTestId("provenance-finding")).toHaveLength(2));
  });

  it("closes through the close button", async () => {
    provenance.mockResolvedValue(TRAIL);
    const onOpenChange = vi.fn();
    render(<ProvenanceDrawer assessmentId="asm_1" open onOpenChange={onOpenChange} />);
    await screen.findByTestId("provenance-drawer");
    fireEvent.click(screen.getByRole("button", { name: /close/i }));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });
});
