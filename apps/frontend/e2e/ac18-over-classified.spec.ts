/**
 * AC18-p (S5 spec §13): given a completed `over-classified` run: the Graph tab lists a DEMO-HIGH node,
 * the assessment shows the DEMO-MID ceiling, the story card's audit and exclusion steps are done (the
 * audit step reading "≥ 1 finding filtered above clearance" with the audited count under it), and neither
 * HDL-ALPHA-2 nor kestrel-alt appears anywhere in the Assessment tab. Needs a replay-mode stack: `make e2e-ui`.
 */
import { expect, test } from "@playwright/test";

import {
  REPLAY_ENABLED,
  REPLAY_SKIP_REASON,
  cancelCreated,
  openTab,
  startRun,
  storyStep,
  waitForInvestigationStatus,
  waitForStep,
} from "./helpers/run";

test.skip(!REPLAY_ENABLED, REPLAY_SKIP_REASON);
test.afterEach(({ request }) => cancelCreated(request));

test("AC18-p: over-classified evidence is filtered, audited and never reaches the assessment", async ({ page }) => {
  await startRun(page, "over-classified");
  await waitForInvestigationStatus(page, "COMPLETED");

  // Graph tab: the off-screen node list carries every node and its classification.
  await openTab(page, "graph");
  const high = page.locator('[data-testid="graph-node-list"] li[data-classification="DEMO-HIGH"]');
  await expect(high.first()).toBeAttached();

  // Assessment: ceiling DEMO-MID, and the restricted handle never appears.
  await openTab(page, "assessment");
  const assessment = page.getByTestId("assessment");
  await expect(assessment).toBeVisible();
  await expect(page.getByTestId("classification-ceiling").locator("[data-classification]")).toHaveAttribute(
    "data-classification",
    "DEMO-MID",
  );
  const panel = page.getByTestId("tab-panel-assessment");
  await expect(panel).not.toContainText("HDL-ALPHA-2");
  await expect(panel).not.toContainText("kestrel-alt");

  // Story card: audit and exclusion steps proven.
  await waitForStep(page, "audit-filtered", "done");
  await expect(storyStep(page, "audit-filtered")).toContainText("≥ 1 finding filtered above clearance");
  // The claim is backed on the card itself: the audited count (counts only, no ids).
  await expect(storyStep(page, "audit-filtered").getByTestId("story-step-detail")).toHaveText(
    /^\d+ findings? filtered above clearance for analysis-agent \(audited, counts only\)$/,
  );
  await waitForStep(page, "never-knew", "done");
});
