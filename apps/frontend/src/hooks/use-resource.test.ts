// @vitest-environment jsdom
import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useResource } from "@/hooks/use-resource";

describe("useResource freshness", () => {
  it("is not fresh until the read for the current deps resolves, and goes stale in the same render the deps change", async () => {
    let resolve: (v: number) => void = () => {};
    const load = () => new Promise<number>((r) => (resolve = r));
    const seen: { dep: number; fresh: boolean; data: number | null }[] = [];
    const { result, rerender } = renderHook(
      ({ dep }: { dep: number }) => {
        const r = useResource(load, [dep]);
        seen.push({ dep, fresh: r.fresh, data: r.data });
        return r;
      },
      { initialProps: { dep: 1 } },
    );
    expect(result.current.fresh).toBe(false);
    await act(async () => resolve(10));
    await waitFor(() => expect(result.current.fresh).toBe(true));

    seen.length = 0;
    rerender({ dep: 2 });
    // No committed render with the new deps ever reports the old data as fresh.
    expect(seen.filter((s) => s.dep === 2 && s.fresh)).toEqual([]);
    expect(result.current.data).toBe(10);
    await act(async () => resolve(20));
    await waitFor(() => expect(result.current.fresh).toBe(true));
    expect(result.current.data).toBe(20);
  });

  it("goes stale on reload()", async () => {
    let resolve: (v: number) => void = () => {};
    const { result } = renderHook(() => useResource(() => new Promise<number>((r) => (resolve = r)), []));
    await act(async () => resolve(1));
    await waitFor(() => expect(result.current.fresh).toBe(true));
    act(() => result.current.reload());
    expect(result.current.fresh).toBe(false);
  });
});
