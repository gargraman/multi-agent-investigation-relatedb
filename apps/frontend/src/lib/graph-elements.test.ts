import { describe, expect, it } from "vitest";

import type { Graph, GraphNode, HiddenLink } from "@/api/types";
import { toElements } from "@/lib/graph-elements";

const INV = "inv_abc123";

function node(id: string, label: GraphNode["label"], props: GraphNode["props"] = {}): GraphNode {
  return { id, label, props };
}

function link(over: Partial<HiddenLink> = {}): HiddenLink {
  return {
    disputed: false,
    entity_a: "ALPHA",
    entity_b: "BRAVO",
    via: "CHARLIE",
    geoint_findings: ["fnd_geo_1"],
    sigint_findings: ["fnd_sig_1"],
    windows: [],
    ...over,
  };
}

const GRAPH: Graph = {
  nodes: [
    node(INV, "Investigation", { status: "COMPLETED", scenario_id: "baseline" }),
    node(`${INV}:ALPHA`, "Entity", { manifest_id: "ALPHA", type: "PERSON", status: "ACTIVE" }),
    node(`${INV}:BRAVO`, "Entity", { manifest_id: "BRAVO", type: "PERSON", status: "ACTIVE" }),
    node(`${INV}:CHARLIE`, "Entity", { manifest_id: "CHARLIE", type: "PERSON", status: "ACTIVE" }),
    node(`${INV}:ev-sig-001`, "Evidence", { manifest_id: "ev-sig-001", classification: "DEMO-LOW", status: "ACTIVE" }),
    node("fnd_sig_1", "Finding", { kind: "OBSERVATION", status: "ACTIVE", statement: "x", confidence_band: "HIGH", classification: "DEMO-LOW", source_agent_id: "sigint-agent" }),
    node("fnd_geo_1", "Finding", { kind: "OBSERVATION", status: "DISPUTED", statement: "y", confidence_band: "MODERATE", classification: "DEMO-MID", source_agent_id: "geoint-agent" }),
    node("fnd_hi", "Finding", { kind: "OBSERVATION", status: "ACTIVE", statement: "z", confidence_band: "HIGH", classification: "DEMO-HIGH", source_agent_id: "sigint-agent" }),
  ],
  edges: [
    { source: INV, target: `${INV}:ALPHA`, type: "HAS_ENTITY" },
    { source: INV, target: `${INV}:BRAVO`, type: "HAS_ENTITY" },
    { source: INV, target: `${INV}:CHARLIE`, type: "HAS_ENTITY" },
    { source: "fnd_sig_1", target: `${INV}:ALPHA`, type: "ABOUT" },
    { source: "fnd_sig_1", target: `${INV}:CHARLIE`, type: "ABOUT" },
    { source: "fnd_geo_1", target: `${INV}:CHARLIE`, type: "ABOUT" },
    { source: "fnd_geo_1", target: `${INV}:BRAVO`, type: "ABOUT" },
    { source: "fnd_hi", target: `${INV}:ev-sig-001`, type: "SUPPORTED_BY" },
  ],
};

function byId(els: ReturnType<typeof toElements>, id: string) {
  const el = els.find((e) => e.data.id === id);
  if (!el) throw new Error(`no element ${id}`);
  return el;
}
const classesOf = (el: { classes?: unknown }) => String(el.classes ?? "").split(/\s+/).filter(Boolean);

describe("toElements", () => {
  it("is order-independent: shuffled input gives identical output", () => {
    const base = toElements(GRAPH, [link()], INV);
    const shuffled: Graph = { nodes: [...GRAPH.nodes].reverse(), edges: [...GRAPH.edges].reverse() };
    const rotated: Graph = { nodes: [...GRAPH.nodes.slice(3), ...GRAPH.nodes.slice(0, 3)], edges: [...GRAPH.edges.slice(2), ...GRAPH.edges.slice(0, 2)] };
    expect(toElements(shuffled, [link()], INV)).toEqual(base);
    expect(toElements(rotated, [link()], INV)).toEqual(base);
  });

  it("returns nodes then edges, each sorted by id", () => {
    const els = toElements(GRAPH, [], INV);
    const nodes = els.filter((e) => e.data.source === undefined);
    const edges = els.filter((e) => e.data.source !== undefined);
    expect(els).toEqual([...nodes, ...edges]);
    const ids = (xs: typeof els) => xs.map((e) => String(e.data.id));
    expect(ids(nodes)).toEqual([...ids(nodes)].sort());
    expect(ids(edges)).toEqual([...ids(edges)].sort());
  });

  it("strips the investigation prefix into data.manifestId and leaves other ids alone", () => {
    const els = toElements(GRAPH, [], INV);
    expect(byId(els, `${INV}:ALPHA`).data.manifestId).toBe("ALPHA");
    expect(byId(els, `${INV}:ev-sig-001`).data.manifestId).toBe("ev-sig-001");
    expect(byId(els, "fnd_sig_1").data.manifestId).toBe("fnd_sig_1");
    expect(byId(els, INV).data.manifestId).toBe(INV);
  });

  it("takes classes from the node label", () => {
    const els = toElements(GRAPH, [], INV);
    expect(classesOf(byId(els, `${INV}:ALPHA`))).toContain("entity");
    expect(classesOf(byId(els, "fnd_sig_1"))).toContain("finding");
    expect(classesOf(byId(els, INV))).toContain("investigation");
    expect(byId(els, "fnd_sig_1").data.kind).toBe("Finding");
  });

  it("marks the I4 path nodes and their supporting findings as highlight", () => {
    const els = toElements(GRAPH, [link()], INV);
    for (const id of [`${INV}:ALPHA`, `${INV}:CHARLIE`, `${INV}:BRAVO`, "fnd_sig_1", "fnd_geo_1"]) {
      expect(classesOf(byId(els, id)), id).toContain("highlight");
    }
    for (const id of [INV, `${INV}:ev-sig-001`, "fnd_hi"]) {
      expect(classesOf(byId(els, id)), id).not.toContain("highlight");
    }
  });

  it("highlights only edges whose two ends are both on the path", () => {
    const els = toElements(GRAPH, [link()], INV);
    const hl = els.filter((e) => e.data.source !== undefined && classesOf(e).includes("highlight")).map((e) => e.data.id);
    expect(hl).toHaveLength(4); // the four ABOUT edges between path findings and path entities
    expect(hl.every((id) => String(id).includes("|ABOUT|"))).toBe(true);
    // HAS_ENTITY edges hang off the (unhighlighted) investigation node
    expect(classesOf(byId(els, `${INV}|HAS_ENTITY|${INV}:ALPHA`))).not.toContain("highlight");
  });

  it("highlights nothing when there is no link (a retraction removed the path)", () => {
    const els = toElements(GRAPH, [], INV);
    expect(els.some((e) => classesOf(e).includes("highlight"))).toBe(false);
  });

  it("carries data.classification on findings, including DEMO-HIGH", () => {
    const els = toElements(GRAPH, [], INV);
    expect(byId(els, "fnd_hi").data.classification).toBe("DEMO-HIGH");
    expect(byId(els, "fnd_geo_1").data.classification).toBe("DEMO-MID");
    expect(byId(els, `${INV}:ALPHA`).data.classification).toBeUndefined();
  });

  it("drops an edge whose endpoint is not in the node set (Cytoscape would throw)", () => {
    const g: Graph = { nodes: GRAPH.nodes, edges: [...GRAPH.edges, { source: "fnd_hi", target: "gone", type: "ABOUT" }] };
    const els = toElements(g, [], INV);
    expect(els.some((e) => e.data.target === "gone")).toBe(false);
    expect(els).toHaveLength(GRAPH.nodes.length + GRAPH.edges.length);
  });

  it("keeps model text in props verbatim and never in the display label", () => {
    const evil = '<img src=x onerror=alert(1)> **bold**';
    const g: Graph = { nodes: [node("fnd_x", "Finding", { statement: evil, classification: "DEMO-LOW", status: "ACTIVE" })], edges: [] };
    const [el] = toElements(g, [], INV);
    expect((el!.data.props as Record<string, unknown>).statement).toBe(evil);
    expect(String(el!.data.label)).not.toContain("<img");
  });

  it("gives the display label a classification line for classified nodes", () => {
    const els = toElements(GRAPH, [], INV);
    expect(String(byId(els, "fnd_hi").data.label)).toContain("DEMO-HIGH");
    expect(String(byId(els, "fnd_geo_1").data.label)).toContain("DISPUTED");
  });
});
