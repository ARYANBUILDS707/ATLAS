import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

// Real uploads, real jobs and real results from the synthetic development fixtures. Nothing is
// mocked. The evaluation truth directory is never read.
const FIXTURES = path.resolve(__dirname, "../../data/fixtures/dev");
const SHORTLISTING = "3b6da7f53ef1";
const SHORT_WINDOW = "8c2462d0787f"; // forcing does not cover the requested window
const SHOTS = path.resolve(__dirname, "../../docs/screenshots");

const file = (fixture: string, name: string) => path.join(FIXTURES, fixture, name);

// Research mode is organized in six sections; each control lives in one of them.
type SectionKey = "data" | "detection" | "reconstruction" | "vessels" | "drift" | "evaluation";
async function openData(page: Page) {
  await go(page, "data");
  await page.getByTestId("open-data-management").click();
  await expect(page.getByTestId("data-drawer")).toBeVisible();
}
async function closeData(page: Page) {
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("data-drawer")).toBeHidden();
}
const openSection = (page: Page, title: RegExp) => page.getByRole("button", { name: title }).first().click();
async function useLayers(page: Page) {
  await page.getByRole("button", { name: "Layers" }).click();
}

async function go(page: Page, key: SectionKey) {
  await page.getByTestId(`section-${key}`).click();
  await expect(page.getByTestId(`section-${key}`)).toHaveAttribute("aria-current", "step");
}

async function createCase(page: Page, fixture: string, title: string) {
  await page.goto("/investigations");
  await expect(page.getByTestId("case-panel")).toBeVisible();
  await page.getByRole("button", { name: "New case" }).click();
  await page.getByLabel("Prefill from case.json (optional)").setInputFiles(file(fixture, "case.json"));
  await expect(page.getByLabel("Title")).not.toHaveValue("");
  await page.getByLabel("Title").fill(title);
  await page.getByRole("button", { name: "Create case" }).click();
  await expect(page.getByTestId("data-mode")).toHaveText("SYNTHETIC DATA");
}

async function uploadInputs(page: Page, fixture: string) {
  await openData(page);
  const manifest = JSON.parse(readFileSync(file(fixture, "manifest.json"), "utf8"));
  for (const [label, name, kind] of [
    ["Slick GeoJSON", "slick.geojson", "slick_geojson"],
    ["Environmental NetCDF", "forcing.nc", "forcing_nc"],
    ["AIS CSV", "ais.csv", "ais_csv"],
  ]) {
    if (kind === "forcing_nc") {
      await page.getByText("Provenance of the next upload").click();
      await page.getByLabel("provider", { exact: true }).fill(manifest.provider);
      await page.getByLabel("product id").fill("atlas-synthetic/forcing.nc/1");
      await page.getByLabel("license").fill(manifest.license);
    }
    await page.getByLabel(`Upload ${label}`).setInputFiles(file(fixture, name));
    await expect(page.getByTestId(`asset-${kind}`)).toContainText("1 stored");
  }
  // Provenance applies to one file only.
  await expect(page.getByLabel("product id")).toHaveValue("");
  await expect(page.getByTestId("asset-ais_csv")).toContainText("provider not stated");
  await closeData(page);
  await go(page, "detection");
  await page.getByTestId("slick-panel").getByRole("button", { name: "Accept" }).click();
  await expect(page.getByTestId("review-status")).toHaveText("accepted");
}

test("investigates a synthetic case from upload to evidence", async ({ page }) => {
  const requested: string[] = [];
  const pageErrors: string[] = [];
  page.on("request", (request) => requested.push(request.url()));
  page.on("pageerror", (error) => pageErrors.push(error.message));

  await createCase(page, SHORTLISTING, "E2E synthetic investigation");
  await expect(page.getByTestId("validation-banner")).toContainText("FAILED");
  await uploadInputs(page, SHORTLISTING);
  await expect(page.getByTestId("slick-panel")).toContainText("km²");

  // Data Sources shows the actual loaded data: vessel tracks and wind and current arrows.
  await go(page, "data");
  await expect(page.getByTestId("ais-minimap")).toBeVisible();
  await expect(page.getByTestId("source-ais")).toContainText("Position reports");
  await expect(page.getByTestId("wind-field")).toBeVisible();
  await expect(page.getByTestId("current-field")).toBeVisible();
  const before = await page.getByTestId("source-wind").locator("output").first().textContent();
  await page.getByRole("slider", { name: "Environmental data time" }).first().press("Home");
  await expect(page.getByTestId("source-wind").locator("output").first()).not.toHaveText(before!);

  await go(page, "reconstruction");
  await page.getByRole("button", { name: "Check coverage" }).click();
  await expect(page.getByTestId("preflight")).toContainText("Preflight passed");
  await page.getByRole("button", { name: "Start investigation" }).click();
  await expect(page.getByTestId("job-state")).toHaveText("SUCCEEDED", { timeout: 60_000 });
  await expect(page.getByTestId("job-panel")).toContainText("1000");
  // The run configuration and transport equation come from the stored run.
  await expect(page.getByTestId("run-metrics")).toContainText("Ensemble members");
  await expect(page.getByTestId("particle-illustration")).toContainText("Illustration only");
  // Wind and current vectors and particles come from the stored files and runs, behind layer chips.
  await page.getByTestId("layer-chips").getByRole("button", { name: "Wind" }).click();
  await expect(page.getByTestId("map-legend")).toContainText("Wind");
  await expect(page.getByTestId("map-legend")).toContainText("Simulated particles");
  await page.getByTestId("open-technical").click();
  await expect(page.getByTestId("run-configuration")).toContainText("Recorded with this run");
  await expect(page.getByTestId("run-configuration")).toContainText("Total particles");
  await expect(page.getByTestId("transport-equation")).toContainText("u_current");
  await page.keyboard.press("Escape");

  await go(page, "vessels");

  // Decision, with the validation warning beside it.
  await expect(page.getByTestId("decision-state")).toHaveAttribute("data-state", "AMBIGUOUS");
  await expect(page.getByTestId("decision-panel")).toContainText("TOP_SCORES_WITHIN_MARGIN");
  await expect(page.getByTestId("validation-section")).toContainText("Method validation: FAILED");
  await page.getByTestId("validation-section").getByRole("button", { name: /Method validation/ }).click();
  await expect(page.getByTestId("validation").first()).toContainText("F03");
  await expect(page.getByTestId("decision-summary")).toContainText("What ATLAS did");
  // The equations shown are the run's own weights; each vessel's score is reproduced from them.
  await openSection(page, /Score equations/);
  await expect(page.getByTestId("score-equations")).toContainText("R0 = 0.75 L + 0.25 S");
  await expect(page.getByTestId("score-equations")).toContainText("R  = 0.6 R0 + 0.4 F");
  await expect(page.getByTestId("vessel-counts")).toContainText("Forward-tested");
  // The ranking is a bar chart; selecting a bar shows the three compatibility bars and both simulated footprints.
  await expect(page.getByTestId("rank-bars").getByRole("button").first()).toBeVisible();
  await expect(page.getByTestId("vessel-three-bars")).toContainText("Combined");
  await expect(page.getByTestId("footprint-point")).toBeVisible();
  await expect(page.getByTestId("vessel-interpretation")).toContainText("not responsibility");
  await openSection(page, /C\. Final ranking/);
  await expect(page.getByTestId("leader-gates")).toBeVisible();
  // The development forcing ends under 2 h after the observation: drift says so, the run stands.
  await go(page, "drift");
  await expect(page.getByTestId("forecast")).toContainText("Unavailable: forcing covers");
  await go(page, "vessels");

  // Map layers carry real results.
  const map = page.getByTestId("map");
  await expect.poll(async () => Number(await map.getAttribute("data-density-cells"))).toBeGreaterThan(0);
  expect(Number(await map.getAttribute("data-tracks"))).toBeGreaterThan(0);
  await expect(map).toHaveAttribute("data-footprint", "1");

  // Timeline and map stay synchronized with the stored slice for the chosen time.
  const slider = page.getByRole("slider", { name: "Historical time (UTC)" });
  const oldest = page.waitForResponse((r) => r.url().includes("/slices/2026-01-27T01%3A40"));
  await slider.focus();
  await page.keyboard.press("Home");
  const stored = await (await oldest).json();
  await expect(page.getByTestId("timeline-time")).toHaveText("2026-01-27 01:40 UTC");
  await expect(map).toHaveAttribute("data-density-cells", String(stored.density.features.length));
  await expect(page.getByTestId("timeline-quality")).toContainText(stored.quality);
  await page.keyboard.press("ArrowRight");
  await expect(page.getByTestId("timeline-time")).toHaveText("2026-01-27 01:50 UTC");
  await page.getByRole("button", { name: "Play" }).click();
  await expect(page.getByTestId("timeline-time")).not.toHaveText("2026-01-27 01:50 UTC");
  await page.getByRole("button", { name: "Pause" }).click();

  // Candidate selection and forward hypotheses.
  await openSection(page, /D\. Vessel/);
  const rows = page.getByTestId("candidate-row");
  await expect(rows).toHaveCount(10);
  await rows.nth(1).click();
  const vessel = (await rows.nth(1).locator("button").innerText()).trim();
  await expect(page.getByTestId("candidate-detail")).toContainText("Local AIS coverage");
  await expect(page.getByRole("region", { name: `Vessel ${vessel}`, exact: true })).toBeVisible();
  await rows.first().click();
  await openSection(page, /Release hypotheses/);
  await expect(page.getByTestId("hypothesis-row").first()).toBeVisible();
  await page.getByTestId("hypothesis-row").first().click();
  await expect(map).toHaveAttribute("data-footprint", "1");

  // A vessel that was not forward tested shows no score rather than zero.
  const excluded = rows.filter({ hasNotText: "tested" }).first();
  await expect(excluded.locator("td").nth(3)).toHaveText("—");

  // A layer can be hidden.
  await useLayers(page);
  await page.getByRole("checkbox", { name: "Possible origin (density)" }).uncheck();
  await page.getByRole("checkbox", { name: "Possible origin (density)" }).check();

  await go(page, "evaluation");
  await expect(page.getByTestId("status-attribution")).toContainText("FAILED");
  await expect(page.getByTestId("status-detection")).toContainText("PARTIAL");
  await expect(page.getByTestId("status-mvp")).toContainText("NOT MET");
  await expect(page.getByTestId("attribution-evaluation")).toContainText("False leads");
  await expect(page.getByTestId("ranking-comparison").first()).toBeVisible();
  await expect(page.getByTestId("detection-bars").first()).toBeVisible();
  await expect(page.getByTestId("failure-examples").first()).toContainText("as a lead");
  await expect(page.getByTestId("engineering-tests")).toContainText("not accuracy");
  await expect(page.getByTestId("detection-evaluation")).toContainText("Garcia-INPE test");
  await expect(page.getByTestId("provenance")).toContainText("atlas-synthetic");
  await expect(page.getByTestId("artifacts")).toContainText("summary.json");
  await expect(page.getByTestId("run-record")).toContainText("atlas-v3/config-1.2/rules-c18");

  // Report, package and integrity of the published run.
  await page.getByRole("button", { name: "Check integrity" }).click();
  await expect(page.getByTestId("integrity")).toContainText("VERIFIED");
  for (const [name, saved] of [["Report (PDF)", "report.pdf"], ["Evidence package", "evidence_package.zip"]]) {
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name }).click();
    const received = await download;
    expect(received.suggestedFilename()).toBe(saved);
    await received.saveAs(test.info().outputPath(saved));
  }

  // Screenshots of the real results at the target desktop size.
  await page.setViewportSize({ width: 2560, height: 1440 });
  await go(page, "reconstruction");
  await page.waitForTimeout(800); // map repaint
  await page.screenshot({ path: path.join(SHOTS, "dashboard-decision.png") });
  await go(page, "vessels");
  await rows.first().click();
  await page.waitForTimeout(800);
  await page.screenshot({ path: path.join(SHOTS, "dashboard-candidates.png") });
  await page.setViewportSize({ width: 1440, height: 900 });
  await go(page, "evaluation");
  await page.waitForTimeout(800);
  await page.screenshot({ path: path.join(SHOTS, "dashboard-evidence-1440x900.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);

  expect(pageErrors).toEqual([]);
  const external = requested.filter((url) => {
    const { protocol, hostname } = new URL(url);
    return protocol.startsWith("http") && !["localhost", "127.0.0.1"].includes(hostname);
  });
  expect(external).toEqual([]);
});

test("shows structured errors and refuses a run without coverage", async ({ page }) => {
  await createCase(page, SHORT_WINDOW, "E2E uncovered window");
  await openData(page);
  await page.getByLabel("Upload Slick GeoJSON").setInputFiles({
    name: "bad.geojson",
    mimeType: "application/geo+json",
    buffer: Buffer.from("not json"),
  });
  await expect(page.getByTestId("intake-panel").getByRole("alert")).toBeVisible();
  await expect(page.getByTestId("asset-slick_geojson")).toContainText("missing");
  await closeData(page);

  await uploadInputs(page, SHORT_WINDOW);
  await go(page, "reconstruction");
  await page.getByRole("button", { name: "Start investigation" }).click();
  await expect(page.getByTestId("runs-panel")).toContainText("No runs for this case");
  await expect(page.getByTestId("run-outcome")).toContainText("refused before execution");
  await go(page, "vessels");
  await expect(page.getByTestId("decision-state")).toHaveText("Blocked");
  await expect(page.getByTestId("decision-panel")).toContainText("No run was created");
  await expect(page.getByTestId("decision-panel")).toContainText("TIME_COVERAGE");
  await page.screenshot({ path: path.join(SHOTS, "dashboard-blocked-1440x900.png") });
});

test("cancels a running job and publishes no results", async ({ page }) => {
  await createCase(page, SHORTLISTING, "E2E cancellation");
  await uploadInputs(page, SHORTLISTING);
  await go(page, "reconstruction");
  await page.getByRole("button", { name: "Start investigation" }).click();
  await page.getByRole("button", { name: "Cancel job" }).click();
  await expect(page.getByTestId("job-state")).toHaveText("CANCELLED", { timeout: 60_000 });
  await expect(page.getByTestId("timeline")).toContainText("Timeline unavailable");
  await go(page, "vessels");
  await expect(page.getByTestId("decision-panel")).toContainText("No decision");
});

test("takes a SAR raster through candidate, review and investigation", async ({ page }) => {
  await createCase(page, SHORTLISTING, "E2E SAR candidate path");
  await openData(page);
  await page.getByText("Provenance of the next upload").click();
  const provenance = async (product: string) => {
    await page.getByLabel("provider", { exact: true }).fill("atlas-synthetic");
    await page.getByLabel("product id").fill(product);
    await page.getByLabel("license").fill("synthetic data; no third-party rights");
  };
  await provenance("synthetic-sar-like-raster");
  await page.getByLabel("Upload SAR GeoTIFF").setInputFiles(
    path.resolve(__dirname, `fixtures/${SHORTLISTING}_synthetic_sigma0_db.tif`));
  await expect(page.getByTestId("asset-sar_geotiff")).toContainText("1 stored");
  await closeData(page);

  await go(page, "detection");
  const panel = page.getByTestId("detection-panel");
  await panel.getByText("Advanced configuration").click();
  await panel.getByLabel("Water mask").selectOption("all_water");
  await expect(panel.getByRole("button", { name: "Find dark regions" })).toBeDisabled();
  await panel.getByRole("checkbox").check();
  await panel.getByRole("button", { name: "Find dark regions" }).click();
  await expect(page.getByTestId("detection-result")).toContainText("not confirmed oil");
  // The model lab shows the original image beside the detections, with opacity and region bars.
  await expect(page.getByTestId("lab-map-original")).toHaveAttribute("data-state", "ready");
  await expect(page.getByTestId("lab-map-detected")).toHaveAttribute("data-sar-overlay", "shown");
  await expect(page.getByTestId("responsible-detector")).toContainText("Classical");
  await expect(page.getByTestId("region-areas")).toContainText("Region 1");
  await page.getByRole("slider", { name: "Overlay opacity" }).fill("0.3");
  await expect(page.getByTestId("detection-lab")).toContainText("30%");
  await panel.getByRole("button", { name: "Send to review" }).first().click();
  await expect(page.getByTestId("review-status")).toHaveText("pending");
  await expect(page.getByTestId("slick-panel")).toContainText("not confirmed oil");
  await page.screenshot({ path: path.join(SHOTS, "dashboard-sar-candidate-1440x900.png") });
  await page.getByTestId("slick-panel").getByRole("button", { name: "Accept" }).click();
  await expect(page.getByTestId("review-status")).toHaveText("accepted");

  await openData(page);
  await provenance("atlas-synthetic/forcing.nc/1");
  await page.getByLabel("Upload Environmental NetCDF").setInputFiles(file(SHORTLISTING, "forcing.nc"));
  await expect(page.getByTestId("asset-forcing_nc")).toContainText("1 stored");
  await page.getByLabel("Upload AIS CSV").setInputFiles(file(SHORTLISTING, "ais.csv"));
  await expect(page.getByTestId("asset-ais_csv")).toContainText("1 stored");
  await closeData(page);
  await go(page, "reconstruction");
  await page.getByRole("button", { name: "Start investigation" }).click();
  await expect(page.getByTestId("job-state")).toHaveText("SUCCEEDED", { timeout: 60_000 });
  await expect(page.getByTestId("decision-state")).toHaveAttribute("data-state", /.+/);
});

test("shows forward drift only when the forcing covers it, apart from the origin timeline", async ({ page }) => {
  await createCase(page, SHORTLISTING, "E2E forward drift");
  await uploadInputs(page, SHORTLISTING);
  // Replace the forcing with the SYNTHETIC extension that reaches 12 h past the observation.
  // The provenance form is still open from the earlier upload.
  await openData(page);
  await page.getByLabel("provider", { exact: true }).fill("atlas-synthetic");
  await page.getByLabel("product id").fill("atlas-synthetic/forcing-extended/1");
  await page.getByLabel("license").fill("synthetic");
  await page.getByLabel("Upload Environmental NetCDF").setInputFiles(
    path.join(__dirname, "fixtures", `${SHORTLISTING}_synthetic_forcing_extended.nc`));
  await expect(page.getByTestId("asset-forcing_nc")).toContainText("2 stored");
  await closeData(page);

  await go(page, "reconstruction");
  await page.getByRole("button", { name: "Start investigation" }).click();
  await expect(page.getByTestId("job-state")).toHaveText("SUCCEEDED", { timeout: 60_000 });
  const origin = await page.getByTestId("timeline-time").textContent();

  await go(page, "drift");
  const bar = page.getByTestId("forecast");
  // Opens at the end of the simulation; the slider walks back to the observation.
  await expect(bar).toContainText("+12 h · 01:40 UTC");
  await expect(bar).toContainText("not a validated forecast");
  await page.getByRole("slider", { name: "Forward drift hours" }).focus();
  await page.keyboard.press("Home");
  await expect(bar).toContainText("observation (up to +12 h)");
  await page.keyboard.press("End");
  await expect(bar).toContainText("+12 h · 01:40 UTC");
  await expect(page.getByTestId("drift-metrics")).toContainText("Outer region now");
  await expect(page.getByTestId("area-chart")).toBeVisible();
  await expect(page.getByTestId("simulation-comparison")).toContainText("Historical backtracking");
  await useLayers(page);
  await expect(page.getByRole("checkbox", { name: "Possible future movement (simulation)" })).toBeChecked();
  await page.screenshot({ path: path.join(SHOTS, "dashboard-forward-drift-1440x900.png") });
  // The future-movement slider never moved the historical timeline.
  await go(page, "reconstruction");
  await expect(page.getByTestId("timeline-time")).toHaveText(origin!);
});

// REAL Sentinel-1 data (Copernicus, 2023-09-24, Gulf of Mexico MC20 site) through the pretrained
// model. No labels exist for this scene: these tests show the path, not accuracy.
const REAL = path.resolve(__dirname, "../../data/sar/s1_mc20_20230924_vv_vh_384.tif");
const REAL_SCENE = path.resolve(
  __dirname, "../../data/raw/s1_mc20_20230924_with-noise/sigma0_vv_vh_db.tif");

async function realSarCase(page: Page, title: string, raster: string,
  recordPath = REAL.replace(/\.tif$/, ".json")) {
  const record = JSON.parse(readFileSync(recordPath, "utf8"));
  await page.goto("/investigations");
  await expect(page.getByTestId("case-panel")).toBeVisible();
  await page.getByRole("button", { name: "New case" }).click();
  await page.getByLabel("Title").fill(title);
  await page.getByLabel("Data mode").selectOption("real");
  // The form takes whole seconds; the scene's mid time is 00:02:27.8 within 00:02:15-00:02:40.
  await page.getByLabel(/Observation time/).fill(record.acquired_at.replace(/\.\d+Z$/, "Z"));
  await page.getByRole("button", { name: "Create case" }).click();
  await expect(page.getByTestId("data-mode")).toHaveText("REAL DATA");
  await openData(page);
  await page.getByText("Provenance of the next upload").click();
  await page.getByLabel("provider", { exact: true }).fill(record.provider);
  await page.getByLabel("product id").fill(record.product_id);
  await page.getByLabel("license").fill(record.license);
  await page.getByLabel("Upload SAR GeoTIFF").setInputFiles(raster);
  await expect(page.getByTestId("asset-sar_geotiff")).toContainText("1 stored");
  await closeData(page);
  await go(page, "detection");
  await expect(page.getByTestId("lab-map-original")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
}

async function runDetector(page: Page, detector: "classical" | "pretrained" | "physics", seconds: number) {
  const panel = page.getByTestId("detection-panel");
  const radio = { pretrained: /Pretrained AI model/, physics: /Physics-aware/, classical: /Classical/ }[detector];
  await panel.getByRole("radio", { name: radio }).check();
  const advanced = panel.getByTestId("advanced-configuration");
  if (await advanced.getAttribute("open") === null) await advanced.locator("summary").click();
  await panel.getByLabel("VV band").selectOption("1");
  await panel.getByLabel("VH band").selectOption("2");
  await panel.getByRole("checkbox").check();
  const button = { pretrained: "Run pretrained model", physics: "Find dark regions (physics-aware)",
    classical: "Find dark regions" }[detector];
  await panel.getByRole("button", { name: button, exact: true }).click();
  await expect(page.getByTestId("detection-result")).toBeVisible({ timeout: seconds * 1000 });
}

test("runs the pretrained model on a real Sentinel-1 crop and names the detector", async ({ page }) => {
  await realSarCase(page, "E2E real SAR, pretrained model", REAL);
  const panel = page.getByTestId("detection-panel");
  const status = panel.getByTestId("detector-status");
  await expect(status).toContainText("Scientific evaluation");
  // Classical detection is the default; the AI model is offered as experimental.
  await expect(panel.getByRole("radio", { name: /Classical/ })).toBeChecked();

  // Without a VH band the model cannot be asked to run.
  await panel.getByRole("radio", { name: /Pretrained AI model/ }).check();
  await expect(status).toContainText("TideTrace U-Net++ oil segmenter @1e69cb7");
  await expect(status).toContainText("MIT");
  await expect(status).toContainText("Experimental");
  await expect(status).toContainText("declared: sea, look_alike, mineral_oil");
  await panel.getByRole("checkbox").check();
  await expect(panel.getByRole("button", { name: "Run pretrained model" })).toBeDisabled();
  await expect(panel).toContainText("VH is never derived from VV");

  await runDetector(page, "pretrained", 120);
  const used = page.getByTestId("detector-used");
  await expect(used).toContainText("AI model");
  await expect(used).toContainText("Detector used: TideTrace U-Net++ oil segmenter @1e69cb7");
  await expect(used).toContainText("Runtime");
  await expect(used).toContainText("look-alike class untrained");
  await expect(used).toContainText("AI model, experimental");
  await used.getByText("Inference configuration").click();
  await expect(page.getByTestId("inference-config")).toContainText("threads: 4");
  await expect(page.getByTestId("inference-config")).toContainText("tile_px: 512");
  await expect(page.getByTestId("detection-result")).toContainText("not confirmed oil");

  // The classical detector on the same raster is reported as classical, never as AI.
  await runDetector(page, "classical", 60);
  await expect(page.getByTestId("detector-used")).toContainText("Classical");
  await expect(page.getByTestId("detector-used")).not.toContainText("AI model");
});

test("captures the pretrained model on the full real MC20 scene", async ({ page }) => {
  test.skip(!existsSync(REAL_SCENE), "run scripts/fetch_sentinel1_grd_window.py first");
  test.setTimeout(240_000);
  await realSarCase(page, "Real Sentinel-1, Gulf of Mexico MC20, 2023-09-24", REAL_SCENE);
  await runDetector(page, "pretrained", 200);
  await expect(page.getByTestId("lab-map-detected")).toHaveAttribute("data-sar-overlay", "shown");
  await page.waitForTimeout(2500);
  await page.screenshot({ path: path.join(SHOTS, "dashboard-sar-pretrained-real-1440x900.png") });
  await runDetector(page, "classical", 120);
  await page.waitForTimeout(1500);
  await page.screenshot({ path: path.join(SHOTS, "dashboard-sar-classical-real-1440x900.png") });
});

// Development case F03 (SYNTHETIC; the source is absent). This method is known to support a wrong
// vessel here, so it shows how a SUPPORTED_LEADS result is presented.
test("presents a supported lead only as an UNVERIFIED CANDIDATE LEAD", async ({ page }) => {
  const FALSE_LEAD = "d6d66a840348";
  await createCase(page, FALSE_LEAD, "E2E unverified candidate lead");
  await uploadInputs(page, FALSE_LEAD);
  await go(page, "reconstruction");
  await page.getByRole("button", { name: "Check coverage" }).click();
  await page.getByRole("button", { name: "Start investigation" }).click();
  await go(page, "vessels");
  const state = page.getByTestId("decision-state");
  await expect(state).toHaveAttribute("data-state", /.+/, { timeout: 90_000 });
  test.skip(await state.getAttribute("data-state") !== "SUPPORTED_LEADS",
            "this run did not end with SUPPORTED_LEADS");
  await expect(state).toContainText("UNVERIFIED CANDIDATE LEAD");
  await expect(state).not.toContainText("Supported leads");
  const notice = page.getByTestId("experimental");
  await expect(notice).toContainText("not an identification of a responsible vessel");
  await expect(notice).toContainText("Unverified candidate leads:");
});

// Manual annotation on the REAL crop. The polygon below is a test drawing around the map centre,
// not an interpretation of the image; it is submitted only to show that review stays separate.
test("annotates the real SAR raster manually and leaves acceptance to the analyst", async ({ page }) => {
  await realSarCase(page, "E2E manual annotation (test drawing)", REAL);
  const panel = page.getByTestId("annotation-panel");
  const map = page.getByTestId("map");
  // Manual annotation is a secondary, collapsed fallback.
  await panel.getByRole("button", { name: /Draw the slick manually/ }).click();
  await expect(panel).toContainText("not an AI detection");
  await expect(map).toHaveAttribute("data-sar-image", "shown");
  await panel.getByLabel("Display band").selectOption({ label: "VH" });
  await panel.getByLabel("Speckle reduction").selectOption("3");
  await panel.getByLabel("Contrast").fill("0.3");
  await panel.getByLabel("Brightness").fill("0.1");
  await expect(map).toHaveAttribute("data-sar-image", "shown");

  await page.getByRole("button", { name: "Fit to case" }).click();
  await page.waitForTimeout(500);
  const box = (await map.boundingBox())!;
  const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
  await panel.getByRole("button", { name: "Start drawing" }).click();
  await expect(map).toHaveAttribute("data-drawing", "on");
  for (const [dx, dy] of [[-20, -20], [20, -20], [20, 20], [-20, 20]]) {
    await page.mouse.click(cx + dx, cy + dy);
  }
  await expect(panel.getByTestId("annotation-status")).toContainText("Drawing, 4 points");
  await panel.getByRole("button", { name: "Finish polygon" }).click();
  await expect(panel.getByTestId("annotation-status")).toContainText("Polygon with 4 points");
  await expect(map).toHaveAttribute("data-drawing", "off");

  // Nothing can be submitted before a name and a passed coverage check.
  const submit = panel.getByRole("button", { name: "Submit annotation for review" });
  await expect(submit).toBeDisabled();
  await panel.getByLabel("Annotator").fill("E2E Test Analyst");
  await panel.getByRole("button", { name: "Check raster coverage" }).click();
  await expect(panel.getByTestId("coverage-result")).toContainText("Coverage passed");
  await expect(submit).toBeEnabled();

  // Moving a point makes the earlier check stale.
  await page.mouse.move(cx + 20, cy + 20);
  await page.mouse.down();
  await page.mouse.move(cx + 26, cy + 14, { steps: 4 });
  await page.mouse.up();
  await expect(panel.getByTestId("coverage-result")).toHaveCount(0);
  await expect(submit).toBeDisabled();
  await panel.getByRole("button", { name: "Check raster coverage" }).click();
  await expect(panel.getByTestId("coverage-result")).toContainText("Coverage passed");

  const download = page.waitForEvent("download");
  await panel.getByRole("button", { name: "Download GeoJSON" }).click();
  const feature = JSON.parse(readFileSync(await (await download).path(), "utf8"));
  expect(feature.geometry.type).toBe("Polygon");
  expect(feature.geometry.coordinates[0]).toHaveLength(5);
  const [lon, lat] = feature.geometry.coordinates[0][0];
  expect(lon).toBeGreaterThan(-90); expect(lon).toBeLessThan(-88);
  expect(lat).toBeGreaterThan(28); expect(lat).toBeLessThan(30);
  expect(feature.properties.source).toContain("MANUAL ANNOTATION by E2E Test Analyst");
  expect(feature.properties.annotation.display.band).toBe("VH");
  expect(feature.properties.annotation.coverage_check.passed).toBe(true);

  await page.screenshot({ path: path.join(SHOTS, "dashboard-manual-annotation-1440x900.png") });
  await submit.click();
  await expect(panel.getByTestId("annotation-submitted")).toContainText("nothing has been accepted");
  await expect(page.getByTestId("review-status")).toHaveText("pending");
  await expect(page.getByTestId("slick-panel")).toContainText("MANUAL ANNOTATION");
});

test("shows the full real scene in the annotation viewer", async ({ page }) => {
  test.skip(!existsSync(REAL_SCENE), "run scripts/fetch_sentinel1_grd_window.py first");
  await realSarCase(page, "Real Sentinel-1 MC20 in the annotation viewer", REAL_SCENE);
  const panel = page.getByTestId("annotation-panel");
  await panel.getByRole("button", { name: /Draw the slick manually/ }).click();
  await panel.getByLabel("Speckle reduction").selectOption("3");
  await expect(page.getByTestId("map")).toHaveAttribute("data-sar-image", "shown");
  await page.getByRole("button", { name: "Fit to case" }).click();
  await page.waitForTimeout(2500);
  await page.screenshot({ path: path.join(SHOTS, "dashboard-sar-viewer-real-1440x900.png") });
});

// Showcase screenshots with a geographical basemap (network tiles, so outside the offline tests).
const FL_SCENE = path.resolve(__dirname, "../../data/raw/s1_fl_20240816/with-noise/sigma0_vv_vh_db.tif");
const useBasemap = async (page: Page, name = "dark") => {
  const layers = page.getByRole("button", { name: "Layers" });
  if (await layers.count() && !(await page.getByLabel("Basemap").count())) await layers.click();
  await page.getByLabel("Basemap").selectOption(name);
  await expect(page.getByTestId("map")).toHaveAttribute("data-basemap", name);
};

test("showcase: workflow screenshots on a geographical basemap", async ({ page }) => {
  await page.goto("/investigations");
  await go(page, "reconstruction");
  await expect(page.getByTestId("map")).toHaveAttribute("data-state", "ready", { timeout: 30_000 });
  await useBasemap(page);
  await expect(page.getByTestId("workflow")).toBeVisible();
  await page.waitForTimeout(2500);
  await page.screenshot({ path: path.join(SHOTS, "final-01-initial-workspace.png") });

  await createCase(page, SHORTLISTING, "Showcase synthetic investigation");
  await uploadInputs(page, SHORTLISTING);
  await go(page, "reconstruction");
  await useBasemap(page);
  await page.getByRole("button", { name: "Check coverage" }).click();
  await expect(page.getByTestId("preflight")).toContainText("Preflight passed");
  await page.getByRole("button", { name: "Start investigation" }).click();
  await expect(page.getByTestId("job-panel")).toBeVisible();
  await page.screenshot({ path: path.join(SHOTS, "final-04-active-investigation.png") });
  await expect(page.getByTestId("job-state")).toHaveText("SUCCEEDED", { timeout: 60_000 });
  await page.waitForTimeout(2500);
  await page.screenshot({ path: path.join(SHOTS, "final-05-historical-origin-map.png") });
  await go(page, "vessels");
  await openSection(page, /C\. Final ranking/);
  await openSection(page, /D\. Vessel/);
  await page.getByTestId("candidate-row").first().click();
  await expect(page.getByTestId("vessel-context")).toContainText("Why this vessel was considered");
  await expect(page.getByTestId("vessel-context")).toContainText("Not evidence of a discharge");
  await page.waitForTimeout(1500);
  await page.screenshot({ path: path.join(SHOTS, "final-06-candidate-results.png") });
  await go(page, "evaluation");
  await page.getByRole("button", { name: "Check integrity" }).click();
  await expect(page.getByTestId("integrity")).toContainText("VERIFIED");
  await page.screenshot({ path: path.join(SHOTS, "final-07-evidence-export.png") });
  await page.getByTestId("validation-banner").click();
  await expect(page.getByTestId("validation-details")).toContainText("PARTIAL");
  await page.screenshot({ path: path.join(SHOTS, "final-09-validation-details.png") });

  await page.goto("/");
  await page.getByTestId("group-synthetic").click();
  await expect(page.getByTestId("overview-cases")).toContainText("Showcase synthetic investigation");
  await expect(page.getByTestId("status-backend")).toHaveAttribute("data-state", "ok");
  await page.screenshot({ path: path.join(SHOTS, "final-00-overview.png") });
  await page.goto("/reports");
  await expect(page.getByTestId("reports-table")).toContainText("Download PDF");
  await page.screenshot({ path: path.join(SHOTS, "final-08-reports.png") });
});

test("operator mode explains a completed investigation without technical scores", async ({ page }) => {
  await createCase(page, SHORTLISTING, "Operator acceptance investigation");
  await uploadInputs(page, SHORTLISTING);
  await go(page, "reconstruction");
  await page.getByRole("button", { name: "Start investigation" }).click();
  await expect(page.getByTestId("job-state")).toHaveText("SUCCEEDED", { timeout: 60_000 });

  await page.goto("/investigation");
  await page.getByTestId("case-picker").selectOption({ label: "Operator acceptance investigation" });
  await expect(page.getByTestId("readiness-panel")).toContainText("Investigation complete");
  await expect(page.getByTestId("decision-plain")).toBeVisible();
  await expect(page.getByTestId("decision-summary")).toContainText("What ATLAS did");
  await expect(page.getByTestId("summary-tab")).toContainText("How certain is this?");
  const jargon = page.getByText(/\b(R0|L \(peak fit\)|random seed|native cadence)\b/i);
  await expect(jargon).toHaveCount(0);
  await page.screenshot({ path: path.join(SHOTS, "operator-investigation-summary.png") });

  await page.getByRole("tab", { name: "Possible origin" }).click();
  await expect(page.getByTestId("origin-time")).toBeVisible();
  // The playback controls stay on screen and work.
  const play = page.getByRole("button", { name: "Play backwards" });
  const viewport = page.viewportSize()!;
  const box = (await play.boundingBox())!;
  expect(box.y + box.height).toBeLessThanOrEqual(viewport.height);
  await play.click();
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  await page.getByRole("button", { name: "Pause" }).click();
  const slider = page.getByRole("slider", { name: "Time before the observation" });
  await slider.fill("0");
  await expect(page.getByTestId("origin-time")).not.toHaveText("at the observation");
  await page.getByRole("tab", { name: "Vessel evidence" }).click();
  await expect(page.getByTestId("vessel-story")).toContainText("Passing the possible origin at the right time is context");
  await expect(page.getByTestId("vessels-tab")).toContainText("No vessel is labelled responsible");
  await expect(jargon).toHaveCount(0);
  await page.getByTestId("show-all-vessels").click();
  await page.getByRole("tab", { name: "Possible movement" }).click();
  // The development forcing ends soon after the observation: the page must say so, not extrapolate.
  await expect(page.getByTestId("movement-tab")).toContainText(/does not extrapolate|not a validated operational forecast/);

  await page.goto("/reports");
  const row = page.getByTestId("report-row").filter({ hasText: "Operator acceptance investigation" });
  await row.getByTestId("check-integrity").click();
  await expect(row.getByTestId("integrity-result")).toContainText("Verified");
  const [download] = await Promise.all([page.waitForEvent("download"), row.getByTestId("download-report").click()]);
  expect(download.suggestedFilename()).toBe("report.pdf");
  const pdf = readFileSync(await download.path());
  expect(pdf.subarray(0, 5).toString()).toBe("%PDF-");
  expect(pdf.length).toBeGreaterThan(100_000);
  const [evidence] = await Promise.all([page.waitForEvent("download"), row.getByTestId("download-evidence").click()]);
  expect(evidence.suggestedFilename()).toBe("evidence_package.zip");
  await expect(row.getByTestId("presentation-report")).toHaveCount(0); // none was generated for this run
  await page.goto("/");
  await page.getByTestId("group-synthetic").click();
  await expect(page.getByTestId("overview-cases")).toContainText("Operator acceptance investigation");
  // Category, selected summary and list agree after every switch.
  await expect(page.getByTestId("overview-selected")).toContainText("Synthetic demo");
  const rows = page.getByTestId("overview-case");
  await rows.filter({ hasText: "Operator acceptance investigation" }).click();
  await expect(page.getByTestId("overview-selected")).toContainText("Operator acceptance investigation");
  await expect(page.getByTestId("overview-decision")).toBeVisible();
  for (const group of ["real_incident", "real_benchmark"] as const) {
    await page.getByTestId(`group-${group}`).click();
    const selected = page.getByTestId("overview-selected");
    if (await rows.count()) {
      await expect(selected).toContainText(group === "real_incident" ? "Real observation" : "Detection benchmark");
      await expect(selected).not.toContainText("Synthetic");
    }
  }
  // A detection-only benchmark has no vessel or ocean data, so it is never "Ready to investigate".
  await expect(page.getByTestId("overview-cases")).not.toContainText("Ready to investigate");
});

test("showcase: automatic detection on the real Florida scene", async ({ page }) => {
  test.skip(!existsSync(FL_SCENE), "fetch the 2024-08-16 Sentinel-1 window first");
  test.setTimeout(600_000);
  await realSarCase(page, "Showcase REAL Sentinel-1 off Florida 2024-08-16", FL_SCENE,
    FL_SCENE.replace("sigma0_vv_vh_db.tif", "provenance.json"));
  await runDetector(page, "physics", 300);
  await expect(page.getByTestId("observation-quality")).toBeVisible();
  await expect(page.getByTestId("candidate-bars")).toContainText("Physics-aware detector");
  await page.waitForTimeout(3000);
  await page.screenshot({ path: path.join(SHOTS, "final-02-satellite-detection-real.png") });
  const rows = page.getByTestId("sar-candidates").locator("tbody tr");
  if (await rows.count()) {
    await rows.first().click();
    await expect(rows.first()).toHaveAttribute("aria-selected", "true");
  }
  await page.waitForTimeout(1000);
  await page.screenshot({ path: path.join(SHOTS, "final-03-candidate-review-real.png") });
});
