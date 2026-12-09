import { FileMagnifyingGlass, Hourglass, TreeStructure } from "@phosphor-icons/react";

import type { Assessment } from "@/api/types";
import { ClassificationBadge, ConfidenceBandBadge, FindingStatusBadge } from "@/components/detail/finding-badges";
import { SyntheticMarker } from "@/components/detail/synthetic-marker";
import { cn } from "@/lib/utils";

/**
 * The analysis agent's assessment. Every string here is model output and is rendered as plain
 * text (spec §6.1): no HTML, no markdown. `whitespace-pre-wrap` keeps its line breaks only.
 */
export function AssessmentTab({
  assessment,
  reason,
  onOpenProvenance,
}: {
  assessment: Assessment | null;
  /** Why there is no assessment. Set once the run has ended; absent while it may still arrive. */
  reason?: string;
  onOpenProvenance: (findingId: string) => void;
}) {
  if (!assessment) {
    if (reason) {
      return (
        <div className="flex gap-3 rounded-md border border-dashed border-border px-4 py-5" data-testid="assessment-empty">
          <FileMagnifyingGlass aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
          <div className="grid gap-1.5">
            <p className="text-sm font-medium">This run ended without an assessment.</p>
            <p className="font-mono text-[13px] [overflow-wrap:anywhere] text-muted-foreground">{reason}</p>
          </div>
        </div>
      );
    }
    return (
      <div className="flex gap-3 rounded-md border border-dashed border-border px-4 py-5" data-testid="assessment-pending">
        <Hourglass aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
        <p className="text-sm text-muted-foreground">Waiting for the analysis agent. The assessment appears here once it is submitted.</p>
      </div>
    );
  }

  const contradictions = assessment.contradictions ?? [];
  const gaps = assessment.information_gaps ?? [];
  const followUps = assessment.follow_up_questions ?? [];

  return (
    <div className="grid gap-6" data-testid="assessment" data-assessment-id={assessment.assessment_id}>
      <div className="grid gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <FindingStatusBadge status={assessment.status} data-testid="assessment-status" />
          <SyntheticMarker />
        </div>
        <div className="flex flex-wrap items-center gap-2" data-testid="classification-ceiling">
          <span className="text-xs text-muted-foreground">Highest classification cited</span>
          <ClassificationBadge classification={assessment.max_classification_cited} />
        </div>
        <p className="max-w-[65ch] text-sm leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">{assessment.summary}</p>
        <p className="font-mono text-[11px] text-muted-foreground [overflow-wrap:anywhere]">
          {assessment.model_id} / {assessment.prompt_version}
        </p>
      </div>

      <Section title="Conclusions" count={assessment.conclusions.length}>
        <ol className="divide-y divide-border rounded-md border border-border">
          {assessment.conclusions.map((c, i) => (
            <li key={i} className="grid gap-2 px-3 py-3" data-testid="conclusion">
              <div className="flex flex-wrap items-center gap-1.5">
                <ConfidenceBandBadge band={c.confidence_band} />
                <span className="font-mono text-xs text-muted-foreground tabular-nums">{c.confidence.toFixed(2)}</span>
                <span className="font-mono text-xs text-muted-foreground">{c.kind}</span>
              </div>
              <p className="max-w-[65ch] text-sm leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">{c.statement}</p>
              {c.limitations && c.limitations.length > 0 && (
                <TextList label="Limitations" items={c.limitations} />
              )}
              <CitedFindings ids={c.supporting_finding_ids} onOpen={onOpenProvenance} />
            </li>
          ))}
        </ol>
      </Section>

      {contradictions.length > 0 && (
        <Section title="Contradictions" count={contradictions.length}>
          <ul className="divide-y divide-border rounded-md border border-border">
            {contradictions.map((c, i) => (
              <li key={i} className="grid gap-2 px-3 py-3" data-testid="assessment-contradiction">
                <p className="max-w-[65ch] text-sm leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">{c.description}</p>
                <p className="max-w-[65ch] text-xs leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap text-muted-foreground">
                  {c.effect_on_confidence}
                </p>
                <CitedFindings ids={c.finding_ids} onOpen={onOpenProvenance} />
              </li>
            ))}
          </ul>
        </Section>
      )}

      {gaps.length > 0 && (
        <Section title="Information gaps" count={gaps.length}>
          <TextList items={gaps} />
        </Section>
      )}

      {followUps.length > 0 && (
        <Section title="Follow-up questions" count={followUps.length}>
          <TextList items={followUps} />
        </Section>
      )}
    </div>
  );
}

function Section({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  return (
    <section aria-label={title} className="grid gap-2">
      <h3 className="text-sm font-semibold">
        {title} <span className="font-mono text-xs font-normal text-muted-foreground">({count})</span>
      </h3>
      {children}
    </section>
  );
}

function TextList({ items, label }: { items: string[]; label?: string }) {
  return (
    <div className="grid gap-1">
      {label && <p className="text-xs text-muted-foreground">{label}</p>}
      <ul className="grid list-disc gap-1 pl-4 text-sm marker:text-muted-foreground">
        {items.map((t, i) => (
          <li key={i} className="max-w-[65ch] leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">
            {t}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Finding ids as buttons that open the provenance drawer focused on that finding. */
function CitedFindings({ ids, onOpen }: { ids: readonly string[]; onOpen: (findingId: string) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="text-xs text-muted-foreground">Cites</span>
      {ids.map((id) => (
        <button
          key={id}
          type="button"
          data-testid="provenance-link"
          aria-label={`Open provenance for ${id}`}
          onClick={() => onOpen(id)}
          className={cn(
            "inline-flex items-center gap-1 rounded-sm font-mono text-xs underline underline-offset-4 [overflow-wrap:anywhere]",
            "hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring [&_svg]:size-3.5 [&_svg]:shrink-0",
          )}
        >
          <TreeStructure aria-hidden />
          {id}
        </button>
      ))}
    </div>
  );
}
