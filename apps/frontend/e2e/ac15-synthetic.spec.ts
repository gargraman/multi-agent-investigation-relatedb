/**
 * AC15-p (S5 spec §13): the synthetic banner is visible on the create, list, detail and about pages;
 * a finding row and the assessment show SYNTHETIC. Needs a replay-mode stack: `make e2e-ui`.
 */
import { expect, test } from "@playwright/test";

import {
  REPLAY_ENABLED,
  REPLAY_SKIP_REASON,
  cancelCreated,
  openTab,
  startRun,
  waitForInvestigationStatus,
} from "./helpers/run";

test.skip(!REPLAY_ENABLED, REPLAY_SKIP_REASON);
test.afterEach(({ request }) => cancelCreated(request));

test("AC15-p: banner on every page; findings and the assessment say SYNTHETIC", async ({ page }) => {
  const banner = page.getByTestId("synthetic-banner");

  for (const path of ["/", "/investigations", "/about"]) {
    await page.goto(path);
    await expect(banner, `banner on ${path}`).toBeVisible();
    await expect(banner).toContainText("SYNTHETIC DATA");
  }

  await startRun(page, "baseline-corroboration");
  await expect(banner, "banner on the detail page").toBeVisible();
  await waitForInvestigationStatus(page, "COMPLETED");
  await expect(banner).toBeVisible();

  const row = page.getByTestId("finding-row").first();
  await expect(row).toBeVisible();
  await expect(row).toContainText("SYNTHETIC");

  await openTab(page, "assessment");
  const assessment = page.getByTestId("assessment");
  await expect(assessment).toBeVisible();
  await expect(assessment).toContainText("SYNTHETIC");
});
