import { Files, Info } from "@phosphor-icons/react";
import { useEffect, useMemo, useRef } from "react";

import type { ContextEvidenceRef, ContextFinding, RetractionImpact } from "@/api/types";
import { EvidenceStatusBadge } from "@/components/detail/finding-badges";
import { RetractDialog } from "@/components/detail/retract-dialog";
import { cn } from "@/lib/utils";

type EvidenceRow = ContextEvidenceRef & { citedBy: string[] };

/** One row per evidence id, however many findings cite it. RETRACTED wins if any citation says so. */
function collectEvidence(findings: ContextFinding[], retractedNow: string | undefined): EvidenceRow[] {
  const byId = new Map<string, EvidenceRow>();
  for (const f of findings) {
    for (const e of f.evidence) {
      const cur = byId.get(e.evidence_id);
      if (!cur) byId.set(e.evidence_id, { ...e, citedBy: [f.id] });
      else {
        if (!cur.citedBy.includes(f.id)) cur.citedBy.push(f.id);
        if (e.status === "RETRACTED") cur.status = "RETRACTED";
      }
    }
  }
  const rows = [...byId.values()];
  // The server already accepted this retraction; do not wait for the findings refetch to say so.
  for (const r of rows) if (r.evidence_id === retractedNow) r.status = "RETRACTED";
  return rows;
}

/** Evidence behind the findings, deduplicated, with retraction (I2) and the latest impact set. */
export function EvidenceTab({
  investigationId,
  findings,
  investigationTerminal,
  selectedEvidenceId,
  onRetracted,
  impact,
  onOpenFinding,
  onOpenAssessment,
}: {
  investigationId: string;
  findings: ContextFinding[];
  /** Retract stays disabled until the run is terminal. UI rule only; the server allows it any time. */
  investigationTerminal: boolean;
  selectedEvidenceId?: string | null;
  onRetracted: (impact: RetractionImpact) => void;
  /** The most recent retraction's impact set, held by the page. */
  impact?: RetractionImpact | null;
  onOpenFinding?: (findingId: string) => void;
  onOpenAssessment?: (assessmentId: string) => void;
}) {
  const rows = useMemo(() => collectEvidence(findings, impact?.evidence_id), [findings, impact?.evidence_id]);

  return (
    <div className="grid gap-4">
      {impact && <ImpactPanel impact={impact} onOpenFinding={onOpenFinding} onOpenAssessment={onOpenAssessment} />}
      {!investigationTerminal && rows.length > 0 && (
        <p className="flex gap-2 text-xs text-muted-foreground" data-testid="evidence-run-note">
          <Info aria-hidden weight="bold" className="mt-px size-4 shrink-0" />
          Retraction opens once the run ends, so a retraction cannot race the agents.
        </p>
      )}
      {rows.length === 0 ? (
        <div className="flex gap-3 rounded-md border border-dashed border-border px-4 py-5" data-testid="evidence-empty">
          <Files aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
          <p className="text-sm text-muted-foreground">No finding cites evidence yet. It appears here as agents commit findings.</p>
        </div>
      ) : (
        <ul className="divide-y divide-border rounded-md border border-border" data-testid="evidence-list">
          {rows.map((e) => (
            <EvidenceItem
              key={e.evidence_id}
              evidence={e}
              selected={e.evidence_id === selectedEvidenceId}
              retractDisabled={!investigationTerminal || e.status === "RETRACTED"}
              investigationId={investigationId}
              onRetracted={onRetracted}
              onOpenFinding={onOpenFinding}
            />
          ))}
        </ul>
      )}
    </div>
  );
}

function EvidenceItem({
  evidence: e,
  selected,
  retractDisabled,
  investigationId,
  onRetracted,
  onOpenFinding,
}: {
  evidence: EvidenceRow;
  selected: boolean;
  retractDisabled: boolean;
  investigationId: string;
  onRetracted: (impact: RetractionImpact) => void;
  onOpenFinding?: (findingId: string) => void;
}) {
  const ref = useRef<HTMLLIElement | null>(null);
  useEffect(() => {
    // A deep link (?evidence=) should land on its row. Optional call: jsdom has no scrollIntoView.
    if (selected) ref.current?.scrollIntoView?.({ block: "nearest" });
  }, [selected]);
  return (
    <li
      ref={ref}
      data-testid="evidence-row"
      data-evidence-id={e.evidence_id}
      aria-current={selected ? "true" : undefined}
      className={cn("grid gap-2 border-l-2 border-l-transparent px-3 py-3", selected && "border-l-accent bg-accent-soft/50")}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="font-mono text-[13px] font-medium [overflow-wrap:anywhere]">{e.evidence_id}</span>
          <EvidenceStatusBadge status={e.status} />
        </div>
        <RetractDialog investigationId={investigationId} evidenceId={e.evidence_id} onDone={onRetracted} disabled={retractDisabled} />
      </div>
      <p className="max-w-[65ch] text-sm leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">{e.summary}</p>
      <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
        <div className="flex gap-1.5">
          <dt>Owner</dt>
          <dd className="font-mono text-foreground [overflow-wrap:anywhere]">{e.owner_node_id}</dd>
        </div>
        <div className="flex gap-1.5">
          <dt>SHA-256</dt>
          <dd className="font-mono text-foreground" title={e.sha256}>
            {e.sha256.slice(0, 12)}
          </dd>
        </div>
        <div className="flex min-w-0 gap-1.5">
          <dt>Cited by</dt>
          <dd className="flex min-w-0 flex-wrap gap-x-2 font-mono text-foreground">
            {e.citedBy.map((id) => (
              <IdLink key={id} id={id} onOpen={onOpenFinding} />
            ))}
          </dd>
        </div>
      </dl>
    </li>
  );
}

/** An id that opens its row when a handler is given, plain text otherwise. */
function IdLink({ id, onOpen }: { id: string; onOpen?: (id: string) => void }) {
  if (!onOpen) return <span className="[overflow-wrap:anywhere]">{id}</span>;
  return (
    <button
      type="button"
      onClick={() => onOpen(id)}
      className="rounded-sm underline underline-offset-4 hover:text-accent-foreground focus-visible:outline-2 focus-visible:outline-ring [overflow-wrap:anywhere]"
    >
      {id}
    </button>
  );
}

function ImpactPanel({
  impact,
  onOpenFinding,
  onOpenAssessment,
}: {
  impact: RetractionImpact;
  onOpenFinding?: (id: string) => void;
  onOpenAssessment?: (id: string) => void;
}) {
  const groups: { label: string; ids: string[]; onOpen?: (id: string) => void }[] = [
    { label: "Findings", ids: impact.finding_ids ?? [], onOpen: onOpenFinding },
    { label: "Assessments", ids: impact.assessment_ids ?? [], onOpen: onOpenAssessment },
    { label: "Assertions", ids: impact.assertion_ids ?? [] },
  ];
  return (
    <section
      aria-label="Retraction impact"
      data-testid="retraction-impact"
      className="grid gap-3 rounded-md border border-border border-l-2 border-l-warn bg-warn/5 px-4 py-3"
    >
      <h2 className="text-sm font-semibold [overflow-wrap:anywhere]">
        Retracted <span className="font-mono">{impact.evidence_id}</span>
      </h2>
      <p className="text-xs text-muted-foreground">Everything that depended on it is now marked for review.</p>
      <dl className="grid gap-x-4 gap-y-2 text-xs sm:grid-cols-[auto_minmax(0,1fr)]">
        {groups.map(({ label, ids, onOpen }) => (
          <div key={label} className="grid gap-x-4 gap-y-1 sm:col-span-2 sm:grid-cols-subgrid">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="flex flex-wrap gap-x-3 gap-y-1 font-mono text-foreground">
              {ids.length === 0 ? <span className="font-sans text-muted-foreground">none</span> : ids.map((id) => <IdLink key={id} id={id} onOpen={onOpen} />)}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
