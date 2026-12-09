// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ContextFinding, RetractionImpact } from "@/api/types";
import { EvidenceTab } from "@/components/detail/evidence-tab";

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  api: { retract: vi.fn() },
}));

afterEach(cleanup);

type Ev = ContextFinding["evidence"][number];
function ev(over: Partial<Ev> = {}): Ev {
  return { evidence_id: "ev-sig-RLY", owner_node_id: "ENT-HANDLE", sha256: "ab".repeat(32), status: "ACTIVE", summary: "Relay log entry", ...over };
}
function finding(id: string, evidence: Ev[], over: Partial<ContextFinding> = {}): ContextFinding {
  return {
    id,
    about: ["ENT-1"],
    attempt: 1,
    classification: "DEMO-LOW",
    confidence: 0.8,
    confidence_band: "HIGH",
    created_at: "2026-11-26T10:00:00Z",
    evidence: evidence as ContextFinding["evidence"],
    kind: "OBSERVATION",
    model_id: "m",
    prompt_version: "v1",
    source_node_id: "sigint-agent",
    statement: "s",
    status: "ACTIVE",
    task_id: "tsk_1",
    valid_from: "2026-11-25T00:00:00Z",
    valid_until: "2026-11-26T00:00:00Z",
    ...over,
  };
}

const rows = () => screen.getAllByTestId("evidence-row");
const retractButton = (row: HTMLElement) => within(row).getByRole("button", { name: /^Retract / }) as HTMLButtonElement;

describe("EvidenceTab", () => {
  it("evidence list is deduplicated across findings", () => {
    render(
      <EvidenceTab
        investigationId="inv_1"
        investigationTerminal
        onRetracted={vi.fn()}
        findings={[finding("fnd_a", [ev()]), finding("fnd_b", [ev(), ev({ evidence_id: "ev-geo-1", summary: "Cell dwell" })])]}
      />,
    );
    expect(rows()).toHaveLength(2);
    const relay = rows().find((r) => r.getAttribute("data-evidence-id") === "ev-sig-RLY")!;
    // Both findings that cite the evidence are listed on its one row.
    expect(within(relay).getByText("fnd_a")).toBeTruthy();
    expect(within(relay).getByText("fnd_b")).toBeTruthy();
  });

  it("retract disabled while running and for retracted evidence", () => {
    const findings = [finding("fnd_a", [ev(), ev({ evidence_id: "ev-old", status: "RETRACTED" })])];
    const { rerender } = render(<EvidenceTab investigationId="inv_1" investigationTerminal={false} onRetracted={vi.fn()} findings={findings} />);
    for (const r of rows()) expect(retractButton(r).disabled).toBe(true);
    expect(screen.getByTestId("evidence-run-note").textContent).toMatch(/run ends/i);

    rerender(<EvidenceTab investigationId="inv_1" investigationTerminal onRetracted={vi.fn()} findings={findings} />);
    const byId = (id: string) => rows().find((r) => r.getAttribute("data-evidence-id") === id)!;
    expect(retractButton(byId("ev-sig-RLY")).disabled).toBe(false);
    expect(retractButton(byId("ev-old")).disabled).toBe(true);
    expect(within(byId("ev-old")).getByText("RETRACTED")).toBeTruthy();
    expect(screen.queryByTestId("evidence-run-note")).toBeNull();
  });

  it("marks the selected evidence row", () => {
    render(
      <EvidenceTab
        investigationId="inv_1"
        investigationTerminal
        onRetracted={vi.fn()}
        selectedEvidenceId="ev-geo-1"
        findings={[finding("fnd_a", [ev(), ev({ evidence_id: "ev-geo-1" })])]}
      />,
    );
    const selected = rows().filter((r) => r.getAttribute("aria-current") === "true");
    expect(selected.map((r) => r.getAttribute("data-evidence-id"))).toEqual(["ev-geo-1"]);
  });

  it("renders summaries as plain text", () => {
    const s = "<img src=x onerror=alert(1)>";
    const { container } = render(
      <EvidenceTab investigationId="inv_1" investigationTerminal onRetracted={vi.fn()} findings={[finding("fnd_a", [ev({ summary: s })])]} />,
    );
    expect(screen.getByText(s)).toBeTruthy();
    expect(container.querySelector("img")).toBeNull();
  });

  it("empty state when no finding cites evidence", () => {
    render(<EvidenceTab investigationId="inv_1" investigationTerminal onRetracted={vi.fn()} findings={[finding("fnd_a", [])]} />);
    expect(screen.getByTestId("evidence-empty")).toBeTruthy();
  });

  it("shows the latest impact set, links its rows, and treats the evidence as retracted at once", () => {
    const impact: RetractionImpact = {
      decision_id: "dec_1",
      evidence_id: "ev-sig-RLY",
      finding_ids: ["fnd_a"],
      assessment_ids: ["asm_1"],
      assertion_ids: ["ast_1"],
    };
    const onOpenFinding = vi.fn();
    const onOpenAssessment = vi.fn();
    render(
      <EvidenceTab
        investigationId="inv_1"
        investigationTerminal
        onRetracted={vi.fn()}
        impact={impact}
        onOpenFinding={onOpenFinding}
        onOpenAssessment={onOpenAssessment}
        findings={[finding("fnd_a", [ev()])]}
      />,
    );
    const panel = within(screen.getByTestId("retraction-impact"));
    expect(panel.getByText(/ev-sig-RLY/)).toBeTruthy();
    fireEvent.click(panel.getByRole("button", { name: "fnd_a" }));
    expect(onOpenFinding).toHaveBeenCalledWith("fnd_a");
    fireEvent.click(panel.getByRole("button", { name: "asm_1" }));
    expect(onOpenAssessment).toHaveBeenCalledWith("asm_1");
    expect(panel.getByText("ast_1")).toBeTruthy();
    // Server succeeded; the row does not wait for the findings refetch to show RETRACTED.
    expect(retractButton(rows()[0]!).disabled).toBe(true);
    expect(within(rows()[0]!).getByText("RETRACTED")).toBeTruthy();
  });
});
