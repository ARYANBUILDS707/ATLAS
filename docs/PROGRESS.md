# Progress

Status values: NOT STARTED, IN PROGRESS, COMPLETE. Test values: NOT RUN, PARTIAL, PASS, FAIL,
DEFERRED.
A test is PASS only with recorded evidence.

## Modules

| Module | Priority | Status |
|---|---|---|
| M0.1 Repository foundation | P0 | COMPLETE, approved |
| M0.2 Backend, frontend, PostGIS | P0 | COMPLETE; manually verified and merged into `develop`; truth isolation DEFERRED |
| M0.3 Database models and API contracts | P0 | COMPLETE, approved and merged |
| M1.1 Synthetic truth generator | P0 | COMPLETE, approved and merged |
| M1.2 Slick intake and geometry | P0 | COMPLETE, approved and merged |
| M1.3 Environmental providers and preflight | P0 | COMPLETE, approved and merged |
| M2.1 Vectorized transport solver | P0 | COMPLETE, approved and merged |
| M2.2 Backtracking and origin surfaces | P0 | COMPLETE, approved and merged |
| M2.3 AIS ingestion and matching | P0 | COMPLETE, approved and merged |
| M3.1 Ranking, anomalies, abstention | P0 | COMPLETE, approved and merged |
| M3.2 Forward consistency | P0 | Implementation COMPLETE (uncommitted); scientific validation FAILED |
| M3.3 Forward forecasting | P1 | NOT STARTED |
| M3.4 Job execution and run API | P0 | NOT STARTED |
| M4.1 Dashboard and timeline | P0 | NOT STARTED |
| M4.2 SAR extraction and data integration | P1 | NOT STARTED |
| M4.3 Evidence reports and integrity | P0 | NOT STARTED |
| M5.1 Evaluation, integration, release | P0 | NOT STARTED |

**Scientific validation status: FAILED. Complete scientific MVP acceptance: NOT MET** (F03, F07,
AC09). `SUPPORTED_LEADS` is experimental algorithm output (C19).

M0.1 checks, 2026-12-13: V3 SHA-256 unchanged
(`76b06ec32d087c35aec123ddd3dba871c435337d8a0f7cbe7d3d00ff57783837`); ignore rules checked on
sample paths; module and test IDs present; relative links resolve. These are repository checks,
not scientific tests.

## M0.2 verification (2026-12-13, branch `feature/backend-foundation`)

These are engineering checks, not scientific tests.

| # | Check and command | Result |
|---|---|---|
| 1 | `uv run python --version` | PASS: 3.12.13 |
| 2 | `uv sync --locked`, `pnpm install --frozen-lockfile`, also in a clean copy | PASS (warm package caches) |
| 3 | Backend import and OpenAPI paths | PASS: two health paths |
| 4 | `GET /api/v1/health`, database up and stopped | PASS: 200 in 1 ms both times |
| 5 | `SELECT 1` | PASS |
| 6 | `PostGIS_Full_Version()`, `ST_Distance`; image architecture | PASS: PostGIS 3.6.1, 111319.49 m for 1° at the equator, linux/arm64 |
| 7 | `GET /api/v1/health/ready`, database up | PASS: 200 in 32 ms |
| 8 | Readiness with database stopped, and with a silent TCP server | PASS: 503 in 2 ms; 503 in 2.01 s |
| 9 | Alembic upgrade (twice), current, check, downgrade, upgrade; empty-database test | PASS: revision 0001, no pending operations |
| 10 | `pnpm typecheck` | PASS |
| 11 | `pnpm lint` | PASS |
| 12 | `pnpm build` | PASS: about 3 s |
| 13 | `ATLAS_E2E_OUTAGE=1 pnpm test:e2e` (Chromium headless shell) | PASS: 3 of 3; database indicator fails and recovers |
| 13 | One-off script stopping and restarting the real API | PASS: backend error, database unknown, then recovery |
| 14 | Map canvas loads; no non-localhost requests | PASS; screenshot inspected |
| 15 | `.env`, `frontend/.env.local` ignored; password absent from committable files and build output | PASS |
| + | `uv run pytest` | PASS: 10 of 10, one deprecation warning |
| + | Row survives `docker compose down` and `up` | PASS |
| + | Scientific stack resolves to arm64 wheels only (`uv pip compile --only-binary :all:`, macOS and manylinux), nothing installed | PASS (resolution only; imports NOT RUN) |
| + | Truth absent from API image and mounts | DEFERRED: no inference image exists |

**Versions.** Docker 29.10.1, Compose 5.8.1, PostgreSQL 17.7, PostGIS 3.6.1. FastAPI 0.168.0,
Uvicorn 0.56.0, Pydantic 2.14.4, pydantic-settings 2.16.4, SQLAlchemy 2.1.10, psycopg 3.3.10,
Alembic 1.20.1, Pytest 9.2.0, HTTPX 0.29.0. Next 16.5.1, React 19.3.1, MapLibre 5.24.1,
TypeScript 5.9.3, ESLint 9.39.5, Tailwind 4.3.3, Playwright 1.66.0.

**Timings.** First `docker compose up` including image pull 20 s; Chromium download 26 s;
backend tests 3 s; browser tests about 18 s.

## M0.3 verification (2026-12-13, branch `feature/data-contracts`)

Engineering checks, not scientific tests.

| # | Check | Result |
|---|---|---|
| 1 | M0.2 regressions: backend tests; `ATLAS_E2E_OUTAGE=1` browser tests | PASS; browser 3 of 3 (on port 3100, see below) |
| 2 | Migration applies to empty and image-like databases; `alembic check`; SQL inspected | PASS |
| 3 | Downgrade and re-upgrade on disposable databases only | PASS |
| 4 | Geometry types and SRID 4326 | PASS |
| 5 | GiST and case/vessel/time indexes | PASS |
| 6, 7 | Foreign-key, uniqueness and cross-case constraints; preservation triggers | PASS |
| 8 | Case create and read back: tests, and live uvicorn on a disposable database | PASS: 201, 200, 422, 404 |
| 9, 10 | Invalid coordinates, timestamps, non-finite numbers; missing records | PASS |
| 11 | UTC round-trip from +05:30 | PASS |
| 12 | NULL versus zero evidence | PASS |
| 13 | Uncomputed decision, `UNKNOWN_SOURCE` reasons, serialization | PASS |
| 14 | Failed audit write rolls back the case | PASS |
| 15 | PostGIS, tiger and topology columns, extensions and row contents unchanged | PASS, on disposable databases and on `atlas` |
| 16 | Health endpoints | PASS |

**Test counts.** `science`: 25 of 25, also from a clean copy with no web or database packages.
`backend`: 113 of 113; 60 of them without a database (`-m "not integration"`). Browser: 3 of 3.
Frontend typecheck and lint pass. One Starlette deprecation warning.

**Local database.** Migration `0002` applied to `atlas` (Compose project `atlas`, volume
`atlas_pgdata`) after the disposable tests passed. It had no domain data before and has none now.

**Added dependencies.** GeoAlchemy2 0.21.0 (backend); Pydantic 2.14.4 and NumPy 2.5.5 (`science`).

**Deviations.** An existing `next dev` server held port 3000, so browser tests ran on port 3100 with
a temporary config, removed afterwards. One M0.2 test that migrated the development database now
uses a disposable one; the empty-database test also expects the new tables.

**Truth isolation:** DEFERRED, not verified.

**Closure.** AIS quarantine verified by an added test: a plain SQL relabel leaves every observation
column identical, and a corrected row can then be accepted. No schema change was needed. `backend`
is now 114 of 114. Carried forward:

- The PostGIS image is community-published and experimental on arm64 (D20).
- One `StarletteDeprecationWarning` (HTTPX in the test client).
- Truth isolation stays DEFERRED until an inference image exists.
- Run gate for unreviewed or rejected slicks (D30) and decision immutability (D31) are recorded,
  not implemented.

## M1.1 verification (2026-12-13, branch `feature/synthetic-generator`)

These test the generator and its data. No inference algorithm exists, so no F, B or AC item has run.

| # | Check (`evaluation/` unless stated) | Result |
|---|---|---|
| 1 | RK4 against meridian arc, parallel circle and rhumb line over 12 h; fourth-order convergence | PASS, < 1 m |
| 2 | Zero velocity without spreading | PASS, exact |
| 3, 4 | Same seed byte-identical; other seed differs; `generate --check` | PASS |
| 5 | UTC stamps and WGS84 coordinates | PASS |
| 6 | NetCDF variables, units, axes, masks | PASS |
| 7 | Slick polygons valid; accepted by PostGIS constraints (`backend/`) | PASS |
| 8 | AIS order, uniqueness, speed against SOG | PASS |
| 9-11 | Wrong-time crossings, F04 gap, F05 damage, F03 source absent | PASS |
| 12 | Manifest and frozen-registry integrity; edit, removal and addition detected | PASS |
| 13 | Leakage scan of inputs; domain follows the slick, not the release | PASS |
| 14 | Development and held-out seeds and folders disjoint | PASS |
| 15 | `science` 25 of 25; `backend` 144 of 144; `alembic check` | PASS |

**Test counts.** `evaluation`: 36 of 36, also from a clean copy. `backend`: 144 (114 earlier plus 30
fixture contract tests). `science`: 25. Browser tests NOT RUN: the frontend did not change.

**Runtimes** (Apple Silicon): development 12 cases in 2.7 s; held-out 16 in 4.1 s.

**Sizes.** 28 cases: development 3.47 MB, held-out 5.16 MB, truth 0.22 MB; largest file 184 KB.

**Mismatch, development cases.** Without spreading, drift under the true fields plus bias ends
0.15-2.9 km from drift under the fields in `forcing.nc` (ages 3.6-8.2 h; windage held at truth).

**Fixed during development, before freezing:** wrong-time offset measured from the release start,
so the vessel could pass during the seep; exclusion zone followed the source vessel instead of the
release location; wrong-time vessel crossed exactly at the release point (D36).

## M1.2 verification (2026-12-13, branch `feature/slick-characterization`)

| # | Check | Result |
|---|---|---|
| 1-5 | Valid and invalid topology, empty, zero area, non-finite, out of range, polar, antimeridian | PASS |
| 6, 7 | Area against closed-form ellipsoidal cells, rectangles, circle; perimeter; compactness | PASS |
| 8, 9 | Orientation at bearings 0, 30, 90, 135, 179; undefined at ratio 1.19, defined at 1.21 | PASS |
| 10, 11 | Holes, MultiPolygon; invariance to winding, start vertex and vertex density | PASS |
| 12 | Real API persistence with PostgreSQL; stored bytes and hash; rejected uploads leave nothing | PASS |
| 13, 14 | Review transitions, audit records, eligibility gate and its audit | PASS |
| 15 | Cross-case access; immutability of observations | PASS |
| 16 | `science` 71 of 71 (also from a clean copy); `backend` 200 of 200; `evaluation` 36 of 36 | PASS |
| 17 | `atlas_evaluation.verify`; no change under `data/` or `evaluation/` | PASS |

Live check with uvicorn on a disposable database: upload 201, review 200, list 200, self-intersection
422, stored file identical to the upload. Migration `0003` applied to local `atlas` (no domain rows
before or after). The 12 development fixtures upload through the real API; no held-out case or truth
file was used by the new tests. Browser tests NOT RUN: the frontend did not change.

## M1.3 verification (2026-12-13, branch `feature/environmental-forcing`)

| # | Check | Result |
|---|---|---|
| 1-3 | Valid load; missing variables, units, timestamps, coordinates, masks, format | PASS |
| 4-7 | Analytic bilinear and temporal interpolation; batch equals single; nodes and edges | PASS |
| 8, 9 | No extrapolation; gaps and missing values refused, never zero | PASS |
| 10, 11 | Land points and segment crossing, compared with dense sampling on coastal test fields | PASS |
| 12 | Local-frame round trip; geodesic displacement in known directions; zero is stationary | PASS |
| 13-16 | Velocity envelope, full-polygon buffer, each failure, explicit reduced horizon | PASS |
| 17 | Real API persistence, checksum, coverage, provenance, audit, cleanup on failure | PASS |
| 18 | All 12 development fixtures: 9 pass, 3 blocked (time, space, missing values) | PASS |
| 19 | `science` 127 of 127 (also clean copy); `backend` 226 of 226; `evaluation` 36 of 36 | PASS |
| 20 | `atlas_evaluation.verify`; no change under `data/` or `evaluation/` | PASS |

No migration. Live uvicorn run on a disposable database: forcing upload 201 in 125 ms; preflight
200 in 26 ms, `V_bound` 0.975 m/s, buffer 57.9 km (drift 42.1, interpolation 11.1, stochastic 4.6).
Median times at 2,000 particles (Apple Silicon, synthetic grid): interpolation 1.3 ms, land check
1.2 ms, geodesic update 0.5 ms. No held-out case or truth file was used. Browser tests NOT RUN.

## M2.1 verification (2026-12-13, branch `feature/transport-engine`)

| # | Check | Result |
|---|---|---|
| 1-3 | Stationary; constant velocity at 0, 15, -45 and 60° latitude, both directions, 12 h | PASS, worst 0.0002 m (limit 10 m) |
| 4, 5 | Signed time step; east/north directions; current, windage and bias add | PASS |
| 6, 7 | Accelerating flow; rotating flow convergence | PASS: errors 107.2, 26.7, 6.6 m at 1200, 600, 300 s (ratios 4.01, 4.05) |
| 8 | 600 against 300 s, rotating flow | 20.1 m apart |
| 9-12 | Seeded repeatability; variance 2KT within 3%; persistent bias; truncation bounds | PASS |
| 13-17 | Missing data, invalid midpoint, grid exit, land crossing, no revival, weight accounting | PASS |
| 18 | Final partial step | PASS |
| 19 | Benchmarks (below) | Measured |
| 20 | `science` 204 of 204; `backend` 226 of 226; `evaluation` 36 of 36 | PASS |
| 21 | `atlas_evaluation.verify`; no change under `data/` or `evaluation/` | PASS |

A clean copy of `science/` gives 201 passed and 2 F01 tests skipped, because they need the
repository fixtures. F01 errors: 0.49 m (constant) and 0.78 m (zero velocity) in both directions,
which is the sampling scatter of the truth release disk.

**Benchmarks** (`scripts/benchmark_transport.py`, Apple Silicon, one development fixture, 10
members, 12 h backward, median of 5):

| Particles | 600 s | 300 s |
|---|---|---|
| 500 | 0.16 s | 0.31 s |
| 1000 | 0.25 s | 0.49 s |
| 2000 | 0.42 s | 0.81 s |

AC06 and AC08 remain NOT RUN: solver repeatability and step sensitivity are only part of them.
Held-out data was not used.

## M2.2 verification (2026-12-13, branch `feature/ensemble-backtracking`)

| # | Check | Result |
|---|---|---|
| 1-4 | Uniform area, holes, parts, thin and concave shapes; weights, allocation, repeatability | PASS |
| 5, 6 | Backtracking through the solver; 73 slices at 600 s, 145 at 300 s | PASS |
| 7-10 | Finite non-negative density, sum within 1e-6, survival kept, degraded and invalid slices | PASS |
| 11, 12 | Cell boundaries, grid coverage, overflow accounting | PASS |
| 13-15 | 50% and 90% regions: mass, area, ties, nesting, disconnected parts, valid WGS84 GeoJSON | PASS |
| 16, 17 | NetCDF round trip; byte-identical rerun; smoothing conserves mass | PASS |
| 18 | Development fixtures: 9 reconstructed, 3 refused by preflight | PASS |
| 19 | Benchmarks (below) | Measured |
| 20 | `science` 234 of 234; `backend` 234 of 234; `evaluation` 36 of 36 | PASS |
| 21 | `atlas_evaluation.verify`; no change under `data/` or `evaluation/` | PASS |

**Stored cases.** Unreviewed, rejected, failed-preflight, altered-forcing, cross-case, failed-record
and rejected-during-computation paths leave no run and no file. A clean copy of `science/` gives 219
passed and 3 skipped (they need the repository fixtures). The local `atlas` database was not changed.

**Benchmarks** (`scripts/benchmark_backtrack.py`, Apple Silicon, one development fixture, 12 h,
600 s, grid 124 × 126 × 73, median of 3):

| Particles | Backtrack | Artifacts | Total size |
|---|---|---|---|
| 500 | 0.32 s | 0.05 s | 6.5 MB |
| 1000 | 0.39 s | 0.04 s | 6.9 MB |
| 2000 | 0.54 s | 0.04 s | 8.1 MB |

**Development measurement, not an acceptance test** (truth compared at the release start; nothing
tuned from it). Density centroid to true release position: 0.5-5.7 km over eight cases. The 90%
region contained it in seven and the 50% region in two. The largest errors are moving releases,
where one start position is compared with a 30-minute release.

F02, AC06, AC08 and attribution accuracy remain NOT RUN. Held-out data was not used.

## M2.3 verification (2026-12-14, branch `feature/ais-correlation`)

| # | Check | Result |
|---|---|---|
| 1-5 | Intake, string IDs, UTC, duplicates, conflicts, invalid values, preservation | PASS |
| 6-8 | Real persistence, both indexes usable, bracketing and crossing tracks | PASS |
| 9-13 | Exact and interpolated positions, gap and speed limits, no extrapolation | PASS |
| 14-17 | Disk average against a direct count; range; zero/missing/invalid distinct | PASS |
| 18-21 | Correct against wrong time; coverage; anomalies without score effect; radii | PASS |
| 22 | 9 development fixtures end to end through the real API | PASS |
| 23 | `science` 282 of 282; `backend` 256 of 256; `evaluation` 36 of 36 | PASS |
| 24 | `atlas_evaluation.verify`; no change under `data/` or `evaluation/` | PASS |

**Runtimes** (Apple Silicon): 20,000-row upload 1.7 s; correlation of a development run (5-11
vessels, about 900-2,000 reports) 0.12-0.21 s including database and publication. No migration; the
local `atlas` database was not changed.

**Development measurement, not an acceptance test** (nothing tuned). In the five cases whose source
reports AIS through the release, its peak f occurs within 0.3 h of the true release time, but it is
the highest of all vessels in only one (F01a). Higher peaks come from vessels passing the slick near
observation time (F02: 0.92 at 0.2 h), crossing the origin cloud at another time (F01b 0.78, F02
0.62) or travelling with the source (F06). f is normalized per time slice, so it cannot by itself
prefer one release time over another; V3 relies on forward testing (M3.2) for that. In F04 the
wrong-time vessel reaches 0.30, above the preliminary gate of 0.2.

No ranking was computed. Held-out data was not used.

## M3.1 verification (2026-12-14, branch `feature/candidate-ranking`)

| # | Check | Result |
|---|---|---|
| 1-4 | `L`, `S`, `R0`; ties; missing against zero; isolated peaks | PASS |
| 5-9 | Gates and boundaries, top three, expansion, plausible untested, ordering | PASS |
| 10-13 | Anomalies add nothing; abstention; ambiguity; variants | PASS |
| 14, 15 | Decision rules on synthetic test records; no supported lead without forward evidence | PASS |
| 16, 17 | Real persistence, hashes, immutability; 9 development fixtures end to end | PASS |
| 18 | `science` 314 of 314; `backend` 268 of 268; `evaluation` 36 of 36 | PASS |
| 19 | `atlas_evaluation.verify`; no change under `data/` or `evaluation/` | PASS |

Ranking takes 0.24-0.37 s per development run. Migration `0004` applied to local `atlas` (no domain
rows before or after).

**Development outcomes, not an acceptance test** (nothing tuned):

- No run was published: every one awaits forward testing (the seep case has no shortlist, only a
  plausible vessel, and would be `AMBIGUOUS` if left so). The three damaged cases are refused earlier.
- The reporting source is shortlisted in 5 of 5 cases, but first by `R0` in only 1 (ranks 1, 2, 2,
  3, 2).
- F04: the silent source is excluded; a wrong-time vessel is shortlisted at `R0` 0.24.
- F07b (look-alike) and F03 (absent source) shortlist three or four vessels; only forward testing
  or ambiguity can stop a lead there.
- Under the first definition 6 of 9 cases had a preliminary rank flip, mixing two things. Q13 was
  then clarified (below).

**Q13 clarification (C16, D72), after these results.** Rank flip: F02 (both cases) and F06, 3 of 9.
Eligibility instability: F01a, F04 and F07a, 3 of 9. No case had both. The same 6 of 9 cases still
cannot give `SUPPORTED_LEADS`. No weight, threshold, radius or fixture changed. After the change:
`science` 326 of 326, `backend` 268 of 268, `evaluation` 36 of 36, fixtures intact.

No held-out data was used.

## M3.2 verification (2026-12-14, branch `feature/forward-consistency`)

| # | Check | Result |
|---|---|---|
| 1-4 | Selection, separation, point and moving releases, unsupported gaps | PASS |
| 5-7 | Equal budgets, transport against analytic drift, common grid | PASS |
| 8-13 | IoU, empty masks, centroid distance, coverage, survival gates | PASS |
| 14-20 | Median, scheduled against valid, `R`, nulls, weight sensitivity, Q13, states | PASS |
| 21 | Published decisions immutable; earlier artifacts untouched; failures publish nothing | PASS |
| 22 | 12 development fixtures: 9 decided, 3 `BLOCKED` | RAN; scientific failure below |
| 23 | `science` 363 of 363; `backend` 283 of 283; `evaluation` 36 of 36 (after C18) | PASS |
| 24 | `atlas_evaluation.verify`; no change under `data/` or `evaluation/` | PASS |

**Full investigation, per development case:** 1.1-3.3 s, 3.7-8.8 MB of artifacts. No migration; the
local `atlas` database was not changed.

### Original development results, before C18 (nothing tuned; held-out not used)

Full values: [original](results/m3.2-development-original.json),
[after C18](results/m3.2-development-c18.json).

| Case | Expected | Decision | Source: preliminary → final rank | Notes |
|---|---|---|---|---|
| F01a | analytic | UNKNOWN_SOURCE | 1 → untested | slick has no 1 km cell centre |
| F01b | stationary | UNKNOWN_SOURCE | 2 → untested | same |
| F02 (1) | measure | UNKNOWN_SOURCE | 2 → 2 | leader by `R` has F 0.05; source ties it at R 0.48, F 0.15 (Q14) |
| F02 (2) | measure | AMBIGUOUS | 3 → 3 | margin and rank flip |
| F03 | UNKNOWN | **SUPPORTED_LEADS** | absent | **false lead**: wrong-time vessel, R0 0.62, F 0.14, R 0.43, next 0.25 |
| F04 | UNKNOWN | UNKNOWN_SOURCE | excluded | wrong-time vessel F 0.04 |
| F05 a-c | BLOCKED | BLOCKED | - | time, space, missing data; no run recorded |
| F06 | AMBIGUOUS | AMBIGUOUS | 2 → 2 | margin, rank flip, plausible untested |
| F07a | UNKNOWN or BLOCKED | AMBIGUOUS | absent | eligibility instability; no vessel shortlisted |
| F07b | UNKNOWN or BLOCKED | UNKNOWN_SOURCE | absent | |

No correct supported lead was produced in any development case. Rank flips: F02 (both), F06.
Eligibility instability: F01a, F04, F07a.

**Forward IoU is low and discriminates weakly.** Candidate medians are 0.02-0.17 and best values at
most 0.38. Sources: median 0.15, 0.06, 0.13 (best 0.38, 0.12, 0.19). Wrong-time vessels: 0.14, 0.15,
0.14, 0.04 (best 0.20 or less). The 0.1 gate on `F` sits inside this range for right and wrong
vessels alike.

**Consequence:** a failed mandatory gate (AC09, F03) means a complete V3 MVP cannot be claimed
(p18) unless it is resolved and re-evaluated.

### Closure: Q14 and Q15 (2026-12-14)

All 12 development cases were rerun after C18. One changed; scores, IoU values, rankings and the
other 11 decisions are identical.

| Case | Before | After |
|---|---|---|
| F02 (1) `3b6da7f53ef1` | `UNKNOWN_SOURCE`: insufficient evidence | `AMBIGUOUS`: margin, rank flip, plausible untested |

Recorded for the current methodology (`atlas-v3/config-1.2/rules-c18`):

- **Known false supported lead:** F03, source absent, a wrong-time vessel is supported.
- **No correct supported lead** on any development case.
- **IoU ranges overlap:** true-source medians 0.06-0.15, wrong-time vessels 0.04-0.15.
- **Shared model:** forward consistency reuses the backtracking transport; it is not verification.
- **Small slicks:** a slick with no 1 km cell centre (both F01 cases) cannot be forward tested.
- **Scientific validation: FAILED. Complete scientific MVP acceptance: NOT MET.** F03, F07 and
  AC09 remain FAIL.

## Scientific tests

| Item | Result | Evidence |
|---|---|---|
| F01 | PASS | M2.1: analytical and stationary behaviour (p15) on both development variants; the end-to-end path through matching and forward testing is M3.2 |
| F02 | PARTIAL | M3.2: measured on 2 development cases; the source is not ranked first in either (below) |
| F03 | FAIL | M3.2: with the source absent, a wrong-time vessel got `SUPPORTED_LEADS` (expected `UNKNOWN_SOURCE`) |
| F04 | PARTIAL | M3.2: development case returns `UNKNOWN_SOURCE`, no wrong-time or gap-only support; held-out not run |
| F05 | PASS | M1.3: the three development variants are blocked by preflight; no held-out F05 case |
| F06 | PARTIAL | M3.2: development case `AMBIGUOUS` with source and companions visible; held-out not run |
| F07 | FAIL | M3.2: look-alike `UNKNOWN_SOURCE`; seep `AMBIGUOUS`, expected unknown or blocked. Neither gave a lead |
| B1 | NOT RUN | |
| B2 | NOT RUN | |
| B3 | NOT RUN | |
| B4 | NOT RUN | |
| AC01 | PASS | M1.2: invalid polygons and times rejected, metrics checked against reference geometries (`science/tests/test_geometry.py`, `backend/tests/test_slicks_api.py`) |
| AC02 | PASS | M1.3: insufficient space or time, gaps and missing values blocked (`science/tests/test_preflight.py`, `backend/tests/test_forcing_api.py`) |
| AC03 | PASS | M2.1: 32 constant-velocity cases over 12 h against rhumb-line solutions, worst 0.0002 m; zero velocity exactly stationary (`science/tests/test_transport.py`) |
| AC04 | PASS | M2.2: finite non-negative mass, valid slices sum to 1 within 1e-6, survival recorded (`science/tests/test_backtrack.py`) |
| AC05 | PARTIAL | No extrapolation (M2.3); F04 wrong-time vessel refused, but a wrong-time vessel was supported in F03 |
| AC06 | NOT RUN | |
| AC07 | PASS | M3.2: identical masks IoU 1, disjoint 0, empty invalid (`science/tests/test_forward.py`) |
| AC08 | NOT RUN | |
| AC09 | FAIL | M3.2: F06 ambiguous as expected, but the F03 unknown case forced a source |
| AC10 | NOT RUN | |
| AC11 | NOT RUN | |

## Defects

| Found | Defect | State |
|---|---|---|
| M0.2 | Alembic autogenerate proposed dropping the image's `tiger` and `topology` tables | Fixed (D23), regression test added |
| M0.2 | `next dev` wrote an `AGENTS.md` into `frontend/` | Disabled in `next.config.ts`, file removed |
| M0.2 | Frontend servers listened on the local network | Fixed: bound to 127.0.0.1 |

## Limitations and prerequisites

- Slick and forcing assets can be uploaded; AIS intake arrives in M2.3.
- Forcing is NetCDF3 only; no real product has been loaded.
- Land is resolved only to the forcing grid; the synthetic fixtures contain no coastline, so land
  behaviour is tested on code-built fields only.
- A passing preflight does not guarantee particles stay inside the domain; the solver records exits.
- Preflight is not yet called by any job, and is not stored beyond its audit event.
- The solver has not been compared with truth under variable forcing; that needs backtracking and
  origin surfaces (M2.2) and is measured in M5.1.
- Transport runs only within the preflighted window before the observation; forecasting beyond it
  needs its own preflight (M3.3).
- No executor runs the solver or backtracking; neither is reachable through the API (M3.4).
- With about 1000 particles on 1 km cells, slices are sparse and noisy.
- Results are conditional on the transport model and the stated uncertainty ranges; regions are not
  calibrated, and on development cases the 50% region often misses the true release position.
- Each run stores about 7 MB; no retention policy exists.
- Peak compatibility alone does not identify the source (see M2.3 measurement); M3.1 and M3.2 must
  be evaluated against that.
- One speed cap for all vessels: the AIS contract carries no vessel class.
- "Other vessels reporting" during a gap counts only vessels retrieved for the run.
- Correlation, ranking and backtracking have no job or endpoint until M3.4.
- Rank flips or eligibility instability affect 6 of 9 development cases; each prevents a supported
  lead.
- Forward consistency does not reliably separate the source from other vessels; a supported lead can
  be wrong, including when the source is absent (D79).
- Slicks containing no 1 km cell centre cannot be forward tested.
- `BLOCKED` results from failed preflight are not stored as runs.
- Land behaviour is tested on code-built fields only; segments are straight in lon/lat.
- The eligibility gate has no caller yet. The execution workflow must call it and re-check the slick
  under a row lock when creating a job; the database does not enforce it.
- No frontend for upload or review (M4.1); CORS still allows `GET` only.
- Rejected uploads are not audited. There is no authentication, so audit events name no person.
- A crash between publishing a file and committing can leave an unreferenced file in `artifacts/`.
- `installations.geojson` intake is deferred (D44).

- Synthetic data only: open water, no coastline (land-crossing rejection is not exercised), gently
  curving tracks, sparse traffic.
- Truth and generator share the repository and author. Held-out tests read held-out truth to check
  construction; no inference has been tuned against it.
- Mismatch is moderate and lies within V3's ensemble ranges, which may favour the inference engine.
- F05a (short time coverage) could also be handled by an explicit horizon reduction (p7).
- Byte-identical regeneration is expected only on the same platform and locked versions.

- Only case endpoints exist. Assets, slicks, runs, jobs and candidates have tables and schemas but
  no API; no executor, artifact store or data provider is implemented.
- References inside JSONB (input snapshots, evidence) are not checked by the database.
- Triggers do not stop `TRUNCATE` or a database owner who disables them.
- `alembic check` does not compare check constraints or triggers.
- A computed decision can still be overwritten until publication is implemented (D31); job transition rules are enforced in Python only.
- CORS allows `GET` only; browser-side case creation needs that widened when the UI requires it.
- Offset pagination can shift if cases are added between page requests.

- No matched real incident, Indian historical AIS rights, trained SAR weights or empirical
  accuracy (V3 p19).
- The 96-hour start time is not recorded.
- Database image is community-published and self-described as experimental on arm64 (D20).
- The image also installs `postgis_topology`, `postgis_tiger_geocoder` and `fuzzystrmatch`.
- Browser tests cover headless Chromium only; Safari, Firefox and GPU rendering are NOT RUN.
- The simulated-failure browser test aborts requests in the browser; it is not a real outage.
- Starlette deprecates HTTPX in its test client in favour of `httpx2`; not changed.
- pnpm 10.2.0 rejects the scaffold's `pnpm-workspace.yaml`; its settings are in `package.json`.
- On macOS the wheel dry run picks older netCDF4, pyproj and rasterio than on Linux; pin in M1.3.
- A fresh clone on another machine has not been tested.
- Port 8000 is used by another process; the API uses 8001. Do not kill existing processes.
- Docker is 29.10.1; the project brief listed 29.9.3.
- Truth isolation is enforced only when the API runs in a container.
- Synthetic results will not be real-world validation.
- Recalibration is deferred until after the application integration milestones (D79).
- The validation status contract is defined but nothing serves or displays it yet (M3.4, M4.1, M4.3).
- With more tied vessels than the forward budget, which of them are tested follows vessel ID; the
  rest stay plausible untested.
