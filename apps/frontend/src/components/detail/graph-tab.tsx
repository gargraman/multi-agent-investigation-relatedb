import { ArrowClockwise, CornersOut, MagnifyingGlassMinus, MagnifyingGlassPlus, Graph as GraphIcon } from "@phosphor-icons/react";
import cytoscape, { type Core } from "cytoscape";
import { useEffect, useMemo, useRef, useState } from "react";

import { api } from "@/api/client";
import type { Graph, GraphNode, GraphNodeLabel, HiddenLink } from "@/api/types";
import { ProblemAlert } from "@/components/problem-alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useResource } from "@/hooks/use-resource";
import { toElements } from "@/lib/graph-elements";
import { buildStyle, GRAPH_LABELS, NODE_SHAPES, readPalette } from "@/lib/graph-style";
import { cn } from "@/lib/utils";

/**
 * Same data in, same layout out (NFR-504): `breadthfirst` is a pure function of the sorted elements and the
 * root, with no random seed, and nothing animates, so the graph sits still while you point at it.
 */
const LAYOUT = {
  name: "breadthfirst",
  roots: "node.investigation",
  directed: true,
  animate: false,
  fit: true,
  padding: 28,
  spacingFactor: 1.15,
} as const;

const ZOOM_STEP = 1.25;

/**
 * Knowledge Explorer (I6): a read-only Cytoscape view of one investigation's graph. Every string here, props
 * included, is data and renders as text. The canvas draws ids and enum-like props only; free text appears
 * in the side panel through React text nodes.
 */
export default function GraphTab({
  investigationId,
  links,
  refreshKey = 0,
}: {
  investigationId: string;
  /** I4 hidden links: their path is drawn highlighted. */
  links: HiddenLink[];
  /** Bump to re-read the graph, e.g. after a retraction or a stream event. */
  refreshKey?: number;
}) {
  const graph = useResource((s) => api.graph(investigationId, s), [investigationId, refreshKey]);
  const data = graph.data;
  const retry = (
    <Button size="sm" variant="outline" onClick={graph.reload}>
      <ArrowClockwise aria-hidden /> Retry
    </Button>
  );

  if (!data) {
    if (graph.state === "error") return <ProblemAlert error={graph.error} action={retry} />;
    return (
      <div className="grid gap-3" aria-busy="true" aria-label="Loading graph" data-testid="graph-loading">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-[26rem]" />
      </div>
    );
  }
  return (
    <div className="grid gap-4">
      {graph.state === "error" && <ProblemAlert error={graph.error} action={retry} />}
      {data.nodes.length === 0 ? (
        <div className="flex gap-3 rounded-md border border-dashed border-border px-4 py-5" data-testid="graph-empty">
          <GraphIcon aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
          <p className="text-sm text-muted-foreground">
            The graph is empty. Entities, evidence and findings appear here as agents commit them.
          </p>
        </div>
      ) : (
        <Explorer graph={data} links={links} investigationId={investigationId} />
      )}
    </div>
  );
}

function Explorer({ graph, links, investigationId }: { graph: Graph; links: HiddenLink[]; investigationId: string }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [themeTick, setThemeTick] = useState(0);

  const elements = useMemo(() => toElements(graph, links, investigationId), [graph, links, investigationId]);
  // Every stream event re-reads the graph (and links), so `elements` gets a new identity even when nothing
  // changed. The canvas is keyed on its content instead: identical data keeps the same Cytoscape instance,
  // so a presenter's pan and zoom survive (decision 7: the graph sits still while you point at it).
  // The elements are plain JSON data, so the signature is also what the canvas is built from.
  const signature = useMemo(() => JSON.stringify(elements), [elements]);
  const nodesById = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph]);
  const highlightIds = useMemo(
    () => new Set(elements.filter((e) => e.data.source === undefined && String(e.classes ?? "").includes("highlight")).map((e) => String(e.data.id))),
    [elements],
  );
  // A node that vanished (a retraction can remove one) simply stops being selected.
  const selected = selectedId ? (nodesById.get(selectedId) ?? null) : null;
  const selectedUid = selected?.id ?? null;

  // Build the canvas. It is torn down and rebuilt only when the elements' content changes, which keeps
  // the layout a pure function of the data.
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const cy = cytoscape({
      container,
      elements: JSON.parse(signature) as typeof elements,
      style: buildStyle(readPalette()),
      layout: { ...LAYOUT },
      // Read-only: nodes cannot be dragged, so positions never drift. Pan and zoom stay.
      autoungrabify: true,
      boxSelectionEnabled: false,
      minZoom: 0.1,
      maxZoom: 3,
    });
    cyRef.current = cy;
    cy.on("tap", "node", (e) => setSelectedId(e.target.id()));
    cy.on("tap", (e) => {
      if (e.target === cy) setSelectedId(null);
    });
    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [signature]);

  // Keep the canvas selection in step with the panel (a click on the canvas or a press on the node list).
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.elements().unselect();
    if (selectedUid) cy.getElementById(selectedUid).select();
  }, [signature, selectedUid]);

  // The canvas cannot read CSS variables, so a light/dark switch restyles it explicitly.
  useEffect(() => {
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!mq) return;
    const onChange = () => setThemeTick((t) => t + 1);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  useEffect(() => {
    if (themeTick > 0) cyRef.current?.style(buildStyle(readPalette()));
  }, [themeTick]);

  const zoomBy = (factor: number) => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.zoom({ level: cy.zoom() * factor, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
  };
  const fit = () => cyRef.current?.fit(undefined, LAYOUT.padding);

  const edgeCount = elements.length - graph.nodes.length;
  return (
    <div className="grid gap-3" data-testid="graph-explorer">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-mono text-xs text-muted-foreground" data-testid="graph-counts">
          {graph.nodes.length} nodes, {edgeCount} edges
        </p>
        <div className="flex items-center gap-1.5" role="group" aria-label="Graph view controls">
          <Button size="sm" variant="outline" onClick={() => zoomBy(ZOOM_STEP)} aria-label="Zoom in">
            <MagnifyingGlassPlus aria-hidden />
          </Button>
          <Button size="sm" variant="outline" onClick={() => zoomBy(1 / ZOOM_STEP)} aria-label="Zoom out">
            <MagnifyingGlassMinus aria-hidden />
          </Button>
          <Button size="sm" variant="outline" onClick={fit}>
            <CornersOut aria-hidden /> Fit
          </Button>
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_17rem]">
        <div className="grid min-w-0 gap-3">
          {/* The canvas is a picture of the list below, which is what assistive tech and tests read. */}
          <div
            ref={containerRef}
            role="img"
            aria-label={`Knowledge graph with ${graph.nodes.length} nodes and ${edgeCount} edges. The node list below has the same content.`}
            className="h-[26rem] w-full min-w-0 rounded-md border border-border bg-background lg:h-[32rem]"
            data-testid="graph-canvas"
          />
          <Legend showPath={highlightIds.size > 0} />
        </div>
        <NodePanel node={selected} graph={graph} onPath={selected ? highlightIds.has(selected.id) : false} investigationId={investigationId} />
      </div>

      <ul className="sr-only" aria-label="Graph nodes" data-testid="graph-node-list">
        {elements
          .filter((e) => e.data.source === undefined)
          .map((e) => {
            const id = String(e.data.id);
            const kind = e.data.kind as GraphNodeLabel;
            const classification = e.data.classification as string | undefined;
            const manifestId = String(e.data.manifestId);
            return (
              <li
                key={id}
                data-node-id={id}
                data-manifest-id={manifestId}
                data-label={kind}
                data-highlight={highlightIds.has(id) ? "true" : undefined}
                {...(classification ? { "data-classification": classification } : {})}
              >
                <button type="button" onClick={() => setSelectedId(id)} aria-pressed={selectedUid === id}>
                  {kind} {manifestId}
                  {classification ? `, ${classification}` : ""}
                  {highlightIds.has(id) ? ", on the hidden-link path" : ""}
                </button>
              </li>
            );
          })}
      </ul>
    </div>
  );
}

/** A small CSS drawing of the node's canvas shape, so the legend is the key to shape rather than colour. */
function ShapeSwatch({ label, className }: { label: GraphNodeLabel; className?: string }) {
  const s = NODE_SHAPES[label];
  return (
    <span
      aria-hidden
      className={cn(
        "inline-block size-3.5 shrink-0 bg-muted-foreground",
        s.round === "full" && "rounded-full",
        s.round === "soft" && "rounded-[3px]",
        className,
      )}
      style={s.clip ? { clipPath: s.clip } : undefined}
    />
  );
}

function Legend({ showPath }: { showPath: boolean }) {
  return (
    <div className="grid gap-2" data-testid="graph-legend">
      <ul className="flex flex-wrap gap-x-4 gap-y-1.5" aria-label="Node shapes">
        {GRAPH_LABELS.map((label) => (
          <li key={label} className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <ShapeSwatch label={label} />
            {label}
          </li>
        ))}
      </ul>
      <ul className="flex flex-wrap gap-x-4 gap-y-1.5 text-xs text-muted-foreground" aria-label="Emphasis">
        <li>Heavy outline: DEMO-HIGH</li>
        <li>Dashed outline: DISPUTED, NEEDS_REVIEW, RETRACTED or SUPERSEDED</li>
        {showPath && <li>Thick amber outline and wide edges: hidden-link path</li>}
      </ul>
    </div>
  );
}

function show(v: GraphNode["props"][string]): string {
  return v === null || v === undefined ? "none" : String(v);
}

/** Side panel for the clicked node. Props are model and agent output, rendered as text and nothing else. */
function NodePanel({
  node,
  graph,
  onPath,
  investigationId,
}: {
  node: GraphNode | null;
  graph: Graph;
  onPath: boolean;
  investigationId: string;
}) {
  const connections = useMemo(() => {
    if (!node) return [];
    const strip = (id: string) => (id.startsWith(`${investigationId}:`) ? id.slice(investigationId.length + 1) : id);
    return graph.edges
      .filter((e) => e.source === node.id || e.target === node.id)
      .map((e) => ({
        key: `${e.source}|${e.type}|${e.target}`,
        text: e.source === node.id ? `${e.type} to ${strip(e.target)}` : `${strip(e.source)} ${e.type} this`,
      }))
      .sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  }, [node, graph.edges, investigationId]);

  return (
    <aside aria-live="polite" className="min-w-0 rounded-md border border-border px-3 py-3" data-testid="graph-node-panel">
      {!node ? (
        <p className="text-sm text-muted-foreground">Select a node to see its properties.</p>
      ) : (
        <div className="grid gap-3" data-node-id={node.id}>
          <div className="grid gap-1.5">
            <div className="flex flex-wrap items-center gap-1.5">
              <Badge tone="neutral">
                <ShapeSwatch label={node.label} className="size-3" />
                {node.label}
              </Badge>
              {onPath && <Badge tone="info">On hidden-link path</Badge>}
            </div>
            <p className="break-all font-mono text-[13px]" data-testid="graph-node-id">
              {node.id.startsWith(`${investigationId}:`) ? node.id.slice(investigationId.length + 1) : node.id}
            </p>
          </div>
          <dl className="grid gap-2 text-sm" data-testid="graph-node-props">
            {Object.entries(node.props)
              .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
              .map(([k, v]) => (
                <div key={k} className="grid gap-0.5">
                  <dt className="font-mono text-[11px] uppercase tracking-wide text-muted-foreground">{k}</dt>
                  <dd className="whitespace-pre-wrap break-words" data-prop={k}>
                    {show(v)}
                  </dd>
                </div>
              ))}
          </dl>
          {connections.length > 0 && (
            <div className="grid gap-1">
              <h3 className="font-mono text-[11px] uppercase tracking-wide text-muted-foreground">
                Connections ({connections.length})
              </h3>
              <ul className="grid max-h-40 gap-0.5 overflow-auto font-mono text-xs">
                {connections.map((c) => (
                  <li key={c.key} className="break-all">
                    {c.text}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </aside>
  );
}
