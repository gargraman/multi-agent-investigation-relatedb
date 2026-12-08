import { Flask } from "@phosphor-icons/react";

import { api } from "@/api/client";
import type { SystemHealth } from "@/api/types";
import { ProblemAlert } from "@/components/problem-alert";
import { ReplayBadge } from "@/components/replay-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useResource } from "@/hooks/use-resource";
import { healthLevel, HEALTH_LEVEL } from "@/lib/health-level";
import { replayBadge } from "@/lib/replay-mode";
import { cn } from "@/lib/utils";

const LIMITATIONS: { title: string; body: string }[] = [
  {
    title: "No real data",
    body: "Every scenario, entity and report is fictional. Nothing here describes real people, places or intelligence.",
  },
  {
    title: "No production security claims",
    body: "This prototype has not been security-reviewed for production. Keep it on a trusted network and away from real data.",
  },
  {
    title: "Single-process orchestrator",
    body: "One orchestrator process coordinates every investigation. There is no clustering or failover, so it is a single point of failure.",
  },
];

function StatusCell({ status }: { status: string }) {
  const l = healthLevel(status);
  const I = l.icon;
  return (
    <span className="inline-flex items-center gap-1.5">
      <I weight="fill" aria-hidden className={cn("size-4 shrink-0", l.cls)} />
      <span className="font-medium">{l.label}</span>
    </span>
  );
}

function ComponentTable({ components }: { components: SystemHealth["components"] }) {
  if (components.length === 0) {
    return <p className="text-sm text-muted-foreground">No components reported.</p>;
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[32rem] text-left text-[13px]" data-testid="component-table">
        <caption className="sr-only">Component status reported by the orchestrator</caption>
        <thead>
          <tr className="border-b border-border text-muted-foreground">
            <th scope="col" className="py-2 pr-4 font-medium">
              Component
            </th>
            <th scope="col" className="py-2 pr-4 font-medium">
              Status
            </th>
            <th scope="col" className="py-2 pr-4 font-medium">
              LLM mode
            </th>
            <th scope="col" className="py-2 font-medium">
              Detail
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {components.map((c) => (
            <tr key={c.name}>
              <th scope="row" className="py-2.5 pr-4 font-mono font-normal">
                {c.name}
              </th>
              <td className="py-2.5 pr-4">
                <StatusCell status={c.status} />
              </td>
              <td className="py-2.5 pr-4 font-mono">{c.llm_mode ?? <span className="text-muted-foreground">n/a</span>}</td>
              <td className="py-2.5 text-muted-foreground">{c.detail ?? ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ModeLine({ components }: { components: SystemHealth["components"] }) {
  const text = replayBadge(components);
  if (!text) {
    const anyAgent = components.some((c) => c.llm_mode !== null);
    return (
      <p className="text-sm text-muted-foreground" data-testid="mode-line">
        {anyAgent ? "Every agent is calling a live model. No replay badge is shown." : "No agent has reported an LLM mode yet."}
      </p>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-3" data-testid="mode-line">
      <ReplayBadge components={components} />
      <p className="max-w-[65ch] text-sm text-muted-foreground">
        Agents in replay answer from recorded outputs instead of calling a live model. The same badge shows in the header on every page.
      </p>
    </div>
  );
}

export function AboutPage() {
  const health = useResource((s) => api.systemHealth(s), [], { pollMs: 15000 });
  const overall = health.state === "error" ? "UNREACHABLE" : health.data ? health.data.overall : "CHECKING";
  const o = HEALTH_LEVEL[overall]!;
  const OverallIcon = o.icon;

  return (
    <article aria-labelledby="about-heading" className="grid max-w-4xl gap-10">
      <header>
        <h1 id="about-heading" className="text-xl font-semibold tracking-tight">
          About Nexus
        </h1>
        <p className="mt-1 max-w-[65ch] text-sm text-muted-foreground">
          A prototype operator console for multi-agent investigations over a knowledge graph. This page shows what is running and what the
          prototype does not claim.
        </p>
      </header>

      <section aria-labelledby="health-heading" className="grid gap-4">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <h2 id="health-heading" className="text-base font-semibold tracking-tight">
            System health
          </h2>
          <p className="flex items-center gap-1.5 text-[13px]" data-testid="overall-status">
            <OverallIcon weight="fill" aria-hidden className={cn("size-4", o.cls)} />
            <span className="text-muted-foreground">Overall</span>
            <span className="font-medium">{o.label}</span>
          </p>
        </div>
        {health.state === "error" && <ProblemAlert error={health.error} />}
        {health.data ? (
          <>
            <ModeLine components={health.data.components} />
            <ComponentTable components={health.data.components} />
          </>
        ) : health.state === "loading" ? (
          <div className="grid gap-2" role="status" aria-label="Loading system health">
            <Skeleton className="h-4 w-2/3" />
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
          </div>
        ) : null}
        <p className="text-xs text-muted-foreground">Refreshes every 15 seconds.</p>
      </section>

      <section aria-labelledby="synthetic-heading" className="grid gap-2 border-l-2 border-accent pl-4">
        <h2 id="synthetic-heading" className="flex items-center gap-2 text-base font-semibold tracking-tight">
          <Flask weight="bold" aria-hidden className="size-4" />
          Synthetic data only
        </h2>
        <p className="max-w-[65ch] text-sm">
          All data in this console is synthetic. The scenarios, people, places, signals and findings are invented for demonstration, and any
          resemblance to real events is coincidental.
        </p>
      </section>

      <section aria-labelledby="limits-heading" className="grid gap-4">
        <h2 id="limits-heading" className="text-base font-semibold tracking-tight">
          Prototype limitations
        </h2>
        <dl className="grid gap-x-8 gap-y-5 md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
          {LIMITATIONS.map((l) => (
            <div key={l.title} className="grid gap-1 md:col-span-2 md:grid-cols-subgrid">
              <dt className="text-sm font-medium">{l.title}</dt>
              <dd className="max-w-[65ch] text-sm text-muted-foreground">{l.body}</dd>
            </div>
          ))}
        </dl>
      </section>
    </article>
  );
}
