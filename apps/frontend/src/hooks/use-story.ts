import { useEffect, useMemo, useState } from "react";

import { api } from "@/api/client";
import type {
  AuditSummary,
  ContradictionPair,
  HiddenLink,
  InvestigationContext,
  InvestigationStatus,
  Provenance,
  ScenarioEntity,
  ScenarioSummary,
  Story,
  TimelineEvent,
} from "@/api/types";
import type { RemovedPath } from "@/lib/hidden-path";
import {
  evaluateStory,
  pendingContradictionEntities,
  sourcesNeeded,
  type RunState,
  type StepResult,
  type StepStatus,
  type StoryData,
} from "@/lib/story/evaluate";

const TERMINAL: ReadonlySet<string> = new Set(["COMPLETED", "PARTIAL", "FAILED", "CANCELLED"]);
const TERMINAL_TASK: ReadonlySet<string> = new Set(["COMPLETED", "FAILED", "TIMED_OUT", "CANCELLED"]);
const NO_ENTITIES: readonly ScenarioEntity[] = [];

/** FR-512: the stream events after which a rule's data may have changed. */
function isRefreshEvent(e: TimelineEvent): boolean {
  if (e.type === "investigation.status_changed" || e.type === "evidence.retracted") return true;
  return e.type === "task.status_changed" && TERMINAL_TASK.has(String(e.payload?.to_state ?? ""));
}

/**
 * Retracted evidence ids: every `evidence.retracted` timeline event, plus every evidence ref the
 * findings read reports as RETRACTED. The second source matters on reload: the SSE history replay
 * arrives asynchronously, and a fresh findings read already shows the retraction, so the card never
 * briefly claims "Retract ... to continue" or a failure for a run that was already retracted.
 */
function retractedIds(events: readonly TimelineEvent[], context: InvestigationContext | null): Set<string> {
  const out = new Set<string>();
  for (const e of events) {
    const id = e.type === "evidence.retracted" ? e.payload?.evidence_id : undefined;
    if (typeof id === "string" && id) out.add(id);
  }
  for (const f of context?.findings ?? []) {
    for (const ev of f.evidence ?? []) if (ev.status === "RETRACTED" && ev.evidence_id) out.add(ev.evidence_id);
  }
  return out;
}

/** Reason carried by the newest stream event announcing `status`, if any. */
function streamReason(events: readonly TimelineEvent[], status: string): string | null {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i]!;
    if (e.type === "investigation.status_changed" && e.payload?.to_status === status) {
      return typeof e.payload.reason === "string" && e.payload.reason ? e.payload.reason : null;
    }
  }
  return null;
}

/**
 * Paths a retraction took away, from the story alone: one per `absent` hidden-link step that is done,
 * naming that step's path and the latest retracted operator step before it. The story itself proved
 * the path stood before the operator acted (FR-512a), so after a reload the page can still say
 * "Path removed by ..." for each removed path (FR-527).
 */
function removedPathsOf(story: Story, results: readonly StepResult[], retracted: ReadonlySet<string>): RemovedPath[] {
  const out: RemovedPath[] = [];
  story.steps.forEach((s, i) => {
    const hl = s.done_when.hidden_link;
    if (!hl?.absent || results[i]?.status !== "done") return;
    for (let j = i - 1; j >= 0; j--) {
      const ev = story.steps[j]!.done_when.retracted?.evidence_id;
      if (ev && retracted.has(ev)) {
        out.push({ a: hl.a, via: hl.via, b: hl.b, evidenceId: ev });
        return;
      }
    }
  });
  return out;
}

interface Fetched {
  key: string | null;
  audit: AuditSummary | null;
  contradictions: Record<string, ContradictionPair[]>;
  provenance: Provenance | null;
}

export interface StoryInputs {
  /** The page's SSE timeline (one stream per page: this hook does not open its own). */
  events: readonly TimelineEvent[];
  /** Current investigation status as the page shows it. */
  status: InvestigationStatus;
  /** The server's `status_reason`, when it belongs to `status`. */
  statusReason: string | null;
  /** The page's findings + assessment read, reused rather than re-fetched. */
  context: InvestigationContext | null;
  /** True once `context` answers the latest refresh (useResource `fresh`). */
  contextFresh: boolean;
  /** The page's I4 links read, reused rather than re-fetched. */
  links: HiddenLink[] | null;
  /** True once `links` answers the latest refresh (useResource `fresh`). */
  linksFresh: boolean;
}

/**
 * Drives the story card. Findings, the assessment and links come from the page (already read there);
 * this hook fetches only the remaining sources the not-yet-done steps need (audit, contradictions,
 * provenance), on mount and on every FR-512 stream event. `prior` latches done steps (FR-512a).
 * Returns null when the scenario has no story.
 */
export function useStory(
  investigationId: string,
  scenario: ScenarioSummary | null,
  inputs: StoryInputs,
): { results: StepResult[]; run: RunState; removed: RemovedPath[] } | null {
  const { events, status, statusReason, context, contextFresh, links, linksFresh } = inputs;
  const story = scenario?.story ?? null;
  const entities = scenario?.entities ?? NO_ENTITIES;
  const [prior, setPrior] = useState<Record<string, StepStatus>>({});

  const retracted = useMemo(() => retractedIds(events, context), [events, context]);
  const trigger = useMemo(() => events.filter(isRefreshEvent).length, [events]);

  const needed = story ? sourcesNeeded(story, prior) : new Set<keyof StoryData>();
  const needAudit = needed.has("audit");
  const contradictionKey = story ? pendingContradictionEntities(story, prior).join("\u0000") : "";
  const provenanceFor = needed.has("provenance") ? (context?.assessment?.assessment_id ?? null) : null;
  const wantsFetch = needAudit || contradictionKey !== "" || provenanceFor !== null;
  const fetchKey = `${investigationId}|${trigger}|${needAudit}|${contradictionKey}|${provenanceFor ?? ""}`;

  const [fetched, setFetched] = useState<Fetched>({ key: null, audit: null, contradictions: {}, provenance: null });

  useEffect(() => {
    if (!wantsFetch) return;
    const ctrl = new AbortController();
    const { signal } = ctrl;
    const entityIds = contradictionKey ? contradictionKey.split("\u0000") : [];
    // Best effort: a failed read keeps the previous value and the step simply stays where it was.
    void Promise.all([
      needAudit ? api.audit(investigationId, signal).catch(() => null) : Promise.resolve(null),
      Promise.all(
        entityIds.map((e) =>
          api
            .contradictions(investigationId, e, signal)
            .then((pairs): [string, ContradictionPair[]] => [e, pairs])
            .catch(() => null),
        ),
      ),
      provenanceFor ? api.provenance(provenanceFor, signal).catch(() => null) : Promise.resolve(null),
    ]).then(([audit, pairs, provenance]) => {
      if (signal.aborted) return;
      setFetched((prev) => ({
        key: fetchKey,
        audit: audit ?? prev.audit,
        contradictions: { ...prev.contradictions, ...Object.fromEntries(pairs.filter((p) => p !== null)) },
        provenance: provenance ?? prev.provenance,
      }));
    });
    return () => ctrl.abort();
  }, [investigationId, fetchKey, wantsFetch, needAudit, contradictionKey, provenanceFor]);

  // The run only counts as ended for the card once every read answers the latest refresh: the
  // findings read is fresh and itself reports a terminal status, links are fresh if a step needs them
  // (a refetch keeps the old links on screen, e.g. the path just after a retraction event), and this
  // hook's own reads for the latest event have settled. Otherwise a step could flash failed, then done.
  const settled =
    context !== null &&
    contextFresh &&
    TERMINAL.has(context.status) &&
    (!needed.has("links") || (links !== null && linksFresh)) &&
    (!wantsFetch || fetched.key === fetchKey);
  const terminal = TERMINAL.has(status) && settled;
  const reason = streamReason(events, status) ?? statusReason;

  const results = useMemo(() => {
    if (!story) return null;
    const data: StoryData = {
      findings: context?.findings ?? null,
      assessment: context?.assessment ?? null,
      provenance: fetched.provenance,
      contradictions: fetched.contradictions,
      links,
      audit: fetched.audit,
      retracted,
    };
    return evaluateStory(story, data, { status, reason, terminal }, entities, prior);
  }, [story, context, fetched, links, retracted, status, reason, terminal, entities, prior]);

  // FR-512a latch: remember every step that turned done. Adjusting state during render (guarded so it
  // runs once per newly done step) avoids a committed frame where a done step could flip back.
  if (results) {
    const newly = results.filter((r) => r.status === "done" && prior[r.id] !== "done");
    if (newly.length > 0) {
      setPrior((p) => {
        const next = { ...p };
        for (const r of newly) next[r.id] = "done";
        return next;
      });
    }
  }

  if (!results || !story) return null;
  return { results, run: { status, reason, terminal }, removed: removedPathsOf(story, results, retracted) };
}
