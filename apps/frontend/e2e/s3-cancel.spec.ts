/**
 * FR-150 (S3b): the operator cancels a running investigation from the UI.
 * Runs against a REAL stack at BASE_URL (default http://localhost:3000). No route mocking.
 *
 * Skipped unless NEXUS_E2E_REPLAY=1: this spec creates an investigation, which on a live-LLM stack
 * means real OpenAI calls. Set the flag only when the stack runs in replay mode.
 *
 * Needs paced replay so the investigation is still non-terminal when Cancel is clicked. Its home is
 * `make e2e-ui-staged`, which runs it (`--project chromium -g FR-150`) right after Story-a, while the
 * agents are on compose.demo.yaml (4 s per replay call: a run cannot end before two sequential calls,
 * collection then analysis, about 8 s or more, and this spec cancels about 1-2 s after creating it).
 * The target restores the stack on exit. `make e2e-ui` excludes it (unpaced, a run can end first).
 */
import { expect, test } from "@playwright/test";

const SCENARIO = "baseline-corroboration";

test.skip(process.env.NEXUS_E2E_REPLAY !== "1", "needs a replay-mode stack: set NEXUS_E2E_REPLAY=1");

// Whatever happens after creation, never leave the investigation running (it would keep
// dispatching agent work). 409 (already terminal) and 404 are fine.
let createdId: string | null = null;

test.afterEach(async ({ request }) => {
  if (!createdId) return;
  const id = createdId;
  createdId = null;
  const res = await request.post(`/api/v1/investigations/${encodeURIComponent(id)}/cancel`);
  expect([200, 404, 409]).toContain(res.status());
});

test("FR-150: operator cancels a running investigation from the UI", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Scenario").selectOption(SCENARIO);

  const created = page.waitForResponse(
    (r) => r.url().endsWith("/api/v1/investigations") && r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Create investigation" }).click();
  const inv = (await (await created).json()) as { id: string };
  createdId = inv.id;
  await expect(page).toHaveURL(new RegExp(`/investigations/${encodeURIComponent(inv.id)}$`));

  const status = page.getByTestId("investigation-status");
  await expect(status).toContainText(/CREATED|RUNNING/);

  // Cancel opens a confirm dialog; nothing is sent until it is confirmed.
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog.getByText("Cancel investigation?")).toBeVisible();

  const cancelled = page.waitForResponse(
    (r) => r.url().endsWith(`/api/v1/investigations/${inv.id}/cancel`) && r.request().method() === "POST",
  );
  await dialog.getByRole("button", { name: "Cancel investigation" }).click();
  const res = await cancelled;
  expect(res.status()).toBe(200);
  expect(await res.json()).toMatchObject({ id: inv.id, status: "CANCELLED" });

  await expect(status).toContainText("CANCELLED");
  await expect(page.getByTestId("cancel-context")).toHaveText(/Context close(d| pending)/);
  await expect(page.getByRole("button", { name: "Cancel", exact: true })).toHaveCount(0);
});
