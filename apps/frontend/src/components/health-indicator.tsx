import { Link } from "react-router";

import type { Resource } from "@/hooks/use-resource";
import type { SystemHealth } from "@/api/types";
import { HEALTH_LEVEL } from "@/lib/health-level";
import { cn } from "@/lib/utils";

/** Header status chip. Links to `/about`, which carries the per-component table (FR-540). */
export function HealthIndicator({ health }: { health: Resource<SystemHealth> }) {
  const key = health.state === "error" ? "UNREACHABLE" : health.data ? health.data.overall : "CHECKING";
  const l = HEALTH_LEVEL[key]!;
  const I = l.icon;

  return (
    <Link
      to="/about"
      data-testid="health-indicator"
      aria-label={`System ${l.label}. Open health and about page`}
      className="inline-flex h-8 shrink-0 items-center gap-2 rounded-md border border-border px-2.5 text-[13px] hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      <I weight="fill" aria-hidden className={cn("size-4", l.cls)} />
      <span className="text-muted-foreground">System</span>
      <span className="font-medium">{l.label}</span>
    </Link>
  );
}
