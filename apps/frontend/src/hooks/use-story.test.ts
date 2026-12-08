// @vitest-environment jsdom
import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ContextFinding, HiddenLink, InvestigationContext, ScenarioSummary, TimelineEvent } from "@/api/types";
import { useStory, type StoryInputs } from "@/hooks/use-story";

vi.mock("@/api/client", () => ({ api: { audit: vi.fn(), contradictions: vi.fn(), provenance: vi.fn() } }));

const SCENARIO: ScenarioSummary = {
  id: "retraction",
  version: "1",
  objective: "o",
  task_count: 3,
  agents: ["sigint-agent", "geoint-agent", "analysis-agent"],
  entities: [],
  story: {
    headline: "h",
    beat: "b",
    steps: [
      { id: "hidden-link", label: "link", done_when: { hidden_link: { a: "A", via: "C", b: "B" } } },
      { id: "retract", label: "retract", done_when: { retracted: { evidence_id: "ev-sig-RLY" } } },
      { id: "link-gone", label: "gone", done_when: { hidden_link: { a: "A", via: "C", b: "B", absent: true } } },
    ],
  },
};
const PATH: HiddenLink = { entity_a: "A", via: "C", entity_b: "B", disputed: false, sigint_findings: [], geoint_findings: [], windows: [] };
const CTX: InvestigationContext = { investigation_id: "inv_1", status: "COMPLETED", findings: [], assessment: null };
const retractEvent: TimelineEvent = {
  seq: 9,
  type: "evidence.retracted",
  investigation_id: "inv_1",
  created_at: "2026-11-26T10:00:00Z",
  payload: { evidence_id: "ev-sig-RLY", decision_id: "d", findings: 1, assertions: 1, assessments: 1 },
};

function statuses(r: ReturnType<typeof useStory>) {
  return Object.fromEntries((r?.results ?? []).map((x) => [x.id, x.status]));
}

describe("useStory", () => {
  it("returns null without a story", () => {
    const { result } = renderHook(() =>
      useStory("inv_1", { ...SCENARIO, story: null }, { events: [], status: "RUNNING", statusReason: null, context: null, contextFresh: false, links: null, linksFresh: false }),
    );
    expect(result.current).toBeNull();
  });

  it("latches a done step when its data goes away, and replays change nothing", () => {
    const base: StoryInputs = { events: [], status: "COMPLETED", statusReason: null, context: CTX, contextFresh: true, links: [PATH], linksFresh: true };
    const { result, rerender } = renderHook((p: StoryInputs) => useStory("inv_1", SCENARIO, p), { initialProps: base });
    expect(statuses(result.current)).toEqual({ "hidden-link": "done", retract: "waiting_operator", "link-gone": "pending" });

    // Links re-read before the retraction event arrives: the earlier tick stays (FR-512a).
    rerender({ ...base, links: [] });
    expect(statuses(result.current)["hidden-link"]).toBe("done");

    rerender({ ...base, links: [], events: [retractEvent] });
    const after = statuses(result.current);
    expect(after).toEqual({ "hidden-link": "done", retract: "done", "link-gone": "done" });

    // SSE reconnect replays the same event (the page's merge keeps one copy, but a new array arrives).
    rerender({ ...base, links: [], events: [{ ...retractEvent }] });
    expect(statuses(result.current)).toEqual(after);
  });

  it("does not fail the final step while links are re-read after the retraction event (realistic order)", () => {
    const base: StoryInputs = { events: [], status: "COMPLETED", statusReason: null, context: CTX, contextFresh: true, links: [PATH], linksFresh: true };
    const { result, rerender } = renderHook((p: StoryInputs) => useStory("inv_1", SCENARIO, p), { initialProps: base });
    expect(statuses(result.current)).toEqual({ "hidden-link": "done", retract: "waiting_operator", "link-gone": "pending" });

    // The event lands first; the page's links read is now in flight and still holds the old path.
    rerender({ ...base, events: [retractEvent], linksFresh: false });
    const mid = result.current!.results;
    expect(mid.find((r) => r.id === "retract")?.status).toBe("done");
    expect(mid.find((r) => r.id === "link-gone")?.status).toBe("pending");
    expect(mid.some((r) => r.status === "failed")).toBe(false);

    // The re-read lands: the path is gone.
    rerender({ ...base, events: [retractEvent], links: [], linksFresh: true });
    expect(statuses(result.current)).toEqual({ "hidden-link": "done", retract: "done", "link-gone": "done" });
    expect(result.current!.removed).toEqual([{ a: "A", via: "C", b: "B", evidenceId: "ev-sig-RLY" }]);
  });

  it("a fresh findings read that predates its own refresh does not end the run for the card", () => {
    const base: StoryInputs = { events: [], status: "COMPLETED", statusReason: null, context: CTX, contextFresh: false, links: [], linksFresh: true };
    const { result } = renderHook((p: StoryInputs) => useStory("inv_1", SCENARIO, p), { initialProps: base });
    expect(result.current!.run.terminal).toBe(false);
    expect(result.current!.results.every((r) => r.status === "pending")).toBe(true);
  });

  it("reload of a retracted run: no false failure before the SSE history replay arrives", () => {
    const relay = {
      id: "fnd_relay",
      about: ["ENT-ECHO", "ENT-FOXTROT"],
      evidence: [{ evidence_id: "ev-sig-RLY", owner_node_id: "sigint-agent", sha256: "x", status: "RETRACTED", summary: "relay log" }],
      source_node_id: "sigint-agent",
      status: "NEEDS_REVIEW",
    } as unknown as ContextFinding;
    // inv, findings and links have landed; the replayed evidence.retracted event has not.
    const inputs: StoryInputs = {
      events: [],
      status: "COMPLETED",
      statusReason: null,
      context: { ...CTX, findings: [relay] },
      contextFresh: true,
      links: [],
      linksFresh: true,
    };
    const { result } = renderHook(() => useStory("inv_1", SCENARIO, inputs));
    expect(statuses(result.current)).toEqual({ "hidden-link": "done", retract: "done", "link-gone": "done" });
    expect(result.current!.removed).toEqual([{ a: "A", via: "C", b: "B", evidenceId: "ev-sig-RLY" }]);
  });
});
