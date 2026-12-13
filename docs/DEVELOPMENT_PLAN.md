# Development plan

96 hours, one developer with Claude Code. Day *n* covers hours 24(n−1) to 24n; the start time is
not yet recorded. Module status is tracked in [PROGRESS.md](PROGRESS.md). Page numbers refer to V3.

P0 is mandatory; P1 is conditional on P0 gates passing.

## Order and gates

| Day | Modules, in order | Exit gate |
|---|---|---|
| 1 | M0.1, M0.2, M0.3, M1.1, M1.2, M1.3 | A frozen synthetic case loads, is reviewed and passes preflight |
| 2 | M2.1, M2.2, M2.3, M3.1, M3.2, M3.4, M4.1 (start) | Full F01 path runs end to end; unknown and ambiguous cases work |
| 3 | M4.1 (finish), M4.3, then M3.3, M4.2 | P0 UI and export complete before any P1 work |
| 4 | M5.1 | Freeze features; held-out evaluation; fresh start; demo |

The complete scientific vertical slice comes first; advanced targets stay in scope behind it.
Clarifications C01-C07 in [IMPLEMENTATION_AMENDMENT.md](IMPLEMENTATION_AMENDMENT.md) apply.

**Cut order** if behind: M4.2, then M3.3. Never cut abstention, truth isolation, preflight or
tests. If compute is too slow, reduce the declared hypothesis budget or horizon, rerun, and mark
untested alternatives (p17).

## Modules

### M0.1 Repository foundation
- **Depends:** none. **Priority:** P0.
- **Deliverables:** documentation, ignore and editor rules, environment template, placeholders.
- **Acceptance:** all files exist; V3 unchanged; no code, dependencies or containers.

### M0.2 Backend, frontend and PostGIS setup
- **Depends:** M0.1. **Priority:** P0.
- **Deliverables:** uv project pinned to 3.12; FastAPI health endpoint; Next.js shell; Docker
  Compose with PostGIS; Pytest and Playwright smoke tests.
- **Acceptance:** fresh start works on arm64; PostGIS image and scientific wheels verified;
  versions pinned; documented commands were executed; truth folder absent from the API mount and
  image.
- **Prerequisite:** port 8000 was occupied on 2026-12-13. Use another API port or ask the owner to
  free it; do not kill existing processes.

### M0.3 Database models and API contracts
- **Depends:** M0.2. **Priority:** P0.
- **Deliverables:** Alembic migration for the eight entities; Pydantic schemas; versioned
  scientific config; job state machine; executor and storage interfaces.
- **Acceptance:** migration applies to an empty database; contract tests pass; invalid state
  transitions rejected; config is hashed per run.

### M1.1 Independent synthetic truth generator
- **Depends:** M0.3. **Priority:** P0.
- **Deliverables:** finer-step RK4 generator with different spreading, forcing perturbations and
  observation mask distortion; fictional vessels; fixtures F01-F07; development cases and at least
  12 held-out seeds, frozen before tuning; `manifest.json` per case.
- **Acceptance:** same seed reproduces files; no `science/` solver imports; truth written only to
  `evaluation/truth/`; every asset labelled synthetic.

### M1.2 Slick intake and geometry characterization
- **Depends:** M0.3. **Priority:** P0.
- **Deliverables:** WGS84 Polygon/MultiPolygon validation; area, perimeter, centroid, bounding box,
  compactness 4πA/P², orientation (undefined when axis ratio < 1.2); review and audit (A05);
  optional sourced installations (deferred to M3.2, D44).
- **Acceptance:** AC01; invalid, zero-area, polar and antimeridian inputs rejected; unreviewed or
  rejected slicks cannot produce leads.
- **Run gate (C08, D30):** unreviewed or rejected slicks are refused before job execution, with a
  structured reason and audit event; the execution workflow applies the same gate, and both are tested.

### M1.3 Environmental providers and preflight
- **Depends:** M0.3, M1.1. **Priority:** P0.
- **Deliverables:** provider interface; synthetic NetCDF adapter; UTC and coordinate
  normalization; bilinear space and linear time interpolation; buffer from
  V_bound = max current + α_max × max wind + max member bias, times horizon, plus margins (p7).
- **Acceptance:** AC02, F05; no zero-filling; unsupported coverage blocks or requires explicit
  horizon reduction; native cadence and grid recorded.

### M2.1 Vectorized transport solver
- **Depends:** M1.3. **Priority:** P0.
- **Deliverables:** drift-model interface; NumPy midpoint solver, forward and backward, with
  `v = u_current + α·u_wind + b` and noise `sqrt(2K|dt|)·Z` (p8); land and domain rejection.
- **Acceptance:** AC03 (error ≤ 10 m; zero velocity stationary); F01 analytic case; no
  per-particle Python loops; lost particles stay lost, counted by cause and member.

### M2.2 Ensemble backtracking and origin surfaces
- **Depends:** M1.2, M2.1. **Priority:** P0.
- **Deliverables:** area-uniform seeding; 10 × 100 particles; α 0.01-0.04; current bias σ 0.10 m/s
  per axis, bounded ±0.30; K sampled per member, uniform 1-10 m²/s; 12 h horizon (max 24); 600 s
  step; 1 km histogram grid with configurable smoothing; time-indexed H(t,x,y); 50% and 90% mass
  regions.
- **Acceptance:** AC04 (sum within 1e-6, survival recorded); AC06 for these artifacts; survival
  bands per C01; missing slices stay invalid; no release age chosen from density.
- **Settled:** Q7 (D57).

### M2.3 AIS ingestion and space-time matching
- **Depends:** M1.1, M2.2. **Priority:** P0.
- **Deliverables:** AIS provider; ID and time normalization, quarantine, deduplication; spatial
  query; interpolation (gap ≤ 30 min, speed ≤ 40 kn default); fit f(t) over a 1 km disk every
  10 min (p10); local and global coverage; eligible/total bins.
- **Acceptance:** AC05, F04; no extrapolation; missing positions are null, not zero; observed and
  interpolated points distinguished.

### M3.1 Ranking, anomalies and abstention
- **Depends:** M2.3. **Priority:** P0.
- **Deliverables:** L = max f(t); S = mean of available bins within ±20 min of the peak, peak
  included (S = L, flagged, if fewer than two); R0 = 0.75L + 0.25S; anomalies as context only;
  decision gates and precedence (p11, A07, C06).
- **Acceptance:** AC09, F03, F06, F07; local coverage < 0.5 or survival < 0.8 bars a supported
  lead; gaps add no rank; UNKNOWN_SOURCE always retained.
- **Settled:** Q5, Q10, Q11 (C13-C15).
- **Publication (D31):** whichever module first publishes results makes published decisions
  immutable and tests it.

### M3.2 Candidate-specific forward consistency
- **Depends:** M3.1. **Priority:** P0.
- **Deliverables:** top three by R0 (up to five); up to two release bins each, ≥ 30 min apart; point and 30 min
  moving release; 200 particles per hypothesis; common grid; IoU, centroid error, observed
  coverage; F = median valid IoU with best, range and count; R = 0.6R0 + 0.4F.
- **Acceptance:** AC07; equal budget and no candidate-specific tuning; at least half the
  hypotheses and the best one valid for a strong lead; R never compared with untested R0; output
  labelled shared-model consistency. Gates: top tested R0 < 0.2 or F < 0.1 gives insufficient
  evidence; top two R within 0.1, rank flips or plausible untested gives AMBIGUOUS.
- **Settled:** Q13 (C16): forward evidence removes neither a rank flip nor eligibility instability.
- **Settled:** Q14 (C18), Q15 (C19). Scientific validation FAILED; MVP acceptance NOT MET.
- **Deferred:** recalibration, until after M3.4, M4.1 and M4.3; any new method is versioned.

### M3.3 Conditional forward forecasting
- **Depends:** M1.3, M2.1. **Priority:** P1.
- **Deliverables:** +6/+12 h envelope from the observed slick.
- **Acceptance:** runs only when forcing coverage passes; labelled retrospective simulation
  (historical fields) or conditional forecast (forecast fields); disabled otherwise.

### M3.4 Job execution and run API
- **Depends:** M2.2, M3.2. **Priority:** P0.
- **Deliverables:** `ProcessPoolExecutor` implementation of the executor interface; run creation,
  job status, cancel and result endpoints (p13), with validation status (C19); orphaned-job handling (A06).
- **Acceptance:** eligibility and preflight repeated at admission; legal state transitions; no
  partial results; no scientific computation inside HTTP requests.

### M4.1 Investigator dashboard and timeline
- **Depends:** M3.2, M3.4 (skeleton may start after M0.3). **Priority:** P0.
- **Deliverables:** case header, map, UTC timeline, candidates, footprint comparison, decision
  panel, export control (p14); validation status and experimental label (C19).
- **Acceptance:** UI part of AC10; keyboard timeline control; scoring cadence shown separately from
  display cadence; real job status; works offline; no mock results shown as science.

### M4.2 SAR candidate extraction and data integration
- **Depends:** M1.2, M1.3. **Priority:** P1.
- **Deliverables:** threshold/morphology extraction with Rasterio and OpenCV (p6); real-data
  provider adapters.
- **Acceptance:** regions labelled candidate slicks and sent to review; pixel IoU, precision and
  recall with denominators, or NOT EVALUATED; each asset labelled real, synthetic or mixed, with
  license; no unmatched data presented as a matched incident.

### M4.3 Evidence reports and integrity verification
- **Depends:** M3.2, M4.1. **Priority:** P0.
- **Deliverables:** ReportLab/Matplotlib report; export set; manifest; verification script; validation status and limitations (C19).
- **Acceptance:** integrity part of AC10 (altered or missing files detected); report states
  limitations and NOT RUN items; no legal admissibility claim.

### M5.1 Scientific evaluation, integration and release
- **Depends:** all P0 modules. **Priority:** P0.
- **Deliverables:** baselines B1-B4; held-out evaluation; ablations; sensitivity runs;
  end-to-end tests; run instructions; known limitations.
- **Acceptance:** AC06, AC08, AC11; metrics reported with sample counts; parameters frozen before
  held-out runs; each gate recorded PASS / FAIL / DEFERRED with evidence path. A failed mandatory
  gate prevents claiming a complete V3 MVP.

## Traceability

| Fixture | Built | Verified in |
|---|---|---|
| F01 constant/zero drift | M1.1 | M2.1; full path M3.2 |
| F02 variable/moving release | M1.1 | M3.2, M5.1 |
| F03 absent source | M1.1 | M3.1 |
| F04 wrong time / gap | M1.1 | M2.3 |
| F05 missing forcing | M1.1 | M1.3 |
| F06 similar vessels | M1.1 | M3.1 |
| F07 non-vessel / look-alike | M1.1 | M3.1 |

| Baseline (all in M5.1) | Definition |
|---|---|
| B1 | Nearest to observed slick |
| B2 | Historical fixed-radius nearest |
| B3 | Deterministic backward drift |
| B4 | Ensemble with peak-only matching |

| Test | Module | Test | Module |
|---|---|---|---|
| AC01 geometry | M1.2 | AC07 forward | M3.2 |
| AC02 forcing | M1.3 | AC08 uncertainty | M5.1 |
| AC03 analytic solver | M2.1 | AC09 decision | M3.1 |
| AC04 density | M2.2 | AC10 integrity/UI | M4.1, M4.3 |
| AC05 time match | M2.3 | AC11 delivery | M5.1 |
| AC06 repeatability | M2.2, M5.1 | | |

**AC08 sensitivity (M5.1):** 500/1000/2000 particles; 10/20 members; 600/300 s; seeds; final
weights 0.4/0.6 and 0.8/0.2; tolerance 0.5/1/2 km; alternate grid; peak-only comparison. Report
rank flips.

**Metrics:** Recall@1 and @3, MRR, origin distance, mass-region coverage and area, time error,
false supported-lead rate, abstention, latency, sample counts. Targets, not results: Recall@3
≥ 80% on source-present held-out cases; core job < 120 s.

## Major-project roadmap

Not in this sprint.

1. Real matched incidents, AIS rights and domain expert review.
2. OpenDrift adapter and cross-check.
3. Multiple observations and improved release-time constraints.
4. Oil chemistry and weathering.
5. Validated SAR segmentation models.
6. Calibrated source probabilities, only with independent incident data.
7. Distributed workers, object storage, authentication, deployment hardening.
