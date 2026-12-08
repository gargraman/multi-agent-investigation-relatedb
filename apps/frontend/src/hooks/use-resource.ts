import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError } from "@/api/client";

export type Resource<T> =
  | { state: "loading"; data: T | null; error: null }
  | { state: "ready"; data: T; error: null }
  | { state: "error"; data: T | null; error: ApiError };

function sameDeps(a: readonly unknown[], b: readonly unknown[]): boolean {
  return a.length === b.length && a.every((v, i) => Object.is(v, b[i]));
}

/**
 * Tiny fetch-on-mount hook with abort, optional polling and manual reload.
 *
 * A refetch keeps the previous data on screen, so `state` alone cannot say whether `data` answers
 * the current request. `fresh` does: it is true only once the read started for the current deps
 * (or the latest `reload()`) has resolved, and it turns false in the very render the deps change.
 */
export function useResource<T>(
  load: (signal: AbortSignal) => Promise<T>,
  deps: readonly unknown[],
  opts: { pollMs?: number } = {},
): Resource<T> & { reload: () => void; fresh: boolean } {
  const [res, setRes] = useState<Resource<T> & { gen: number }>({ state: "loading", data: null, error: null, gen: -1 });
  const [tick, setTick] = useState(0);
  // Request generation, bumped during render whenever the inputs of the read change.
  const key = [...deps, tick, opts.pollMs];
  const [gen, setGen] = useState<{ key: readonly unknown[]; n: number }>({ key, n: 0 });
  let current = gen.n;
  if (!sameDeps(gen.key, key)) {
    current = gen.n + 1;
    setGen({ key, n: current });
  }
  const loadRef = useRef(load);
  useEffect(() => {
    loadRef.current = load;
  });

  useEffect(() => {
    const ctrl = new AbortController();
    loadRef
      .current(ctrl.signal)
      .then((data) => setRes({ state: "ready", data, error: null, gen: current }))
      .catch((err: unknown) => {
        if (ctrl.signal.aborted) return;
        const error =
          err instanceof ApiError
            ? err
            : new ApiError({ type: "about:blank", title: "Unexpected error", status: 0, detail: String(err) });
        // A failed read never makes the held data fresh.
        setRes((prev) => ({ state: "error", data: prev.data, error, gen: prev.gen }));
      });
    let timer: number | undefined;
    if (opts.pollMs) timer = window.setTimeout(() => setTick((t) => t + 1), opts.pollMs);
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
    // `current` changes exactly when deps, tick or pollMs change.
  }, [current, opts.pollMs]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const { gen: resGen, ...rest } = res;
  return { ...(rest as Resource<T>), reload, fresh: rest.state === "ready" && resGen === current };
}
