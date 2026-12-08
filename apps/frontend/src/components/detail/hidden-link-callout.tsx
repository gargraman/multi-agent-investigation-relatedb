import { LinkBreak, LinkSimple } from "@phosphor-icons/react";

import type { HiddenLink, ScenarioEntity } from "@/api/types";
import { FindingStatusBadge } from "@/components/detail/finding-badges";
import { entityName } from "@/lib/entities";
import { linkTriple, pathKey, type RemovedPath } from "@/lib/hidden-path";
import { formatUtcRange } from "@/lib/utils";

/**
 * I4 hidden link: A -> via -> B, the two cells where `via` overlapped, the window, and the findings
 * that support it. Sits above the tabs. FR-527 is per path: each path a retraction took away gets its
 * own "removed" note naming the evidence, above the cards for the paths that still stand.
 */
export function HiddenLinkCallout({
  links,
  entities,
  removed = [],
  onOpenFinding,
}: {
  links: HiddenLink[];
  entities: readonly ScenarioEntity[];
  /** Paths that stood before a retraction and are gone now, each with the evidence that removed it. */
  removed?: readonly RemovedPath[];
  /** Turns supporting finding ids into links; without it they are plain text. */
  onOpenFinding?: (findingId: string) => void;
}) {
  if (links.length === 0 && removed.length === 0) return null;
  return (
    <div className="grid gap-3">
      {removed.map((r) => (
        <section
          key={`removed|${pathKey(r)}`}
          aria-label="Hidden link removed"
          data-testid="hidden-link"
          data-state="removed"
          data-path={pathKey(r)}
          className="flex gap-3 rounded-md border border-dashed border-border bg-muted px-4 py-3"
        >
          <LinkBreak aria-hidden weight="bold" className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
          <p className="text-sm [overflow-wrap:anywhere]">
            <span className="font-medium">{[r.a, r.via, r.b].map((id) => entityName(entities, id)).join(" → ")}</span>
            {": "}Path removed by retraction of <span className="font-mono">{r.evidenceId}</span>
          </p>
        </section>
      ))}
      {links.map((l) => (
        <LinkCard key={`${l.entity_a}|${l.via}|${l.entity_b}`} link={l} entities={entities} onOpenFinding={onOpenFinding} />
      ))}
    </div>
  );
}

function LinkCard({
  link,
  entities,
  onOpenFinding,
}: {
  link: HiddenLink;
  entities: readonly ScenarioEntity[];
  onOpenFinding?: (findingId: string) => void;
}) {
  const path = [link.entity_a, link.via, link.entity_b].map((id) => entityName(entities, id)).join(" → ");
  const findings = [
    { label: "SIGINT", ids: link.sigint_findings },
    { label: "GEOINT", ids: link.geoint_findings },
  ];
  return (
    <section
      aria-label="Hidden link"
      data-testid="hidden-link"
      data-state="active"
      data-path={pathKey(linkTriple(link))}
      data-disputed={link.disputed ? "true" : undefined}
      className="grid gap-3 rounded-md border border-border border-l-2 border-l-accent bg-accent-soft/40 px-4 py-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <LinkSimple aria-hidden weight="bold" className="size-5 shrink-0 text-foreground" />
        <h2 className="text-sm font-semibold">Hidden link</h2>
        {link.disputed && <FindingStatusBadge status="DISPUTED" />}
      </div>
      <p className="text-base font-medium [overflow-wrap:anywhere]">{path}</p>
      <dl className="grid gap-x-6 gap-y-2 text-xs sm:grid-cols-[auto_minmax(0,1fr)]">
        {link.windows.map((w, i) => (
          <div key={i} className="grid gap-x-3 gap-y-1 sm:col-span-2 sm:grid-cols-subgrid">
            <dt className="text-muted-foreground">Cells</dt>
            <dd className="flex flex-wrap gap-x-2 font-mono text-foreground [overflow-wrap:anywhere]">
              <span>{w.cell_c}</span>
              <span aria-hidden>+</span>
              <span className="sr-only">and</span>
              <span>{w.cell_b}</span>
            </dd>
            <dt className="text-muted-foreground">Overlap</dt>
            <dd className="font-mono text-foreground">{formatUtcRange(w.from, w.until)}</dd>
          </div>
        ))}
        {findings.map(({ label, ids }) =>
          ids.length === 0 ? null : (
            <div key={label} className="grid gap-x-3 gap-y-1 sm:col-span-2 sm:grid-cols-subgrid">
              <dt className="text-muted-foreground">{label} findings</dt>
              <dd className="flex flex-wrap gap-x-3 gap-y-1">
                {ids.map((id) =>
                  onOpenFinding ? (
                    <button
                      key={id}
                      type="button"
                      onClick={() => onOpenFinding(id)}
                      className="rounded-sm font-mono text-foreground underline underline-offset-4 hover:text-accent-foreground focus-visible:outline-2 focus-visible:outline-ring [overflow-wrap:anywhere]"
                    >
                      {id}
                    </button>
                  ) : (
                    <span key={id} className="font-mono text-foreground [overflow-wrap:anywhere]">
                      {id}
                    </span>
                  ),
                )}
              </dd>
            </div>
          ),
        )}
      </dl>
    </section>
  );
}
