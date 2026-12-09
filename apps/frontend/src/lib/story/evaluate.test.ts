import { describe, expect, it } from "vitest";

import type { Assessment, AuditSummary, ContextFinding, HiddenLink, Provenance, ScenarioEntity, Story } from "@/api/types";
import {
  evaluateStory,
  peopleOf,
  sourcesNeeded,
  type RunState,
  type StepStatus,
  type StoryData,
} from "@/lib/story/evaluate";

const ENTITIES: ScenarioEntity[] = [
  { id: "ENT-ALPHA", type: "PERSON", display_name: "ALPHA" },
  { id: "ENT-BRAVO", type: "PERSON", display_name: "BRAVO" },
  { id: "ENT-CHARLIE", type: "PERSON", display_name: "CHARLIE" },
  { id: "HDL-ALPHA-1", type: "HANDLE", display_name: "kestrel", used_by: "ENT-ALPHA" },
  { id: "HDL-CHARLIE-1", type: "HANDLE", display_name: "osprey", used_by: "ENT-CHARLIE" },
];

const RUNNING: RunState = { status: "RUNNING", reason: null, terminal: false };
const COMPLETED: RunState = { status: "COMPLETED", reason: null, terminal: true };

function empty(over: Partial<StoryData> = {}): StoryData {
  return {
    findings: null,
    assessment: null,
    provenance: null,
    contradictions: {},
    links: null,
    audit: null,
    retracted: new Set(),
    ...over,
  };
}

function finding(over: Partial<ContextFinding> = {}): ContextFinding {
  return {
    id: "fnd_1",
    about: ["ENT-ALPHA"],
    attempt: 1,
    classification: "DEMO-LOW",
    confidence: 0.8,
    confidence_band: "HIGH",
    created_at: "2026-11-25T10:00:00Z",
    evidence: [{ evidence_id: "ev-sig-001", owner_node_id: "sigint-agent", sha256: "x", status: "ACTIVE", summary: "s" }],
    kind: "OBSERVATION",
    model_id: "m",
    prompt_version: "p",
    source_node_id: "sigint-agent",
    statement: "ALPHA contacted CHARLIE",
    status: "ACTIVE",
    task_id: "tsk_1",
    valid_from: "2026-11-25T10:00:00Z",
    valid_until: "2026-11-25T11:00:00Z",
    ...over,
  } as ContextFinding;
}

function assessment(over: Partial<Assessment> = {}): Assessment {
  return {
    assessment_id: "asm_1",
    investigation_id: "inv_1",
    conclusions: [
      { confidence: 0.7, confidence_band: "MODERATE", kind: "INFERENCE", statement: "ALPHA is linked to BRAVO", supporting_finding_ids: ["fnd_1"] },
    ],
    max_classification_cited: "DEMO-MID",
    model_id: "m",
    prompt_version: "p",
    status: "ACTIVE",
    summary: "Subjects are connected.",
    ...over,
  };
}

const PATH: HiddenLink = {
  entity_a: "ENT-ALPHA",
  via: "ENT-CHARLIE",
  entity_b: "ENT-BRAVO",
  disputed: false,
  sigint_findings: ["fnd_1"],
  geoint_findings: ["fnd_2"],
  windows: [],
};

function story(...steps: Story["steps"][number][]): Story {
  return { headline: "h", beat: "b", steps: steps as Story["steps"] };
}

function statusOf(results: { id: string; status: StepStatus }[], id: string): StepStatus | undefined {
  return results.find((r) => r.id === id)?.status;
}

/** The committed retraction story (data/scenarios/retraction/manifest.yaml). */
const RETRACTION = story(
  { id: "relay-contact", label: "relay", done_when: { finding: { source_agent: "sigint-agent", about_all: ["ENT-ECHO", "ENT-FOXTROT"] } } },
  { id: "provenance", label: "prov", done_when: { provenance: {} }, show_me: "provenance" },
  { id: "hidden-link", label: "link", done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO" } }, show_me: "hidden_link" },
  { id: "retract-relay", label: "retract", done_when: { retracted: { evidence_id: "ev-sig-RLY" } }, show_me: "evidence", evidence_id: "ev-sig-RLY" },
  {
    id: "link-gone",
    label: "gone",
    done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO", absent: true } },
    show_me: "hidden_link",
  },
);

describe("peopleOf", () => {
  it("maps handles to the person that uses them and keeps unknown ids", () => {
    const people = peopleOf(["HDL-ALPHA-1", "ENT-BRAVO", "UNRESOLVED-x"], ENTITIES);
    expect(people.has("ENT-ALPHA")).toBe(true);
    expect(people.has("ENT-BRAVO")).toBe(true);
    expect(people.has("UNRESOLVED-x")).toBe(true);
  });
});

describe("evaluateStory: one test per rule kind", () => {
  it("finding: done when a finding covers every entity (agent and status respected)", () => {
    const s = story({ id: "f", label: "f", done_when: { finding: { source_agent: "sigint-agent", about_all: ["ENT-ALPHA"], status: "ACTIVE" } } });
    expect(statusOf(evaluateStory(s, empty({ findings: [finding()] }), RUNNING, ENTITIES, {}), "f")).toBe("done");
    expect(statusOf(evaluateStory(s, empty({ findings: [finding({ source_node_id: "geoint-agent" })] }), RUNNING, ENTITIES, {}), "f")).toBe("pending");
    expect(statusOf(evaluateStory(s, empty({ findings: [finding({ status: "DISPUTED" })] }), RUNNING, ENTITIES, {}), "f")).toBe("pending");
    expect(statusOf(evaluateStory(s, empty(), RUNNING, ENTITIES, {}), "f")).toBe("pending");
  });

  it("finding rule resolves handles", () => {
    const s = story({ id: "f", label: "f", done_when: { finding: { about_all: ["ENT-ALPHA", "ENT-CHARLIE"] } } });
    const data = empty({ findings: [finding({ about: ["HDL-ALPHA-1", "HDL-CHARLIE-1"] })] });
    expect(statusOf(evaluateStory(s, data, RUNNING, ENTITIES, {}), "f")).toBe("done");
  });

  it("unknown about ids are ignored", () => {
    const s = story({ id: "f", label: "f", done_when: { finding: { about_all: ["ENT-ALPHA"] } } });
    const data = empty({ findings: [finding({ about: ["UNRESOLVED-x"] })] });
    expect(() => evaluateStory(s, data, RUNNING, ENTITIES, {})).not.toThrow();
    expect(statusOf(evaluateStory(s, data, RUNNING, ENTITIES, {}), "f")).toBe("pending");
  });

  it("assessment: done when the assessment exists", () => {
    const s = story({ id: "a", label: "a", done_when: { assessment: {} } });
    expect(statusOf(evaluateStory(s, empty({ assessment: assessment() }), RUNNING, ENTITIES, {}), "a")).toBe("done");
    expect(statusOf(evaluateStory(s, empty(), RUNNING, ENTITIES, {}), "a")).toBe("pending");
  });

  it("provenance: done when the assessment's provenance has a finding with evidence", () => {
    const s = story({ id: "p", label: "p", done_when: { provenance: {} } });
    const prov: Provenance = {
      assessment_id: "asm_1",
      findings: [
        {
          finding_id: "fnd_1",
          classification: "DEMO-LOW",
          source_agent_id: "sigint-agent",
          status: "ACTIVE",
          evidence: [{ evidence_id: "ev-sig-001", owner_node_id: "sigint-agent", sha256: "x", status: "ACTIVE" }],
        },
      ],
    } as Provenance;
    expect(statusOf(evaluateStory(s, empty({ assessment: assessment(), provenance: prov }), RUNNING, ENTITIES, {}), "p")).toBe("done");
    expect(statusOf(evaluateStory(s, empty({ assessment: assessment(), provenance: { ...prov, findings: [] } as Provenance }), RUNNING, ENTITIES, {}), "p")).toBe("pending");
    expect(statusOf(evaluateStory(s, empty({ provenance: prov }), RUNNING, ENTITIES, {}), "p")).toBe("pending");
  });

  it("contradiction: done when the entity has at least one pair", () => {
    const s = story({ id: "c", label: "c", done_when: { contradiction: { entity: "ENT-ALPHA" } } });
    const pair = { finding_a: "fnd_1", finding_b: "fnd_2" };
    expect(statusOf(evaluateStory(s, empty({ contradictions: { "ENT-ALPHA": [pair] } }), RUNNING, ENTITIES, {}), "c")).toBe("done");
    expect(statusOf(evaluateStory(s, empty({ contradictions: { "ENT-ALPHA": [] } }), RUNNING, ENTITIES, {}), "c")).toBe("pending");
  });

  it("hidden_link: done when the path is present", () => {
    const s = story({ id: "h", label: "h", done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO" } } });
    expect(statusOf(evaluateStory(s, empty({ links: [PATH] }), RUNNING, ENTITIES, {}), "h")).toBe("done");
    expect(statusOf(evaluateStory(s, empty({ links: [] }), RUNNING, ENTITIES, {}), "h")).toBe("pending");
  });

  it("hidden_link absent: needs a retraction and the path missing", () => {
    const s = story({ id: "h", label: "h", done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO", absent: true } } });
    expect(statusOf(evaluateStory(s, empty({ links: [], retracted: new Set(["ev-sig-RLY"]) }), RUNNING, ENTITIES, {}), "h")).toBe("done");
    expect(statusOf(evaluateStory(s, empty({ links: [] }), RUNNING, ENTITIES, {}), "h")).toBe("pending");
    expect(statusOf(evaluateStory(s, empty({ links: [PATH], retracted: new Set(["ev-sig-RLY"]) }), RUNNING, ENTITIES, {}), "h")).toBe("pending");
    expect(statusOf(evaluateStory(s, empty({ links: null, retracted: new Set(["ev-sig-RLY"]) }), RUNNING, ENTITIES, {}), "h")).toBe("pending");
  });

  it("retracted: done when the evidence was retracted", () => {
    const s = story({ id: "r", label: "r", done_when: { retracted: { evidence_id: "ev-sig-RLY" } } });
    expect(statusOf(evaluateStory(s, empty({ retracted: new Set(["ev-sig-RLY"]) }), RUNNING, ENTITIES, {}), "r")).toBe("done");
    expect(statusOf(evaluateStory(s, empty({ retracted: new Set(["ev-sig-001"]) }), RUNNING, ENTITIES, {}), "r")).toBe("pending");
  });

  it("audit: sums analysis-agent FILTERED groups only", () => {
    const s = story({ id: "au", label: "au", done_when: { audit: { filtered_min: 2 } } });
    const audit = (reads: AuditSummary["reads"]): AuditSummary => ({ investigation_id: "inv_1", denied_total: 0, reads });
    const g = (caller: string, outcome: "SUCCESS" | "FILTERED" | "DENIED", n: number) => ({
      caller,
      outcome,
      operation: "read_findings",
      count: 1,
      filtered_above_clearance_total: n,
    });
    const hit = audit([g("analysis-agent", "FILTERED", 1), g("analysis-agent", "FILTERED", 1)]);
    const miss = audit([g("analysis-agent", "FILTERED", 1), g("sigint-agent", "FILTERED", 5), g("analysis-agent", "SUCCESS", 5)]);
    expect(statusOf(evaluateStory(s, empty({ audit: hit }), RUNNING, ENTITIES, {}), "au")).toBe("done");
    expect(statusOf(evaluateStory(s, empty({ audit: miss }), RUNNING, ENTITIES, {}), "au")).toBe("pending");
  });

  it("audit: a done step carries the filtered count as its on-card detail (counts only, no ids)", () => {
    const s = story({ id: "au", label: "au", done_when: { audit: { filtered_min: 1 } } });
    const g = (n: number) => ({ caller: "analysis-agent", outcome: "FILTERED" as const, operation: "read_findings", count: 1, filtered_above_clearance_total: n });
    const audit = (...ns: number[]): AuditSummary => ({ investigation_id: "inv_1", denied_total: 0, reads: ns.map(g) });
    const two = evaluateStory(s, empty({ audit: audit(1, 1) }), RUNNING, ENTITIES, {})[0]!;
    expect(two).toEqual({ id: "au", status: "done", detail: "2 findings filtered above clearance for analysis-agent (audited, counts only)" });
    const one = evaluateStory(s, empty({ audit: audit(1) }), RUNNING, ENTITIES, {})[0]!;
    expect(one.detail).toBe("1 finding filtered above clearance for analysis-agent (audited, counts only)");
    // Not done: no detail, so the card never shows a count it has not proven.
    expect(evaluateStory(s, empty({ audit: audit(0) }), RUNNING, ENTITIES, {})[0]!.detail).toBeUndefined();
    // Latched with no audit read held: done, but no count to show.
    expect(evaluateStory(s, empty(), RUNNING, ENTITIES, { au: "done" })[0]).toEqual({ id: "au", status: "done" });
  });

  it("classification_cited_max: done when the assessment cites at or below the level", () => {
    const s = story({ id: "cl", label: "cl", done_when: { classification_cited_max: { level: "DEMO-MID" } } });
    expect(statusOf(evaluateStory(s, empty({ assessment: assessment({ max_classification_cited: "DEMO-LOW" }) }), RUNNING, ENTITIES, {}), "cl")).toBe("done");
    expect(statusOf(evaluateStory(s, empty({ assessment: assessment({ max_classification_cited: "DEMO-HIGH" }) }), RUNNING, ENTITIES, {}), "cl")).toBe("pending");
    expect(statusOf(evaluateStory(s, empty(), RUNNING, ENTITIES, {}), "cl")).toBe("pending");
  });

  it("assessment_excludes: case-insensitive over the whole assessment", () => {
    const s = story({ id: "x", label: "x", done_when: { assessment_excludes: { strings: ["kestrel-alt"] } } });
    expect(statusOf(evaluateStory(s, empty({ assessment: assessment() }), RUNNING, ENTITIES, {}), "x")).toBe("done");
    const leaked = assessment({ information_gaps: ["Handle KESTREL-ALT unexplained"] });
    expect(statusOf(evaluateStory(s, empty({ assessment: leaked }), RUNNING, ENTITIES, {}), "x")).toBe("pending");
    expect(statusOf(evaluateStory(s, empty(), RUNNING, ENTITIES, {}), "x")).toBe("pending");
  });
});

describe("evaluateStory: latch, reload, terminal", () => {
  it("done latches", () => {
    const s = story({ id: "h", label: "h", done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO" } } });
    const r = evaluateStory(s, empty({ links: [] }), COMPLETED, ENTITIES, { h: "done" });
    expect(statusOf(r, "h")).toBe("done");
  });

  it("reload reconstructs pre-operator steps", () => {
    const data = empty({ links: [], retracted: new Set(["ev-sig-RLY"]) });
    const r = evaluateStory(RETRACTION, data, COMPLETED, ENTITIES, {});
    expect(statusOf(r, "relay-contact")).toBe("done");
    expect(statusOf(r, "provenance")).toBe("done");
    expect(statusOf(r, "hidden-link")).toBe("done");
    expect(statusOf(r, "retract-relay")).toBe("done");
    expect(statusOf(r, "link-gone")).toBe("done");
  });

  it("terminal fails pending with reason", () => {
    const s = story(
      { id: "a", label: "a", done_when: { assessment: {} } },
      { id: "f", label: "f", done_when: { finding: { about_all: ["ENT-ALPHA"] } } },
    );
    const r = evaluateStory(s, empty({ findings: [finding()] }), { status: "PARTIAL", reason: "deadline_exceeded", terminal: true }, ENTITIES, {});
    const a = r.find((x) => x.id === "a")!;
    expect(a.status).toBe("failed");
    expect(a.reason).toContain("PARTIAL");
    expect(a.reason).toContain("deadline_exceeded");
    expect(statusOf(r, "f")).toBe("done");
    const c = evaluateStory(s, empty(), COMPLETED, ENTITIES, {}).find((x) => x.id === "a")!;
    expect(c).toEqual({ id: "a", status: "failed", reason: "not found in this run" });
  });

  it("a PARTIAL or FAILED run with no reason says the run ended first, not that the data is absent", () => {
    const s = story({ id: "a", label: "a", done_when: { assessment: {} } });
    for (const status of ["PARTIAL", "FAILED"] as const) {
      const r = evaluateStory(s, empty(), { status, reason: null, terminal: true }, ENTITIES, {})[0]!;
      expect(r).toEqual({ id: "a", status: "failed", reason: `run ended ${status} before this was shown` });
      const withReason = evaluateStory(s, empty(), { status, reason: "task_lost", terminal: true }, ENTITIES, {})[0]!;
      expect(withReason.reason).toBe(`${status}: task_lost`);
    }
  });

  it("operator step waits at terminal", () => {
    const data = empty({ links: [PATH], findings: [], assessment: null });
    const r = evaluateStory(RETRACTION, data, COMPLETED, ENTITIES, { "hidden-link": "done" });
    expect(statusOf(r, "relay-contact")).toBe("failed");
    expect(statusOf(r, "hidden-link")).toBe("done");
    expect(statusOf(r, "retract-relay")).toBe("waiting_operator");
    expect(statusOf(r, "link-gone")).toBe("pending");
  });

  it("does not wait for the operator before the run ends", () => {
    const r = evaluateStory(RETRACTION, empty(), RUNNING, ENTITIES, {});
    expect(r.every((x) => x.status === "pending")).toBe(true);
  });

  it("cancelled", () => {
    const r = evaluateStory(RETRACTION, empty({ links: [PATH] }), { status: "CANCELLED", reason: null, terminal: true }, ENTITIES, {});
    expect(statusOf(r, "hidden-link")).toBe("done");
    expect(statusOf(r, "relay-contact")).toBe("cancelled");
    expect(statusOf(r, "retract-relay")).toBe("cancelled");
    expect(statusOf(r, "link-gone")).toBe("cancelled");
  });

  it("idempotent re-evaluation", () => {
    const data = empty({ links: [PATH], findings: [finding()], assessment: assessment() });
    const run: RunState = { status: "PARTIAL", reason: "deadline_exceeded", terminal: true };
    const first = evaluateStory(RETRACTION, data, run, ENTITIES, {});
    const prior = Object.fromEntries(first.map((x) => [x.id, x.status]));
    expect(evaluateStory(RETRACTION, data, run, ENTITIES, prior)).toEqual(first);
  });

  it("keeps manifest order", () => {
    expect(evaluateStory(RETRACTION, empty(), RUNNING, ENTITIES, {}).map((x) => x.id)).toEqual(RETRACTION.steps.map((x) => x.id));
  });
});

describe("sourcesNeeded", () => {
  it("lists only pending steps' sources", () => {
    const s = story(
      { id: "au", label: "au", done_when: { audit: { filtered_min: 1 } } },
      { id: "p", label: "p", done_when: { provenance: {} } },
      { id: "c", label: "c", done_when: { contradiction: { entity: "ENT-ALPHA" } } },
    );
    expect(sourcesNeeded(s, {})).toEqual(new Set(["audit", "assessment", "provenance", "contradictions"]));
    expect(sourcesNeeded(s, { au: "done", p: "done" })).toEqual(new Set(["contradictions"]));
    expect(sourcesNeeded(s, { au: "done", p: "done", c: "done" }).size).toBe(0);
  });
});
