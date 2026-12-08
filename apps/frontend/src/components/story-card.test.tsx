// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Story } from "@/api/types";
import { StoryCard } from "@/components/story-card";
import type { RunState, StepResult } from "@/lib/story/evaluate";

afterEach(cleanup);

const STORY: Story = {
  headline: "One source turns out unreliable, and you see exactly what it touched.",
  beat: "A source turns out unreliable, and you see exactly what it touched",
  steps: [
    { id: "relay-contact", label: "SIGINT: ECHO and FOXTROT are in contact (relay log)", done_when: { finding: { about_all: ["ENT-ECHO"] } } },
    { id: "provenance", label: "Trace the assessment back to its evidence", done_when: { provenance: {} }, show_me: "provenance" },
    { id: "hidden-link", label: "Hidden link ALPHA to CHARLIE to BRAVO", done_when: { hidden_link: { a: "A", via: "C", b: "B" } }, show_me: "hidden_link" },
    {
      id: "retract-relay",
      label: "Retract the relay log (ev-sig-RLY)",
      done_when: { retracted: { evidence_id: "ev-sig-RLY" } },
      show_me: "evidence",
      evidence_id: "ev-sig-RLY",
    },
    { id: "link-gone", label: "The link is gone", done_when: { hidden_link: { a: "A", via: "C", b: "B", absent: true } }, show_me: "hidden_link" },
  ],
};

const COMPLETED: RunState = { status: "COMPLETED", reason: null, terminal: true };

function renderCard(results: StepResult[], run: RunState = COMPLETED, extra: Partial<Parameters<typeof StoryCard>[0]> = {}) {
  const props = {
    story: STORY,
    results,
    run,
    open: vi.fn(),
    onOpenProvenance: vi.fn(),
    onFocusHiddenLink: vi.fn(),
    ...extra,
  };
  render(<StoryCard {...props} />);
  return props;
}

function step(id: string) {
  return document.querySelector(`[data-step-id="${id}"]`) as HTMLElement;
}

describe("StoryCard", () => {
  it("renders headline, beat and steps in manifest order with their status", () => {
    renderCard([
      { id: "relay-contact", status: "done" },
      { id: "provenance", status: "failed", reason: "not found in this run" },
      { id: "hidden-link", status: "pending" },
      { id: "retract-relay", status: "waiting_operator" },
      { id: "link-gone", status: "pending" },
    ]);
    expect(screen.getByText(STORY.headline)).toBeTruthy();
    expect(screen.getByText(STORY.beat)).toBeTruthy();
    const list = screen.getByRole("list");
    expect(list.getAttribute("aria-live")).toBe("polite");
    const ids = Array.from(list.querySelectorAll("[data-step-id]")).map((el) => el.getAttribute("data-step-id"));
    expect(ids).toEqual(STORY.steps.map((s) => s.id));
    expect(step("relay-contact").getAttribute("data-step-status")).toBe("done");
    // State is never colour alone: each step carries a text label.
    expect(within(step("relay-contact")).getByText("Done")).toBeTruthy();
    expect(within(step("provenance")).getByText("Failed")).toBeTruthy();
    expect(within(step("provenance")).getByText("not found in this run")).toBeTruthy();
    expect(within(step("hidden-link")).getByText("Pending")).toBeTruthy();
  });

  it("done step with show_me renders Show me; clicking it calls open with the target", () => {
    const props = renderCard([
      { id: "relay-contact", status: "done" },
      { id: "provenance", status: "done" },
      { id: "hidden-link", status: "done" },
      { id: "retract-relay", status: "done" },
      { id: "link-gone", status: "pending" },
    ]);
    expect(within(step("relay-contact")).queryByRole("button")).toBeNull();
    expect(within(step("link-gone")).queryByRole("button")).toBeNull();
    const retract = within(step("retract-relay")).getByRole("button", { name: /show me/i });
    // The last done step's button is emphasised.
    expect(retract.getAttribute("data-emphasis")).toBe("true");
    expect(within(step("provenance")).getByRole("button", { name: /show me/i }).getAttribute("data-emphasis")).toBe("false");
    fireEvent.click(retract);
    expect(props.open).toHaveBeenCalledWith("evidence", { evidenceId: "ev-sig-RLY" });
    fireEvent.click(within(step("provenance")).getByRole("button", { name: /show me/i }));
    expect(props.onOpenProvenance).toHaveBeenCalled();
    fireEvent.click(within(step("hidden-link")).getByRole("button", { name: /show me/i }));
    expect(props.onFocusHiddenLink).toHaveBeenCalledWith({ a: "A", via: "C", b: "B" });
  });

  it("shows a done step's detail under its label, as plain text, and hides it otherwise", () => {
    const story: Story = { ...STORY, steps: [{ id: "au", label: "Audit: ≥ 1 finding filtered above clearance", done_when: { audit: { filtered_min: 1 } } }] };
    const detail = "2 findings filtered above clearance for analysis-agent (audited, counts only)";
    renderCard([{ id: "au", status: "done", detail }], COMPLETED, { story });
    expect(within(step("au")).getByTestId("story-step-detail").textContent).toBe(detail);
    cleanup();
    renderCard([{ id: "au", status: "pending", detail }], { status: "RUNNING", reason: null, terminal: false }, { story });
    expect(within(step("au")).queryByTestId("story-step-detail")).toBeNull();
  });

  it("maps tab targets and passes the contradiction rule's entity", () => {
    const story: Story = {
      headline: "h",
      beat: "b",
      steps: [
        { id: "c", label: "c", done_when: { contradiction: { entity: "ENT-ALPHA" } }, show_me: "contradictions" },
        { id: "g", label: "g", done_when: { audit: { filtered_min: 1 } }, show_me: "graph" },
      ],
    };
    const props = renderCard(
      [
        { id: "c", status: "done" },
        { id: "g", status: "done" },
      ],
      COMPLETED,
      { story },
    );
    fireEvent.click(within(step("c")).getByRole("button", { name: /show me/i }));
    expect(props.open).toHaveBeenCalledWith("contradictions", { entityId: "ENT-ALPHA" });
    fireEvent.click(within(step("g")).getByRole("button", { name: /show me/i }));
    expect(props.open).toHaveBeenCalledWith("graph", undefined);
  });

  it("hides provenance Show me when the drawer cannot open", () => {
    renderCard(
      [
        { id: "relay-contact", status: "done" },
        { id: "provenance", status: "done" },
        { id: "hidden-link", status: "pending" },
        { id: "retract-relay", status: "pending" },
        { id: "link-gone", status: "pending" },
      ],
      COMPLETED,
      { onOpenProvenance: undefined },
    );
    expect(within(step("provenance")).queryByRole("button")).toBeNull();
  });

  it("waiting step asks the operator to retract and opens the evidence", () => {
    const props = renderCard([
      { id: "relay-contact", status: "done" },
      { id: "provenance", status: "done" },
      { id: "hidden-link", status: "done" },
      { id: "retract-relay", status: "waiting_operator" },
      { id: "link-gone", status: "pending" },
    ]);
    expect(within(step("retract-relay")).getByText("Waiting for operator")).toBeTruthy();
    fireEvent.click(within(step("retract-relay")).getByRole("button", { name: /retract ev-sig-RLY to continue/i }));
    expect(props.open).toHaveBeenCalledWith("evidence", { evidenceId: "ev-sig-RLY" });
  });

  it("notes a PARTIAL or FAILED run in the header", () => {
    renderCard(
      STORY.steps.map((s) => ({ id: s.id, status: "failed" as const, reason: "PARTIAL: deadline_exceeded" })),
      { status: "PARTIAL", reason: "deadline_exceeded", terminal: true },
    );
    expect(screen.getByTestId("story-run-note").textContent).toBe("This run ended PARTIAL: deadline_exceeded.");
  });

  it("shows no run note while the run is live", () => {
    renderCard(
      STORY.steps.map((s) => ({ id: s.id, status: "pending" as const })),
      { status: "RUNNING", reason: null, terminal: false },
    );
    expect(screen.queryByTestId("story-run-note")).toBeNull();
  });
});
