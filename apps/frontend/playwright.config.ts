import { defineConfig, devices } from "@playwright/test";

/**
 * E2E against a REAL running stack (no mocks). BASE_URL defaults to the Compose frontend.
 *   BASE_URL=http://localhost:3000 npm run test:e2e
 *
 * Two projects (S5 FR-551):
 *   chromium  every spec except e2e/staged/**, against the replay stack, unpaced   (`make e2e-ui`)
 *   staged    e2e/staged/** (Story-a paced, Story-b with GEOINT stopped), 240 s each (`make e2e-ui-staged`)
 * The staged specs need a stack the make target sets up and restores, so they also skip themselves
 * unless NEXUS_E2E_STAGED=1.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  // One shared stack and one investigation at a time: replay timing stays deterministic.
  workers: 1,
  expect: { timeout: 15_000 },
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      testIgnore: "**/staged/**",
      timeout: 120_000,
      use: { ...devices["Desktop Chrome"] },
    },
    {
      name: "staged",
      testMatch: "**/staged/**/*.spec.ts",
      timeout: 240_000,
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
