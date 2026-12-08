// @vitest-environment jsdom
import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ContextFinding, HiddenLink, InvestigationContext, ScenarioSummary, TimelineEvent } from "@/api/types";
import { ApiError, api } from "@/api/client";
import { useStory, type StoryInputs } from "@/hooks/use-story";

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  api: { audit: vi.fn(), contradictions: vi.fn(), provenance: vi.fn() },
}));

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

  describe("fetched sources (audit, contradictions)", () => {
    const AUDIT_STORY: ScenarioSummary = {
      ...SCENARIO,
      id: "over-classified",
      story: {
        headline: "h",
        beat: "b",
        steps: [
          { id: "audit", label: "audit", done_when: { audit: { filtered_min: 1 } } },
          { id: "pair", label: "pair", done_when: { contradiction: { entity: "ENT-ALPHA" } } },
        ],
      },
    };
    const ENDED: StoryInputs = { events: [], status: "PARTIAL", statusReason: "deadline_exceeded", context: { ...CTX, status: "PARTIAL" }, contextFresh: true, links: [], linksFresh: true };
    const filtered = {
      investigation_id: "inv_1",
      denied_total: 0,
      reads: [{ caller: "analysis-agent", operation: "read_findings", outcome: "FILTERED" as const, count: 1, filtered_above_clearance_total: 1 }],
    };
    beforeEach(() => {
      vi.mocked(api.audit).mockReset();
      vi.mocked(api.contradictions).mockReset();
      vi.mocked(api.provenance).mockReset();
    });

    it("a failed read fails the step with the read problem, never 'not found in this run'", async () => {
      vi.mocked(api.audit).mockRejectedValue(new ApiError({ type: "about:blank", title: "Bad gateway", status: 502 }));
      vi.mocked(api.contradictions).mockResolvedValue([]);
      const { result } = renderHook(() => useStory("inv_1", AUDIT_STORY, ENDED));
      await waitFor(() => expect(result.current!.results.find((r) => r.id === "audit")?.status).toBe("failed"));
      const audit = result.current!.results.find((r) => r.id === "audit")!;
      expect(audit.reason).toBe("could not read audit: Bad gateway");
      // The read that worked still reports absence in the run's terms.
      expect(result.current!.results.find((r) => r.id === "pair")?.reason).toBe("PARTIAL: deadline_exceeded");
    });

    it("a latch that shrinks the reads still needed does not unsettle the card (no blink)", async () => {
      vi.mocked(api.audit).mockResolvedValue(filtered);
      // First read: no pairs. Any later read never answers (still in flight).
      vi.mocked(api.contradictions).mockResolvedValueOnce([]).mockImplementation(() => new Promise(() => {}));
      const { result } = renderHook(() => useStory("inv_1", AUDIT_STORY, ENDED));
      await waitFor(() => expect(result.current!.results.find((r) => r.id === "audit")?.status).toBe("done"));
      // The audit latch changed the fetch key (audit no longer needed) and a new read started.
      await waitFor(() => expect(api.contradictions).toHaveBeenCalledTimes(2));
      expect(result.current!.run.terminal).toBe(true);
      expect(result.current!.results.find((r) => r.id === "pair")?.status).toBe("failed");
    });
  });
});
