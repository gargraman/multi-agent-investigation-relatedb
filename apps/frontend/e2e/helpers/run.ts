/**
 * Shared helpers for the S5 Playwright specs (spec §13). Everything runs against a REAL stack at
 * BASE_URL (default http://localhost:3000): no route mocking, no direct DB access. The only API calls
 * are reads that resolve ids the UI does not make predictable (finding ids are server-generated) and
 * the cancel in cleanup.
 *
 * The specs create investigations, which on a live-LLM stack would mean paid OpenAI calls, so each
 * one is skipped unless NEXUS_E2E_REPLAY=1 (same guard as ac2 and s3-cancel). `make e2e-ui` sets it
 * after putting the agents in replay.
 */
import { expect, type APIRequestContext, type Locator, type Page } from "@playwright/test";

export const REPLAY_ENABLED = process.env.NEXUS_E2E_REPLAY === "1";
export const REPLAY_SKIP_REASON = "needs a replay-mode stack: set NEXUS_E2E_REPLAY=1";

export type StepStatus = "pending" | "done" | "failed" | "cancelled" | "waiting_operator";

/** Ids of the investigations this worker created, cancelled by `cancelCreated`. */
const created: string[] = [];

/**
 * Creates an investigation through the New Investigation page and returns its id, read from the URL
 * the app navigates to. Leaves the page on the Detail route.
 */
export async function startRun(page: Page, scenarioId: string): Promise<string> {
  await page.goto("/");
  const select = page.getByLabel("Scenario");
  await expect(select).toBeEnabled();
  await select.selectOption(scenarioId);
  await page.getByRole("button", { name: "Create investigation" }).click();
  await page.waitForURL(/\/investigations\/[^/?#]+$/);
  const last = new URL(page.url()).pathname.split("/").pop() ?? "";
  const id = decodeURIComponent(last);
  expect(id).not.toBe("");
  created.push(id);
  return id;
}

/** Whatever happens, never leave a run dispatching agent work. 404 and 409 (already terminal) are fine. */
export async function cancelCreated(request: APIRequestContext): Promise<void> {
  const ids = created.splice(0);
  for (const id of ids) {
    const res = await request.post(`/api/v1/investigations/${encodeURIComponent(id)}/cancel`);
    expect([200, 404, 409]).toContain(res.status());
  }
}

/** Waits for the header status badge. It reads the badge text, so pass the API status (COMPLETED, PARTIAL, ...). */
export async function waitForInvestigationStatus(page: Page, status: string, timeoutMs = 90_000): Promise<void> {
  await expect(page.getByTestId("investigation-status")).toContainText(status, { timeout: timeoutMs });
}

/** One story-card step. */
export function storyStep(page: Page, stepId: string): Locator {
  return page.getByTestId("story-card").locator(`[data-step-id="${stepId}"]`);
}

export async function waitForStep(page: Page, stepId: string, status: StepStatus, timeoutMs = 30_000): Promise<void> {
  await expect(storyStep(page, stepId)).toHaveAttribute("data-step-status", status, { timeout: timeoutMs });
}

/** The status badge of one finding row on the Findings tab. */
export function findingStatus(page: Page, findingId: string): Locator {
  return page
    .locator(`[data-testid="finding-row"][data-finding-id="${findingId}"]`)
    .locator('[data-testid="finding-status"]');
}

export async function openTab(page: Page, tab: "findings" | "assessment" | "contradictions" | "evidence" | "graph"): Promise<void> {
  await page.getByTestId(`tab-${tab}`).click();
  await expect(page.getByTestId(`tab-panel-${tab}`)).toBeVisible();
}

// --- reads through the real API, to resolve server-generated ids ----------------------------

export interface ApiFinding {
  id: string;
  status: string;
  about: string[];
  source_node_id: string;
  evidence: { evidence_id: string }[];
}

export async function apiFindings(request: APIRequestContext, investigationId: string): Promise<ApiFinding[]> {
  const res = await request.get(`/api/v1/investigations/${encodeURIComponent(investigationId)}/findings`);
  expect(res.status()).toBe(200);
  const body = (await res.json()) as { findings?: ApiFinding[] };
  return body.findings ?? [];
}

// --- retraction -------------------------------------------------------------------------------

/** Retracts one evidence item from the Evidence tab through the confirm dialog. The run must be terminal. */
export async function retractEvidence(page: Page, evidenceId: string): Promise<void> {
  await openTab(page, "evidence");
  const row = page.locator(`[data-testid="evidence-row"][data-evidence-id="${evidenceId}"]`);
  await expect(row).toBeVisible();
  await row.getByTestId("retract-evidence").click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog.getByText("Retract evidence?")).toBeVisible();
  const done = page.waitForResponse(
    (r) => r.url().endsWith(`/evidence/${evidenceId}/retract`) && r.request().method() === "POST",
  );
  await dialog.getByRole("button", { name: "Retract evidence" }).click();
  expect([200, 201]).toContain((await done).status());
  await expect(dialog).toHaveCount(0);
}

// --- transition log ---------------------------------------------------------------------------
// Replay runs finish in a couple of seconds, so polling the DOM can miss a RUNNING chip or a step
// turning done. `watchUi` installs a MutationObserver before the app loads and records every state
// each agent chip and story step passes through; `readUiLog` reads it back.

export interface ChipSample {
  agent: string;
  state: string;
  t: number;
}
export interface StepSample {
  id: string;
  status: string;
  t: number;
}
export interface UiLog {
  chips: ChipSample[];
  steps: StepSample[];
}

declare global {
  interface Window {
    __nexusUi?: UiLog;
  }
}

/** Call BEFORE `startRun`: the init script runs on the first navigation. */
export async function watchUi(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const log = { chips: [], steps: [] } as { chips: { agent: string; state: string; t: number }[]; steps: { id: string; status: string; t: number }[] };
    window.__nexusUi = log;
    const lastChip = new Map<string, string>();
    const lastStep = new Map<string, string>();
    const scan = () => {
      const t = Date.now();
      document.querySelectorAll<HTMLElement>('[data-testid="task-row"]').forEach((row) => {
        const agent = row.dataset.agent;
        const state = row.querySelector<HTMLElement>('[data-testid="task-chip"]')?.dataset.state;
        if (!agent || !state || lastChip.get(agent) === state) return;
        lastChip.set(agent, state);
        log.chips.push({ agent, state, t });
      });
      document.querySelectorAll<HTMLElement>('[data-testid="story-card"] [data-step-id]').forEach((li) => {
        const id = li.dataset.stepId;
        const status = li.dataset.stepStatus;
        if (!id || !status || lastStep.get(id) === status) return;
        lastStep.set(id, status);
        log.steps.push({ id, status, t });
      });
    };
    new MutationObserver(scan).observe(document, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ["data-state", "data-step-status", "data-agent"],
    });
  });
}

export async function readUiLog(page: Page): Promise<UiLog> {
  return page.evaluate(() => window.__nexusUi ?? { chips: [], steps: [] });
}

/** The distinct consecutive states one agent's chip showed, in order. */
export function chipStates(log: UiLog, agent: string): string[] {
  return log.chips.filter((c) => c.agent === agent).map((c) => c.state);
}
