/**
 * AC9-p (S5 spec §13): given a completed `contradiction` run, both ALPHA findings show DISPUTED in
 * Findings and appear as a pair in Contradictions. The two findings are the GEOINT placements of
 * ENT-ALPHA (ev-geo-003 and ev-geo-008); their ids are server-generated, so they are resolved through
 * the findings API and then asserted in the UI. Needs a replay-mode stack: `make e2e-ui`.
 */
import { expect, test } from "@playwright/test";

import {
  REPLAY_ENABLED,
  REPLAY_SKIP_REASON,
  apiFindings,
  cancelCreated,
  findingStatus,
  startRun,
  waitForInvestigationStatus,
} from "./helpers/run";

test.skip(!REPLAY_ENABLED, REPLAY_SKIP_REASON);
test.afterEach(({ request }) => cancelCreated(request));

test("AC9-p: both ALPHA findings are DISPUTED and appear as a pair in Contradictions", async ({ page, request }) => {
  const id = await startRun(page, "contradiction");
  await waitForInvestigationStatus(page, "COMPLETED");

  const alpha = (await apiFindings(request, id)).filter(
    (f) => f.source_node_id === "geoint-agent" && f.about.includes("ENT-ALPHA"),
  );
  expect(alpha, "GEOINT findings about ENT-ALPHA").toHaveLength(2);
  const [a, b] = alpha.map((f) => f.id) as [string, string];

  // Findings tab is the default.
  for (const fid of [a, b]) await expect(findingStatus(page, fid)).toHaveAttribute("data-status", "DISPUTED");

  // Contradictions tab, deep-linked to ENT-ALPHA.
  await page.goto(`/investigations/${encodeURIComponent(id)}?tab=contradictions&entity=ENT-ALPHA`);
  const pair = page
    .getByTestId("contradiction-pair")
    .filter({ has: page.locator(`[data-finding-id="${a}"]`) })
    .filter({ has: page.locator(`[data-finding-id="${b}"]`) });
  await expect(pair).toHaveCount(1);
});
