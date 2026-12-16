import { expect, test } from "@playwright/test";

test("shell shows real backend and database status and loads nothing from outside", async ({ page }) => {
  const requested: string[] = [];
  const pageErrors: string[] = [];
  page.on("request", (request) => requested.push(request.url()));
  page.on("pageerror", (error) => pageErrors.push(error.message));

  await page.goto("/research?section=detection");
  await expect(page.getByRole("heading", { name: "ATLAS" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeVisible();
  await expect(page.getByTestId("section-detection")).toHaveAttribute("aria-current", "step");
  await expect(page.getByTestId("status-backend")).toHaveAttribute("data-state", "ok");
  await expect(page.getByTestId("status-database")).toHaveAttribute("data-state", "ok");
  // Maps appear once an investigation is chosen; without one the workspace asks for a choice.
  await expect(page.getByText("No investigation selected")).toBeVisible();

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

test("operator overview and reports load real stored data and offer research mode", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("overview")).toBeVisible();
  await expect(page.getByRole("link", { name: "Overview" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByTestId("overview-cases")).toBeVisible();
  await page.getByTestId("new-investigation-button").click();
  await expect(page.getByTestId("new-investigation")).toContainText("not built yet");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("validation-banner")).toContainText("Research prototype");
  await page.getByTestId("validation-banner").click();
  const details = page.getByTestId("validation-details");
  await expect(details).toContainText("Detection validation");
  await expect(details).toContainText("PARTIAL");
  await expect(details).toContainText("FAILED");
  await expect(details).toContainText("NOT MET");
  await expect(page.getByTestId("health-backend")).toHaveAttribute("data-state", "ok");
  await expect(page.getByTestId("health-database")).toHaveAttribute("data-state", "ok");
  await expect(page.getByTestId("capability-row")).toHaveCount(7);
  await expect(page.getByTestId("capabilities")).toContainText("Validation FAILED");
  await page.getByTestId("status-evaluation-fold").locator("summary").click();
  await expect(page.getByTestId("eval-attribution").first()).toContainText("Recall@1");
  await expect(page.getByTestId("eval-detection")).toContainText("IoU");
  await expect(page.getByTestId("eval-seed")).toContainText("Seed");
  await expect(page.getByTestId("status-failed-criteria")).toContainText("F03");
  await expect(page.getByTestId("status-limitations")).not.toHaveAttribute("open", "");
  await page.getByTestId("status-limitations").locator("summary").click();
  await expect(page.getByTestId("status-limitations")).toContainText("compatibility indices");
  const box = await details.boundingBox();
  expect(box!.width).toBeLessThanOrEqual(470);
  await page.getByTestId("status-close").click();
  await expect(details).toHaveCount(0);
  await page.getByTestId("system-status-button").click();
  await expect(details).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(details).toHaveCount(0);
  await page.getByRole("link", { name: "Reports" }).click();
  await expect(page.getByTestId("reports")).toBeVisible();
  await page.getByTestId("mode-switch").click();
  await expect(page).toHaveURL(/\/research/);
  await expect(page.getByTestId("case-panel")).toBeVisible();
});
