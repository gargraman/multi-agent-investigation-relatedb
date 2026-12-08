// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, api } from "@/api/client";
import type { Graph, GraphNode, HiddenLink } from "@/api/types";
import GraphTab from "@/components/detail/graph-tab";

// Cytoscape draws to a canvas, which jsdom does not have. The mock records what the component asks of it.
const cy = vi.hoisted(() => {
  const handlers: Record<string, (e: unknown) => void> = {};
  const core = {
    on: vi.fn((ev: string, a: unknown, b?: unknown) => {
      handlers[typeof a === "string" ? `${ev} ${a}` : ev] = (typeof a === "string" ? b : a) as (e: unknown) => void;
    }),
    destroy: vi.fn(),
    elements: vi.fn(() => ({ unselect: vi.fn() })),
    getElementById: vi.fn(() => ({ select: vi.fn() })),
    zoom: vi.fn(() => 1),
    width: vi.fn(() => 400),
    height: vi.fn(() => 300),
    fit: vi.fn(),
    style: vi.fn(),
  };
  const factory = vi.fn<(opts: unknown) => typeof core>(() => core);
  return { core, factory, handlers };
});
vi.mock("cytoscape", () => ({ default: cy.factory }));
vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  api: { graph: vi.fn() },
}));
const graphApi = vi.mocked(api.graph);

const INV = "inv_abc123";
const EVIL = '<img src=x onerror=alert(1)> **bold**';

function node(id: string, label: GraphNode["label"], props: GraphNode["props"] = {}): GraphNode {
  return { id, label, props };
}
const GRAPH: Graph = {
  nodes: [
    node(INV, "Investigation", { status: "COMPLETED", scenario_id: "baseline" }),
    node(`${INV}:ALPHA`, "Entity", { manifest_id: "ALPHA", type: "PERSON", status: "ACTIVE" }),
    node("fnd_hi", "Finding", { statement: EVIL, classification: "DEMO-HIGH", status: "ACTIVE", kind: "OBSERVATION" }),
    node("fnd_geo_1", "Finding", { statement: "y", classification: "DEMO-MID", status: "DISPUTED", kind: "OBSERVATION" }),
  ],
  edges: [
    { source: INV, target: `${INV}:ALPHA`, type: "HAS_ENTITY" },
    { source: "fnd_hi", target: `${INV}:ALPHA`, type: "ABOUT" },
  ],
};
const LINK: HiddenLink = {
  disputed: false,
  entity_a: "ALPHA",
  entity_b: "BRAVO",
  via: "CHARLIE",
  geoint_findings: ["fnd_geo_1"],
  sigint_findings: [],
  windows: [],
};

beforeEach(() => {
  graphApi.mockReset();
  cy.factory.mockClear();
  cy.core.destroy.mockClear();
  // jsdom has no canvas: let the palette fall back to its defaults without noise.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("GraphTab", () => {
  it("shows a loading state, then lists every node off-screen with its hooks", async () => {
    graphApi.mockResolvedValue(GRAPH);
    render(<GraphTab investigationId={INV} links={[]} />);
    expect(screen.getByTestId("graph-loading")).toBeTruthy();

    const list = await screen.findByTestId("graph-node-list");
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(4);
    const hi = items.find((li) => li.getAttribute("data-node-id") === "fnd_hi")!;
    expect(hi.getAttribute("data-label")).toBe("Finding");
    expect(hi.getAttribute("data-classification")).toBe("DEMO-HIGH");
    // Nodes without a classification carry no data-classification at all.
    const entity = items.find((li) => li.getAttribute("data-node-id") === `${INV}:ALPHA`)!;
    expect(entity.hasAttribute("data-classification")).toBe(false);
    expect(entity.getAttribute("data-manifest-id")).toBe("ALPHA");
    expect(list.querySelectorAll("li[data-node-id][data-classification]")).toHaveLength(2);
  });

  it("builds the canvas from sorted elements with a non-animated deterministic layout", async () => {
    graphApi.mockResolvedValue(GRAPH);
    render(<GraphTab investigationId={INV} links={[]} />);
    await screen.findByTestId("graph-explorer");
    expect(cy.factory).toHaveBeenCalledTimes(1);
    const opts = cy.factory.mock.calls[0]![0] as { layout: Record<string, unknown>; autoungrabify: boolean; elements: { data: { id: string } }[] };
    expect(opts.layout).toMatchObject({ name: "breadthfirst", animate: false });
    expect(opts.autoungrabify).toBe(true);
    const nodeIds = opts.elements.filter((e) => !("source" in e.data)).map((e) => e.data.id);
    expect(nodeIds).toEqual([...nodeIds].sort());
  });

  it("marks the I4 path in the list and the panel", async () => {
    graphApi.mockResolvedValue(GRAPH);
    render(<GraphTab investigationId={INV} links={[LINK]} />);
    const list = await screen.findByTestId("graph-node-list");
    const on = Array.from(list.querySelectorAll("li[data-highlight='true']")).map((li) => li.getAttribute("data-node-id"));
    expect(on.sort()).toEqual([`${INV}:ALPHA`, "fnd_geo_1"].sort());
    expect(screen.getByTestId("graph-legend").textContent).toContain("hidden-link path");
  });

  it("shows a clicked node's props as literal text, never as markup", async () => {
    graphApi.mockResolvedValue(GRAPH);
    const { container } = render(<GraphTab investigationId={INV} links={[]} />);
    const list = await screen.findByTestId("graph-node-list");
    expect(screen.getByTestId("graph-node-panel").textContent).toContain("Select a node");

    fireEvent.click(within(list).getByRole("button", { name: /fnd_hi/ }));

    const panel = screen.getByTestId("graph-node-panel");
    expect(panel.querySelector('[data-prop="statement"]')!.textContent).toBe(EVIL);
    expect(panel.querySelector('[data-prop="classification"]')!.textContent).toBe("DEMO-HIGH");
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("strong, b")).toBeNull();
    expect(panel.textContent).toContain("ABOUT to ALPHA");
  });

  it("selects on a canvas tap and clears on a background tap", async () => {
    graphApi.mockResolvedValue(GRAPH);
    render(<GraphTab investigationId={INV} links={[]} />);
    await screen.findByTestId("graph-explorer");
    act(() => cy.handlers["tap node"]!({ target: { id: () => `${INV}:ALPHA` } }));
    expect(screen.getByTestId("graph-node-id").textContent).toBe("ALPHA");
    act(() => cy.handlers["tap"]!({ target: cy.core }));
    expect(screen.getByTestId("graph-node-panel").textContent).toContain("Select a node");
  });

  it("re-reads the graph when refreshKey changes and tears the old canvas down", async () => {
    graphApi.mockResolvedValue(GRAPH);
    const { rerender } = render(<GraphTab investigationId={INV} links={[]} refreshKey={0} />);
    await screen.findByTestId("graph-explorer");
    expect(graphApi).toHaveBeenCalledTimes(1);

    const smaller: Graph = { nodes: GRAPH.nodes.slice(0, 2), edges: GRAPH.edges.slice(0, 1) };
    graphApi.mockResolvedValue(smaller);
    rerender(<GraphTab investigationId={INV} links={[]} refreshKey={1} />);
    await waitFor(() => expect(graphApi).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.getByTestId("graph-counts").textContent).toContain("2 nodes"));
    expect(cy.core.destroy).toHaveBeenCalled();
  });

  it("keeps the same canvas (and its pan/zoom) when a refresh returns structurally equal data", async () => {
    graphApi.mockImplementation(async () => structuredClone(GRAPH));
    const { rerender } = render(<GraphTab investigationId={INV} links={[{ ...LINK }]} refreshKey={0} />);
    await screen.findByTestId("graph-explorer");
    expect(cy.factory).toHaveBeenCalledTimes(1);

    // A stream event bumps refreshKey: a new graph object and a new links array, same content.
    rerender(<GraphTab investigationId={INV} links={[{ ...LINK }]} refreshKey={1} />);
    await waitFor(() => expect(graphApi).toHaveBeenCalledTimes(2));
    rerender(<GraphTab investigationId={INV} links={[{ ...LINK }]} refreshKey={1} />);
    await act(async () => {});
    expect(cy.factory).toHaveBeenCalledTimes(1);
    expect(cy.core.destroy).not.toHaveBeenCalled();
  });

  it("offers a retry on a failed read", async () => {
    graphApi.mockRejectedValueOnce(new ApiError({ type: "about:blank", title: "Boom", status: 500, detail: "down" }));
    graphApi.mockResolvedValueOnce(GRAPH);
    render(<GraphTab investigationId={INV} links={[]} />);
    fireEvent.click(await screen.findByRole("button", { name: /retry/i }));
    expect(await screen.findByTestId("graph-explorer")).toBeTruthy();
  });

  it("explains an empty graph and does not create a canvas", async () => {
    graphApi.mockResolvedValue({ nodes: [], edges: [] });
    render(<GraphTab investigationId={INV} links={[]} />);
    expect(await screen.findByTestId("graph-empty")).toBeTruthy();
    expect(cy.factory).not.toHaveBeenCalled();
  });
});
