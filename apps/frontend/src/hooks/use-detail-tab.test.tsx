// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, describe, expect, it } from "vitest";

import { useDetailTab } from "@/hooks/use-detail-tab";

afterEach(cleanup);

function setup(initial: string) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[initial]}>{children}</MemoryRouter>
  );
  return renderHook(() => ({ tab: useDetailTab(), loc: useLocation() }), { wrapper });
}

describe("useDetailTab", () => {
  it("defaults to findings", () => {
    const { result } = setup("/investigations/inv_1");
    expect(result.current.tab.tab).toBe("findings");
    expect(result.current.tab.evidenceId).toBeNull();
    expect(result.current.tab.entityId).toBeNull();
  });

  it("falls back to findings for an unknown tab", () => {
    const { result } = setup("/investigations/inv_1?tab=foo");
    expect(result.current.tab.tab).toBe("findings");
  });

  it("open(evidence, {evidenceId}) writes ?tab=evidence&evidence=...", () => {
    const { result } = setup("/investigations/inv_1");
    act(() => result.current.tab.open("evidence", { evidenceId: "ev-sig-RLY" }));
    expect(new URLSearchParams(result.current.loc.search).toString()).toBe("tab=evidence&evidence=ev-sig-RLY");
    expect(result.current.tab.tab).toBe("evidence");
    expect(result.current.tab.evidenceId).toBe("ev-sig-RLY");
  });

  it("open(contradictions, {entityId}) writes entity and drops a stale evidence id", () => {
    const { result } = setup("/investigations/inv_1?tab=evidence&evidence=ev-1");
    act(() => result.current.tab.open("contradictions", { entityId: "ent-1" }));
    expect(new URLSearchParams(result.current.loc.search).toString()).toBe("tab=contradictions&entity=ent-1");
    expect(result.current.tab.evidenceId).toBeNull();
  });
});
