import {
  ArrowRight,
  CheckCircle,
  Circle,
  HandPointing,
  Prohibit,
  XCircle,
  type Icon,
} from "@phosphor-icons/react";
import { useId } from "react";

import type { Story, StoryStep } from "@/api/types";
import { Button } from "@/components/ui/button";
import type { DetailTab } from "@/hooks/use-detail-tab";
import type { PathTriple } from "@/lib/hidden-path";
import type { RunState, StepResult, StepStatus } from "@/lib/story/evaluate";
import { cn } from "@/lib/utils";

/** Icon + text label + colour per state (NFR-502: never colour alone). */
const STATE_META: Record<StepStatus, { label: string; icon: Icon; weight: "bold" | "fill"; className: string }> = {
  done: { label: "Done", icon: CheckCircle, weight: "fill", className: "text-ok" },
  pending: { label: "Pending", icon: Circle, weight: "bold", className: "text-muted-foreground" },
  failed: { label: "Failed", icon: XCircle, weight: "fill", className: "text-fail" },
  cancelled: { label: "Cancelled", icon: Prohibit, weight: "bold", className: "text-cancelled" },
  waiting_operator: { label: "Waiting for operator", icon: HandPointing, weight: "bold", className: "text-warn" },
};

type OpenTab = (tab: DetailTab, opts?: { evidenceId?: string; entityId?: string }) => void;

/**
 * The guided-demo story (S5 FR-510 to FR-515): the scenario's headline and beat, then each step,
 * ticked as the live run proves it. Purely presentational; `useStory` supplies `results` and `run`.
 * Every string from the manifest renders as text.
 */
export function StoryCard({
  story,
  results,
  run,
  open,
  onOpenProvenance,
  onFocusHiddenLink,
}: {
  story: Story;
  results: StepResult[];
  run: RunState;
  open: OpenTab;
  /** Opens the provenance drawer. Omit when it cannot open (no assessment): the provenance Show me is then hidden. */
  onOpenProvenance?: () => void;
  /** Brings the step's path into view (its standing card, or its removed note after a retraction). */
  onFocusHiddenLink: (path?: PathTriple) => void;
}) {
  const headingId = useId();
  const byId = new Map(results.map((r) => [r.id, r]));
  const statusOf = (s: StoryStep): StepStatus => byId.get(s.id)?.status ?? "pending";
  const canShow = (s: StoryStep) => Boolean(s.show_me) && (s.show_me !== "provenance" || Boolean(onOpenProvenance));
  // FR-514: the most recent proven beat gets the emphasised button.
  const lastShowable = [...story.steps].reverse().find((s) => statusOf(s) === "done" && canShow(s))?.id;
  const doneCount = story.steps.filter((s) => statusOf(s) === "done").length;
  const note = runNote(run);

  const showMe = (s: StoryStep) => {
    switch (s.show_me) {
      case "hidden_link": {
        const hl = s.done_when.hidden_link;
        return onFocusHiddenLink(hl ? { a: hl.a, via: hl.via, b: hl.b } : undefined);
      }
      case "provenance":
        return onOpenProvenance?.();
      case "evidence":
        return open("evidence", s.evidence_id ? { evidenceId: s.evidence_id } : undefined);
      case "contradictions": {
        const entityId = s.done_when.contradiction?.entity;
        return open("contradictions", entityId ? { entityId } : undefined);
      }
      case "assessment":
      case "graph":
      case "findings":
        return open(s.show_me, undefined);
      default:
        return undefined;
    }
  };

  return (
    <section
      aria-labelledby={headingId}
      data-testid="story-card"
      className="grid gap-4 rounded-md border border-border border-l-2 border-l-accent bg-surface px-4 py-4 sm:px-5"
    >
      <header className="grid gap-1.5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 id={headingId} className="max-w-[65ch] text-base font-semibold leading-snug text-balance">
            {story.headline}
          </h2>
          <span className="font-mono text-xs text-muted-foreground tabular-nums" data-testid="story-progress">
            {doneCount} of {story.steps.length} shown
          </span>
        </div>
        <p className="max-w-[65ch] text-sm text-muted-foreground">{story.beat}</p>
        {note && (
          <p data-testid="story-run-note" className={cn("text-sm font-medium", run.status === "CANCELLED" ? "text-cancelled" : run.status === "FAILED" ? "text-fail" : "text-partial")}>
            {note}
          </p>
        )}
      </header>
      <ol aria-live="polite" className="divide-y divide-border rounded-md border border-border">
        {story.steps.map((s) => {
          const r = byId.get(s.id);
          const status = statusOf(s);
          const meta = STATE_META[status];
          const I = meta.icon;
          const labelId = `${headingId}-${s.id}`;
          const retractId = s.done_when.retracted?.evidence_id ?? s.evidence_id ?? null;
          return (
            <li
              key={s.id}
              data-step-id={s.id}
              data-step-status={status}
              className="grid grid-cols-[1.25rem_minmax(0,1fr)] items-start gap-x-3 gap-y-2 px-3 py-2.5 sm:grid-cols-[1.25rem_minmax(0,1fr)_auto] sm:items-center"
            >
              {/* Keyed by status so the icon re-enters when the step changes state (gated on reduced motion). */}
              <I key={status} aria-hidden weight={meta.weight} className={cn("event-enter mt-0.5 size-5 sm:mt-0", meta.className)} />
              <div className="min-w-0">
                <p id={labelId} className={cn("text-sm [overflow-wrap:anywhere]", status === "pending" && "text-muted-foreground")}>
                  {s.label}
                </p>
                {status === "done" && r?.detail && (
                  <p data-testid="story-step-detail" className="text-xs text-muted-foreground [overflow-wrap:anywhere]">
                    {r.detail}
                  </p>
                )}
                <p className="flex flex-wrap gap-x-2 text-xs">
                  <span className={cn("font-medium", meta.className)}>{meta.label}</span>
                  {status === "failed" && r?.reason && <span className="font-mono text-muted-foreground [overflow-wrap:anywhere]">{r.reason}</span>}
                </p>
              </div>
              <div className="col-start-2 sm:col-start-auto">
                {status === "waiting_operator" && retractId ? (
                  <Button size="sm" variant="accent" onClick={() => open("evidence", { evidenceId: retractId })}>
                    Retract <span className="font-mono">{retractId}</span> to continue <ArrowRight aria-hidden weight="bold" />
                  </Button>
                ) : status === "done" && canShow(s) ? (
                  <Button
                    size="sm"
                    variant={s.id === lastShowable ? "accent" : "outline"}
                    data-emphasis={s.id === lastShowable ? "true" : "false"}
                    aria-describedby={labelId}
                    onClick={() => showMe(s)}
                  >
                    Show me
                  </Button>
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

function runNote(run: RunState): string | null {
  if (!run.terminal) return null;
  if (run.status === "PARTIAL" || run.status === "FAILED") return `This run ended ${run.status}${run.reason ? `: ${run.reason}` : ""}.`;
  if (run.status === "CANCELLED") return "This run was cancelled.";
  return null;
}
