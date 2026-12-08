import { ArrowsClockwise, X } from "@phosphor-icons/react";
import { useEffect, useRef } from "react";

import { api } from "@/api/client";
import type { Provenance } from "@/api/types";
import { ClassificationBadge, EvidenceStatusBadge, FindingStatusBadge } from "@/components/detail/finding-badges";
import { ProblemAlert } from "@/components/problem-alert";
import { Button } from "@/components/ui/button";
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { useResource } from "@/hooks/use-resource";

/**
 * I1 provenance trail as a side drawer: assessment, each finding it cites (agent, status,
 * classification), and each finding's evidence (id, owner node, ACTIVE/RETRACTED).
 * The trail is fetched only while the drawer is open, because the body mounts with the content.
 */
export function ProvenanceDrawer({
  assessmentId,
  open,
  focusFindingId,
  onOpenChange,
}: {
  assessmentId: string;
  open: boolean;
  focusFindingId?: string | null;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent data-testid="provenance-drawer">
        <header className="flex items-start justify-between gap-4 border-b border-border px-5 py-4">
          <div className="grid gap-1">
            <SheetTitle>Provenance</SheetTitle>
            <SheetDescription>Which findings the assessment cites, and the evidence behind each.</SheetDescription>
          </div>
          <SheetClose asChild>
            <Button variant="ghost" size="icon" aria-label="Close provenance" className="-mt-1 -mr-2 shrink-0">
              <X aria-hidden />
            </Button>
          </SheetClose>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
          <ProvenanceBody assessmentId={assessmentId} focusFindingId={focusFindingId ?? null} />
        </div>
      </SheetContent>
    </Sheet>
  );
}

function ProvenanceBody({ assessmentId, focusFindingId }: { assessmentId: string; focusFindingId: string | null }) {
  const res = useResource((s) => api.provenance(assessmentId, s), [assessmentId]);

  if (res.state === "error" && !res.data) {
    return (
      <ProblemAlert
        error={res.error}
        action={
          <Button size="sm" variant="outline" onClick={res.reload}>
            <ArrowsClockwise aria-hidden /> Retry
          </Button>
        }
      />
    );
  }
  if (!res.data) {
    return (
      <div className="grid gap-3" aria-busy="true" aria-label="Loading provenance">
        <Skeleton className="h-6 w-48" />
        <Skeleton className="h-24" />
        <Skeleton className="h-24" />
      </div>
    );
  }
  return <Trail trail={res.data} focusFindingId={focusFindingId} />;
}

function Trail({ trail, focusFindingId }: { trail: Provenance; focusFindingId: string | null }) {
  const focusRef = useRef<HTMLLIElement | null>(null);
  useEffect(() => {
    // `nearest` and no smooth behaviour: respects reduced motion by construction.
    focusRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [trail, focusFindingId]);

  return (
    <div className="grid gap-4">
      <div className="grid gap-0.5">
        <span className="text-xs text-muted-foreground">Assessment</span>
        <span className="font-mono text-[13px] [overflow-wrap:anywhere]">{trail.assessment_id}</span>
      </div>
      {trail.findings.length === 0 ? (
        <p className="rounded-md border border-dashed border-border px-4 py-4 text-sm text-muted-foreground" data-testid="provenance-empty">
          This assessment cites no findings.
        </p>
      ) : (
        <ol className="grid gap-3 border-l border-border pl-4">
          {trail.findings.map((f) => {
            const focused = f.finding_id === focusFindingId;
            return (
              <li
                key={f.finding_id}
                ref={focused ? focusRef : undefined}
                data-testid="provenance-finding"
                data-finding-id={f.finding_id}
                data-focused={focused ? "true" : undefined}
                aria-current={focused ? "true" : undefined}
                className="grid gap-2 rounded-md border border-border px-3 py-3 data-[focused=true]:border-accent data-[focused=true]:bg-accent-soft"
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <FindingStatusBadge status={f.status} data-testid="finding-status" />
                  <ClassificationBadge classification={f.classification} />
                </div>
                <dl className="grid gap-1 text-xs">
                  <div className="flex gap-1.5">
                    <dt className="text-muted-foreground">Finding</dt>
                    <dd className="font-mono [overflow-wrap:anywhere]">{f.finding_id}</dd>
                  </div>
                  <div className="flex gap-1.5">
                    <dt className="text-muted-foreground">Agent</dt>
                    <dd className="font-mono">{f.source_agent_id}</dd>
                  </div>
                </dl>
                <div className="grid gap-1.5">
                  <p className="text-xs text-muted-foreground">
                    Evidence <span className="font-mono">({f.evidence.length})</span>
                  </p>
                  <ul className="grid gap-1.5">
                    {f.evidence.map((e) => (
                      <li key={e.evidence_id} className="grid gap-1 rounded-sm bg-muted px-2.5 py-2" data-testid="provenance-evidence">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-xs font-medium [overflow-wrap:anywhere]">{e.evidence_id}</span>
                          <EvidenceStatusBadge status={e.status} />
                        </div>
                        <dl className="grid gap-0.5 text-[11px]">
                          <div className="flex gap-1.5">
                            <dt className="text-muted-foreground">Owner</dt>
                            <dd className="font-mono [overflow-wrap:anywhere]">{e.owner_node_id}</dd>
                          </div>
                          <div className="flex gap-1.5">
                            <dt className="text-muted-foreground">SHA-256</dt>
                            <dd className="font-mono" title={e.sha256}>
                              {e.sha256.slice(0, 12)}
                            </dd>
                          </div>
                        </dl>
                      </li>
                    ))}
                  </ul>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
