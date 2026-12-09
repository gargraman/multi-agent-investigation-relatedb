import { CheckCircle, Question, WarningCircle, XCircle, type Icon } from "@phosphor-icons/react";

export interface HealthLevelView {
  icon: Icon;
  cls: string;
  label: string;
}

/** Overall and per-component status. Every level pairs an icon and a label with its hue. */
export const HEALTH_LEVEL: Record<string, HealthLevelView> = {
  OK: { icon: CheckCircle, cls: "text-ok", label: "OK" },
  DEGRADED: { icon: WarningCircle, cls: "text-warn", label: "Degraded" },
  DOWN: { icon: XCircle, cls: "text-fail", label: "Down" },
  UNREACHABLE: { icon: XCircle, cls: "text-fail", label: "Unavailable" },
  CHECKING: { icon: WarningCircle, cls: "text-muted-foreground", label: "Checking" },
};

const UNKNOWN: HealthLevelView = { icon: Question, cls: "text-muted-foreground", label: "Unknown" };

/** A component may report a status outside the known set; show it as Unknown rather than crash. */
export function healthLevel(status: string): HealthLevelView {
  return HEALTH_LEVEL[status.toUpperCase()] ?? UNKNOWN;
}
