import { Prohibit, SpinnerGap } from "@phosphor-icons/react";
import { useId, useRef, useState } from "react";

import { api, type ApiError } from "@/api/client";
import type { RetractionImpact } from "@/api/types";
import { ProblemAlert } from "@/components/problem-alert";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { asApiError } from "@/lib/api-error";

/**
 * Retract one piece of evidence behind an explicit confirm (I2). The confirm button is a plain button,
 * not Radix's Action, because Action closes the dialog on click; here the dialog stays open on a
 * problem so the operator sees it, and only a success closes it and calls `onDone`.
 */
export function RetractDialog({
  investigationId,
  evidenceId,
  onDone,
  disabled = false,
}: {
  investigationId: string;
  evidenceId: string;
  onDone: (impact: RetractionImpact) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  // A ref, not state: two clicks in the same tick both see the same render, so state alone cannot guard them.
  const inFlight = useRef(false);
  const reasonId = useId();

  const confirm = async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      const impact = await api.retract(investigationId, evidenceId, reason.trim() || undefined);
      setOpen(false);
      onDone(impact);
    } catch (err) {
      setError(asApiError(err));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  };

  const onOpenChange = (next: boolean) => {
    if (busy) return; // no dismissing a request in flight
    if (next) {
      setReason("");
      setError(null);
    }
    setOpen(next);
  };

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled} aria-label={`Retract ${evidenceId}`} data-testid="retract-evidence">
          <Prohibit aria-hidden /> Retract
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogTitle>Retract evidence?</AlertDialogTitle>
        <p className="font-mono text-[13px] [overflow-wrap:anywhere]">{evidenceId}</p>
        <AlertDialogDescription>This marks the evidence unreliable for this investigation and cannot be undone.</AlertDialogDescription>
        <div className="grid gap-2">
          <Label htmlFor={reasonId}>Reason (optional)</Label>
          <Textarea id={reasonId} value={reason} maxLength={500} disabled={busy} onChange={(e) => setReason(e.target.value)} />
        </div>
        {error && <ProblemAlert error={error} />}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
          <Button onClick={() => void confirm()} disabled={busy} aria-busy={busy}>
            {busy ? <SpinnerGap aria-hidden className="animate-spin motion-reduce:animate-none" /> : <Prohibit aria-hidden />}
            Retract evidence
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
