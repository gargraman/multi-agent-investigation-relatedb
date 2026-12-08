import { describe, expect, it } from "vitest";

import type { SystemHealth } from "@/api/types";

import { replayBadge } from "./replay-mode";

type Components = SystemHealth["components"];
const c = (name: string, llm_mode: "live" | "replay" | null): Components[number] => ({
  name,
  status: "OK",
  detail: null,
  llm_mode,
});

describe("replayBadge", () => {
  it("is REPLAY when every agent is in replay", () => {
    expect(replayBadge([c("sigint-agent", "replay"), c("osint-agent", "replay")])).toBe("REPLAY");
  });

  it("lists the replay agents, sorted, when only some are in replay", () => {
    expect(replayBadge([c("sigint-agent", "replay"), c("osint-agent", "live")])).toBe("MIXED: sigint-agent=replay");
    expect(replayBadge([c("sigint-agent", "replay"), c("imint-agent", "replay"), c("osint-agent", "live")])).toBe(
      "MIXED: imint-agent=replay, sigint-agent=replay",
    );
  });

  it("is null when every agent is live", () => {
    expect(replayBadge([c("sigint-agent", "live"), c("osint-agent", "live")])).toBeNull();
  });

  it("ignores components without an llm_mode", () => {
    expect(replayBadge([c("orchestrator", null), c("context-service", null), c("sigint-agent", "replay")])).toBe("REPLAY");
    expect(replayBadge([c("orchestrator", null), c("context-service", null)])).toBeNull();
    expect(replayBadge([])).toBeNull();
  });
});
