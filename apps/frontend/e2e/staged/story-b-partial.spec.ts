/**
 * Story-b (S5 spec §13): with GEOINT stopped, the baseline story card ends with the GEOINT and
 * hidden-link steps failed and a PARTIAL note, and no step shows done without its data.
 *
 * Staged: `make e2e-ui-staged` recreates the orchestrator with compose.staged.yaml (task deadline
 * 45 s, so PARTIAL lands in about 90 s) and stops geoint-agent BEFORE this spec runs, then restores
 * the stack. Skipped otherwise (NEXUS_E2E_STAGED=1 is set by that target).
 */
import { expect, test } from "@playwright/test";

import {
  REPLAY_ENABLED,
  REPLAY_SKIP_REASON,
  cancelCreated,
  startRun,
  storyStep,
  waitForInvestigationStatus,
  waitForStep,
} from "../helpers/run";

test.skip(!REPLAY_ENABLED, REPLAY_SKIP_REASON);
test.skip(process.env.NEXUS_E2E_STAGED !== "1", "needs GEOINT stopped: run `make e2e-ui-staged`");
test.afterEach(({ request }) => cancelCreated(request));

test("Story-b: GEOINT down ends PARTIAL, GEOINT and hidden-link steps fail with a PARTIAL reason", async ({ page }) => {
  await startRun(page, "baseline-corroboration");
  await waitForInvestigationStatus(page, "PARTIAL", 200_000);
  await expect(page.getByTestId("story-run-note")).toContainText("PARTIAL");

  // Steps whose data needs GEOINT: failed, with the reason shown. Never done.
  for (const id of ["geoint-charlie", "geoint-bravo", "hidden-link"]) {
    await waitForStep(page, id, "failed");
    await expect(storyStep(page, id)).toContainText("PARTIAL");
    await expect(storyStep(page, id)).not.toHaveAttribute("data-step-status", "done");
  }
});
