import type { HiddenLink } from "@/api/types";

/** An I4 path A -> via -> B. The two ends are interchangeable (the evaluator matches either way round). */
export interface PathTriple {
  a: string;
  via: string;
  b: string;
}

/** A path that stood before a retraction and is gone after it (FR-527: one note per path). */
export interface RemovedPath extends PathTriple {
  evidenceId: string;
}

/** Stable key for a path, with A and B unordered. */
export function pathKey(p: PathTriple): string {
  const [x, y] = p.a <= p.b ? [p.a, p.b] : [p.b, p.a];
  return `${x}|${p.via}|${y}`;
}

export function linkTriple(l: HiddenLink): PathTriple {
  return { a: l.entity_a, via: l.via, b: l.entity_b };
}

export function linkKeys(links: readonly HiddenLink[]): Set<string> {
  return new Set(links.map((l) => pathKey(linkTriple(l))));
}
