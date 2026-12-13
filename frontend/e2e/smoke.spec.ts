import { expect, test } from "@playwright/test";

test("shell shows real backend and database status and an offline map", async ({ page }) => {
  const requested: string[] = [];
  const pageErrors: string[] = [];
  page.on("request", (request) => requested.push(request.url()));
  page.on("pageerror", (error) => pageErrors.push(error.message));

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "ATLAS" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
  await expect(page.getByTestId("status-backend")).toHaveAttribute("data-state", "ok");
  await expect(page.getByTestId("status-database")).toHaveAttribute("data-state", "ok");
  await expect(page.getByTestId("map")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await expect(page.locator("canvas.maplibregl-canvas")).toBeVisible();

  expect(requested.some((url) => url.endsWith("/api/v1/health/ready"))).toBe(true);
  const external = requested.filter((url) => {
    const { protocol, hostname } = new URL(url);
    return protocol.startsWith("http") && !["localhost", "127.0.0.1"].includes(hostname);
  });
  expect(external).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test("shows error states when API requests fail (simulated in the browser)", async ({ page }) => {
  await page.route("**/api/v1/**", (route) => route.abort());
  await page.goto("/");
  await expect(page.getByTestId("status-backend")).toHaveAttribute("data-state", "error");
  await expect(page.getByTestId("status-database")).toHaveAttribute("data-state", "unknown");
});
