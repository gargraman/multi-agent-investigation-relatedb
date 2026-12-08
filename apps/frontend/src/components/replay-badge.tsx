import { ClockCounterClockwise } from "@phosphor-icons/react";

import type { SystemHealth } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { replayBadge } from "@/lib/replay-mode";
import { cn } from "@/lib/utils";

/**
 * FR-540/542. Renders nothing when all agents are live. The full text stays in `title` and the
 * accessible name; the visible text truncates so a long MIXED list cannot break the header.
 */
export function ReplayBadge({ components, className }: { components: SystemHealth["components"]; className?: string }) {
  const text = replayBadge(components);
  if (!text) return null;
  return (
    <Badge
      tone="info"
      role="status"
      title={text}
      data-testid="replay-badge"
      className={cn("min-w-0 max-w-full", className)}
    >
      <ClockCounterClockwise weight="bold" aria-hidden />
      <span className="truncate">{text}</span>
    </Badge>
  );
}
