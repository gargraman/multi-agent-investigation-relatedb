import { describe, expect, it } from "vitest";

import { InvestigationStatusValues, OrchestratorTaskStateValues } from "@/api/generated/enums";
import type { InvestigationStatus, OrchestratorTaskState, TaskView } from "@/api/types";
import { CHIP_META, investigationChipState, taskChipState, type ChipState } from "@/lib/task-state";

const CHIP_STATES = Object.keys(CHIP_META) as ChipState[];

function task(status: OrchestratorTaskState): TaskView {
  return {
    id: "tsk_1",
    agent_id: "sigint-agent",
    task_type: "collect",
    attempt: 1,
    status,
    created_at: "2026-11-26T10:00:00Z",
    updated_at: "2026-11-26T10:00:00Z",
    deadline: "2026-11-26T10:00:00Z",
  };
}

describe("task chip state mapping", () => {
  it.each([...OrchestratorTaskStateValues])("maps task state %s to a known chip state", (s) => {
    expect(CHIP_STATES).toContain(taskChipState(task(s)));
  });

  it.each([...InvestigationStatusValues])("maps investigation status %s to a known chip state", (s: InvestigationStatus) => {
    expect(CHIP_STATES).toContain(investigationChipState(s));
  });

  it("treats pending and dispatched tasks as not yet running vs running", () => {
    expect(taskChipState(task("PENDING"))).toBe("WAITING");
    expect(taskChipState(task("RUNNING"))).toBe("RUNNING");
    expect(taskChipState(task("TIMED_OUT"))).toBe("TIMED_OUT");
  });

  it("maps CREATED investigations to WAITING and ANALYZING to RUNNING", () => {
    expect(investigationChipState("CREATED")).toBe("WAITING");
    expect(investigationChipState("ANALYZING")).toBe("RUNNING");
    expect(investigationChipState("PARTIAL")).toBe("PARTIAL");
  });
});

describe("CHIP_META", () => {
  it("covers exactly the seven states", () => {
    expect([...CHIP_STATES].sort()).toEqual(
      ["CANCELLED", "COMPLETED", "FAILED", "PARTIAL", "RUNNING", "TIMED_OUT", "WAITING"].sort(),
    );
  });

  it("gives every state a distinct label and a distinct icon", () => {
    const labels = CHIP_STATES.map((s) => CHIP_META[s].label);
    const icons = CHIP_STATES.map((s) => CHIP_META[s].icon);
    expect(new Set(labels).size).toBe(7);
    expect(new Set(icons).size).toBe(7);
  });

  it("gives every state its own colour tone (FR-521)", () => {
    const tones = CHIP_STATES.map((s) => CHIP_META[s].tone);
    expect(new Set(tones).size).toBe(7);
  });
});
