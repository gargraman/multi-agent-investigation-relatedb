/**
 * AC8-p (S5 spec §13): on a baseline run the SIGINT chip is seen RUNNING and then COMPLETED, and the
 * analysis chip is seen WAITING before it runs. Matches on `data-state`, never on the chip text (the
 * TIMED_OUT chip reads "TIMED OUT"). The seven-state Vitest half lives in task-chip.test.tsx.
 *
 * Replay is fast (about 2 s a run), so the states come from a MutationObserver log, not from polling.
 * Needs a replay-mode stack: `make e2e-ui`.
 */
import { expect, test } from "@playwright/test";

import {
  REPLAY_ENABLED,
  REPLAY_SKIP_REASON,
  cancelCreated,
  chipStates,
  readUiLog,
  startRun,
  waitForInvestigationStatus,
  watchUi,
} from "./helpers/run";

test.skip(!REPLAY_ENABLED, REPLAY_SKIP_REASON);
test.afterEach(({ request }) => cancelCreated(request));

test("AC8-p: SIGINT chip RUNNING then COMPLETED, analysis chip WAITING before it runs", async ({ page }) => {
  await watchUi(page);
  await startRun(page, "baseline-corroboration");
  await waitForInvestigationStatus(page, "COMPLETED");

  const sigint = page.locator('[data-testid="task-row"][data-agent="sigint-agent"]').getByTestId("task-chip");
  const analysis = page.locator('[data-testid="task-row"][data-agent="analysis-agent"]').getByTestId("task-chip");
  await expect(sigint).toHaveAttribute("data-state", "COMPLETED");
  await expect(analysis).toHaveAttribute("data-state", "COMPLETED");

  const log = await readUiLog(page);
  const sig = chipStates(log, "sigint-agent");
  expect(sig, `SIGINT chip states seen: ${sig.join(" > ")}`).toContain("RUNNING");
  expect(sig.indexOf("RUNNING")).toBeLessThan(sig.lastIndexOf("COMPLETED"));

  const ana = chipStates(log, "analysis-agent");
  expect(ana, `analysis chip states seen: ${ana.join(" > ")}`).toContain("WAITING");
  if (ana.includes("RUNNING")) expect(ana.indexOf("WAITING")).toBeLessThan(ana.indexOf("RUNNING"));
  // It must not have run before SIGINT finished: WAITING is its first state.
  expect(ana[0]).toBe("WAITING");
});
