import { ListMagnifyingGlass } from "@phosphor-icons/react";

import type { ContextFinding } from "@/api/types";
import {
  ClassificationBadge,
  ConfidenceBandBadge,
  EvidenceStatusBadge,
  FindingStatusBadge,
} from "@/components/detail/finding-badges";
import { SyntheticMarker } from "@/components/detail/synthetic-marker";
import { cn } from "@/lib/utils";

/** DISPUTED and NEEDS_REVIEW get a coloured edge and tint on top of their badge; the badge still names them. */
const ROW_EMPHASIS: Partial<Record<ContextFinding["status"], string>> = {
  DISPUTED: "border-l-fail bg-fail/5",
  NEEDS_REVIEW: "border-l-warn bg-warn/5",
};

/** Committed findings, one row each. Every string is model or agent output and renders as text. */
export function FindingsTab({
  findings,
  highlightIds,
  runEnded = false,
}: {
  findings: ContextFinding[];
  /** Rows to flash briefly, e.g. the findings a retraction touched. */
  highlightIds?: string[];
  /** Picks the empty-state wording: still waiting on agents, or nothing was committed. */
  runEnded?: boolean;
}) {
  if (findings.length === 0) {
    return (
      <div className="flex gap-3 rounded-md border border-dashed border-border px-4 py-5" data-testid="findings-empty">
        <ListMagnifyingGlass aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
        <p className="text-sm text-muted-foreground">
          {runEnded
            ? "The run ended without any committed findings."
            : "No findings yet. Agents commit findings as their tasks finish."}
        </p>
      </div>
    );
  }
  const highlighted = new Set(highlightIds);
  return (
    <ul className="divide-y divide-border rounded-md border border-border" data-testid="findings-list">
      {findings.map((f) => (
        <li
          key={f.id}
          data-testid="finding-row"
          data-finding-id={f.id}
          data-highlighted={highlighted.has(f.id) ? "true" : undefined}
          className={cn(
            "grid gap-2 border-l-2 border-l-transparent px-3 py-3",
            ROW_EMPHASIS[f.status],
            highlighted.has(f.id) && "finding-highlight",
          )}
        >
          <div className="flex flex-wrap items-center gap-1.5">
            <FindingStatusBadge status={f.status} data-testid="finding-status" />
            <ConfidenceBandBadge band={f.confidence_band} />
            <ClassificationBadge classification={f.classification} />
            <SyntheticMarker />
          </div>
          <p className="max-w-[65ch] text-sm leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">{f.statement}</p>
          <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
            <div className="flex gap-1.5">
              <dt>Agent</dt>
              <dd className="font-mono text-foreground">{f.source_node_id}</dd>
            </div>
            <div className="flex min-w-0 gap-1.5">
              <dt>About</dt>
              <dd className="min-w-0 font-mono text-foreground [overflow-wrap:anywhere]">{f.about.join(", ")}</dd>
            </div>
            <div className="flex gap-1.5">
              <dt>Kind</dt>
              <dd className="font-mono text-foreground">{f.kind}</dd>
            </div>
          </dl>
          <details className="group">
            <summary className="w-fit cursor-pointer rounded-sm text-xs text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring">
              Evidence <span className="font-mono">({f.evidence.length})</span>
            </summary>
            <ul className="mt-2 grid gap-2">
              {f.evidence.map((e) => (
                <li key={e.evidence_id} className="grid gap-1 rounded-sm bg-muted px-2.5 py-2" data-testid="finding-evidence">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs font-medium [overflow-wrap:anywhere]">{e.evidence_id}</span>
                    <EvidenceStatusBadge status={e.status} />
                  </div>
                  <p className="text-xs leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">{e.summary}</p>
                  <p className="font-mono text-[11px] text-muted-foreground [overflow-wrap:anywhere]">owner {e.owner_node_id}</p>
                </li>
              ))}
            </ul>
          </details>
        </li>
      ))}
    </ul>
  );
}
