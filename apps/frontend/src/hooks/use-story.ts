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
  TimelineEvent,
} from "@/api/types";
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

function retractedIds(events: readonly TimelineEvent[]): Set<string> {
  const out = new Set<string>();
  for (const e of events) {
    const id = e.type === "evidence.retracted" ? e.payload?.evidence_id : undefined;
    if (typeof id === "string" && id) out.add(id);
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
  /** The page's I4 links read, reused rather than re-fetched. */
  links: HiddenLink[] | null;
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
): { results: StepResult[]; run: RunState } | null {
  const { events, status, statusReason, context, links } = inputs;
  const story = scenario?.story ?? null;
  const entities = scenario?.entities ?? NO_ENTITIES;
  const [prior, setPrior] = useState<Record<string, StepStatus>>({});

  const retracted = useMemo(() => retractedIds(events), [events]);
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

  // The run only counts as ended for the card once the data reflects the end: the findings read
  // itself reports a terminal status, links have been read if a step needs them, and this hook's own
  // reads for the latest event have settled. Otherwise a step could flash failed and then turn done.
  const settled =
    context !== null &&
    TERMINAL.has(context.status) &&
    (!needed.has("links") || links !== null) &&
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

  if (!results) return null;
  return { results, run: { status, reason, terminal } };
}
