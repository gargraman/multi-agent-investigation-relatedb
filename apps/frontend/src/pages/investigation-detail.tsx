import { ArrowClockwise, Prohibit, Robot } from "@phosphor-icons/react";
import { lazy, Suspense, useCallback, useMemo, useState } from "react";
import { useParams } from "react-router";

import { api, ApiError } from "@/api/client";
import { latestStatus, summarize } from "@/api/timeline";
import type {
  AgentId,
  HiddenLink,
  Investigation,
  InvestigationCancelResponse,
  InvestigationContext,
  InvestigationStatus,
  RetractionImpact,
  ScenarioEntity,
  TaskView,
  TimelineEvent,
} from "@/api/types";
import { ConnectionBadge } from "@/components/connection-badge";
import { AssessmentTab } from "@/components/detail/assessment-tab";
import { ContradictionsTab } from "@/components/detail/contradictions-tab";
import { EvidenceTab } from "@/components/detail/evidence-tab";
import { FindingsTab } from "@/components/detail/findings-tab";
import { HiddenLinkCallout } from "@/components/detail/hidden-link-callout";
import { ProvenanceDrawer } from "@/components/detail/provenance-drawer";
import { ProblemAlert } from "@/components/problem-alert";
import { StatusBadge } from "@/components/status-badge";
import { StoryCard } from "@/components/story-card";
import { TaskChip } from "@/components/task-chip";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { DETAIL_TABS, useDetailTab, type DetailTab } from "@/hooks/use-detail-tab";
import { useInvestigationEvents } from "@/hooks/use-investigation-events";
import { useResource, type Resource } from "@/hooks/use-resource";
import { useStory } from "@/hooks/use-story";
import { linkKeys, linkTriple, pathKey, type PathTriple, type RemovedPath } from "@/lib/hidden-path";
import { taskChipState } from "@/lib/task-state";
import { formatDateTime, formatTime } from "@/lib/utils";

// The Graph tab (Cytoscape) is its own chunk: the Detail page's first render never waits on it (NFR-503).
const GraphTab = lazy(() => import("@/components/detail/graph-tab"));

export function InvestigationDetailPage() {
  const { id = "" } = useParams();
  return <InvestigationDetail key={id} id={id} />;
}

const NO_LINKS: HiddenLink[] = [];

function InvestigationDetail({ id }: { id: string }) {
  const { events, state } = useInvestigationEvents(id);
  // Re-read the investigation whenever a state change lands, so header + tasks stay current.
  const changeCount = events.filter((e) => e.type.endsWith("status_changed")).length;
  const inv = useResource((s) => api.getInvestigation(id, s), [id, changeCount]);
  // Findings and the assessment come from one read. Refetch on mount and whenever the stream reports
  // something that can change them (state changes, a late result, a retraction).
  const dataVersion = events.filter((e) => CONTEXT_EVENTS.has(e.type)).length;
  const context = useResource((s) => api.findings(id, s), [id, dataVersion]);
  // The scenario template gives the full agent list, so agents with no task row yet render as WAITING.
  // Best effort: without it the chips fall back to the task rows alone.
  const scenarios = useResource((s) => api.scenarios(s), []);
  // A successful cancel returns the new status; hold it so the page does not wait for the next refresh.
  const [cancelledStatus, setCancelledStatus] = useState<InvestigationStatus | null>(null);
  // The page owns the provenance drawer so any trigger (assessment citation, story card) can open it.
  const [provenance, setProvenance] = useState<{ open: boolean; focusFindingId: string | null }>({
    open: false,
    focusFindingId: null,
  });
  const openProvenance = useCallback(
    (findingId?: string) => setProvenance({ open: true, focusFindingId: findingId ?? null }),
    [],
  );
  const detail = useDetailTab();
  const { open: openTab } = detail;
  // I4 hidden links. Refetched on the same stream events as the findings, and on every retraction.
  const links = useResource((s) => api.links(id, s), [id, dataVersion]);
  // The latest retraction's impact set. Held here, not in the Evidence tab, so other surfaces
  // (the story card's impact banner) can read it and so it survives switching tabs.
  const [impact, setImpact] = useState<RetractionImpact | null>(null);
  // One watch per retraction that landed while hidden links stood: the evidence id and the paths standing
  // at that moment. A watched path missing from a fresh links read was taken away by the latest retraction
  // that saw it (FR-527, per path). Cleared with the page (this component is keyed by id).
  const [pathWatches, setPathWatches] = useState<{ evidenceId: string; before: PathTriple[] }[]>([]);
  // Finding rows to flash after a deep link from the callout or the impact panel.
  const [flashFindingIds, setFlashFindingIds] = useState<string[]>([]);
  const { reload: reloadContext } = context;
  const { reload: reloadLinks } = links;
  const standing = links.data;
  // The graph is read by the Graph tab itself (only while it is open); this counter tells it to read again.
  const [graphTick, setGraphTick] = useState(0);
  /** One call re-reads everything a retraction can change: findings, assessment, links and the graph. */
  const refreshAll = useCallback(() => {
    reloadContext(); // findings and the assessment come from one read
    reloadLinks();
    setGraphTick((t) => t + 1);
  }, [reloadContext, reloadLinks]);
  const onRetracted = useCallback(
    (res: RetractionImpact) => {
      setImpact(res);
      if (standing && standing.length > 0) {
        const before = standing.map(linkTriple);
        setPathWatches((w) => [...w, { evidenceId: res.evidence_id, before }]);
      }
      refreshAll();
    },
    [standing, refreshAll],
  );
  const openFinding = useCallback(
    (findingId: string) => {
      setFlashFindingIds([findingId]);
      openTab("findings");
      // The findings panel mounts on the next commit; scroll to the row once it is there.
      requestAnimationFrame(() => {
        const row = Array.from(document.querySelectorAll("[data-finding-id]")).find((el) => el.getAttribute("data-finding-id") === findingId);
        row?.scrollIntoView?.({ block: "center" });
      });
    },
    [openTab],
  );
  const openAssessment = useCallback(() => openTab("assessment"), [openTab]);
  const flashIds = useMemo(() => [...(impact?.finding_ids ?? []), ...flashFindingIds], [impact, flashFindingIds]);
  // Story card inputs. Computed before the early returns so the hook order never changes.
  const template = scenarios.data?.find((sc) => sc.id === inv.data?.scenario_id) ?? null;
  const status: InvestigationStatus = cancelledStatus ?? latestStatus(events) ?? inv.data?.status ?? "CREATED";
  const story = useStory(id, template, {
    events,
    status,
    statusReason: inv.data && inv.data.status === status ? (inv.data.status_reason ?? null) : null,
    context: context.data,
    contextFresh: context.fresh,
    links: links.data,
    linksFresh: links.fresh,
  });
  const storyAssessment = context.data?.assessment ?? null;
  // FR-503: provenance opens the drawer on the first cited finding. Without an assessment the drawer
  // is not mounted, so the card hides that Show me instead of offering a dead button.
  const firstCited = storyAssessment?.conclusions[0]?.supporting_finding_ids[0];
  const storyOpenProvenance = useMemo(
    () => (storyAssessment ? () => openProvenance(firstCited) : undefined),
    [storyAssessment, firstCited, openProvenance],
  );

  if (inv.state === "loading" && !inv.data) return <DetailSkeleton />;
  if (inv.state === "error" && !inv.data) {
    return (
      <div className="max-w-2xl">
        <ProblemAlert
          error={inv.error}
          action={
            <Button size="sm" variant="outline" onClick={inv.reload}>
              <ArrowClockwise aria-hidden /> Retry
            </Button>
          }
        />
      </div>
    );
  }
  const data = inv.data!;
  const onCancelled = (res: InvestigationCancelResponse) => {
    setCancelledStatus(res.status);
    inv.reload();
  };

  const runEnded = TERMINAL.includes(status);
  // "Ended without ..." is a claim about the data, so it waits for a context read that answers the latest
  // refresh and itself reports a terminal run. Between the streamed terminal status and that read, the
  // panels still say pending (the assessment may be one read away). Retract enablement keeps `runEnded`.
  const contextEnded = runEnded && context.fresh && TERMINAL.includes(context.data?.status ?? "");
  // status_reason belongs to the status the server last reported; a newer streamed status has none yet.
  const endedReason = contextEnded
    ? status === data.status && data.status_reason
      ? `${status}: ${data.status_reason}`
      : status
    : undefined;
  const assessment = context.data?.assessment ?? null;
  const entities = template?.entities ?? [];
  const removed = removedPaths(pathWatches, links.data ?? NO_LINKS, story?.removed ?? []);

  return (
    <div className="grid gap-8">
      <Header inv={data} status={status} onCancelled={onCancelled} onStale={inv.reload} />
      {/* FR-510: the guided story sits above the tabs when the run's scenario has one. */}
      {template?.story && story && (
        <StoryCard
          story={template.story}
          results={story.results}
          run={story.run}
          open={openTab}
          onOpenProvenance={storyOpenProvenance}
          onFocusHiddenLink={focusHiddenLink}
        />
      )}
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <div className="grid min-w-0 content-start gap-8">
          <AgentChips inv={data} agents={template?.agents ?? null} terminal={TERMINAL.includes(status)} />
          <Timeline events={events} state={state} />
        </div>
        <div className="grid min-w-0 content-start gap-6">
          {/* A failed re-read keeps the last links on screen, so say so: after a retraction they may be stale. */}
          {links.state === "error" && (
            <ProblemAlert
              error={links.error}
              action={
                <Button size="sm" variant="outline" onClick={links.reload}>
                  <ArrowClockwise aria-hidden /> Retry
                </Button>
              }
            />
          )}
          <HiddenLinkCallout links={links.data ?? NO_LINKS} entities={entities} removed={removed} onOpenFinding={openFinding} />
          <DetailTabs
            investigationId={id}
            detail={detail}
            context={context}
            entities={entities}
            runEnded={runEnded}
            contextEnded={contextEnded}
            endedReason={endedReason}
            impact={impact}
            highlightIds={flashIds}
            links={links.data ?? NO_LINKS}
            graphRefreshKey={dataVersion + graphTick}
            onRetracted={onRetracted}
            onOpenProvenance={openProvenance}
            onOpenFinding={openFinding}
            onOpenAssessment={openAssessment}
          />
        </div>
      </div>
      {assessment && (
        <ProvenanceDrawer
          assessmentId={assessment.assessment_id}
          open={provenance.open}
          focusFindingId={provenance.focusFindingId}
          onOpenChange={(open) => setProvenance((p) => ({ ...p, open }))}
        />
      )}
    </div>
  );
}

/**
 * FR-527, per path: every path a watched retraction took away (the latest watch that saw it names the
 * evidence), then the story's own removed paths for a reload with no watch. A path that stands in the
 * current links is never reported removed. While the re-read after a retraction is in flight (or if it
 * fails) the held links still contain the watched paths, so nothing is reported removed early.
 */
function removedPaths(
  watches: readonly { evidenceId: string; before: readonly PathTriple[] }[],
  current: readonly HiddenLink[],
  fromStory: readonly RemovedPath[],
): RemovedPath[] {
  const now = linkKeys(current);
  const out = new Map<string, RemovedPath>();
  for (let i = watches.length - 1; i >= 0; i--) {
    const w = watches[i]!;
    for (const p of w.before) {
      const k = pathKey(p);
      if (!now.has(k) && !out.has(k)) out.set(k, { ...p, evidenceId: w.evidenceId });
    }
  }
  for (const r of fromStory) {
    const k = pathKey(r);
    if (!now.has(k) && !out.has(k)) out.set(k, r);
  }
  return [...out.values()];
}

/**
 * "Show me" for a hidden-link step: bring that step's path (standing card or removed note) into view and
 * move focus to it. Falls back to the first callout entry when the path is not on screen.
 */
function focusHiddenLink(path?: PathTriple) {
  const entries = Array.from(document.querySelectorAll<HTMLElement>('[data-testid="hidden-link"]'));
  const key = path ? pathKey(path) : null;
  const el = entries.find((e) => key !== null && e.getAttribute("data-path") === key) ?? entries[0];
  if (!el) return;
  const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
  el.scrollIntoView?.({ block: "center", behavior: reduce ? "auto" : "smooth" });
  if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
  el.focus({ preventScroll: true });
}

/** Stream events after which findings or the assessment may have changed. */
const CONTEXT_EVENTS: ReadonlySet<string> = new Set([
  "investigation.status_changed",
  "task.status_changed",
  "task.late_result",
  "evidence.retracted",
]);

function Header({
  inv,
  status,
  onCancelled,
  onStale,
}: {
  inv: Investigation;
  status: string;
  onCancelled: (res: InvestigationCancelResponse) => void;
  onStale: () => void;
}) {
  const facts: [string, string][] = [
    ["Scenario", inv.scenario_id],
    ["Created", formatDateTime(inv.created_at)],
    ["Deadline", formatDateTime(inv.deadline)],
    ["Tokens", `${inv.tokens_used.toLocaleString()} / ${inv.token_budget.toLocaleString()}`],
  ];
  return (
    <header className="grid gap-4 border-b border-border pb-6">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-mono text-lg font-semibold tracking-tight break-all" data-testid="investigation-id">
          {inv.id}
        </h1>
        <StatusBadge status={status} data-testid="investigation-status" />
        {inv.status_reason && <span className="font-mono text-xs text-muted-foreground">{inv.status_reason}</span>}
      </div>
      <CancelControl id={inv.id} status={status} onCancelled={onCancelled} onStale={onStale} />
      <dl className="grid grid-cols-2 gap-x-8 gap-y-3 sm:grid-cols-4">
        {facts.map(([k, v]) => (
          <div key={k} className="min-w-0">
            <dt className="text-xs text-muted-foreground">{k}</dt>
            <dd className="truncate font-mono text-[13px]" data-testid={k === "Scenario" ? "investigation-scenario" : undefined}>
              {v}
            </dd>
          </div>
        ))}
      </dl>
      <p className="max-w-[65ch] whitespace-pre-wrap text-sm leading-relaxed text-muted-foreground">{inv.objective}</p>
    </header>
  );
}

const CANCELLABLE: readonly string[] = ["CREATED", "RUNNING", "ANALYZING"];
const TERMINAL: readonly string[] = ["COMPLETED", "PARTIAL", "FAILED", "CANCELLED"];

function CancelControl({
  id,
  status,
  onCancelled,
  onStale,
}: {
  id: string;
  status: string;
  onCancelled: (res: InvestigationCancelResponse) => void;
  onStale: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<InvestigationCancelResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const confirm = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await api.cancelInvestigation(id);
      setResult(res);
      onCancelled(res);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err
          : new ApiError({ type: "about:blank", title: "Unexpected error", status: 0, detail: String(err) }),
      );
      // A 409 means our view is stale (already terminal): re-read so the page shows the real status.
      onStale();
    } finally {
      setBusy(false);
    }
  };

  const canCancel = CANCELLABLE.includes(status) && !result;
  if (!canCancel && !result && !error) return null;
  return (
    <div className="grid gap-3">
      {canCancel && (
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button variant="outline" size="sm" className="w-fit" disabled={busy} data-testid="cancel-investigation">
              <Prohibit aria-hidden /> Cancel
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogTitle>Cancel investigation?</AlertDialogTitle>
            <AlertDialogDescription>
              Running agent tasks are stopped and the investigation moves to CANCELLED. This cannot be undone.
            </AlertDialogDescription>
            <AlertDialogFooter>
              <AlertDialogCancel>Keep running</AlertDialogCancel>
              <AlertDialogAction onClick={() => void confirm()}>Cancel investigation</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      )}
      {result && (
        <p className="text-sm text-muted-foreground" data-testid="cancel-context">
          {result.context_closed ? "Context closed" : "Context close pending"}
        </p>
      )}
      {error && <ProblemAlert error={error} />}
    </div>
  );
}

function Timeline({ events, state }: { events: TimelineEvent[]; state: Parameters<typeof ConnectionBadge>[0]["state"] }) {
  const newestFirst = [...events].reverse();
  return (
    <section aria-labelledby="timeline-heading">
      <div className="flex items-center justify-between gap-4">
        <h2 id="timeline-heading" className="text-sm font-semibold">
          Timeline <span className="font-mono text-xs font-normal text-muted-foreground">({events.length})</span>
        </h2>
        <ConnectionBadge state={state} />
      </div>
      {events.length === 0 ? (
        <p className="mt-3 rounded-md border border-dashed border-border px-4 py-6 text-sm text-muted-foreground">
          {state === "live" ? "Connected. Waiting for the first event." : "Opening the event stream…"}
        </p>
      ) : (
        <ol className="mt-3 divide-y divide-border rounded-md border border-border" aria-live="polite" data-testid="timeline">
          {newestFirst.map((e) => (
            <li key={e.seq} className="event-enter px-3 py-2.5" data-testid="timeline-event" data-type={e.type}>
              <div className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 sm:grid-cols-[4.5rem_3rem_minmax(0,1fr)]">
                <time dateTime={e.created_at} className="font-mono text-xs text-muted-foreground tabular-nums">
                  {formatTime(e.created_at)}
                </time>
                <span className="hidden font-mono text-xs text-muted-foreground tabular-nums sm:block">#{e.seq}</span>
                <div className="min-w-0">
                  <p className="text-sm">{summarize(e)}</p>
                  <details className="group mt-0.5">
                    <summary className="w-fit cursor-pointer rounded-sm font-mono text-[11px] text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring">
                      {e.type}
                    </summary>
                    {/* Payload is untrusted: shown as JSON text inside <pre>, never parsed as markup. */}
                    <pre className="mt-1.5 max-h-64 overflow-auto rounded-sm bg-muted p-2 font-mono text-[11px] leading-relaxed">
                      {JSON.stringify(e.payload ?? {}, null, 2)}
                    </pre>
                  </details>
                </div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

/** The newest attempt per agent: highest attempt wins, later creation breaks a tie. */
function latestByAgent(tasks: TaskView[]): Map<string, TaskView> {
  const out = new Map<string, TaskView>();
  for (const t of tasks) {
    const cur = out.get(t.agent_id);
    if (!cur || t.attempt > cur.attempt || (t.attempt === cur.attempt && t.created_at > cur.created_at)) out.set(t.agent_id, t);
  }
  return out;
}

type AgentRow = { agent: string; task: TaskView | null };

function AgentChips({ inv, agents, terminal }: { inv: Investigation; agents: AgentId[] | null; terminal: boolean }) {
  const tasks = inv.tasks ?? [];
  let rows: AgentRow[];
  if (agents) {
    const latest = latestByAgent(tasks);
    rows = agents.map((agent) => ({ agent, task: latest.get(agent) ?? null }));
    // A task from an agent outside the template should still be visible.
    for (const [agent, task] of latest) if (!agents.includes(agent as AgentId)) rows.push({ agent, task });
  } else {
    rows = tasks.map((task) => ({ agent: task.agent_id, task }));
  }
  return (
    <section aria-labelledby="tasks-heading">
      <h2 id="tasks-heading" className="text-sm font-semibold">
        Agent tasks <span className="font-mono text-xs font-normal text-muted-foreground">({rows.length})</span>
      </h2>
      {rows.length === 0 ? (
        <div className="mt-3 flex gap-3 rounded-md border border-dashed border-border px-4 py-5" data-testid="tasks-empty">
          <Robot aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
          <p className="text-sm text-muted-foreground">No agents dispatched yet.</p>
        </div>
      ) : (
        <ul className="mt-3 divide-y divide-border rounded-md border border-border">
          {rows.map(({ agent, task }) => (
            <li
              key={task?.id ?? agent}
              data-testid="task-row"
              data-agent={agent}
              className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-3 py-2.5"
            >
              <span className="min-w-0">
                <span className="block truncate font-mono text-[13px]">{agent}</span>
                <span className="block truncate text-xs text-muted-foreground">
                  {task ? `${task.task_type}, attempt ${task.attempt}` : terminal ? "Not dispatched" : "Not started"}
                </span>
                {task?.status_reason && (
                  <span className="block truncate font-mono text-xs text-muted-foreground" data-testid="task-reason">
                    {task.status_reason}
                  </span>
                )}
              </span>
              <TaskChip state={task ? taskChipState(task) : "WAITING"} data-testid="task-chip" />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const TAB_META: Record<DetailTab, { label: string }> = {
  findings: { label: "Findings" },
  assessment: { label: "Assessment" },
  contradictions: { label: "Contradictions" },
  evidence: { label: "Evidence" },
  graph: { label: "Graph" },
};

type ContextResource = Resource<InvestigationContext> & { reload: () => void };

function DetailTabs({
  investigationId,
  detail,
  context,
  entities,
  runEnded,
  contextEnded,
  endedReason,
  impact,
  highlightIds,
  links,
  graphRefreshKey,
  onRetracted,
  onOpenProvenance,
  onOpenFinding,
  onOpenAssessment,
}: {
  investigationId: string;
  detail: ReturnType<typeof useDetailTab>;
  context: ContextResource;
  entities: readonly ScenarioEntity[];
  /** Run ended for the Evidence tab's Retract enablement. */
  runEnded: boolean;
  /** Run ended AND the context read caught up with it: gates every "ended without ..." empty state. */
  contextEnded: boolean;
  endedReason: string | undefined;
  impact: RetractionImpact | null;
  highlightIds: string[];
  links: HiddenLink[];
  graphRefreshKey: number;
  onRetracted: (impact: RetractionImpact) => void;
  onOpenProvenance: (findingId: string) => void;
  onOpenFinding: (findingId: string) => void;
  onOpenAssessment: () => void;
}) {
  const { tab, evidenceId, entityId, open } = detail;
  return (
    <Tabs
      value={tab}
      onValueChange={(next) => {
        const t = next as DetailTab;
        // Keep a selection only when moving to the tab it belongs to.
        open(t, {
          ...(t === "evidence" && evidenceId ? { evidenceId } : {}),
          ...(t === "contradictions" && entityId ? { entityId } : {}),
        });
      }}
      className="min-w-0"
    >
      <TabsList aria-label="Investigation detail">
        {DETAIL_TABS.map((t) => (
          <TabsTrigger key={t} value={t} data-testid={`tab-${t}`}>
            {TAB_META[t].label}
          </TabsTrigger>
        ))}
      </TabsList>
      {DETAIL_TABS.map((t) => (
        <TabsContent key={t} value={t} data-testid={`tab-panel-${t}`}>
          {t === "findings" ? (
            <ContextPanel context={context}>
              {(c) => <FindingsTab findings={c.findings ?? []} highlightIds={highlightIds} runEnded={contextEnded} />}
            </ContextPanel>
          ) : t === "assessment" ? (
            <ContextPanel context={context}>
              {(c) => <AssessmentTab assessment={c.assessment ?? null} reason={endedReason} onOpenProvenance={onOpenProvenance} />}
            </ContextPanel>
          ) : t === "contradictions" ? (
            <ContextPanel context={context}>
              {(c) => (
                <ContradictionsTab
                  // A new deep link (?entity=) remounts the tab so the picker follows it.
                  key={entityId ?? ""}
                  investigationId={investigationId}
                  entities={entities}
                  findings={c.findings ?? []}
                  defaultEntityId={entityId}
                />
              )}
            </ContextPanel>
          ) : t === "evidence" ? (
            <ContextPanel context={context}>
              {(c) => (
                <EvidenceTab
                  investigationId={investigationId}
                  findings={c.findings ?? []}
                  investigationTerminal={runEnded}
                  selectedEvidenceId={evidenceId}
                  impact={impact}
                  onRetracted={onRetracted}
                  onOpenFinding={onOpenFinding}
                  onOpenAssessment={onOpenAssessment}
                />
              )}
            </ContextPanel>
          ) : (
            <Suspense fallback={<GraphFallback />}>
              <GraphTab investigationId={investigationId} links={links} refreshKey={graphRefreshKey} />
            </Suspense>
          )}
        </TabsContent>
      ))}
    </Tabs>
  );
}

/** Loading skeleton, retryable error, or the data. A failed refresh keeps the last good data and says so. */
function ContextPanel({
  context,
  children,
}: {
  context: ContextResource;
  children: (c: InvestigationContext) => React.ReactNode;
}) {
  const retry = (
    <Button size="sm" variant="outline" onClick={context.reload}>
      <ArrowClockwise aria-hidden /> Retry
    </Button>
  );
  if (!context.data) {
    if (context.state === "error") return <ProblemAlert error={context.error} action={retry} />;
    return (
      <div className="grid gap-3" aria-busy="true" aria-label="Loading findings">
        <Skeleton className="h-20" />
        <Skeleton className="h-20" />
        <Skeleton className="h-20" />
      </div>
    );
  }
  return (
    <div className="grid gap-4">
      {context.state === "error" && <ProblemAlert error={context.error} action={retry} />}
      {children(context.data)}
    </div>
  );
}

/** Shown while the graph chunk downloads. */
function GraphFallback() {
  return (
    <div className="grid gap-3" aria-busy="true" aria-label="Loading graph" data-testid="graph-loading">
      <Skeleton className="h-8 w-48" />
      <Skeleton className="h-[26rem]" />
    </div>
  );
}

function DetailSkeleton() {
  return (
    <div className="grid gap-8" aria-busy="true" aria-label="Loading investigation">
      <div className="grid gap-4 border-b border-border pb-6">
        <Skeleton className="h-7 w-80" />
        <div className="grid grid-cols-2 gap-6 sm:grid-cols-4">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-9" />
          ))}
        </div>
      </div>
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <Skeleton className="h-64" />
        <Skeleton className="h-64" />
      </div>
    </div>
  );
}
