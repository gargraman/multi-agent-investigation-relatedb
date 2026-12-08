import { describe, expect, it } from "vitest";

import { LABEL_CLASS } from "@/lib/graph-elements";
import { buildStyle, GRAPH_LABELS, NODE_SHAPES, readPalette } from "@/lib/graph-style";

describe("graph style", () => {
  it("gives every node label its own shape, so kind never rests on colour alone", () => {
    const shapes = GRAPH_LABELS.map((l) => NODE_SHAPES[l].shape);
    expect(new Set(shapes).size).toBe(GRAPH_LABELS.length);
  });

  it("covers the same labels as the element classes", () => {
    expect([...GRAPH_LABELS].sort()).toEqual(Object.keys(LABEL_CLASS).sort());
  });

  it("falls back to usable colours where CSS variables cannot be resolved", () => {
    const p = readPalette();
    for (const v of Object.values(p)) expect(v).toMatch(/^(#|rgb)/);
  });

  it("styles the path highlight with a width change, not only a colour", () => {
    const sheet = buildStyle(readPalette()) as { selector: string; style: Record<string, unknown> }[];
    const nodeHl = sheet.find((s) => s.selector === "node.highlight");
    const edgeHl = sheet.find((s) => s.selector === "edge.highlight");
    expect(nodeHl?.style["border-width"]).toBeGreaterThan(2);
    expect(edgeHl?.style.width).toBeGreaterThan(2);
  });
});
