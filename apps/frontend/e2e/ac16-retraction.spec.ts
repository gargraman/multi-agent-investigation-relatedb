/**
 * AC16-p (S5 spec §13): given a completed `retraction` run, after retracting ev-sig-RLY in the UI:
 * both relay-log findings and the assessment show NEEDS_REVIEW, the CHARLIE-DELTA finding (its own
 * evidence, ev-sig-IND) does not, the hidden-link callout reports the ALPHA path removed while the DELTA
 * path still stands, the timeline has exactly one `evidence.retracted` event, and the story's "link gone"
 * step is done.
 * Finding ids are server-generated, so they are resolved through the findings API before the retraction.
 * Needs a replay-mode stack: `make e2e-ui`.
 */
import { expect, test } from "@playwright/test";

import {
  REPLAY_ENABLED,
  REPLAY_SKIP_REASON,
  apiFindings,
  cancelCreated,
  findingStatus,
  openTab,
  retractEvidence,
  startRun,
  waitForInvestigationStatus,
  waitForStep,
} from "./helpers/run";

test.skip(!REPLAY_ENABLED, REPLAY_SKIP_REASON);
test.afterEach(({ request }) => cancelCreated(request));

test("AC16-p: retracting ev-sig-RLY marks what it touched and nothing else", async ({ page, request }) => {
  const id = await startRun(page, "retraction");
  await waitForInvestigationStatus(page, "COMPLETED");

  const all = await apiFindings(request, id);
  const cites = (evidenceId: string) => all.filter((f) => f.evidence.some((e) => e.evidence_id === evidenceId));
  const relay = cites("ev-sig-RLY").map((f) => f.id);
  const independent = cites("ev-sig-IND").map((f) => f.id);
  expect(relay, "findings citing ev-sig-RLY").toHaveLength(2);
  expect(independent.length, "findings citing ev-sig-IND (CHARLIE-DELTA)").toBeGreaterThanOrEqual(1);
  expect(relay.filter((r) => independent.includes(r))).toEqual([]);

  // Before: the ALPHA -> CHARLIE -> BRAVO path stands and the relay story step is waiting on the operator.
  await expect(
    page.locator('[data-testid="hidden-link"][data-state="active"]').filter({ hasText: "Subject ALPHA → Subject CHARLIE → Subject BRAVO" }),
  ).toBeVisible();
  await waitForStep(page, "retract-relay", "waiting_operator");

  await retractEvidence(page, "ev-sig-RLY");

  // Findings tab.
  await openTab(page, "findings");
  for (const fid of relay) await expect(findingStatus(page, fid)).toHaveAttribute("data-status", "NEEDS_REVIEW");
  for (const fid of independent) await expect(findingStatus(page, fid)).not.toHaveAttribute("data-status", "NEEDS_REVIEW");

  // Assessment.
  await openTab(page, "assessment");
  await expect(page.getByTestId("assessment-status")).toHaveAttribute("data-status", "NEEDS_REVIEW");

  // Callout (FR-527, per path): the ALPHA path gets its own removed note naming the evidence, and the
  // DELTA path, which ev-sig-RLY never touched, still stands as an active card.
  const removed = page.locator('[data-testid="hidden-link"][data-state="removed"]');
  await expect(removed).toHaveCount(1);
  await expect(removed).toContainText("Subject ALPHA → Subject CHARLIE → Subject BRAVO");
  await expect(removed).toContainText("Path removed by retraction of ev-sig-RLY");
  await expect(
    page.locator('[data-testid="hidden-link"][data-state="active"]').filter({ hasText: "Subject DELTA → Subject CHARLIE → Subject BRAVO" }),
  ).toBeVisible();

  // Timeline: exactly one retraction event.
  await expect(page.locator('[data-testid="timeline-event"][data-type="evidence.retracted"]')).toHaveCount(1);

  // Story: the absent-step is proven.
  await waitForStep(page, "link-gone", "done");
});
