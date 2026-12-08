import type { SystemHealth } from "@/api/types";

/**
 * ADR-006 E3 / S5 FR-540. Only agent components carry an `llm_mode`; everything else is ignored.
 * `"REPLAY"` when every agent is in replay, `"MIXED: a=replay, b=replay"` (sorted) when some are,
 * `null` when none are (including when no agent reports a mode at all).
 */
export function replayBadge(components: SystemHealth["components"]): string | null {
  const agents = components.filter((c) => c.llm_mode !== null);
  const replaying = agents.filter((c) => c.llm_mode === "replay").map((c) => c.name);
  if (replaying.length === 0) return null;
  if (replaying.length === agents.length) return "REPLAY";
  return `MIXED: ${replaying
    .sort()
    .map((n) => `${n}=replay`)
    .join(", ")}`;
}
