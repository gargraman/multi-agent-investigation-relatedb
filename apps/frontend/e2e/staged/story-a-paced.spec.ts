/**
 * Story-a (S5 spec §13): under demo pacing (4 s per replay call) the baseline story card's steps are
 * seen turning done one at a time, at least two distinct moments, and "Show me" on the last step opens
 * the hidden-link callout.
 *
 * Staged: needs the agents recreated with compose.demo.yaml, which `make e2e-ui-staged` does and
 * restores. Skipped otherwise (NEXUS_E2E_STAGED=1 is set by that target).
 */
import { expect, test } from "@playwright/test";

import {
  REPLAY_ENABLED,
  REPLAY_SKIP_REASON,
  cancelCreated,
  readUiLog,
  startRun,
  storyStep,
  waitForInvestigationStatus,
  waitForStep,
  watchUi,
} from "../helpers/run";

test.skip(!REPLAY_ENABLED, REPLAY_SKIP_REASON);
test.skip(process.env.NEXUS_E2E_STAGED !== "1", "needs the paced stack: run `make e2e-ui-staged`");
test.afterEach(({ request }) => cancelCreated(request));

const STEPS = ["sigint-contact", "geoint-charlie", "geoint-bravo", "provenance", "hidden-link"] as const;

test("Story-a: steps turn done at distinct moments; Show me opens the hidden-link callout", async ({ page }) => {
  await watchUi(page);
  await startRun(page, "baseline-corroboration");
  await waitForInvestigationStatus(page, "COMPLETED", 180_000);
  for (const s of STEPS) await waitForStep(page, s, "done");

  // First moment each step was seen done, from the in-page observer.
  const log = await readUiLog(page);
  const firstDone = new Map<string, number>();
  for (const s of log.steps) if (s.status === "done" && !firstDone.has(s.id)) firstDone.set(s.id, s.t);
  const moments = STEPS.map((s) => firstDone.get(s)).filter((t): t is number => t !== undefined);
  expect(moments, `steps seen done: ${[...firstDone.keys()].join(", ")}`).toHaveLength(STEPS.length);
  const spreadMs = Math.max(...moments) - Math.min(...moments);
  expect(spreadMs, `done moments (ms from first): ${moments.map((t) => t - Math.min(...moments)).join(", ")}`).toBeGreaterThanOrEqual(2000);

  // Show me on the last step.
  await storyStep(page, "hidden-link").getByRole("button", { name: "Show me" }).click();
  const callout = page.getByTestId("hidden-link").filter({ hasText: "Subject ALPHA → Subject CHARLIE → Subject BRAVO" });
  await expect(callout).toBeVisible();
});
