import type { ElementDefinition } from "cytoscape";

import type { Graph, GraphNode, GraphNodeLabel, HiddenLink } from "@/api/types";

/** Cytoscape class per node label. Shape (not only colour) tells the kinds apart; see graph-tab styles. */
export const LABEL_CLASS: Record<GraphNodeLabel, string> = {
  Investigation: "investigation",
  Entity: "entity",
  Evidence: "evidence",
  Finding: "finding",
  Assertion: "assertion",
  Assessment: "assessment",
  Decision: "decision",
};

const MAX_ID_CHARS = 22;

/** Plain code-unit order: locale-independent, so the same data sorts the same on every machine. */
function byId(a: ElementDefinition, b: ElementDefinition): number {
  const x = String(a.data.id);
  const y = String(b.data.id);
  return x < y ? -1 : x > y ? 1 : 0;
}

function clip(s: string): string {
  return s.length > MAX_ID_CHARS ? `${s.slice(0, MAX_ID_CHARS - 1)}...` : s;
}

function str(v: unknown): string | undefined {
  return typeof v === "string" && v !== "" ? v : undefined;
}

/**
 * Canvas label: the short id, then a classification line and, when it is not ACTIVE, a status line.
 * Built from ids and enum-like props only. Free model text (statements, summaries) stays in `props`.
 */
function displayLabel(n: GraphNode, manifestId: string): string {
  const head = n.label === "Assertion" ? (str(n.props.type) ?? manifestId) : manifestId;
  const lines = [clip(head)];
  const classification = str(n.props.classification);
  if (classification) lines.push(classification);
  const status = str(n.props.status);
  if (status && status !== "ACTIVE") lines.push(status);
  return lines.join("\n");
}

/**
 * The nodes of the I4 hidden-link path: its three entities (matched on the prefixed uid) and the
 * supporting finding ids (matched as-is, findings are not prefixed).
 */
function pathNodeIds(nodes: GraphNode[], links: HiddenLink[], investigationId: string): Set<string> {
  const wanted = new Set<string>();
  for (const l of links) {
    for (const entity of [l.entity_a, l.via, l.entity_b]) wanted.add(`${investigationId}:${entity}`);
    for (const f of [...l.sigint_findings, ...l.geoint_findings]) wanted.add(f);
  }
  return new Set(nodes.filter((n) => wanted.has(n.id)).map((n) => n.id));
}

/**
 * Graph payload -> Cytoscape elements. Pure and deterministic: nodes then edges, each sorted by id, so the
 * same data gives the same elements in the same order whatever order the server sent them (NFR-504).
 * An edge with a missing endpoint is dropped (Cytoscape throws on it). `highlight` marks the I4 path.
 */
export function toElements(graph: Graph, links: HiddenLink[], investigationId: string): ElementDefinition[] {
  const prefix = `${investigationId}:`;
  const onPath = pathNodeIds(graph.nodes, links, investigationId);

  const nodes: ElementDefinition[] = graph.nodes.map((n) => {
    const manifestId = n.id.startsWith(prefix) ? n.id.slice(prefix.length) : n.id;
    const classification = str(n.props.classification);
    const status = str(n.props.status);
    const classes = [LABEL_CLASS[n.label], onPath.has(n.id) ? "highlight" : ""].filter(Boolean).join(" ");
    return {
      group: "nodes",
      data: {
        id: n.id,
        manifestId,
        kind: n.label,
        label: displayLabel(n, manifestId),
        props: n.props,
        ...(classification ? { classification } : {}),
        ...(status ? { status } : {}),
      },
      classes,
    };
  });
  nodes.sort(byId);

  const ids = new Set(graph.nodes.map((n) => n.id));
  const seen = new Set<string>();
  const edges: ElementDefinition[] = [];
  for (const e of graph.edges) {
    if (!ids.has(e.source) || !ids.has(e.target)) continue;
    const id = `${e.source}|${e.type}|${e.target}`;
    if (seen.has(id)) continue;
    seen.add(id);
    const hl = onPath.has(e.source) && onPath.has(e.target);
    edges.push({
      group: "edges",
      data: { id, source: e.source, target: e.target, type: e.type },
      classes: hl ? "highlight" : "",
    });
  }
  edges.sort(byId);
  return [...nodes, ...edges];
}
