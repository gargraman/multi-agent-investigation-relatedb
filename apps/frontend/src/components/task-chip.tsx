import { Badge } from "@/components/ui/badge";
import { CHIP_META, type ChipState } from "@/lib/task-state";
import { cn } from "@/lib/utils";

/** Icon + text label + tone for one chip state. `data-state` is the stable hook for tests. */
export function TaskChip({ state, className, ...rest }: { state: ChipState } & React.ComponentProps<"span">) {
  const m = CHIP_META[state];
  const I = m.icon;
  return (
    <Badge
      tone={m.tone}
      data-state={state}
      className={cn(state === "WAITING" && "border-dashed text-muted-foreground", className)}
      {...rest}
    >
      <I weight="bold" aria-hidden className={cn(state === "RUNNING" && "motion-safe:animate-spin")} />
      {m.label}
    </Badge>
  );
}
