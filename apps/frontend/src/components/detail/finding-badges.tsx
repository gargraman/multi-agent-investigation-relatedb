import {
  CellSignalHigh,
  CellSignalLow,
  CellSignalMedium,
  CheckCircle,
  ClockCounterClockwise,
  Lock,
  LockSimple,
  LockSimpleOpen,
  MagnifyingGlass,
  Prohibit,
  WarningDiamond,
  type Icon,
} from "@phosphor-icons/react";

import type { Assessment, ContextEvidenceRef, ContextFinding } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

type Tone = React.ComponentProps<typeof Badge>["tone"];
type Status = ContextFinding["status"] | Assessment["status"];

/** Every state pairs its own icon with its own label, so colour is never the only signal. */
const STATUS: Record<Status, { tone: Tone; icon: Icon }> = {
  ACTIVE: { tone: "ok", icon: CheckCircle },
  DISPUTED: { tone: "fail", icon: WarningDiamond },
  NEEDS_REVIEW: { tone: "warn", icon: MagnifyingGlass },
  SUPERSEDED: { tone: "neutral", icon: ClockCounterClockwise },
};

/** Finding and assessment lifecycle status. `data-status` is the stable hook for tests. */
export function FindingStatusBadge({ status, className, ...rest }: { status: Status } & React.ComponentProps<"span">) {
  const m = STATUS[status];
  const I = m.icon;
  return (
    <Badge tone={m.tone} data-status={status} className={className} {...rest}>
      <I weight="bold" aria-hidden />
      {status}
    </Badge>
  );
}

const BAND: Record<ContextFinding["confidence_band"], Icon> = {
  LOW: CellSignalLow,
  MODERATE: CellSignalMedium,
  HIGH: CellSignalHigh,
};

export function ConfidenceBandBadge({ band, className, ...rest }: { band: ContextFinding["confidence_band"] } & React.ComponentProps<"span">) {
  const I = BAND[band];
  return (
    <Badge tone="neutral" title="Confidence band" data-band={band} className={className} {...rest}>
      <I weight="bold" aria-hidden />
      {band}
    </Badge>
  );
}

const CLASSIFICATION: Record<ContextFinding["classification"], { icon: Icon; className?: string; tone: Tone }> = {
  "DEMO-LOW": { icon: LockSimpleOpen, tone: "neutral" },
  "DEMO-MID": { icon: LockSimple, tone: "info" },
  // Inverted fill: the highest level reads as heaviest without borrowing a status hue.
  "DEMO-HIGH": { icon: Lock, tone: "neutral", className: "border-primary bg-primary text-primary-foreground" },
};

export function ClassificationBadge({
  classification,
  className,
  ...rest
}: { classification: ContextFinding["classification"] } & React.ComponentProps<"span">) {
  const m = CLASSIFICATION[classification];
  const I = m.icon;
  return (
    <Badge tone={m.tone} title="Classification" data-classification={classification} className={cn(m.className, className)} {...rest}>
      <I weight="bold" aria-hidden />
      {classification}
    </Badge>
  );
}

export function EvidenceStatusBadge({ status, className, ...rest }: { status: ContextEvidenceRef["status"] } & React.ComponentProps<"span">) {
  const retracted = status === "RETRACTED";
  const I = retracted ? Prohibit : CheckCircle;
  return (
    <Badge tone={retracted ? "fail" : "ok"} data-status={status} className={className} {...rest}>
      <I weight="bold" aria-hidden />
      {status}
    </Badge>
  );
}
