import {
  CheckCircle,
  Hourglass,
  MinusCircle,
  Prohibit,
  Spinner,
  WarningCircle,
  XCircle,
  type Icon,
} from "@phosphor-icons/react";

import type { InvestigationStatus, TaskView } from "@/api/types";

/**
 * The seven chip states of FR-521. PARTIAL exists only at investigation level, but it lives in
 * the same vocabulary so one component renders both.
 */
export type ChipState = "WAITING" | "RUNNING" | "COMPLETED" | "PARTIAL" | "FAILED" | "TIMED_OUT" | "CANCELLED";

/** Colour tones match the Badge variants. Colour is never the only signal: every state also has its own icon and label. */
export type ChipTone = "neutral" | "info" | "ok" | "warn" | "fail";

export const CHIP_META: Record<ChipState, { label: string; icon: Icon; tone: ChipTone }> = {
  WAITING: { label: "WAITING", icon: Hourglass, tone: "neutral" },
  RUNNING: { label: "RUNNING", icon: Spinner, tone: "info" },
  COMPLETED: { label: "COMPLETED", icon: CheckCircle, tone: "ok" },
  PARTIAL: { label: "PARTIAL", icon: MinusCircle, tone: "warn" },
  FAILED: { label: "FAILED", icon: XCircle, tone: "fail" },
  TIMED_OUT: { label: "TIMED OUT", icon: WarningCircle, tone: "warn" },
  CANCELLED: { label: "CANCELLED", icon: Prohibit, tone: "neutral" },
};

/** Task state to chip. DISPATCHED means the work has left the queue, so it reads as RUNNING. */
export function taskChipState(task: TaskView): ChipState {
  switch (task.status) {
    case "PENDING":
      return "WAITING";
    case "DISPATCHED":
    case "RUNNING":
      return "RUNNING";
    case "COMPLETED":
      return "COMPLETED";
    case "FAILED":
      return "FAILED";
    case "TIMED_OUT":
      return "TIMED_OUT";
    case "CANCELLED":
      return "CANCELLED";
  }
}

export function investigationChipState(status: InvestigationStatus): ChipState {
  switch (status) {
    case "CREATED":
      return "WAITING";
    case "RUNNING":
    case "ANALYZING":
      return "RUNNING";
    case "COMPLETED":
      return "COMPLETED";
    case "PARTIAL":
      return "PARTIAL";
    case "FAILED":
      return "FAILED";
    case "CANCELLED":
      return "CANCELLED";
  }
}
