import type { StylesheetJson } from "cytoscape";

import type { GraphNodeLabel } from "@/api/types";

/**
 * One shape per node label, so a node's kind never rests on colour alone (NFR-502).
 * `clip` is the matching CSS polygon for the legend swatch (empty = plain box or circle via `round`).
 */
export const NODE_SHAPES: Record<GraphNodeLabel, { shape: string; clip?: string; round?: "full" | "soft" }> = {
  Investigation: { shape: "hexagon", clip: "polygon(25% 5%, 75% 5%, 100% 50%, 75% 95%, 25% 95%, 0 50%)" },
  Entity: { shape: "ellipse", round: "full" },
  Evidence: { shape: "round-rectangle", round: "soft" },
  Finding: { shape: "diamond", clip: "polygon(50% 0, 100% 50%, 50% 100%, 0 50%)" },
  Assertion: { shape: "triangle", clip: "polygon(50% 5%, 100% 95%, 0 95%)" },
  Assessment: {
    shape: "star",
    clip: "polygon(50% 0, 61% 35%, 98% 35%, 68% 57%, 79% 91%, 50% 70%, 21% 91%, 32% 57%, 2% 35%, 39% 35%)",
  },
  Decision: { shape: "octagon", clip: "polygon(30% 0, 70% 0, 100% 30%, 100% 70%, 70% 100%, 30% 100%, 0 70%, 0 30%)" },
};

export const GRAPH_LABELS = Object.keys(NODE_SHAPES) as GraphNodeLabel[];

/** Statuses that make a node read as "not in good standing": drawn with a dashed outline and named in its label. */
export const DASHED_STATUSES = ["DISPUTED", "NEEDS_REVIEW", "RETRACTED", "SUPERSEDED"] as const;

export type Palette = {
  foreground: string;
  muted: string;
  mutedForeground: string;
  border: string;
  edge: string;
  background: string;
  accent: string;
  accentSoft: string;
  primary: string;
  fail: string;
  ring: string;
};

/** Neutral stand-ins used when the CSS variables cannot be resolved (jsdom, no canvas). */
const FALLBACK: Palette = {
  foreground: "#27272a",
  muted: "#f4f4f5",
  mutedForeground: "#52525b",
  border: "#d4d4d8",
  edge: "#a1a1aa",
  background: "#fafafa",
  accent: "#d97706",
  accentSoft: "#fef3c7",
  primary: "#27272a",
  fail: "#dc2626",
  ring: "#d97706",
};

const VARS: Record<keyof Palette, string> = {
  foreground: "--foreground",
  muted: "--muted",
  mutedForeground: "--muted-foreground",
  border: "--border",
  edge: "--input",
  background: "--background",
  accent: "--accent",
  accentSoft: "--accent-soft",
  primary: "--primary",
  fail: "--fail",
  ring: "--ring",
};

let scratch: CanvasRenderingContext2D | null | undefined;

/**
 * The tokens in index.css are oklch(), which Cytoscape's canvas colour parser does not read. A 1px canvas
 * converts any CSS colour to sRGB for us. Returns undefined when there is no canvas to ask.
 */
function toRgb(css: string): string | undefined {
  if (scratch === undefined) {
    try {
      const c = document.createElement("canvas");
      c.width = c.height = 1;
      scratch = c.getContext("2d", { willReadFrequently: true });
    } catch {
      scratch = null;
    }
  }
  if (!scratch) return undefined;
  scratch.clearRect(0, 0, 1, 1);
  scratch.fillStyle = "#000"; // an unparseable value would otherwise keep the previous colour
  scratch.fillStyle = css;
  scratch.fillRect(0, 0, 1, 1);
  const d = scratch.getImageData(0, 0, 1, 1).data;
  return `rgb(${d[0]}, ${d[1]}, ${d[2]})`;
}

/** The live theme's tokens as colours Cytoscape understands. Call again after a light/dark switch. */
export function readPalette(): Palette {
  const styles = typeof document === "undefined" ? null : getComputedStyle(document.documentElement);
  const out = { ...FALLBACK };
  if (!styles) return out;
  for (const key of Object.keys(VARS) as (keyof Palette)[]) {
    const raw = styles.getPropertyValue(VARS[key]).trim();
    const rgb = raw ? toRgb(raw) : undefined;
    if (rgb) out[key] = rgb;
  }
  return out;
}

const FONT = '"Geist Variable", ui-sans-serif, system-ui, sans-serif';

/**
 * Cytoscape stylesheet. Emphasis never rests on colour alone:
 * kind = shape, DEMO-HIGH = heavy outline, not-ACTIVE = dashed outline, I4 path = thick outline and wide edges.
 */
export function buildStyle(p: Palette): StylesheetJson {
  const perKind = GRAPH_LABELS.map((label) => ({
    selector: `node.${label.toLowerCase()}`,
    style: { shape: NODE_SHAPES[label].shape },
  }));
  const dashed = DASHED_STATUSES.map((s) => `node[status = "${s}"]`).join(", ");
  return [
    {
      selector: "node",
      style: {
        width: 34,
        height: 34,
        "background-color": p.muted,
        "border-width": 1.5,
        "border-color": p.mutedForeground,
        label: "data(label)",
        color: p.foreground,
        "font-family": FONT,
        "font-size": 10,
        "text-wrap": "wrap",
        "text-max-width": "110px",
        "text-valign": "bottom",
        "text-margin-y": 5,
        "text-background-color": p.background,
        "text-background-opacity": 0.85,
        "text-background-padding": "2px",
        "min-zoomed-font-size": 7,
      },
    },
    ...perKind,
    { selector: "node.investigation", style: { width: 44, height: 44, "background-color": p.primary } },
    { selector: 'node[classification = "DEMO-HIGH"]', style: { "border-width": 4, "border-color": p.primary } },
    { selector: dashed, style: { "border-style": "dashed", "border-color": p.fail } },
    {
      selector: "edge",
      style: {
        width: 1,
        "line-color": p.edge,
        "target-arrow-color": p.edge,
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.7,
        "curve-style": "bezier",
      },
    },
    { selector: "node.highlight", style: { "border-width": 5, "border-color": p.accent, "background-color": p.accentSoft } },
    {
      selector: "edge.highlight",
      style: { width: 3.5, "line-color": p.accent, "target-arrow-color": p.accent, "z-index": 10 },
    },
    {
      selector: "node:selected",
      style: { "outline-width": 3, "outline-color": p.ring, "outline-offset": 3, "outline-opacity": 1 },
    },
  ] as StylesheetJson;
}
