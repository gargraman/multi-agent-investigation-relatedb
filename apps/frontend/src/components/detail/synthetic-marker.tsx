import { Flask } from "@phosphor-icons/react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

/** Per-record reminder that this is fictional data (the page banner covers the whole app). */
export function SyntheticMarker({ className, ...rest }: React.ComponentProps<"span">) {
  return (
    <Badge tone="neutral" className={cn("border-dashed text-muted-foreground", className)} {...rest}>
      <Flask weight="bold" aria-hidden />
      SYNTHETIC
    </Badge>
  );
}
