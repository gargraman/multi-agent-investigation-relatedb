// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { ContextFinding } from "@/api/types";
import { FindingsTab } from "@/components/detail/findings-tab";

afterEach(cleanup);

function finding(over: Partial<ContextFinding> = {}): ContextFinding {
  return {
    id: "fnd_1",
    about: ["ENT-1"],
    attempt: 1,
    classification: "DEMO-LOW",
    confidence: 0.8,
    confidence_band: "HIGH",
    created_at: "2026-11-26T10:00:00Z",
    evidence: [{ evidence_id: "ev-1", owner_node_id: "ENT-1", sha256: "a".repeat(64), status: "ACTIVE", summary: "Relay log entry" }],
    kind: "OBSERVATION",
    model_id: "gpt-demo",
    prompt_version: "v1",
    source_node_id: "sigint-agent",
    statement: "Handle contacted the relay.",
    status: "ACTIVE",
    task_id: "tsk_1",
    valid_from: "2026-11-25T00:00:00Z",
    valid_until: "2026-11-26T00:00:00Z",
    ...over,
  };
}

describe("FindingsTab", () => {
  it("renders distinct data-status badges for DISPUTED and NEEDS_REVIEW", () => {
    render(
      <FindingsTab
        findings={[
          finding({ id: "fnd_d", status: "DISPUTED" }),
          finding({ id: "fnd_n", status: "NEEDS_REVIEW" }),
          finding({ id: "fnd_a", status: "ACTIVE" }),
        ]}
      />,
    );
    const badge = (id: string) => {
      const row = document.querySelector(`[data-finding-id="${id}"]`) as HTMLElement;
      return within(row).getByTestId("finding-status");
    };
    expect(badge("fnd_d").getAttribute("data-status")).toBe("DISPUTED");
    expect(badge("fnd_n").getAttribute("data-status")).toBe("NEEDS_REVIEW");
    expect(badge("fnd_a").getAttribute("data-status")).toBe("ACTIVE");
    expect(badge("fnd_d").textContent).toContain("DISPUTED");
    expect(badge("fnd_n").textContent).toContain("NEEDS_REVIEW");
    // Icon and class differ, so the states are not told apart by colour alone.
    expect(badge("fnd_d").querySelector("svg")!.innerHTML).not.toBe(badge("fnd_n").querySelector("svg")!.innerHTML);
    expect(badge("fnd_d").className).not.toBe(badge("fnd_n").className);
  });

  it("each row shows SYNTHETIC, agent, band and classification", () => {
    render(<FindingsTab findings={[finding({ id: "a" }), finding({ id: "b", classification: "DEMO-HIGH", source_node_id: "geoint-agent" })]} />);
    const rows = screen.getAllByTestId("finding-row");
    expect(rows).toHaveLength(2);
    for (const r of rows) {
      expect(within(r).getByText("SYNTHETIC")).toBeTruthy();
      expect(within(r).getByText("HIGH")).toBeTruthy();
    }
    expect(within(rows[1]!).getByText("geoint-agent")).toBeTruthy();
    expect(within(rows[1]!).getByText("DEMO-HIGH")).toBeTruthy();
    expect(rows[0]!.getAttribute("data-finding-id")).toBe("a");
  });

  it("renders statements as plain text", () => {
    const s = "<img src=x onerror=alert(1)> **bold**";
    const { container } = render(<FindingsTab findings={[finding({ statement: s })]} />);
    expect(screen.getByText(s)).toBeTruthy();
    expect(container.querySelector("img")).toBeNull();
  });

  it("marks highlighted rows only", () => {
    render(<FindingsTab findings={[finding({ id: "a" }), finding({ id: "b" })]} highlightIds={["b"]} />);
    const rows = screen.getAllByTestId("finding-row");
    expect(rows[0]!.hasAttribute("data-highlighted")).toBe(false);
    expect(rows[1]!.getAttribute("data-highlighted")).toBe("true");
  });

  it("shows a retracted evidence ref with a labelled badge", () => {
    render(
      <FindingsTab
        findings={[
          finding({
            evidence: [{ evidence_id: "ev-9", owner_node_id: "ENT-2", sha256: "b".repeat(64), status: "RETRACTED", summary: "Retracted log" }],
          }),
        ]}
      />,
    );
    expect(screen.getByText("RETRACTED")).toBeTruthy();
    expect(screen.getByText("ev-9")).toBeTruthy();
  });

  it("empty state explains the wait while the run is live and the outcome once it ended", () => {
    const { rerender } = render(<FindingsTab findings={[]} />);
    expect(screen.getByTestId("findings-empty").textContent).toMatch(/commit/i);
    rerender(<FindingsTab findings={[]} runEnded />);
    expect(screen.getByTestId("findings-empty").textContent).toMatch(/ended/i);
  });
});
