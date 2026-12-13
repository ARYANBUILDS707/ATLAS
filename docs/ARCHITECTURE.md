# Architecture

Planned design. Implemented so far (M0.3): health and case endpoints, the database schema, API
contracts, job state rules, interfaces, the frontend shell, the synthetic truth generator, slick
intake with geometry and review, environmental forcing with interpolation and preflight, the
particle transport solver, ensemble backtracking with origin surfaces, AIS intake with space-time
compatibility, preliminary ranking with the decision rules, and candidate forward testing. Science is defined by V3; differences are in
[IMPLEMENTATION_AMENDMENT.md](IMPLEMENTATION_AMENDMENT.md).

## Components

| Component | Location | Responsibility |
|---|---|---|
| UI | `frontend/` | Next.js, TypeScript, Tailwind, MapLibre; one investigation screen |
| API | `backend/` | FastAPI and Pydantic: cases, validation, runs, artifacts, job status |
| Jobs | `backend/` | `ProcessPoolExecutor` behind an executor interface |
| Persistence | `backend/` | SQLAlchemy 2.x, Alembic, PostgreSQL + PostGIS |
| Science | `science/` | Forcing, drift, density, AIS matching, ranking, forward tests |
| Evaluation | `evaluation/` | RK4 truth generator, baselines, metrics |

## Dependency direction

```
frontend ──HTTP──> backend ──> science
evaluation ──> backend API or science public interface
```

- `science/` (package `atlas_science`, own lockfile) takes in-memory arrays and typed config, and
  returns typed results. It imports no web, database or UI code. The backend installs it as an
  editable path dependency.
- `backend/` loads data, calls `science/`, and persists results.
- The truth generator does not import the `science/` solver, interpolation or density code.

## Replaceable interfaces

| Interface | First implementation | Later |
|---|---|---|
| Environmental provider | Synthetic NetCDF (Xarray) | ERA5, Copernicus Marine |
| AIS provider | Synthetic CSV | Historical AIS archives |
| Slick provider | GeoJSON upload | SAR candidate extraction |
| Drift model | Vectorized midpoint tracer | OpenDrift adapter |
| Artifact storage | Local filesystem | Object storage |
| Job executor | Local process pool | Distributed workers |

## Data flow

Intake → review → preflight → backtrack → time-indexed density → AIS candidate query → scoring →
forward consistency → decision gates → immutable result → map and export.

PostGIS selects the AIS records for the buffered domain and time window before computation starts,
including bracketing points. Integration and matching then run in memory.

## Input files (V3 p5)

`case.json`, `slick.geojson`, `forcing.nc`, `ais.csv`, optional `installations.geojson`,
`manifest.json`, and `truth.json` (evaluator only).

Synthetic fixtures are in `data/fixtures/{dev,heldout}/<opaque id>/`, with ground truth in
`evaluation/truth/`. The generator is a separate uv project (`atlas_evaluation`) that imports
neither `atlas_science` nor `atlas_api`; see [evaluation/README.md](../evaluation/README.md).

## API (`/api/v1`)

Implemented: `POST /cases`, `GET /cases` (`limit` 1-100, default 50; `offset`; newest first, ties
broken by ID), `GET /cases/{id}`, `POST /cases/{id}/assets` (slick GeoJSON,
forcing NetCDF and AIS CSV), `POST /cases/{id}/review`, `GET /cases/{id}/slicks[/{slick_id}]`,
`POST /cases/{id}/preflight` and the two health checks. The other
rows below are contracts only and are not registered. Schemas for them are in `backend/src/atlas_api/schemas/records.py`.

Errors have one shape, `{"error": {"code", "message", "details"}}`, for 404, 409, 413, 415, 422,
503 and 500.
Input values and database messages are not echoed.

| Endpoint | Contract |
|---|---|
| `POST /cases` | Create case: title, mode, observation time, horizon |
| `POST /cases/{id}/assets` | Upload or attach; validate type, size, hash |
| `POST /cases/{id}/review` | Accept or reject slick geometry with notes |
| `POST /cases/{id}/runs` | Freeze config and input hash, enqueue; `202` with run and job IDs |
| `GET /jobs/{id}` | State, stage, actual counters, error code |
| `POST /jobs/{id}/cancel` | Cooperative cancellation |
| `GET /runs/{id}` | Summary, quality, decision, candidate scores, artifacts |
| `GET /runs/{id}/slices/{t}` | GeoJSON, survival, timestamp for one time |
| `GET /runs/{id}/candidates/{candidate_id}` | Track evidence, fit series, forward metrics |
| `GET /runs/{id}/export` | Verified ZIP/PDF for a completed run |

## Persistence

Entities: `cases`, `assets`, `slicks`, `ais_points`, `runs`, `jobs`, `candidates`, `audit_events`.

UUID keys, case/run foreign keys, `timestamptz` in UTC, geometry SRID 4326, JSONB evidence.
AIS points have a GiST spatial index and a B-tree on `(case_id, vessel_id, timestamp)`, with one
accepted record per case, vessel and time. Quarantined and duplicate rows are retained.

- Composite foreign keys such as `(case_id, slick_id)` prevent cross-case links; deletes are
  restricted.
- Triggers preserve AIS observations (only status and quarantine reason may change), audit events,
  and each run's configuration and input snapshot.
- `runs.decision_state` is NULL until a decision is computed. Job state never implies a decision.
- Candidate scores are compatibility indices. NULL means unavailable; R requires R0 and F.

Artifact keys are server-built: `cases/{case_id}/assets/{asset_id}/{fixed name}` and
`cases/{case_id}/runs/{run_id}/{name}`. No request accepts a file path.

## Slick intake and geometry

`POST /cases/{id}/assets` takes a raw GeoJSON Feature (at most 5 MB and 50,000 vertices) with
`properties.observed_at` and `properties.source`. The original bytes are stored and hashed; the
asset, slick version, metrics and audit event are committed together. Observation time must equal
the case's; data mode must match unless the case is `mixed`. SAR-derived polygons (M4.2) use the
same path.

Geometry is validated and never repaired: 2D Polygon or MultiPolygon, closed rings, valid topology,
area of at least 1 m², no latitude beyond ±80°, no antimeridian, extent at most 10° (the limits are
provisional engineering choices).

| Metric | Method |
|---|---|
| Area, perimeter | WGS84 geodesic per ring; holes subtract area and add perimeter; parts summed |
| Compactness | 4πA/P² from those totals, so holes and multiple parts lower it |
| Centroid | Area centroid in an equal-area projection (LAEA) centred on the slick; may lie outside it |
| Axis ratio | Square root of the eigenvalue ratio of the polygon's second moments, all parts combined |
| Orientation | Major axis, degrees clockwise from true north, [0, 180); null when ratio < 1.2 |

For a MultiPolygon the axes describe the combined area, including the separation between parts.
Geometry gives no thickness, volume, age or composition.

Review: `pending → accepted | rejected`, changeable with each change audited. Accepted means
accepted for investigation, not confirmed oil. `require_eligible_slick` refuses anything else with
`SLICK_NOT_REVIEWED` or `SLICK_REJECTED` and records a `run_refused` audit event.

## Environmental forcing

**Contract.** NetCDF3 with dims `time, lat, lon`; `u_current, v_current, u_wind, v_wind` in m/s;
`water_mask(lat, lon)`, `valid_mask(time, lat, lon)`; attribute `surface_depth_m` in [0, 1]; strictly
increasing UTC times. Only descending latitude, 0..360 longitude and `m s-1` / `m s**-1` unit
spellings are normalized, and each is recorded. Real-data adapters (M4.2) must produce this.

**Interpolation.** Bilinear in space, linear in time, vectorized, edges inclusive, no
extrapolation. Support is the nodes with non-zero weight. Invalid queries return NaN with a reason:
`OUTSIDE_TIME`, `OUTSIDE_SPACE`, `TIME_GAP` (interval over 1.5 × native cadence), `LAND`, `MISSING`.

**Land.** A point is land if any supporting node is land, so a cell with any land corner counts as
land. Resolution is the forcing grid (about 11 km for the synthetic fields). `crosses_land` cuts a
segment at every grid line and tests each piece, which is exact for this representation; segments
are straight in lon/lat.

**Coordinates.** Velocities stay east/north. Positions move by geodesic updates at constant heading
(`coordinates.displace`: the azimuth is turned back by half the step's meridian convergence, so a
step follows the rhumb line); the azimuthal equidistant frame is only for buffering and metric grids.

**Preflight** (V3 p7): `D = V_bound × T + m_interp + m_stoch`, with
`V_bound = max|current| + α_max × max|wind| + √2 × bias bound`, `m_interp` = 1 native cell and
`m_stoch = 5 √(2 K_max T)`. Maxima are over all valid water nodes in the file. The full slick is
buffered. Failures: `TIME_COVERAGE`, `TIME_GAP`, `CADENCE_TOO_COARSE` (over 6 h),
`SPATIAL_COVERAGE`, `MISSING_DATA`, `SLICK_ON_LAND`, `UNSUPPORTED_DOMAIN`. The margin is a planning
envelope; the transport engine must still track exits. A shorter horizon is a new request.

The transport engine must run this preflight again when a job is admitted.

## Particle transport

`atlas_science.transport.simulate` takes a `Clearance` (from `preflight.clear`), initial particles,
member parameters, start, end and seed. It runs inside the preflighted window only, refuses start
positions outside the preflighted domain and member values beyond what preflight assumed.

```
v(x, t) = u_current + windage * u_wind + member_bias
v0 = v(X, t);  Xm = X (+) dt v0 / 2;  Xnew = X (+) [dt v(Xm, t + dt/2) + sqrt(2 K |dt|) Z]
```

- **Time.** Step size from the configuration, sign from start and end; a shorter last step ends
  exactly at the end time. Every step is saved, in integration order.
- **Backward runs** reverse advection; the spreading stays positive, so it is a search heuristic,
  not reversed diffusion. The midpoint has no noise.
- **Members** (`uncertainty.py`): windage uniform, bias truncated normal per component, diffusivity
  uniform. Parameter and noise streams depend only on (seed, member).
- **Losses**, permanent: invalid start, midpoint or endpoint (`OUTSIDE_TIME`, `OUTSIDE_SPACE`,
  `TIME_GAP`, `LAND`, `MISSING`), either movement segment touching land (`LAND_CROSSING`) or leaving
  the grid, or a non-finite value. A lost particle is NaN in later steps and keeps its last valid
  position; weights are never renormalized.
- Ensemble seeding, density and job execution are not part of the solver.

## Ensemble backtracking and origin surfaces

`atlas_science.backtrack` runs preflight, samples members, seeds particles and transports them from
the observation back over the lookback horizon, which is a search range and not an age estimate.
Every internal time is kept; display sampling is separate.

- **Seeding:** uniform by area (triangulation in an equal-area frame), stratified per member, equal
  weights, never inside holes.
- **Grid:** one Lambert azimuthal equal-area grid for all times, centred on the slick, covering the
  preflighted domain, edges on multiples of the cell size (1 km).
- **H(t, x, y):** weighted particle histogram; Gaussian smoothing off unless configured. Each slice
  keeps surviving, on-grid and overflow fractions. Quality uses the on-grid fraction: at least 0.8
  normal, at least 0.5 degraded, else invalid. Valid slices sum to 1; invalid slices are NaN.
- **Mass regions:** every cell at or above the density at which the cumulative mass reaches 50% or
  90%, ties included, with the actual enclosed mass and area. They are not confidence regions.
- **Artifacts:** `origin_slices.nc`, `particles.nc`, `contours.geojson`, `summary.json`,
  `manifest.json`, built completely before anything is written.

**Stored cases.** `services/backtrack.backtrack_stored_case` requires an accepted slick, verifies
the stored forcing, computes outside any transaction, then re-checks the slick under a lock,
publishes the files and records an immutable run with no decision. It has no endpoint or job; the
executor arrives in M3.4.

## AIS intake and space-time compatibility

**Intake** keeps the original file and labels every row: `accepted`, `duplicate` (same vessel,
time and position), or `quarantined` (impossible position, or rows that disagree about one vessel at
one instant, including an earlier accepted one, which is relabelled, never edited). Rows without a
usable vessel ID, time or source are listed on the asset and remain only in the file.

**Retrieval** (one query) selects vessels that reported inside the density grid's envelope or whose
supported segment crosses it, with their reports from 30 minutes before to after the window.

**Positions** at each internal origin time are `OBSERVED`, `INTERPOLATED` along the geodesic (gap at
most 30 min, implied speed at most 40 kn) or `UNAVAILABLE`. No extrapolation.

**f(t):** grid cells split into 200 m sub-cells; average over the tolerance disk (1 km; 0.5 and 2
for sensitivity), divided by the slice's maximum of the same average. `VALUE` (0 included),
`NO_POSITION` and `NO_ORIGIN_SUPPORT` stay distinct.

**Coverage:** eligible bins are usable origin slices; global coverage is bins with a position over
all bins; local coverage is over eligible bins within ±30 min of the best time. Best time is the
largest non-zero f, earliest on a tie.

**Anomalies** (context only): gaps over 30 min, speed over the cap, course change of 45° or more
between legs of at most 10 min at 3 kn or more.

`services/correlate` publishes `ais_evidence.json` and `tracks.geojson` once under a backtrack run.
No score, rank, job or endpoint.

## Ranking and decisions

**Preliminary ranking** (`ranking.py`, from stored evidence): `L` peak f (earliest on a tie), `S`
mean over ±20 min including the peak (`S = L` if fewer than 2 bins), `R0 = 0.75 L + 0.25 S`.
Eligible: `R0 ≥ 0.2`, local AIS coverage ≥ 0.5, at least 2 support bins, and every support bin with
survival ≥ 0.8. Top three by `R0`, then up to five within 0.1 of the third; further ones are
plausible untested. Excluded vessels are kept with every failed gate. Run gate: usable origin bins
≥ 50%. Variants: 0.5 and 2 km tolerance and peak-only. A different eligible leader is a rank flip;
leader to none or none to leader is eligibility instability (C16). A vessel shortlisted only in a
variant is plausible untested.

**Decision** (`decision.py`): `BLOCKED` > `UNKNOWN_SOURCE` > `AMBIGUOUS` > `SUPPORTED_LEADS`. With
forward evidence, `R = 0.6 R0 + 0.4 F` for tested candidates only. Candidates within 0.1 of the top
`R` contend: none passing `R0 ≥ 0.2` and `F ≥ 0.1` abstains; more than one, a rank flip, eligibility
instability (both also checked over final weights and radii) or any untested alternative is
ambiguous. Ties make every tied vessel a leader, so IDs and order never decide (C18). Without
forward evidence the result is pending, except an abstention that testing cannot
change.

`services/rank` writes `candidates` rows (`F` and `R` null), `ranking.json` and, only for such an
abstention, the run's decision, which the database then keeps immutable.

## Forward consistency

For each shortlisted vessel (`forward.py`), fixed before simulating: release bins at the peak time
and the best f at least 30 min away; per bin a point release and a moving release over ±15 min
(`UNAVAILABLE` without supported positions, still counted as scheduled). The point release at the
peak is the best hypothesis. 200 particles each, the backtrack's members, common random numbers
across vessels. Observed mask: cells whose centre is in the slick; simulated: 90% mass region.
Survival below 0.5 or an empty mask is invalid; a degraded best hypothesis bars a supported lead.
`F` = median valid IoU; `R = 0.6 R0 + 0.4 F` when at least half the scheduled and the best are valid.

`services/forward` adds `forward_evidence.json`, `forward_masks.nc`, `final_ranking.json` and
`final_manifest.json`, fills the candidate columns and publishes the decision.
`services/inference.run_inference` chains all stages; failed preflight returns `BLOCKED` with no run.
M3.4 will run it as a job.

## Validation status (C19)

A contract for M3.4, M4.1 and M4.3; nothing serves or displays it yet. A run records
`summary.forward.methodology_id` (also in the forward artifacts). Consumers call
`atlas_science.validation.validation_status(id)`:

| Field | Meaning |
|---|---|
| `methodology_id` | The ID asked about |
| `scientific_validation` | `FAILED` or `NOT_ASSESSED` |
| `mvp_acceptance` | `NOT_MET` |
| `failed_criteria` | Test and acceptance IDs that failed |
| `limitations` | Codes with statements |
| `supported_leads_label` | Text that must accompany `SUPPORTED_LEADS` |

- API: run results carry `validation` beside `decision`, never merged into it.
- Dashboard: the status and, for `SUPPORTED_LEADS`, the label are visible with the decision, not
  only in a tooltip or details panel.
- Evidence reports: state status, failed criteria, limitations and label next to the decision, with
  the date the status was read.
- A run without an ID (abstention at ranking, blocked inputs) or with an unknown one is
  `NOT_ASSESSED`.

## Jobs and artifacts

Job lifecycle is defined in amendment A06. A run writes to a temporary directory, is checked for
completeness, then is published atomically. Failed runs never overwrite completed ones.

Export set (p14): `report.pdf`, `slick.geojson`, `contours.geojson`, `origin_slices.nc`,
`tracks.geojson`, `candidates.json`, forward masks, `summary.json`, `config.json`, `manifest.json`.
The manifest records hashes of all other files, input hashes, data source IDs, CRS, seed,
dependency versions, code commit and settings.

## Truth isolation

- `evaluation/truth/` is never mounted into the API or job container.
- A process pool does not restrict file access, so evaluation runs use the containerized API.
  Running the API natively gives no enforced isolation.
- A test will check that `backend/` and `science/` contain no reference to truth paths.

### Future inference container

Today the API runs natively on the host, so truth isolation is not enforced. When the inference
image is built: copy only `backend/` and `science/` into it, never `evaluation/`; mount no parent
directory that contains truth; and test the built image and running container for its absence.
The root `.dockerignore` is a first guard only.

## Security (p14)

Bounded uploads, path traversal protection, parameterized SQL, restricted local CORS. A SHA-256
match shows integrity against a trusted manifest, not truth or authenticity.
