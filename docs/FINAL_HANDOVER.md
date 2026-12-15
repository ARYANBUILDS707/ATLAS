# ATLAS final handover (2026-12-15)

**Status: research prototype.** The application works end to end. Attribution validation **FAILED**, detection validation is **PARTIAL**, and scientific MVP acceptance is **NOT MET**. No result here is evidence of real-world attribution accuracy, and nothing identifies a responsible vessel.

Branch `feature/job-execution`. HEAD `35f8ec8`. Everything since is uncommitted.

## 1. Features

| Area | Implemented |
|---|---|
| Transport | Vectorized RK4 drift with windage, current bias, diffusion; forcing preflight (coverage, cadence, land) |
| Attribution | Ensemble backtracking with origin densities and 50/90% mass regions; AIS correlation; ranking with abstention; forward consistency; decisions with sensitivity flags; UNVERIFIED CANDIDATE LEAD presentation |
| Forecast | Conditional forward drift of the observed slick |
| Jobs and API | FastAPI with a PostGIS store; bounded process pool; cancellation; restart recovery; immutable published decisions |
| SAR detection | Classical dark-region extractor (default); multi-scale classical x1 (experimental, new); pretrained TideTrace U-Net++ (experimental); manual annotation (fallback) |
| Evidence | PDF report, evidence package, manifest, integrity re-hash |
| Real data | Sentinel-1 GRD windows (Planetary Computer), MarineCadastre AIS, ERA5, CMEMS; adapters with provenance |
| Dashboard | Map-centric workspace with basemaps, workflow steps, collapsible panels, detector cards, candidate table, timeline, forward drift, evidence export |
| Evaluation | Truth-isolated synthetic generator and scorer; baselines B1-B4; sensitivity; x1 study |

## 2. Module status

| Module | Status |
|---|---|
| M0.1-M3.1 | Complete, approved and merged |
| M3.2 Forward consistency | Implemented; scientific validation FAILED |
| M3.3 Forward drift | Implemented and tested; drift accuracy not evaluated |
| M3.4 Jobs and run API | Implemented and tested |
| M4.1 Dashboard | Implemented, redesigned this sprint; browser-tested |
| M4.2 SAR and real data | Implemented. Detection PARTIAL. Two real matched cases loaded; no accepted observation |
| M4.3 Reports and integrity | Implemented and tested |
| M5.1 Evaluation | Complete; FAILED. x1 study in section 6 |

## 3. Automatic detection

Labelled real data: NGA-Spill, Niger Delta 2015-16. Every sampled tile contains oil, so clean-water and look-alike false-alarm rates are **NOT EVALUATED** for any detector.

| Detector | Sample | IoU | Precision | Recall | Dice | FP pixels |
|---|---|---|---|---|---|---|
| Classical (default) | D103, 60 tiles (now seen) | 0.38 | 0.75 | 0.43 | 0.55 | - |
| Pretrained | D103, 60 tiles (now seen) | 0.23 | 1.00 | 0.23 | 0.38 | - |
| Classical (default) | x1 held-out, 60 fresh tiles | 0.330 | 0.935 | 0.338 | 0.496 | 31,831 |
| **Classical x1 (multi-scale + hysteresis)** | x1 held-out, 60 fresh tiles | **0.553** | 0.849 | 0.614 | 0.712 | 146,667 |
| Pretrained / pretrained x1 | x1 held-out, 60 fresh tiles | 0.225 | 1.000 | 0.225 | 0.367 | 4 |

- Held-out pixel denominators: 1,346,914 oil pixels in 1,591 km².
- The x1 variant was chosen on 40 development tiles only (`docs/evaluation/sar_experimental/`).
- **Classical x1 improves overlap on labelled oil but brings 4.6× the false-positive pixels.** On the real MC20 scene it marks large low-wind patches. It is therefore an experimental option; the evaluated classical detector stays the default.
- **No-data-aware stitching did not remove the pretrained model's edge artefact** (negative result).

Real scenes (unlabelled):

| Scene | Classical | Classical x1 | Pretrained |
|---|---|---|---|
| MC20 2023-09-24 | 0 | 20 candidates, mostly low-wind patches; thin streaks missed | 20; 51% of pixels within 500 m of no-data flagged |
| Florida 2024-08-16 (NOAA MPSR) | 0 | 0 | 5, all on the no-data border |

The streak NOAA reported off Florida is about 200-300 m wide at 2-3.5 dB contrast. It is below every detector's threshold. No candidate on either real scene is defensible, so **no automatic real observation exists**.

Benchmark demo (`docs/evaluation/benchmark_demo/`): one NGA-Spill development tile, classical detector, 1 candidate with IoU 0.74 against the published label. It is a demonstration, not a measurement, and not an investigation.

## 4. Real-data investigations

| Case | ID | Inputs (REAL) | State |
|---|---|---|---|
| MC20, Taylor Energy site (non-vessel context) | `16ea624d-6433-4f24-a44f-1b016af5e8eb` | S1 VV/VH; AIS in 3 parts (533,193 rows, all loaded); ERA5 + CMEMS v2 | Waiting for the owner's annotation and acceptance |
| Florida, NOAA MPSR 2024-08-16 23:28 UTC | `7e2b038d-71bc-460e-8237-ffb7aa25c170` | S1 VV/VH; AIS (133,283 rows, 608 vessels); ERA5 + CMEMS | Preflight diagnostic PASS; no defensible candidate; waiting for the owner |
| Benchmark demo | `9819ceec-6ed4-403c-8410-45cf4bf94036` | NGA-Spill tile | Detection only |

Selection criteria and every scene considered: `docs/evaluation/real_fl_20240816/README.md`. **No real investigation has been run**: each needs an observation reviewed and accepted by the owner.

## 5. Original scientific validation (unchanged)

Held-out results (16 synthetic cases, `docs/evaluation/RESULTS.md`):
- Recall@1 4/9, Recall@3 8/9, MRR 0.66.
- False supported leads 3/16; correct supported leads 1/9.
- Forward testing changed no ranking metric.
- Decisions depend on the seed.

Validation: **FAILED**.

## 6. Attribution study x1

The protocol is in `docs/evaluation/attribution_x1/README.md` (D120-D122): fresh seeds, choices made on development cases only, held-out scored once.

| Held-out, 29 cases (14 source-present) | R@1 | R@3 | MRR | False leads | Correct leads | Abstain |
|---|---|---|---|---|---|---|
| V3 original, seed 1 | 4/14 | 14/14 | 0.58 | 8/29 | 0/14 | 21/29 |
| 40 members, ranking over 3 seeds (primary) | 5/14 | 13/14 | 0.66 | 6/29 | 0/14 | 23/29 |
| 80 members, ranking over 3 seeds | 6/14 | 13/14 | 0.68 | 6/29 | 0/14 | 23/29 |
| 40 members, consensus with forward IoU ≥ 0.3 | 5/14 | 13/14 | 0.66 | 0/29 | 0/14 | 29/29 |
| B2 historical proximity / B4 peak only | 4/14 / 1/14 | 7/14 / 12/14 | 0.46 / 0.43 | - | - | - |

- **Ensemble size:** more members (not more particles per member) improved ranking and seed stability. Leader agreement rose from 15/29 to 19/29, and the minimum 90%-region IoU from 0.25 to 0.49.
- **Origin error:** median 1.55 → 1.48 km.
- **Not helpful:** stratified sampling, a finer 500 m grid and more forward particles.
- **Forward consistency:** its effect was inconsistent (helped on held-out, hurt on development). Its value is not demonstrated.
- **Unknown-source handling:** unsolved. False leads persist in F03 and F07b. The only zero-false-lead rule abstains in every case.
- **Status:** validation remains **FAILED**, and x1 stays experimental.

## 7. Acceptance matrix

| Criterion | Status | Evidence |
|---|---|---|
| Scientific attribution validation | **FAILED** | `RESULTS.md`; x1 did not fix decisions |
| MVP scientific acceptance | **NOT MET** | F03, F07, AC09 |
| Automatic SAR detection | **PARTIAL** | Held-out NGA tiles measured; clean and look-alike unmeasured; real scenes not delineated |
| Real-data investigation | **NOT RUN** | Inputs loaded and verified; awaiting owner-accepted observation |
| Original V3 unchanged | PASS | Methodology ID `atlas-v3/config-1.2/rules-c18` in API and stored runs |
| Frozen fixtures and V3 PDF | PASS | `atlas_evaluation.verify`; SHA-256 76b06ec3… |
| Truth isolation, offline run | PASS | Sandbox: truth reads and outbound network denied; job SUCCEEDED |
| Database outage and recovery (isolated container) | PASS | `hardening.json` |
| Cancellation; kill and restart recovery | PASS | Cancelled job publishes nothing (409); interrupted job FAILED/INTERRUPTED; new job SUCCEEDED |
| Model hash; provider provenance; all AIS parts loaded | PASS | `static_checks.json` (3/3 MC20 parts and 1/1 Florida part, row for row) |
| Artifact integrity; path safety | PASS | Stored runs re-hashed; storage tests |
| Dependencies and migrations | PASS | `uv lock --check` ×3; `alembic check` |
| Frontend build, typecheck, lint, browser | PASS | Section 8 |
| No secrets, model binaries or raw data in Git | PASS | `static_checks.json`: 0 risky paths, none > 5 MB |

## 8. Tests (this sprint, actual counts)

| Suite | Result |
|---|---|
| science (with the ml extra) | 428 passed (+10 this sprint) |
| backend | 370 passed (+2 this sprint; the earlier "320" was the overnight count) |
| evaluation | 42 passed (+3) |
| Browser (Playwright, production build) | 14 passed, 1 skipped (the outage test stops the shared ATLAS database; covered by the isolated outage check instead) |
| Frontend | typecheck, lint, production build: pass |
| Live hardening (`scripts/hardening/live_checks.py`) | 3/3 pass |
| Static checks (`scripts/hardening/static_checks.py`) | all pass |

## 9. Known failures and limitations

- Attribution validation FAILED; x1 did not change that (section 6).
- Detection: clean-water and look-alike false alarms are unmeasured. Thin, low-contrast streaks are missed. Pretrained edge artefacts remain. Look-alikes are never classified.
- No real investigation exists: both real cases wait on owner review. MC20 is a non-vessel context. NOAA marks the Florida event as unconfirmed.
- Synthetic evaluation: one generator by the same author; open water; no coastline.
- Basemap tiles need the network. The OpenStreetMap policy allows light use only; the EOX imagery is non-commercial (CC BY-NC-SA 4.0). The neutral grid is the offline fallback and the default in tests.
- The evaluation freeze record differs for files changed after it (D115). x1 uses its own registry.

## 10. Start the application

```sh
docker compose up -d --wait
(cd backend && uv run alembic upgrade head)
(cd backend && uv run python -m atlas_api)            # http://127.0.0.1:8001
(cd frontend && pnpm dev)                              # http://127.0.0.1:3000
```

The SAR model, needed for the pretrained option: `(cd science && uv run python ../scripts/fetch_sar_model.py)`. It is verified by SHA-256 and kept outside Git.

## 11. Demonstration (about 10 minutes, real application data)

1. Open http://127.0.0.1:3000. Point out the validation pill (click it for details), the workflow steps and the basemap selector.
2. **Automatic detection (labelled real SAR):** select "BENCHMARK DEMO, detection only".
   - In step 3, run *Classical dark-region extractor*: one candidate; click its row to highlight it.
   - Switch to *Multi-scale* to compare.
   - Explain that this is a labelled tile, not an investigation.
3. **Real matched case:** select "REAL Sentinel-1 off Florida".
   - Show the stored real inputs in step 2.
   - Run both detectors: classical finds nothing, and the pretrained model's 5 candidates sit on the no-data border.
   - Explain why no observation was accepted.
4. **Full investigation (synthetic, labelled as such):** create a case from `data/fixtures/dev/3b6da7f53ef1`.
   - Upload `slick.geojson`, `forcing.nc` (provider and licence from its `manifest.json`) and `ais.csv`.
   - Accept the observation, then *Check coverage* and *Start investigation*.
   - Explore the timeline, origin density, candidates, forward footprints and the decision with its validation warnings.
   - On the Evidence tab: *Check integrity*, then download the report and the package.
5. **Blocked run:** case `data/fixtures/dev/8c2462d0787f`. Preflight refuses it with structured reasons.

## 12. Screenshots, reports, evidence

- Screenshots: `docs/screenshots/`.
  - `final-01-initial-workspace.png`
  - `final-02-satellite-detection-real.png`
  - `final-03-candidate-review-real.png`
  - `final-04-active-investigation.png`
  - `final-05-historical-origin-map.png`
  - `final-06-candidate-results.png`
  - `final-07-evidence-export.png`
  - `dashboard-blocked-1440x900.png` (invalid or blocked run)
  - `final-09-validation-details.png`
  - Earlier `dashboard-*.png`.
- Evaluation: `docs/evaluation/` (`RESULTS.md`, `sar_nga_spill.*`, `sar_experimental/`, `attribution_x1/`, `real_mc20/`, `real_fl_20240816/`, `benchmark_demo/`, `hardening.json`, `static_checks.json`).
- Reports and packages are produced per run under `artifacts/` (ignored) and downloaded from the Evidence tab.

## 13. Working tree and suggested commits

- Nothing is committed or pushed.
- About 36 modified files, 1 deleted (`frontend/src/components/map-canvas.tsx`) and about 93 untracked paths (overnight plus this session).
- The tree would add about 39 MB, with no file over 5 MB. That includes the x1 fixtures (17 MB) and their truth (0.5 MB).
- Raw data (`data/raw/`), model weights (`models/`) and `artifacts/` are ignored.

Suggested commits, in order:
1. **M3.3-M3.4-M4.1-M4.3** (overnight): jobs, run API, dashboard, reports. `backend/src` executor, runs, results, reporting, services, plus their tests.
2. **M4.2 SAR**: `science/src/atlas_science/{sar,sar_model,presentation,providers}.py` and tests; backend detection; `data/sar/`; SAR scripts; D99-D110.
3. **Real matched data**: fetch, normalize and case scripts; `docs/evaluation/real_mc20/`, `real_fl_20240816/`, `benchmark_demo/`; `docs/REAL_DATA_INTEGRATION.md`; D111-D117 and D119.
4. **M5.1 evaluation** (overnight): `scripts/evaluation/{infer,baselines,common,freeze,sensitivity}.py`, `evaluation/src/.../score.py`, `docs/evaluation/RESULTS.md`, metrics.
5. **SAR x1**: `sar_experimental.py` and tests; the `classical_x1` API detector; `scripts/evaluation/sar_*`; `docs/evaluation/sar_experimental/`; D118.
6. **Attribution x1**: `uncertainty.py` (stratified sampling) and tests; `evaluation/{seeds_x1.toml,frozen_x1.json}`; `families_x1`, `generate_x1`, `score_x1`, `tests/test_x1.py`; x1 fixtures and truth; `attribution_x1.py`, `x1_report.py`; `docs/evaluation/attribution_x1/`; D120-D122.
7. **Frontend redesign**: `frontend/src/**`, `e2e/`, `playwright.config.ts`, `eslint.config.mjs`, screenshots.
8. **Hardening and docs**: `scripts/hardening/`, `hardening.json`, `static_checks.json`, `.gitignore`, PROGRESS, FINAL_HANDOVER, FINAL_SPRINT_PROGRESS.
