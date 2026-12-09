/**
 * Story-b (S5 spec §13): with GEOINT stopped, the baseline story card ends with the GEOINT and
 * hidden-link steps failed and a PARTIAL note, and no step shows done without its data.
 *
 * `sigint-contact` and `provenance` do not depend on GEOINT, so whether they are done depends on what
 * this run actually produced (e.g. whether analysis ran). Their assertions are data-conditional, read
 * through the real API: done means the matching data is observable, and otherwise the step is failed
 * with the PARTIAL reason, never done.
 *
 * Staged: `make e2e-ui-staged` recreates the orchestrator with compose.staged.yaml (task deadline
 * 45 s, so PARTIAL lands in about 90 s) and stops geoint-agent BEFORE this spec runs, then restores
 * the stack. Skipped otherwise (NEXUS_E2E_STAGED=1 is set by that target).
 */
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import {
  REPLAY_ENABLED,
  REPLAY_SKIP_REASON,
  apiFindings,
  cancelCreated,
  startRun,
  storyStep,
  waitForInvestigationStatus,
  waitForStep,
} from "../helpers/run";

test.skip(!REPLAY_ENABLED, REPLAY_SKIP_REASON);
test.skip(process.env.NEXUS_E2E_STAGED !== "1", "needs GEOINT stopped: run `make e2e-ui-staged`");
test.afterEach(({ request }) => cancelCreated(request));

const SCENARIO = "baseline-corroboration";

/** Once the run has ended, every step of this story (no operator step) settles on done or failed. */
async function settledStatus(page: Page, stepId: string): Promise<string> {
  const step = storyStep(page, stepId);
  await expect(step).toHaveAttribute("data-step-status", /^(done|failed)$/, { timeout: 30_000 });
  return (await step.getAttribute("data-step-status")) ?? "";
}

/** Handle id -> person id, from the scenario manifest the API serves. */
async function usedByMap(request: APIRequestContext): Promise<Map<string, string>> {
  const res = await request.get("/api/v1/scenarios");
  expect(res.status()).toBe(200);
  const body = (await res.json()) as { items: { id: string; entities: { id: string; used_by?: string | null }[] }[] };
  const scenario = body.items.find((sc) => sc.id === SCENARIO);
  expect(scenario, `scenario ${SCENARIO} listed`).toBeTruthy();
  return new Map(scenario!.entities.filter((e) => e.used_by).map((e) => [e.id, e.used_by!]));
}

test("Story-b: GEOINT down ends PARTIAL, GEOINT and hidden-link steps fail with a PARTIAL reason", async ({ page, request }) => {
  const id = await startRun(page, SCENARIO);
  await waitForInvestigationStatus(page, "PARTIAL", 200_000);
  await expect(page.getByTestId("story-run-note")).toContainText("PARTIAL");

  // Steps whose data needs GEOINT: failed, with the reason shown. Never done.
  for (const stepId of ["geoint-charlie", "geoint-bravo", "hidden-link"]) {
    await waitForStep(page, stepId, "failed");
    await expect(storyStep(page, stepId)).toContainText("PARTIAL");
    await expect(storyStep(page, stepId)).not.toHaveAttribute("data-step-status", "done");
  }

  // sigint-contact: done only if a committed sigint-agent finding is about ALPHA and CHARLIE (a handle
  // counts as the person it is used by, as on the card).
  const usedBy = await usedByMap(request);
  const people = (about: string[]) => new Set(about.flatMap((x) => [x, usedBy.get(x) ?? x]));
  const findings = await apiFindings(request, id);
  const contact = findings.some(
    (f) => f.source_node_id === "sigint-agent" && ["ENT-ALPHA", "ENT-CHARLIE"].every((e) => people(f.about).has(e)),
  );
  const contactStatus = await settledStatus(page, "sigint-contact");
  if (contactStatus === "done") {
    expect(contact, "sigint-contact is done, so a sigint-agent finding about ALPHA and CHARLIE exists").toBe(true);
  } else {
    expect(contact, "sigint-contact is not done, so no such finding may exist").toBe(false);
    await expect(storyStep(page, "sigint-contact")).toContainText("PARTIAL");
  }

  // provenance: done only if the run has an assessment and its provenance traces a finding to evidence.
  const asm = await request.get(`/api/v1/investigations/${encodeURIComponent(id)}/assessment`);
  expect([200, 404], "assessment read").toContain(asm.status());
  let traced = false;
  if (asm.status() === 200) {
    const { assessment_id } = (await asm.json()) as { assessment_id: string };
    const prov = await request.get(`/api/v1/assessments/${encodeURIComponent(assessment_id)}/provenance`);
    expect(prov.status()).toBe(200);
    const body = (await prov.json()) as { findings: { evidence: unknown[] }[] };
    traced = body.findings.some((f) => f.evidence.length > 0);
  }
  const provStatus = await settledStatus(page, "provenance");
  if (provStatus === "done") {
    expect(traced, "provenance is done, so the assessment exists and traces to evidence").toBe(true);
  } else {
    expect(traced, "provenance is not done, so no traceable assessment may exist").toBe(false);
    await expect(storyStep(page, "provenance")).toContainText("PARTIAL");
  }
});
