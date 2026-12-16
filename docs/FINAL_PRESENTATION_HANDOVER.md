# ATLAS presentation handover

**Status: research prototype.** Detection validation **PARTIAL**; source attribution validation
**FAILED**; scientific MVP acceptance **NOT MET**. Results are leads for expert review, never
proof of responsibility. Branch `feature/scientific-improvement`, uncommitted on top of
`92480c0` (stable: `origin/feature/job-execution`).

> **Before the demo, restart the API and the frontend** so they serve the final code (operator
> pages, case title correction, report layout). Nothing is committed: branch
> `feature/scientific-improvement`, base `92480c0`.

## 1. What ATLAS does

From a satellite radar (Sentinel-1 SAR) image of a possible oil slick, ATLAS:
1. finds dark, oil-like regions automatically (or lets an analyst draw one),
2. checks whether the image can show oil at all (observation quality),
3. requires an analyst to accept the slick before any attribution,
4. checks that wind, current and vessel (AIS) data cover the needed time and area,
5. traces the slick backwards with an ensemble drift model to possible origin areas,
6. finds vessels whose recorded tracks pass those areas at plausible times,
7. simulates each shortlisted vessel as a source forward and compares with the observed slick,
8. ranks vessels by an evidence compatibility score and makes a cautious decision
   (supported lead, ambiguous, unknown source, or blocked),
9. shows possible future movement of the slick where forcing allows,
10. exports a PDF report and a hashed evidence package.

## 2. Architecture

```
Browser (Next.js 16, MapLibre)  --REST-->  FastAPI backend  --->  PostgreSQL/PostGIS (Docker, :5435)
   Overview / Investigations / Reports      jobs + worker processes      artifact store (artifacts/)
                                              |
                                              v
                                   science/ (atlas_science, pure Python: no web or DB code)
evaluation/ (synthetic generator, truth, scoring) is separate; runtime never reads evaluation/truth.
```

Flow: the frontend calls the API; uploads become hashed assets; detections and investigation runs
are background jobs; the worker calls `atlas_science`; every result file is stored with its
SHA-256 and read back only after verification.

## 3. Integrated models and algorithms

| Module | Method ID | Kind | Status |
|---|---|---|---|
| Detection (default) | `atlas-sar/dark-region-1` | classical local contrast | evaluated, PARTIAL |
| Detection (optional) | `atlas-sar/dark-region-x1` | classical multi-scale + hysteresis | experimental |
| Detection (optional) | `atlas-sar/physics-1` | classical, noise-aware, with quality tiers | experimental, retrospective only |
| Detection (optional) | TideTrace U-Net++ `@1e69cb7` | AI (MIT licence) | experimental; edge artefacts |
| Observation quality | `atlas-sar-suitability/1` | damping margin above radar noise | heuristic |
| Radiometry | `atlas-s1-grd/2` | calibration, noise status per pixel | used for real-scene analysis |
| Backtracking | ATLAS V3 ensemble (`atlas-v3/config-1.2`) | Lagrangian ensemble, wind + current | FAILED validation |
| Vessel correlation | V3 AIS matching (10 min, 30 min gaps, 40 kn) | rule-based | part of V3 |
| Forward consistency | V3 forward IoU | simulation | part of V3 |
| Decision | V3 ranking + sensitivity + abstention | rule-based | part of V3 |
| Vessel context | `atlas-vessel-context/1` | derived from recorded AIS | context only, new |
| Future movement | conditional forward drift | simulation, no extrapolation | not a forecast |

## 4. Research-only or rejected (not in the app)

TinyUNet and EfficientNet-B0 U-Net (failed the integration gate, D124); OilSegSARFormer, Neeraksh,
SegFormer-B0 (no licence, D123); haziqlandge, SpillTrace, OilSlick YOLO, OilSpillNet checkpoints
(no licence; this sprint); stratified ensemble sampling and consensus rules (x1 study, D120-D122,
not adopted); SNAP-style clipped noise removal (raised false alarms, D125).

## 5. Module status

| Capability | Implemented | Integrated | Manually verified | Automated tested | Scientifically validated |
|---|---|---|---|---|---|
| SAR upload and display | yes | yes | yes (owner) | yes | n/a |
| Automatic detection (4 detectors) | yes | yes | yes (owner, benchmark) | yes | PARTIAL (classical); others retrospective |
| Observation quality | yes | yes (physics detector) | no | yes | no |
| Slick review gate | yes | yes | yes | yes | n/a |
| Environmental preflight | yes | yes | yes | yes | n/a |
| Backtracking | yes | yes | yes (synthetic) | yes | FAILED |
| AIS correlation and ranking | yes | yes | yes (synthetic) | yes | FAILED |
| Forward consistency | yes | yes | yes (synthetic) | yes | FAILED |
| Vessel context | yes | yes | no | yes | no (context only) |
| Future movement | yes | yes | yes (synthetic fixture) | yes | no (not a forecast) |
| PDF and evidence package | yes | yes | yes (owner) | yes | n/a |
| Real full investigation | data prepared | partial | no | no | no (no accepted real slick) |

## 6. Data providers and formats

| Data | Provider | Format into ATLAS |
|---|---|---|
| SAR | Copernicus Sentinel-1 IW GRD via Microsoft Planetary Computer (`scripts/fetch_sentinel1_grd_window.py`) | GeoTIFF, VV and VH sigma0 dB, UTM 10 m |
| AIS | NOAA MarineCadastre daily archives (US waters) | CSV (ATLAS columns) |
| Wind | ECMWF ERA5 u10/v10 (CDS API) | normalized NetCDF with currents |
| Currents | Copernicus Marine GLOBAL_ANALYSISFORECAST_PHY_001_024 | normalized NetCDF |
| Slick | detection result or analyst drawing | GeoJSON polygon |

## 7. Startup

```sh
docker start atlas-db-1                                   # PostgreSQL/PostGIS on :5435
(cd backend && uv run python -m atlas_api)                # API  http://127.0.0.1:8001
(cd frontend && pnpm dev)                                 # UI   http://localhost:3000  (open this)
```

Restart both after pulling this working tree: the API serves the new presentation-report and case
title endpoints, and the UI serves operator mode. Research mode: `http://localhost:3000/research`.
The "N" badge at the bottom-left of the dev server is Next.js's development indicator; it does not
appear in a production build (`pnpm build && pnpm start`).

## 8. Demonstration cases (in the main database)

| Case | Type | Use |
|---|---|---|
| REAL Sentinel-1 High Island 536, 2023-07-12 | Real observation | **Main demo**: complete real investigation, run `c72cbe24-2688-44cf-b7de-a1088c2bbebd` |
| Synthetic demo 3b6da7f53ef1 | Synthetic demo | full pipeline with simulated vessels |
| BENCHMARK DEMO, NGA-Spill tile 1774 | Real detection benchmark | detection on a labelled tile |
| REAL Sentinel-1 off Florida, 2024-08-16 | Real observation | difficult case: faint streak |
| REAL Sentinel-1 MC20, 2023-09-24 | Real observation | difficult case: low wind, noise floor |

**High Island results (loaded from the API, not hard-coded):** Sentinel-1A 2023-07-12 00:18:45
UTC; automatically detected partial slick 1.17 km² (physics-aware detector, accepted by the
owner); ERA5 + Copernicus Marine forcing; 184,213 AIS reports from 558 vessels; 12 h traced back
with 1,000 particles and 100% survival; 96 vessels assessed, 4 simulated as sources; 12 h
retrospective future movement; decision **UNKNOWN_SOURCE** ("The available evidence does not
identify a specific source"); 13-page original report; evidence integrity verified (18 files).
The run computed with code `92480c0-dirty`. A regenerated presentation report with the new layout
(14 pages) is offered on the Reports page and stored beside the run; a copy is in
`docs/evaluation/real_hi20230712/report_presentation_regenerated.pdf`. The original report in the
evidence package is unchanged.

## 9. Ten-minute walkthrough (operator mode, High Island)

1. (1 min) **Overview** opens on the completed High Island investigation (real observations are
   shown first; benchmarks and synthetic demos are separate tabs). Point out the status chip
   "Research prototype — validation incomplete"; click **Details** to show Detection PARTIAL,
   Attribution FAILED, MVP NOT MET and the known limitations.
2. (2 min) **Detection**: the image zooms into place; "Detect possible oil spills"; the region is
   described in words; switch **Original / With detected regions**; Review shows the accepted
   observation. ATLAS never accepts on its own.
3. (4 min) **Investigation**: Summary ("The available evidence does not identify a specific
   source"; 96 assessed, 4 simulated; "How certain is this?"), **Possible origin** (play backwards),
   **Vessel evidence** (plain table with closest approach; "Why this vessel was considered"),
   **Possible movement** (12 h, labelled a simulation).
4. (1 min) **Reports**: Download PDF, Download evidence, the presentation report, **Check integrity**
   (18 files verified).
5. (3 min, technical audience) **Research mode**, six visual sections in order: Data Sources (the radar
   image, vessel tracks, wind and current arrows), Detection & Verification (original beside overlay,
   detector pipelines), Historical Reconstruction (particles, origin regions, wind and current layers,
   playback; equations in the Technical details drawer), Vessel Analysis (ranking bars; the selected
   vessel's three bars and simulated slicks against the observed one; F 0.03 is below the 0.1 gate),
   Drift Simulation (map, timeline, area chart), Scientific Evaluation (charts per dataset; PARTIAL /
   FAILED / NOT MET).
6. (1 min) Limitations and next steps (section 11 and 13).

## 10. Interface (final)

Operator mode (default): Overview, Detection, Investigation, Reports. Research mode (`/research`):
the full scientific workspace. Final polish in this release: Inter and Manrope fonts bundled
locally (SIL OFL, no font service); one compact header row; a single research-status chip with a
details dialog; grouped, shortened case names; one primary action per page stage; plain error
wording with technical detail folded away; light map controls; readable vessel table; responsive
down to a phone width. Details: `docs/PRODUCT_INTERFACE_GUIDE.md`.

## 11. Scientific limitations

- Attribution validation FAILED on frozen synthetic held-out sets: false supported leads,
  no correct supported lead, seed sensitivity. The x1 study improved ranking slightly, not decisions.
- Detection PARTIAL: measured only on labelled tiles that all contain oil; look-alike false
  alarms remain high for classical x1 (31-47%) and lower but not zero for physics-1 (10-18%).
- Low-wind scenes are noise-floor limited (MC20); faint streaks are missed (Florida).
- physics-1 tiers strongly damped slicks that reach the noise floor as UNSUPPORTED (High Island).
- Forward consistency reuses the same transport model: not independent verification.
- No real investigation has an accepted slick plus AIS: High Island AIS needs about 820 MB.

## 12. Test results (final)

Science 453 passed; evaluation 42 passed; backend 373 passed; Playwright 16 passed and 1 skipped
(the database-outage test, skipped by design); production build, typecheck and lint clean (the
build runs inside Playwright); fixtures intact; V3 PDF checksum unchanged (`76b06ec3...`); the
High Island evidence re-verified (18 files) after all changes. A browser audit at 1280x720,
1366x768, 1440x900, 1920x1080 and 390x844 found no console errors, failed requests or horizontal
overflow.

## 13. Remaining blockers

- High Island AIS download (about 820 MB) needs owner approval.
- Published reference cases (Zhao et al. 2026) cannot be read (paywalled): not reproducible.
- No licensed third-party detection weights beyond TideTrace.
- OpenDrift comparison not attempted (dependency and disk cost; 5.7 GB free).

## 14. Twenty likely questions

1. **Is ATLAS validated?** No. Attribution FAILED its own acceptance tests; detection is PARTIAL.
2. **What does the score mean?** An evidence compatibility score for ranking; not a probability of guilt.
3. **Can it prove which ship spilled?** No. At most it gives an unverified lead for experts.
4. **Why require analyst review?** Look-alikes (calm water, biogenic films, rain) look like oil.
5. **Which detector is best?** Classical x1 and physics-1 match on Garcia (IoU 0.68); physics-1 has about half the look-alike false alarms; classical remains the default.
6. **Why not a deep model?** Trained models failed the gate on look-alikes; most public weights have no licence.
7. **What is observation quality?** How far the sea background sits above the radar noise floor, i.e. whether a slick could be measured.
8. **Why did MC20 fail?** Low wind: much of the dark water is at the noise floor.
9. **Why did Florida fail?** The streak is 200-300 m wide and only 2-3.5 dB dark.
10. **Where do vessel tracks come from?** NOAA MarineCadastre AIS; gaps over 30 min are not interpolated.
11. **What is backtracking?** An ensemble of simulated particles run backwards with ERA5 wind and CMEMS currents.
12. **What is forward consistency?** Each candidate vessel is simulated as a source and compared with the slick.
13. **Is forward testing independent?** No, it uses the same transport model.
14. **What happens with no suitable vessel?** The decision is unknown source or ambiguous.
15. **Is the synthetic data realistic?** It is controlled test data with known truth; it does not establish real-world accuracy.
16. **Is the future movement a forecast?** No, a model simulation conditioned on available forcing; no extrapolation.
17. **What do the hashes prove?** That files are unchanged since creation; not legal admissibility.
18. **What about non-vessel sources?** Platforms and pipelines are outside the vessel model; ATLAS can only say no vessel stands out.
19. **What data licences apply?** Copernicus (open), ERA5 CC BY 4.0, Copernicus Marine licence, NOAA AIS public domain.
20. **What would make it operational?** Labelled real incidents with vessel truth, independent transport validation, look-alike classification and legal review.

## 15. Screenshots (real app, High Island loaded through the API)

| View | File |
|---|---|
| Overview | `docs/screenshots/release-01-overview.png` |
| Detection | `docs/screenshots/release-02-detection.png` |
| Possible origin | `docs/screenshots/release-03-origin.png` |
| Vessel evidence | `docs/screenshots/release-04-vessels.png` |
| Possible movement | `docs/screenshots/release-05-movement.png` |
| Summary | `docs/screenshots/release-06-summary.png` |
| Reports | `docs/screenshots/release-07-reports.png` |
| Research mode | `docs/screenshots/release-08-research-mode.png`; sections `research-01` to `research-06` (plus `03b`, `04b`, `04c`) |
| Research status details | `docs/screenshots/release-09-validation-details.png` |
| Earlier captures | `product-*.png`, `final-*.png`, `hi-0*.png`, `dashboard-*.png` |
