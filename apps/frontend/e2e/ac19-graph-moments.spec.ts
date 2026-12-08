/**
 * AC19-p (S5 spec §13): the four graph moments, each on a live run in the UI.
 *   I4  baseline       the hidden-link callout shows ALPHA -> CHARLIE -> BRAVO
 *   I1  baseline       the provenance drawer opens from the assessment with >= 1 finding and >= 1 evidence
 *   I3  contradiction  the Contradictions tab shows the ENT-ALPHA pair
 *   I2  retraction     retracting ev-sig-RLY shows the impact set
 * Needs a replay-mode stack: `make e2e-ui`.
 */
import { expect, test } from "@playwright/test";

import {
  REPLAY_ENABLED,
  REPLAY_SKIP_REASON,
  apiFindings,
  cancelCreated,
  openTab,
  retractEvidence,
  startRun,
  waitForInvestigationStatus,
} from "./helpers/run";

test.skip(!REPLAY_ENABLED, REPLAY_SKIP_REASON);
test.afterEach(({ request }) => cancelCreated(request));

test("AC19-p I4: the callout shows ALPHA -> CHARLIE -> BRAVO", async ({ page }) => {
  await startRun(page, "baseline-corroboration");
  await waitForInvestigationStatus(page, "COMPLETED");
  const callout = page.getByTestId("hidden-link").filter({ hasText: "Subject ALPHA → Subject CHARLIE → Subject BRAVO" });
  await expect(callout).toBeVisible();
  await expect(callout).toHaveAttribute("data-state", "active");
});

test("AC19-p I1: the provenance drawer opens from the assessment with findings and evidence", async ({ page }) => {
  await startRun(page, "baseline-corroboration");
  await waitForInvestigationStatus(page, "COMPLETED");
  await openTab(page, "assessment");
  await expect(page.getByTestId("assessment")).toBeVisible();
  await page.getByTestId("provenance-link").first().click();

  const drawer = page.getByTestId("provenance-drawer");
  await expect(drawer).toBeVisible();
  await expect(drawer.getByTestId("provenance-finding").first()).toBeVisible();
  await expect(drawer.getByTestId("provenance-evidence").first()).toBeVisible();
});

test("AC19-p I3: the Contradictions tab shows the ENT-ALPHA pair", async ({ page }) => {
  const id = await startRun(page, "contradiction");
  await waitForInvestigationStatus(page, "COMPLETED");
  await page.goto(`/investigations/${encodeURIComponent(id)}?tab=contradictions&entity=ENT-ALPHA`);
  await expect(page.getByTestId("tab-panel-contradictions")).toBeVisible();
  await expect(page.getByTestId("contradiction-pair").first()).toBeVisible();
});

test("AC19-p I2: retracting ev-sig-RLY shows the impact set", async ({ page, request }) => {
  const id = await startRun(page, "retraction");
  await waitForInvestigationStatus(page, "COMPLETED");
  const relay = (await apiFindings(request, id)).filter((f) => f.evidence.some((e) => e.evidence_id === "ev-sig-RLY"));
  expect(relay.length).toBeGreaterThanOrEqual(1);

  await retractEvidence(page, "ev-sig-RLY");

  const impact = page.getByTestId("retraction-impact");
  await expect(impact).toBeVisible();
  await expect(impact).toContainText("ev-sig-RLY");
  for (const f of relay) await expect(impact).toContainText(f.id);
});
