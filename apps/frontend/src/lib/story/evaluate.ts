/**
 * Pure story evaluator (S5 FR-502, FR-502a, FR-511 to FR-515). No DOM, no fetching: given the
 * manifest's story block, the data the page has read and the run state, say which steps are proven.
 * Deterministic (NFR-504) and idempotent: feeding a result back in as `prior` changes nothing, so an
 * SSE reconnect replay can re-run it freely.
 */
import type {
  Assessment,
  AuditSummary,
  ContextFinding,
  ContradictionPair,
  HiddenLink,
  InvestigationStatus,
  Provenance,
  ScenarioEntity,
  Story,
  StoryStep,
} from "@/api/types";

export type StepStatus = "pending" | "done" | "failed" | "cancelled" | "waiting_operator";

export interface StepResult {
  id: string;
  status: StepStatus;
  reason?: string;
  /**
   * Frontend-only, plain text: the data behind a done step, shown on the card so the claim is visible
   * where it is made (audit steps: the filtered count). Counts only, never finding ids.
   */
  detail?: string;
}

export interface StoryData {
  findings: ContextFinding[] | null;
  assessment: Assessment | null;
  provenance: Provenance | null;
  /** I3 pairs keyed by the rule's entity id. A missing key means not fetched yet. */
  contradictions: Record<string, ContradictionPair[]>;
  links: HiddenLink[] | null;
  audit: AuditSummary | null;
  /** Evidence ids named by `evidence.retracted` timeline events. */
  retracted: Set<string>;
  /** Problems from the latest failed reads of the card's own sources. A missing entry means no error. */
  errors?: ReadErrors;
}

/** Per-source read problems (problem titles). Contradictions are read per entity. */
export interface ReadErrors {
  audit?: string;
  provenance?: string;
  contradictions?: Record<string, string>;
}

export interface RunState {
  status: InvestigationStatus;
  reason: string | null;
  terminal: boolean;
}

type DoneWhen = StoryStep["done_when"];
type RuleKind = keyof DoneWhen;

const RULE_KINDS: readonly RuleKind[] = [
  "finding",
  "assessment",
  "provenance",
  "contradiction",
  "hidden_link",
  "retracted",
  "audit",
  "classification_cited_max",
  "assessment_excludes",
];

const SOURCES: Record<RuleKind, readonly (keyof StoryData)[]> = {
  finding: ["findings"],
  assessment: ["assessment"],
  provenance: ["assessment", "provenance"],
  contradiction: ["contradictions"],
  hidden_link: ["links", "retracted"],
  retracted: ["retracted"],
  audit: ["audit"],
  classification_cited_max: ["assessment"],
  assessment_excludes: ["assessment"],
};

const LEVEL_RANK: Record<string, number> = { "DEMO-LOW": 0, "DEMO-MID": 1, "DEMO-HIGH": 2 };

/** The one rule a step carries (validation guarantees exactly one; tolerate none). */
export function ruleKind(step: StoryStep): RuleKind | null {
  return RULE_KINDS.find((k) => step.done_when[k] != null) ?? null;
}

/**
 * FR-502a: the people a finding is about. A handle counts as the person it is `used_by`; every id
 * (handle, person, or one the manifest does not know) is kept as itself too. Never throws.
 */
export function peopleOf(ids: readonly string[], entities: readonly ScenarioEntity[]): Set<string> {
  const usedBy = new Map<string, string>();
  for (const e of entities) if (e.used_by) usedBy.set(e.id, e.used_by);
  const out = new Set<string>();
  for (const id of ids) {
    if (typeof id !== "string") continue;
    out.add(id);
    const person = usedBy.get(id);
    if (person) out.add(person);
  }
  return out;
}

function hasPath(links: readonly HiddenLink[], a: string, via: string, b: string): boolean {
  return links.some(
    (l) => l.via === via && ((l.entity_a === a && l.entity_b === b) || (l.entity_a === b && l.entity_b === a)),
  );
}

function auditFiltered(audit: AuditSummary): number {
  return audit.reads
    .filter((g) => g.caller === "analysis-agent" && g.outcome === "FILTERED")
    .reduce((sum, g) => sum + g.filtered_above_clearance_total, 0);
}

/** On-card evidence for a done step, from data the card already holds. Counts only. */
function detailOf(step: StoryStep, data: StoryData): string | undefined {
  if (step.done_when.audit && data.audit) {
    const n = auditFiltered(data.audit);
    if (n > 0) return `${n} finding${n === 1 ? "" : "s"} filtered above clearance for analysis-agent (audited, counts only)`;
  }
  return undefined;
}

/** Whether the step's rule holds on the current data alone (no latch, no history). */
function matches(step: StoryStep, data: StoryData, entities: readonly ScenarioEntity[]): boolean {
  const dw = step.done_when;
  if (dw.finding) {
    const r = dw.finding;
    return (data.findings ?? []).some((f) => {
      if (r.source_agent && f.source_node_id !== r.source_agent) return false;
      if (r.status && f.status !== r.status) return false;
      const people = peopleOf(Array.isArray(f.about) ? f.about : [], entities);
      return r.about_all.every((e) => people.has(e));
    });
  }
  if (dw.assessment) return data.assessment !== null;
  if (dw.provenance) {
    const { assessment, provenance } = data;
    return (
      assessment !== null &&
      provenance !== null &&
      provenance.assessment_id === assessment.assessment_id &&
      provenance.findings.some((f) => f.evidence.length > 0)
    );
  }
  if (dw.contradiction) return (data.contradictions[dw.contradiction.entity]?.length ?? 0) > 0;
  if (dw.hidden_link) {
    const { a, via, b, absent } = dw.hidden_link;
    if (data.links === null) return false;
    const present = hasPath(data.links, a, via, b);
    return absent ? data.retracted.size > 0 && !present : present;
  }
  if (dw.retracted) return data.retracted.has(dw.retracted.evidence_id);
  if (dw.audit) return data.audit !== null && auditFiltered(data.audit) >= dw.audit.filtered_min;
  if (dw.classification_cited_max) {
    const a = data.assessment;
    if (!a) return false;
    const cited = LEVEL_RANK[a.max_classification_cited];
    const cap = LEVEL_RANK[dw.classification_cited_max.level];
    return cited !== undefined && cap !== undefined && cited <= cap;
  }
  if (dw.assessment_excludes) {
    if (!data.assessment) return false;
    const text = JSON.stringify(data.assessment).toLowerCase();
    return dw.assessment_excludes.strings.every((s) => !text.includes(s.toLowerCase()));
  }
  return false;
}

/** The read problem behind a step's source, if its latest read failed: a failed read is not an absence. */
function readError(step: StoryStep, errors: ReadErrors | undefined): string | null {
  if (!errors) return null;
  const dw = step.done_when;
  if (dw.audit && errors.audit) return `could not read audit: ${errors.audit}`;
  if (dw.provenance && errors.provenance) return `could not read provenance: ${errors.provenance}`;
  const entity = dw.contradiction?.entity;
  const pairs = entity ? errors.contradictions?.[entity] : undefined;
  if (pairs) return `could not read contradictions: ${pairs}`;
  return null;
}

function failReason(run: RunState): string {
  if (run.status === "PARTIAL" || run.status === "FAILED") {
    // Without a reason, say the run ended first: "not found" would mix in a claim about the data.
    return run.reason ? `${run.status}: ${run.reason}` : `run ended ${run.status} before this was shown`;
  }
  return "not found in this run";
}

export function evaluateStory(
  story: Story,
  data: StoryData,
  run: RunState,
  entities: readonly ScenarioEntity[],
  prior: Readonly<Record<string, StepStatus>>,
): StepResult[] {
  const steps = story.steps;
  // FR-512a: every step before the last operator step whose retraction is on the timeline counts as
  // done (it was the precondition for the operator acting). The only history reconstruction.
  let reconstructBefore = -1;
  steps.forEach((s, i) => {
    if (s.done_when.retracted && data.retracted.has(s.done_when.retracted.evidence_id)) reconstructBefore = i;
  });

  const results: StepResult[] = steps.map((s, i) => {
    const done = prior[s.id] === "done" || i < reconstructBefore || matches(s, data, entities);
    if (!done) return { id: s.id, status: "pending" };
    const detail = detailOf(s, data);
    return detail ? { id: s.id, status: "done", detail } : { id: s.id, status: "done" };
  });
  if (!run.terminal) return results;

  // FR-513 / FR-515: the run ended. The first operator step not yet done waits for the operator,
  // and every step after it stays pending; anything else still pending was not shown by this run.
  const waitAt = steps.findIndex((s, i) => s.done_when.retracted != null && results[i]!.status !== "done");
  return results.map((r, i) => {
    if (r.status !== "pending") return r;
    if (run.status === "CANCELLED") return { id: r.id, status: "cancelled" };
    if (waitAt >= 0 && i === waitAt) return { id: r.id, status: "waiting_operator" };
    if (waitAt >= 0 && i > waitAt) return r;
    return { id: r.id, status: "failed", reason: readError(steps[i]!, data.errors) ?? failReason(run) };
  });
}

/** The data sources the not-yet-done steps need. Done steps are latched, so their sources are not re-read. */
export function sourcesNeeded(story: Story, prior: Readonly<Record<string, StepStatus>>): Set<keyof StoryData> {
  const out = new Set<keyof StoryData>();
  for (const s of story.steps) {
    if (prior[s.id] === "done") continue;
    const k = ruleKind(s);
    if (k) for (const src of SOURCES[k]) out.add(src);
  }
  return out;
}

/** Entity ids of the not-yet-done contradiction rules, in manifest order, deduplicated. */
export function pendingContradictionEntities(story: Story, prior: Readonly<Record<string, StepStatus>>): string[] {
  const out: string[] = [];
  for (const s of story.steps) {
    const e = s.done_when.contradiction?.entity;
    if (e && prior[s.id] !== "done" && !out.includes(e)) out.push(e);
  }
  return out;
}
