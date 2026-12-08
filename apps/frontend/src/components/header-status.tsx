import { api } from "@/api/client";
import { HealthIndicator } from "@/components/health-indicator";
import { ReplayBadge } from "@/components/replay-badge";
import { useResource } from "@/hooks/use-resource";

/** One health poll feeds both the replay badge (FR-542) and the health chip. */
export function HeaderStatus() {
  const health = useResource((s) => api.systemHealth(s), [], { pollMs: 15000 });
  return (
    <div className="ml-auto flex min-w-0 items-center gap-2">
      {health.data && <ReplayBadge components={health.data.components} className="max-w-[16rem]" />}
      <HealthIndicator health={health} />
    </div>
  );
}
