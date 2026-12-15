import { execFileSync } from "node:child_process";

import { expect, test } from "@playwright/test";

// Stops and restarts the ATLAS database only. Opt in with ATLAS_E2E_OUTAGE=1.
test.skip(process.env.ATLAS_E2E_OUTAGE !== "1", "set ATLAS_E2E_OUTAGE=1 to run");

const compose = (...args: string[]) =>
  execFileSync("docker", ["compose", "-f", "../docker-compose.yml", ...args], { stdio: "pipe" });

test.afterAll(() => {
  compose("up", "-d", "--wait", "db");
});

test("database indicator fails during an outage and recovers", async ({ page }) => {
  const database = page.getByTestId("status-database");
  await page.goto("/investigations");
  await expect(database).toHaveAttribute("data-state", "ok");

  compose("stop", "db");
  await expect(database).toHaveAttribute("data-state", "error", { timeout: 20_000 });
  await expect(page.getByTestId("status-backend")).toHaveAttribute("data-state", "ok");

  compose("start", "db");
  await expect(database).toHaveAttribute("data-state", "ok", { timeout: 60_000 });
});
