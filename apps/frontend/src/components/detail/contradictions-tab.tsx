import { ArrowClockwise, ArrowsLeftRight, Scales } from "@phosphor-icons/react";
import { useMemo, useState } from "react";

import { api } from "@/api/client";
import type { ContextFinding, ScenarioEntity } from "@/api/types";
import { FindingStatusBadge } from "@/components/detail/finding-badges";
import { ProblemAlert } from "@/components/problem-alert";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { Skeleton } from "@/components/ui/skeleton";
import { useResource } from "@/hooks/use-resource";
import { entityName } from "@/lib/entities";
import { formatUtcRange } from "@/lib/utils";

/** Entities that have a DISPUTED finding about them, in first-seen order. */
function disputedEntityIds(findings: ContextFinding[]): string[] {
  const out: string[] = [];
  for (const f of findings) if (f.status === "DISPUTED") for (const id of f.about) if (!out.includes(id)) out.push(id);
  return out;
}

/**
 * I3 contradictions: pick an entity, see each conflicting pair side by side with when each finding holds.
 * The picker starts on an entity that has a DISPUTED finding, because that is where the pairs are.
 */
export function ContradictionsTab({
  investigationId,
  entities,
  findings = [],
  defaultEntityId,
}: {
  investigationId: string;
  entities: readonly ScenarioEntity[];
  /** Used to resolve pair ids to statements and to find entities with contradictions. */
  findings?: ContextFinding[];
  defaultEntityId?: string | null;
}) {
  const disputed = useMemo(() => disputedEntityIds(findings), [findings]);
  // The set of DISPUTED findings: when analysis marks (or a retraction clears) a pair mid-stream, the
  // pairs are re-read, so this tab never says "no contradictions" while the story card ticks one.
  const disputedVersion = useMemo(
    () =>
      findings
        .filter((f) => f.status === "DISPUTED")
        .map((f) => f.id)
        .sort()
        .join(","),
    [findings],
  );
  const [picked, setPicked] = useState<string | null>(null);
  const entityId = picked ?? defaultEntityId ?? disputed[0] ?? entities[0]?.id ?? null;
  // Template entities, plus any disputed entity the template does not name, plus a deep-linked unknown one.
  const options = useMemo(() => {
    const out = entities.map((e) => e.id);
    for (const id of [...disputed, ...(entityId ? [entityId] : [])]) if (!out.includes(id)) out.push(id);
    return out;
  }, [entities, disputed, entityId]);

  if (!entityId) {
    return (
      <div className="flex gap-3 rounded-md border border-dashed border-border px-4 py-5" data-testid="contradictions-no-entities">
        <Scales aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
        <p className="text-sm text-muted-foreground">No entities to check yet. Contradictions appear once agents commit findings.</p>
      </div>
    );
  }
  const withContradictions = options.filter((id) => disputed.includes(id));
  const rest = options.filter((id) => !disputed.includes(id));
  const label = (id: string) => {
    const name = entityName(entities, id);
    return name === id ? id : `${name} (${id})`;
  };
  return (
    <div className="grid gap-4">
      <div className="grid max-w-sm gap-2">
        <Label htmlFor="contradictions-entity">Entity</Label>
        <NativeSelect id="contradictions-entity" value={entityId} onChange={(e) => setPicked(e.target.value)}>
          {withContradictions.length > 0 && (
            <optgroup label="With contradictions">
              {withContradictions.map((id) => (
                <option key={id} value={id}>
                  {label(id)}
                </option>
              ))}
            </optgroup>
          )}
          {rest.length > 0 && (
            <optgroup label={withContradictions.length > 0 ? "Other entities" : "Entities"}>
              {rest.map((id) => (
                <option key={id} value={id}>
                  {label(id)}
                </option>
              ))}
            </optgroup>
          )}
        </NativeSelect>
      </div>
      <PairList
        key={entityId}
        investigationId={investigationId}
        entityId={entityId}
        entities={entities}
        findings={findings}
        version={disputedVersion}
      />
    </div>
  );
}

function PairList({
  investigationId,
  entityId,
  entities,
  findings,
  version,
}: {
  investigationId: string;
  entityId: string;
  entities: readonly ScenarioEntity[];
  findings: ContextFinding[];
  /** Changes whenever the DISPUTED findings change; a new value re-reads the pairs. */
  version: string;
}) {
  const res = useResource((s) => api.contradictions(investigationId, entityId, s), [investigationId, entityId, version]);
  if (!res.data) {
    if (res.state === "error") {
      return (
        <ProblemAlert
          error={res.error}
          action={
            <Button size="sm" variant="outline" onClick={res.reload}>
              <ArrowClockwise aria-hidden /> Retry
            </Button>
          }
        />
      );
    }
    return (
      <div className="grid gap-3" aria-busy="true" aria-label="Loading contradictions">
        <Skeleton className="h-28" />
        <Skeleton className="h-28" />
      </div>
    );
  }
  if (res.data.length === 0) {
    return (
      <div className="flex gap-3 rounded-md border border-dashed border-border px-4 py-5" data-testid="contradictions-empty">
        <Scales aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
        <p className="text-sm text-muted-foreground">No contradictions recorded for {entityName(entities, entityId)}.</p>
      </div>
    );
  }
  const byId = new Map(findings.map((f) => [f.id, f]));
  return (
    <ul className="grid gap-3" data-testid="contradiction-list">
      {res.data.map((p) => (
        <li
          key={`${p.finding_a}|${p.finding_b}`}
          data-testid="contradiction-pair"
          className="grid gap-3 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] md:items-stretch"
        >
          <Side id={p.finding_a} finding={byId.get(p.finding_a)} entities={entities} />
          <span className="flex items-center justify-center text-muted-foreground">
            <ArrowsLeftRight aria-hidden weight="bold" className="size-5 rotate-90 md:rotate-0" />
            <span className="sr-only">contradicts</span>
          </span>
          <Side id={p.finding_b} finding={byId.get(p.finding_b)} entities={entities} />
        </li>
      ))}
    </ul>
  );
}

/** One side of a pair. The id alone when the findings read does not have it (yet). */
function Side({ id, finding: f, entities }: { id: string; finding: ContextFinding | undefined; entities: readonly ScenarioEntity[] }) {
  return (
    <article className="grid content-start gap-2 rounded-md border border-border px-3 py-3" data-finding-id={id}>
      <div className="flex flex-wrap items-center gap-2">
        {f && <FindingStatusBadge status={f.status} />}
        <span className="font-mono text-xs text-muted-foreground [overflow-wrap:anywhere]">{id}</span>
      </div>
      {f ? (
        <>
          <p className="text-sm leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap">{f.statement}</p>
          <dl className="grid gap-1 text-xs">
            <div className="flex gap-1.5">
              <dt className="text-muted-foreground">Holds</dt>
              <dd className="font-mono">{formatUtcRange(f.valid_from, f.valid_until)}</dd>
            </div>
            <div className="flex min-w-0 gap-1.5">
              <dt className="text-muted-foreground">About</dt>
              <dd className="min-w-0 [overflow-wrap:anywhere]">{f.about.map((a) => entityName(entities, a)).join(", ")}</dd>
            </div>
            <div className="flex gap-1.5">
              <dt className="text-muted-foreground">Agent</dt>
              <dd className="font-mono">{f.source_node_id}</dd>
            </div>
          </dl>
        </>
      ) : (
        <p className="text-sm text-muted-foreground">Finding details are not loaded.</p>
      )}
    </article>
  );
}
