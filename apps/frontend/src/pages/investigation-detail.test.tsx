// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, api } from "@/api/client";
import type {
  AgentId,
  Assessment,
  ContextFinding,
  HiddenLink,
  Investigation,
  InvestigationContext,
  ScenarioSummary,
  TaskView,
} from "@/api/types";
import { InvestigationDetailPage } from "@/pages/investigation-detail";

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  api: {
    getInvestigation: vi.fn(),
    cancelInvestigation: vi.fn(),
    scenarios: vi.fn(),
    eventsUrl: vi.fn(),
    findings: vi.fn(),
    provenance: vi.fn(),
    links: vi.fn(),
    graph: vi.fn(),
    contradictions: vi.fn(),
    retract: vi.fn(),
    audit: vi.fn(),
  },
}));
vi.mock("@/hooks/use-investigation-events", () => {
  const stable = { events: [], state: "live" as const };
  return { useInvestigationEvents: () => stable };
});

const ID = "inv_abc123";
const NOW = "2026-11-26T10:00:00Z";

function task(over: Partial<TaskView>): TaskView {
  return {
    id: "tsk_1",
    agent_id: "sigint-agent",
    task_type: "collect",
    attempt: 1,
    status: "RUNNING",
    created_at: NOW,
    updated_at: NOW,
    deadline: NOW,
    ...over,
  };
}

function investigation(over: Partial<Investigation> = {}): Investigation {
  return {
    id: ID,
    scenario_id: "baseline-corroboration",
    objective: "Corroborate the sighting.",
    status: "RUNNING",
    tasks: [],
    token_budget: 1000,
    tokens_used: 10,
    created_at: NOW,
    updated_at: NOW,
    deadline: NOW,
    ...over,
  };
}

function renderPage(search = "") {
  return render(
    <MemoryRouter initialEntries={[`/investigations/${ID}${search}`]}>
      <Routes>
        <Route path="/investigations/:id" element={<InvestigationDetailPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const getInvestigation = vi.mocked(api.getInvestigation);
const cancelInvestigation = vi.mocked(api.cancelInvestigation);
const scenarios = vi.mocked(api.scenarios);
const findings = vi.mocked(api.findings);
const provenance = vi.mocked(api.provenance);
const links = vi.mocked(api.links);
const contradictions = vi.mocked(api.contradictions);
const retract = vi.mocked(api.retract);

function finding(over: Partial<ContextFinding> = {}): ContextFinding {
  return {
    id: "fnd_sig_1",
    about: ["ENT-1"],
    attempt: 1,
    classification: "DEMO-LOW",
    confidence: 0.8,
    confidence_band: "HIGH",
    created_at: NOW,
    evidence: [{ evidence_id: "ev-1", owner_node_id: "ENT-1", sha256: "a".repeat(64), status: "ACTIVE", summary: "Relay log" }],
    kind: "OBSERVATION",
    model_id: "m",
    prompt_version: "v1",
    source_node_id: "sigint-agent",
    statement: "Handle contacted the relay.",
    status: "ACTIVE",
    task_id: "tsk_1",
    valid_from: NOW,
    valid_until: NOW,
    ...over,
  };
}

function assessment(): Assessment {
  return {
    assessment_id: "asm_1",
    investigation_id: ID,
    status: "ACTIVE",
    summary: "The handle used the relay.",
    max_classification_cited: "DEMO-LOW",
    model_id: "m",
    prompt_version: "v1",
    conclusions: [
      {
        statement: "Relay use is likely.",
        kind: "INFERENCE",
        confidence: 0.7,
        confidence_band: "MODERATE",
        supporting_finding_ids: ["fnd_sig_1"],
      },
    ],
  };
}

function context(over: Partial<InvestigationContext> = {}): InvestigationContext {
  return { investigation_id: ID, status: "RUNNING", findings: [], assessment: null, ...over };
}

function template(agents: AgentId[]): ScenarioSummary {
  return { id: "baseline-corroboration", version: "1", objective: "o", task_count: agents.length, agents, entities: [] };
}

beforeEach(() => {
  getInvestigation.mockReset();
  cancelInvestigation.mockReset();
  scenarios.mockReset();
  scenarios.mockResolvedValue([]);
  findings.mockReset();
  findings.mockResolvedValue(context());
  provenance.mockReset();
  links.mockReset();
  links.mockResolvedValue([]);
  contradictions.mockReset();
  contradictions.mockResolvedValue([]);
  retract.mockReset();
});
afterEach(cleanup);

describe("investigation detail: cancel", () => {
  it("hides cancel for terminal status", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    renderPage();
    await screen.findByTestId("investigation-status");
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  it("shows cancel for each non-terminal status", async () => {
    for (const status of ["CREATED", "RUNNING", "ANALYZING"] as const) {
      getInvestigation.mockResolvedValue(investigation({ status }));
      renderPage();
      expect(await screen.findByRole("button", { name: "Cancel" })).toBeTruthy();
      cleanup();
    }
  });

  it("confirm calls cancelInvestigation and shows CANCELLED", async () => {
    getInvestigation.mockResolvedValue(investigation());
    cancelInvestigation.mockResolvedValue({ id: ID, status: "CANCELLED", context_closed: true });
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Cancel investigation?")).toBeTruthy();
    expect(within(dialog).getByRole("button", { name: "Keep running" })).toBeTruthy();
    expect(cancelInvestigation).not.toHaveBeenCalled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel investigation" }));

    await waitFor(() => expect(screen.getByTestId("investigation-status").textContent).toContain("CANCELLED"));
    expect(cancelInvestigation).toHaveBeenCalledExactlyOnceWith(ID);
    expect(screen.getByText("Context closed")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  it("shows context close pending when the context was not closed", async () => {
    getInvestigation.mockResolvedValue(investigation());
    cancelInvestigation.mockResolvedValue({ id: ID, status: "CANCELLED", context_closed: false });
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Cancel investigation" }));

    expect(await screen.findByText("Context close pending")).toBeTruthy();
  });

  it("keep running closes the dialog without cancelling", async () => {
    getInvestigation.mockResolvedValue(investigation());
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Keep running" }));

    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(cancelInvestigation).not.toHaveBeenCalled();
  });

  it("409 shows problem alert", async () => {
    getInvestigation.mockResolvedValue(investigation());
    cancelInvestigation.mockRejectedValue(
      new ApiError({
        type: "about:blank",
        title: "Conflict",
        status: 409,
        code: "investigation_terminal",
        detail: "investigation is COMPLETED",
      }),
    );
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Cancel investigation" }));

    const alert = await screen.findByTestId("problem-alert");
    expect(alert.textContent).toContain("investigation is COMPLETED");
    expect(alert.textContent).toContain("investigation_terminal");
    // The page re-reads so a stale non-terminal view is corrected.
    await waitFor(() => expect(getInvestigation).toHaveBeenCalledTimes(2));
  });
});

describe("investigation detail: tasks", () => {
  it("renders two task rows with attempt and reason", async () => {
    getInvestigation.mockResolvedValue(
      investigation({
        tasks: [
          task({ id: "tsk_1", agent_id: "sigint-agent", attempt: 1, status: "COMPLETED" }),
          task({ id: "tsk_2", agent_id: "geoint-agent", attempt: 2, status: "FAILED", status_reason: "llm_unavailable" }),
        ],
      }),
    );
    renderPage();

    const rows = await screen.findAllByTestId("task-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]!.textContent).toContain("sigint-agent");
    expect(rows[0]!.textContent).toContain("attempt 1");
    expect(rows[0]!.textContent).toContain("COMPLETED");
    expect(within(rows[0]!).queryByTestId("task-reason")).toBeNull();
    expect(rows[1]!.textContent).toContain("geoint-agent");
    expect(rows[1]!.textContent).toContain("attempt 2");
    expect(rows[1]!.textContent).toContain("FAILED");
    expect(within(rows[1]!).getByTestId("task-reason").textContent).toBe("llm_unavailable");
  });
});

describe("investigation detail: chips from the scenario template (AC8-p)", () => {
  it("shows WAITING for an agent with no task row yet, in template order", async () => {
    scenarios.mockResolvedValue([template(["sigint-agent", "geoint-agent", "analysis-agent"])]);
    getInvestigation.mockResolvedValue(
      investigation({
        tasks: [
          task({ id: "tsk_1", agent_id: "sigint-agent", status: "RUNNING" }),
          task({ id: "tsk_2", agent_id: "geoint-agent", status: "COMPLETED" }),
        ],
      }),
    );
    renderPage();

    await waitFor(() => expect(screen.getAllByTestId("task-row")).toHaveLength(3));
    const rows = screen.getAllByTestId("task-row");
    expect(rows.map((r) => r.getAttribute("data-agent"))).toEqual(["sigint-agent", "geoint-agent", "analysis-agent"]);
    expect(within(rows[0]!).getByTestId("task-chip").getAttribute("data-state")).toBe("RUNNING");
    expect(within(rows[1]!).getByTestId("task-chip").getAttribute("data-state")).toBe("COMPLETED");
    const analysis = within(rows[2]!).getByTestId("task-chip");
    expect(analysis.getAttribute("data-state")).toBe("WAITING");
    expect(analysis.textContent).toContain("WAITING");
  });

  it("shows only the newest attempt per agent", async () => {
    scenarios.mockResolvedValue([template(["sigint-agent"])]);
    getInvestigation.mockResolvedValue(
      investigation({
        tasks: [
          task({ id: "tsk_1", attempt: 1, status: "FAILED" }),
          task({ id: "tsk_2", attempt: 2, status: "RUNNING" }),
        ],
      }),
    );
    renderPage();

    await waitFor(() => expect(screen.getAllByTestId("task-chip")[0]!.getAttribute("data-state")).toBe("RUNNING"));
    expect(screen.getAllByTestId("task-row")).toHaveLength(1);
  });
});

describe("investigation detail: tab shell", () => {
  it("defaults to the findings tab and lists the five tabs", async () => {
    getInvestigation.mockResolvedValue(investigation());
    renderPage();

    await screen.findByTestId("tab-panel-findings");
    expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual([
      "Findings",
      "Assessment",
      "Contradictions",
      "Evidence",
      "Graph",
    ]);
  });

  it("opens the tab named in the URL", async () => {
    getInvestigation.mockResolvedValue(investigation());
    renderPage("?tab=evidence&evidence=ev-sig-RLY");

    await screen.findByTestId("tab-panel-evidence");
    expect(screen.getByRole("tab", { name: "Evidence" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByRole("tab", { name: "Findings" }).getAttribute("aria-selected")).toBe("false");
  });

  it("switches tab on click", async () => {
    getInvestigation.mockResolvedValue(investigation());
    renderPage();

    vi.mocked(api.graph).mockResolvedValue({ nodes: [], edges: [] });
    const graph = await screen.findByRole("tab", { name: "Graph" });
    fireEvent.mouseDown(graph);
    fireEvent.click(graph);
    expect(await screen.findByTestId("tab-panel-graph")).toBeTruthy();
    // The lazy chunk loads, then the empty graph is explained.
    expect(await screen.findByTestId("graph-empty")).toBeTruthy();
  });
});

describe("investigation detail: findings, assessment, provenance", () => {
  it("fetches findings on mount and lists them in the findings tab", async () => {
    getInvestigation.mockResolvedValue(investigation());
    findings.mockResolvedValue(context({ findings: [finding(), finding({ id: "fnd_geo_1", status: "DISPUTED" })] }));
    renderPage();

    const rows = await screen.findAllByTestId("finding-row");
    expect(rows.map((r) => r.getAttribute("data-finding-id"))).toEqual(["fnd_sig_1", "fnd_geo_1"]);
    expect(findings).toHaveBeenCalledWith(ID, expect.anything());
  });

  it("shows a retryable error when findings fail to load", async () => {
    getInvestigation.mockResolvedValue(investigation());
    findings.mockRejectedValueOnce(new ApiError({ type: "about:blank", title: "Bad gateway", status: 502, detail: "context unavailable" }));
    findings.mockResolvedValue(context({ findings: [finding()] }));
    renderPage();

    const alert = await screen.findByTestId("problem-alert");
    expect(alert.textContent).toContain("context unavailable");
    fireEvent.click(within(alert).getByRole("button", { name: /retry/i }));
    expect(await screen.findByTestId("finding-row")).toBeTruthy();
  });

  it("a run that ended without an assessment shows the reason and no provenance link", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "PARTIAL", status_reason: "task_lost" }));
    findings.mockResolvedValue(context({ status: "PARTIAL" }));
    renderPage("?tab=assessment");

    const empty = await screen.findByTestId("assessment-empty");
    expect(empty.textContent).toContain("PARTIAL: task_lost");
    expect(screen.queryAllByTestId("provenance-link")).toHaveLength(0);
    expect(screen.queryByTestId("provenance-drawer")).toBeNull();
  });

  it("a terminal status before the context read catches up says pending, never 'ended without'", async () => {
    // The header already shows COMPLETED; the findings read still answers from before the assessment.
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    findings.mockResolvedValue(context({ status: "ANALYZING", findings: [], assessment: null }));
    renderPage("?tab=assessment");
    expect(await screen.findByTestId("assessment-pending")).toBeTruthy();
    expect(screen.queryByTestId("assessment-empty")).toBeNull();
    fireEvent.mouseDown(screen.getByTestId("tab-findings"));
    fireEvent.click(screen.getByTestId("tab-findings"));
    const empty = await screen.findByTestId("findings-empty");
    expect(empty.textContent).not.toMatch(/ended/i);
  });

  it("a live run without an assessment says it is still pending", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "ANALYZING" }));
    renderPage("?tab=assessment");
    expect(await screen.findByTestId("assessment-pending")).toBeTruthy();
  });

  it("a cited finding opens the provenance drawer focused on that finding", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    findings.mockResolvedValue(context({ status: "COMPLETED", findings: [finding()], assessment: assessment() }));
    provenance.mockResolvedValue({
      assessment_id: "asm_1",
      findings: [
        {
          finding_id: "fnd_sig_1",
          source_agent_id: "sigint-agent",
          status: "ACTIVE",
          classification: "DEMO-LOW",
          evidence: [{ evidence_id: "ev-1", owner_node_id: "ENT-1", sha256: "a".repeat(64), status: "ACTIVE" }],
        },
      ],
    });
    Element.prototype.scrollIntoView = vi.fn();
    renderPage("?tab=assessment");

    expect(screen.queryByTestId("provenance-drawer")).toBeNull();
    fireEvent.click(await screen.findByTestId("provenance-link"));

    const drawer = await screen.findByTestId("provenance-drawer");
    const row = await within(drawer).findByTestId("provenance-finding");
    expect(row.getAttribute("data-focused")).toBe("true");
    expect(provenance).toHaveBeenCalledWith("asm_1", expect.anything());
  });
});

function hiddenLink(): HiddenLink {
  return {
    entity_a: "ENT-A",
    via: "ENT-C",
    entity_b: "ENT-B",
    disputed: false,
    sigint_findings: ["fnd_sig_1"],
    geoint_findings: ["fnd_geo_1"],
    windows: [{ cell_c: "CELL-1", cell_b: "CELL-2", from: "2026-11-25T14:00:00Z", until: "2026-11-25T15:00:00Z" }],
  };
}

function entityTemplate(): ScenarioSummary {
  return {
    ...template(["sigint-agent"]),
    entities: [
      { id: "ENT-A", type: "PERSON", display_name: "Subject ALPHA" },
      { id: "ENT-C", type: "HANDLE", display_name: "Subject CHARLIE" },
      { id: "ENT-B", type: "PERSON", display_name: "Subject BRAVO" },
    ],
  };
}

describe("investigation detail: hidden link, evidence, retraction", () => {
  it("shows the hidden-link callout above the tabs only when links exist", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    scenarios.mockResolvedValue([entityTemplate()]);
    links.mockResolvedValue([hiddenLink()]);
    renderPage();
    const callout = await screen.findByTestId("hidden-link");
    expect(callout.textContent).toContain("Subject ALPHA → Subject CHARLIE → Subject BRAVO");
    expect(links).toHaveBeenCalledWith(ID, expect.anything());
  });

  it("shows no callout while there are no links", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    renderPage();
    await screen.findByTestId("investigation-status");
    await waitFor(() => expect(links).toHaveBeenCalled());
    expect(screen.queryByTestId("hidden-link")).toBeNull();
  });

  it("retraction refreshes findings and links once, shows the impact and reports the removed path", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    scenarios.mockResolvedValue([entityTemplate()]);
    links.mockResolvedValueOnce([hiddenLink()]).mockResolvedValue([]);
    findings.mockResolvedValueOnce(context({ findings: [finding({ id: "fnd_sig_1" })] }));
    findings.mockResolvedValue(
      context({
        findings: [
          finding({
            id: "fnd_sig_1",
            status: "NEEDS_REVIEW",
            evidence: [{ evidence_id: "ev-1", owner_node_id: "ENT-1", sha256: "a".repeat(64), status: "RETRACTED", summary: "Relay log" }],
          }),
        ],
      }),
    );
    retract.mockResolvedValue({ decision_id: "dec_1", evidence_id: "ev-1", finding_ids: ["fnd_sig_1"], assessment_ids: [], assertion_ids: [] });
    renderPage("?tab=evidence&evidence=ev-1");

    const row = await screen.findByTestId("evidence-row");
    expect(row.getAttribute("aria-current")).toBe("true");
    await screen.findByTestId("hidden-link");
    fireEvent.click(within(row).getByRole("button", { name: "Retract ev-1" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Retract evidence" }));

    await waitFor(() => expect(screen.getByTestId("hidden-link").textContent).toContain("Path removed by retraction of ev-1"));
    expect(retract).toHaveBeenCalledExactlyOnceWith(ID, "ev-1", undefined);
    expect(findings).toHaveBeenCalledTimes(2);
    expect(links).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId("retraction-impact").textContent).toContain("ev-1");
    expect(within(screen.getByTestId("evidence-row")).getByText("RETRACTED")).toBeTruthy();
  });

  it("FR-527: a retraction that removes one of two paths keeps the survivor and names the removed one", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    scenarios.mockResolvedValue([
      { ...entityTemplate(), entities: [...entityTemplate().entities, { id: "ENT-D", type: "PERSON", display_name: "Subject DELTA" }] },
    ]);
    const survivor = { ...hiddenLink(), entity_a: "ENT-D" };
    links.mockResolvedValueOnce([hiddenLink(), survivor]).mockResolvedValue([survivor]);
    findings.mockResolvedValue(context({ findings: [finding({ id: "fnd_sig_1" })] }));
    retract.mockResolvedValue({ decision_id: "dec_1", evidence_id: "ev-1", finding_ids: ["fnd_sig_1"], assessment_ids: [], assertion_ids: [] });
    renderPage("?tab=evidence&evidence=ev-1");

    const row = await screen.findByTestId("evidence-row");
    await waitFor(() => expect(screen.getAllByTestId("hidden-link")).toHaveLength(2));
    fireEvent.click(within(row).getByRole("button", { name: "Retract ev-1" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Retract evidence" }));

    await waitFor(() => expect(document.querySelector('[data-testid="hidden-link"][data-state="removed"]')).not.toBeNull());
    const all = screen.getAllByTestId("hidden-link");
    expect(all.map((el) => el.getAttribute("data-state"))).toEqual(["removed", "active"]);
    expect(all[0]!.textContent).toContain("Subject ALPHA → Subject CHARLIE → Subject BRAVO");
    expect(all[0]!.textContent).toContain("Path removed by retraction of ev-1");
    expect(all[1]!.textContent).toContain("Subject DELTA → Subject CHARLIE → Subject BRAVO");
  });

  it("a failed links re-read shows the problem even while the previous links are still held", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    scenarios.mockResolvedValue([entityTemplate()]);
    links.mockResolvedValueOnce([hiddenLink()]).mockRejectedValue(new ApiError({ type: "about:blank", title: "links unavailable", status: 502 }));
    findings.mockResolvedValue(context({ findings: [finding({ id: "fnd_sig_1" })] }));
    retract.mockResolvedValue({ decision_id: "dec_1", evidence_id: "ev-1", finding_ids: ["fnd_sig_1"], assessment_ids: [], assertion_ids: [] });
    renderPage("?tab=evidence&evidence=ev-1");

    const row = await screen.findByTestId("evidence-row");
    await screen.findByTestId("hidden-link");
    fireEvent.click(within(row).getByRole("button", { name: "Retract ev-1" }));
    fireEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Retract evidence" }));

    await waitFor(() => expect(links).toHaveBeenCalledTimes(2));
    const alert = await screen.findByText("links unavailable");
    expect(alert).toBeTruthy();
  });

  it("a failed retraction shows the problem in the dialog and refreshes nothing", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    findings.mockResolvedValue(context({ findings: [finding()] }));
    retract.mockRejectedValue(new ApiError({ type: "about:blank", title: "Upstream unavailable", status: 502 }));
    renderPage("?tab=evidence");

    fireEvent.click(await screen.findByRole("button", { name: "Retract ev-1" }));
    const dialog = within(await screen.findByRole("alertdialog"));
    fireEvent.click(dialog.getByRole("button", { name: "Retract evidence" }));

    expect(await dialog.findByText("Upstream unavailable")).toBeTruthy();
    expect(findings).toHaveBeenCalledTimes(1);
    expect(links).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("retraction-impact")).toBeNull();
  });

  it("keeps Retract disabled until the run is terminal", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "RUNNING" }));
    findings.mockResolvedValue(context({ findings: [finding()] }));
    renderPage("?tab=evidence");
    const button = (await screen.findByRole("button", { name: "Retract ev-1" })) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
  });

  it("contradictions tab opens on the entity named in the URL", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    scenarios.mockResolvedValue([entityTemplate()]);
    findings.mockResolvedValue(context({ findings: [finding({ status: "DISPUTED", about: ["ENT-C"] })] }));
    renderPage("?tab=contradictions&entity=ENT-B");
    await waitFor(() => expect(contradictions).toHaveBeenCalledWith(ID, "ENT-B", expect.anything()));
    expect((screen.getByLabelText("Entity") as HTMLSelectElement).value).toBe("ENT-B");
  });
});

describe("investigation detail: story card (FR-510 to FR-515)", () => {
  const storyTemplate = (): ScenarioSummary => ({
    ...template(["sigint-agent", "geoint-agent", "analysis-agent"]),
    entities: [
      { id: "ENT-ALPHA", type: "PERSON", display_name: "ALPHA" },
      { id: "ENT-CHARLIE", type: "PERSON", display_name: "CHARLIE" },
      { id: "ENT-BRAVO", type: "PERSON", display_name: "BRAVO" },
      { id: "HDL-ALPHA-1", type: "HANDLE", display_name: "kestrel", used_by: "ENT-ALPHA" },
    ],
    story: {
      headline: "Neither agent alone links ALPHA to BRAVO. The graph does.",
      beat: "Two agents agree, and the graph finds what neither saw",
      steps: [
        { id: "sigint-contact", label: "SIGINT: ALPHA and CHARLIE are in contact", done_when: { finding: { source_agent: "sigint-agent", about_all: ["ENT-ALPHA", "ENT-CHARLIE"] } } },
        { id: "provenance", label: "Trace the assessment back to its evidence", done_when: { provenance: {} }, show_me: "provenance" },
        { id: "hidden-link", label: "Hidden link ALPHA to CHARLIE to BRAVO", done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO" } }, show_me: "hidden_link" },
      ],
    },
  });
  const path: HiddenLink = {
    entity_a: "ENT-ALPHA",
    via: "ENT-CHARLIE",
    entity_b: "ENT-BRAVO",
    disputed: false,
    sigint_findings: ["fnd_sig_1"],
    geoint_findings: [],
    windows: [],
  };

  it("is not shown when the scenario has no story", async () => {
    getInvestigation.mockResolvedValue(investigation());
    scenarios.mockResolvedValue([template(["sigint-agent"])]);
    renderPage();
    await screen.findByTestId("investigation-status");
    await waitFor(() => expect(scenarios).toHaveBeenCalled());
    expect(screen.queryByTestId("story-card")).toBeNull();
  });

  it("ticks steps from the page's data, fetches provenance once and wires Show me", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED" }));
    scenarios.mockResolvedValue([storyTemplate()]);
    findings.mockResolvedValue(
      context({ status: "COMPLETED", findings: [finding({ about: ["HDL-ALPHA-1", "ENT-CHARLIE"] })], assessment: assessment() }),
    );
    links.mockResolvedValue([path]);
    provenance.mockResolvedValue({
      assessment_id: "asm_1",
      findings: [
        {
          finding_id: "fnd_sig_1",
          classification: "DEMO-LOW",
          source_agent_id: "sigint-agent",
          status: "ACTIVE",
          evidence: [{ evidence_id: "ev-1", owner_node_id: "ENT-1", sha256: "a".repeat(64), status: "ACTIVE" }],
        },
      ],
    } as never);
    renderPage();
    const card = await screen.findByTestId("story-card");
    const stepEl = (id: string) => card.querySelector(`[data-step-id="${id}"]`) as HTMLElement;
    await waitFor(() => expect(stepEl("provenance").getAttribute("data-step-status")).toBe("done"));
    expect(stepEl("sigint-contact").getAttribute("data-step-status")).toBe("done");
    expect(stepEl("hidden-link").getAttribute("data-step-status")).toBe("done");
    // Findings and links are reused from the page, not re-read for the card.
    expect(findings).toHaveBeenCalledTimes(1);
    expect(links).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.audit)).not.toHaveBeenCalled();

    fireEvent.click(within(stepEl("hidden-link")).getByRole("button", { name: /show me/i }));
    expect(document.activeElement).toBe(screen.getByTestId("hidden-link"));
    fireEvent.click(within(stepEl("provenance")).getByRole("button", { name: /show me/i }));
    expect(await screen.findByRole("dialog")).toBeTruthy();
  });

  it("fails a step the ended run did not show, with the run's reason", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "PARTIAL", status_reason: "deadline_exceeded" }));
    scenarios.mockResolvedValue([storyTemplate()]);
    findings.mockResolvedValue(context({ status: "PARTIAL", findings: [], assessment: null }));
    renderPage();
    const card = await screen.findByTestId("story-card");
    const prov = card.querySelector('[data-step-id="provenance"]') as HTMLElement;
    await waitFor(() => expect(prov.getAttribute("data-step-status")).toBe("failed"));
    expect(within(prov).getByText("PARTIAL: deadline_exceeded")).toBeTruthy();
    expect(within(prov).queryByRole("button")).toBeNull();
    expect(screen.getByTestId("story-run-note").textContent).toBe("This run ended PARTIAL: deadline_exceeded.");
  });

  it("reload of a retracted run: the link steps' Show me lands on the removed-path callout", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED", scenario_id: "retraction" }));
    scenarios.mockResolvedValue([
      {
        ...template(["sigint-agent", "geoint-agent", "analysis-agent"]),
        id: "retraction",
        entities: [],
        story: {
          headline: "One source turns out unreliable, and you see exactly what it touched.",
          beat: "b",
          steps: [
            { id: "hidden-link", label: "Hidden link", done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO" } }, show_me: "hidden_link" },
            { id: "retract-relay", label: "Retract", done_when: { retracted: { evidence_id: "ev-sig-RLY" } }, show_me: "evidence", evidence_id: "ev-sig-RLY" },
            {
              id: "link-gone",
              label: "Gone",
              done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO", absent: true } },
              show_me: "hidden_link",
            },
          ],
        },
      },
    ]);
    // A reload: no stream history yet (the events mock is empty), findings show the retracted evidence, no links.
    findings.mockResolvedValue(
      context({
        status: "COMPLETED",
        findings: [
          finding({
            id: "fnd_relay",
            status: "NEEDS_REVIEW",
            evidence: [{ evidence_id: "ev-sig-RLY", owner_node_id: "ENT-1", sha256: "a".repeat(64), status: "RETRACTED", summary: "Relay log" }],
          }),
        ],
      }),
    );
    links.mockResolvedValue([]);
    renderPage();
    const card = await screen.findByTestId("story-card");
    const gone = () => card.querySelector('[data-step-id="link-gone"]') as HTMLElement;
    await waitFor(() => expect(gone().getAttribute("data-step-status")).toBe("done"));
    const callout = screen.getByTestId("hidden-link");
    expect(callout.getAttribute("data-state")).toBe("removed");
    expect(within(callout).getByText("ev-sig-RLY")).toBeTruthy();
    fireEvent.click(within(gone()).getByRole("button", { name: /show me/i }));
    expect(document.activeElement).toBe(callout);
  });

  it("reload of a retracted run with a surviving path: the removed path still gets its own note", async () => {
    getInvestigation.mockResolvedValue(investigation({ status: "COMPLETED", scenario_id: "retraction" }));
    scenarios.mockResolvedValue([
      {
        ...template(["sigint-agent", "geoint-agent", "analysis-agent"]),
        id: "retraction",
        entities: [
          { id: "ENT-ALPHA", type: "PERSON", display_name: "Subject ALPHA" },
          { id: "ENT-CHARLIE", type: "PERSON", display_name: "Subject CHARLIE" },
          { id: "ENT-BRAVO", type: "PERSON", display_name: "Subject BRAVO" },
          { id: "ENT-DELTA", type: "PERSON", display_name: "Subject DELTA" },
        ],
        story: {
          headline: "h",
          beat: "b",
          steps: [
            { id: "hidden-link", label: "Hidden link", done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO" } }, show_me: "hidden_link" },
            { id: "retract-relay", label: "Retract", done_when: { retracted: { evidence_id: "ev-sig-RLY" } }, show_me: "evidence", evidence_id: "ev-sig-RLY" },
            {
              id: "link-gone",
              label: "Gone",
              done_when: { hidden_link: { a: "ENT-ALPHA", via: "ENT-CHARLIE", b: "ENT-BRAVO", absent: true } },
              show_me: "hidden_link",
            },
          ],
        },
      },
    ]);
    findings.mockResolvedValue(
      context({
        status: "COMPLETED",
        findings: [
          finding({
            id: "fnd_relay",
            status: "NEEDS_REVIEW",
            evidence: [{ evidence_id: "ev-sig-RLY", owner_node_id: "ENT-1", sha256: "a".repeat(64), status: "RETRACTED", summary: "Relay log" }],
          }),
        ],
      }),
    );
    links.mockResolvedValue([{ ...path, entity_a: "ENT-DELTA" }]);
    renderPage();
    const card = await screen.findByTestId("story-card");
    const gone = () => card.querySelector('[data-step-id="link-gone"]') as HTMLElement;
    await waitFor(() => expect(gone().getAttribute("data-step-status")).toBe("done"));
    const all = screen.getAllByTestId("hidden-link");
    expect(all.map((el) => el.getAttribute("data-state"))).toEqual(["removed", "active"]);
    expect(all[0]!.textContent).toContain("Subject ALPHA → Subject CHARLIE → Subject BRAVO");
    expect(all[0]!.textContent).toContain("Path removed by retraction of ev-sig-RLY");
    expect(all[1]!.textContent).toContain("Subject DELTA → Subject CHARLIE → Subject BRAVO");
    fireEvent.click(within(gone()).getByRole("button", { name: /show me/i }));
    expect(document.activeElement).toBe(all[0]);
  });
});

