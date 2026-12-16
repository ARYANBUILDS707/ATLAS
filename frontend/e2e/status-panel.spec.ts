import { expect, type Page, test } from "@playwright/test";

const API = `http://localhost:${process.env.ATLAS_E2E_API_PORT ?? 8101}/api/v1`;
const READY = /\/api\/v1\/health\/ready$/;

const open = async (page: Page, path = "/") => {
  await page.goto(path);
  await page.getByTestId("system-status-button").click();
  return page.getByTestId("validation-details");
};

test("backend unavailable: the panel says so, shows no stale results, and recovers by itself", async ({ page }) => {
  await page.route("**/api/v1/**", (route) => route.abort());
  const panel = await open(page);
  await expect(page.getByTestId("health-backend")).toHaveAttribute("data-state", "error");
  await expect(page.getByTestId("health-notice")).toContainText("cannot be reached");
  await expect(panel.getByTestId("validation-summary")).toContainText("Unavailable");
  await expect(panel).not.toContainText("PARTIAL");
  await expect(page.getByTestId("capabilities-empty")).toContainText("unavailable");
  await expect(page.getByTestId("capability-row")).toHaveCount(0);
  await page.getByTestId("status-evaluation-fold").locator("summary").click();
  await expect(page.getByTestId("status-evaluation-empty")).toContainText("unreachable");

  await page.unroute("**/api/v1/**");
  await expect(page.getByTestId("health-backend")).toHaveAttribute("data-state", "ok", { timeout: 15_000 });
  await expect(page.getByTestId("health-database")).toHaveAttribute("data-state", "ok", { timeout: 15_000 });
  await expect(page.getByTestId("capability-row")).toHaveCount(7, { timeout: 15_000 });
  await expect(panel.getByTestId("validation-summary")).toContainText("FAILED");
  await expect(page.getByTestId("health-notice")).toHaveCount(0);
});

test("database unavailable: service stays connected, database is flagged, recorded results still load", async ({ page }) => {
  await page.route(READY, (route) => route.fulfill({
    status: 503, contentType: "application/json", body: JSON.stringify({ status: "not_ready", checks: { database: "error" } }),
  }));
  const panel = await open(page);
  await expect(page.getByTestId("health-backend")).toHaveAttribute("data-state", "ok");
  await expect(page.getByTestId("health-database")).toHaveAttribute("data-state", "error");
  await expect(page.getByTestId("health-notice")).toContainText("database is not ready");
  await expect(page.getByTestId("capability-row")).toHaveCount(7);
  await expect(panel.getByTestId("validation-summary")).toContainText("FAILED");

  await page.unroute(READY);
  await expect(page.getByTestId("health-database")).toHaveAttribute("data-state", "ok", { timeout: 15_000 });
  await expect(page.getByTestId("health-notice")).toHaveCount(0);
});

test("empty database: health is ready and the panel is unaffected by there being no investigations", async ({ page }) => {
  await page.route(/\/api\/v1\/cases\?/, (route) => route.fulfill({
    status: 200, contentType: "application/json", body: JSON.stringify({ items: [], total: 0 }),
  }));
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const panel = await open(page);
  await expect(page.getByTestId("health-database")).toHaveAttribute("data-state", "ok");
  await expect(page.getByTestId("health-notice")).toHaveCount(0);
  await expect(page.getByTestId("capability-row")).toHaveCount(7);
  await expect(panel.getByTestId("validation-summary")).toContainText("NOT MET");
  expect(errors).toEqual([]);
});

test("capability marks come from verification metadata and a failing suite changes them", async ({ page }) => {
  await page.route(/\/api\/v1\/evaluation\/summary$/, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.engineering_tests.suites[1].failed = 2; // Backend API and jobs
    await route.fulfill({ response, json: body });
  });
  await open(page);
  await expect(page.getByTestId("capabilities")).toContainText("Tested failing");
  await expect(page.getByTestId("capabilities")).toContainText("Built");
});

test("displayed evaluation values equal the recorded results", async ({ page, request }) => {
  const summary = await (await request.get(`${API}/evaluation/summary`)).json();
  const pct = (r: number) => `${Math.round(r * 100)}%`;
  const panel = await open(page, "/research");
  await expect(page.getByTestId("status-evaluation")).toBeVisible();

  const cards = page.getByTestId("eval-attribution");
  await expect(cards).toHaveCount(summary.attribution.length);
  for (const [i, set] of summary.attribution.entries()) {
    const card = cards.nth(i);
    await expect(card).toContainText(set.name);
    const atlas = set.ranking.ATLAS;
    const text = (await card.innerText()).replace(/\s+/g, "");
    expect(text).toContain(`Recall@1${pct(atlas.recall_at_1.rate)}${atlas.recall_at_1.count}/${atlas.recall_at_1.of}cases`);
    expect(text).toContain(`Recall@3${pct(atlas.recall_at_3.rate)}${atlas.recall_at_3.count}/${atlas.recall_at_3.of}cases`);
    expect(text).toContain(`${set.false_supported_lead.count}/${set.false_supported_lead.of}of${set.cases}cases`);
  }

  const detection = page.getByTestId("eval-detection");
  for (const set of summary.detection) {
    const row = set.rows.find((r: { detector: string }) => r.detector.startsWith("Classical dark-region")) ?? set.rows[0];
    await expect(detection).toContainText(set.dataset);
    if (set.labelled_oil_pixels === 0) {
      await expect(detection.getByTestId("eval-detection-lookalike")).toContainText(pct(row.lookalike_false_positive_fraction));
      await expect(detection.getByTestId("eval-detection-lookalike")).toContainText("no labelled oil");
    } else {
      const block = detection.getByTestId("eval-detection-set").filter({ hasText: set.dataset });
      const text = (await block.innerText()).replace(/\s+/g, "");
      expect(text).toContain(`IoU${row.iou.toFixed(2)}`);
      expect(text).toContain(`Precision${row.precision.toFixed(2)}`);
      expect(text).toContain(`Recall${row.recall.toFixed(2)}`);
    }
  }
  expect(await detection.getByTestId("eval-detection-lookalike").count()).toBe(
    summary.detection.filter((s: { labelled_oil_pixels: number | null }) => s.labelled_oil_pixels === 0).length);

  const seed = (await page.getByTestId("eval-seed").innerText()).replace(/\s+/g, "");
  for (const [name, t] of Object.entries(summary.sensitivity.totals) as [string, { decision_changed: number; cases: number }][]) {
    if (name.startsWith("seed_")) expect(seed).toContain(`Seed${name.replace("seed_", "")}vsbaseline${t.decision_changed}/${t.cases}`);
  }
  await expect(panel).toBeVisible();
});

test("operator panel is concise: evaluation charts stay collapsed until opened", async ({ page }) => {
  const panel = await open(page, "/");
  await expect(page.getByTestId("status-evaluation-fold")).not.toHaveAttribute("open", "");
  await expect(page.getByTestId("eval-attribution").first()).toBeHidden();
  await expect(page.getByTestId("capability-row")).toHaveCount(7);
  await expect(panel).toContainText("PARTIAL");
  for (const id of ["status-failed-criteria", "status-limitations", "status-methodology", "status-verification", "status-detailed-results"]) {
    await expect(page.getByTestId(id)).not.toHaveAttribute("open", "");
  }
});
