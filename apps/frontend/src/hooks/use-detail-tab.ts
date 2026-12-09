import { useCallback } from "react";
import { useSearchParams } from "react-router";

export const DETAIL_TABS = ["findings", "assessment", "contradictions", "evidence", "graph"] as const;
export type DetailTab = (typeof DETAIL_TABS)[number];

function isDetailTab(v: string | null): v is DetailTab {
  return v !== null && (DETAIL_TABS as readonly string[]).includes(v);
}

/**
 * Detail-page tab state kept in the URL (`?tab=&evidence=&entity=`) so "Show me" links and
 * Playwright drive the same mechanism. An unknown or missing tab means `findings`.
 */
export function useDetailTab(): {
  tab: DetailTab;
  evidenceId: string | null;
  entityId: string | null;
  open: (tab: DetailTab, opts?: { evidenceId?: string; entityId?: string }) => void;
} {
  const [params, setParams] = useSearchParams();
  const raw = params.get("tab");
  const tab = isDetailTab(raw) ? raw : "findings";

  const open = useCallback(
    (next: DetailTab, opts?: { evidenceId?: string; entityId?: string }) => {
      setParams((prev) => {
        const p = new URLSearchParams(prev);
        p.set("tab", next);
        // Selection params belong to one open call: never carry a stale one over.
        p.delete("evidence");
        p.delete("entity");
        if (opts?.evidenceId) p.set("evidence", opts.evidenceId);
        if (opts?.entityId) p.set("entity", opts.entityId);
        return p;
      });
    },
    [setParams],
  );

  return { tab, evidenceId: params.get("evidence"), entityId: params.get("entity"), open };
}
