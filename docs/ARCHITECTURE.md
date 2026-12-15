# Architecture

Science is defined by V3; differences are in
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

Errors have one shape, `{"error": {"code", "message", "details"}}`, for 404, 409, 413, 415, 422,
429, 503 and 500. Input values and database messages are not echoed.

| Endpoint | Contract |
|---|---|
| `POST /cases`, `GET /cases`, `GET /cases/{id}` | Cases, newest first, `limit` 1-100 |
| `POST /cases/{id}/assets`, `GET .../assets` | Upload slick, forcing or AIS; list with provenance and hashes |
| `POST /cases/{id}/review`, `GET .../slicks[/{id}]` | Accept or reject a slick version |
| `POST /cases/{id}/preflight` | Coverage report; creates no run |
| `POST /cases/{id}/runs` | Gate, preflight, snapshot, queue: `202` with run and job IDs |
| `GET /cases/{id}/runs` | Runs of a case with job state and decision |
| `GET /jobs/{id}`, `POST /jobs/{id}/cancel` | State, stage, actual counters; cooperative cancellation |
| `GET /runs/{id}` | Job, snapshot, decision, validation status, artifact list |
| `GET /runs/{id}/decision`, `/sensitivity`, `/forward` | Decision and reasons; variants; hypotheses with footprints |
| `GET /runs/{id}/slices[/{t}]`, `/contours` | Origin surface, mass regions, survival and vessel positions at one time |
| `GET /runs/{id}/tracks`, `/candidates[/{id}]` | Tracks; scores, coverage, anomalies, fit series |
| `GET /runs/{id}/artifacts/{name}` | Only names the run recorded, hash-verified |
| `GET /methodology` | Approved configuration and validation status |
| `GET /detectors` | SAR detectors, availability of the pinned model, classes, limitations, evaluation status; loads no model |
| `POST /cases/{id}/detections`, `GET .../detections/{id}[/overlay.png]` | Run a named SAR detector in the worker pool; result, failure reason, overlay |

## Run execution (M3.4)

**Admission** (`services/admission.py`): the slick must be accepted, an AIS dataset attached and the
preflight passing; otherwise the refusal is returned and audited and no run exists. The caller
chooses only horizon (at most the case's) and seed; the configuration is
`atlas_science.methodology.approved_config`. The snapshot holds asset hashes and a digest of the
accepted AIS observations; if either differs at execution, the job fails.

**Execution** (`executor.py`, `services/worker.py`): at most `ATLAS_JOB_WORKERS` spawned processes
and `ATLAS_MAX_ACTIVE_JOBS` unfinished jobs. A job is claimed by one locked `QUEUED → RUNNING`
update. Cancellation and the time limit (`ATLAS_JOB_TIMEOUT_SECONDS`) are checked between stages and
inside transport loops. A crashed worker fails its job and the pool is rebuilt; at startup
unfinished jobs are failed as `INTERRUPTED` (A06, D28).

**Publication boundary.** Each stage writes its files and rows as before, but results are served
only when the job is `SUCCEEDED`, set in one locked update that yields `CANCELLED` if a cancellation
was recorded first. Files of failed or cancelled runs stay on disk and are never served.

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

## SAR candidate extraction (M4.2, P1)

**Input contract** (`atlas_science.sar.read`): calibrated sigma0 GeoTIFF (dB or linear, declared
and checked per band), north-up, with CRS, 1-3 bands, at most 16 million pixels. Legacy layout:
band 1 backscatter of undeclared polarization, water mask in band 2 or all water. Declared layout:
`polarizations: {vv, vh}` band numbers, water mask in `band_2` or `band_3`, never shared with a
polarization band. A band description naming another polarization is refused; no-data in any used
band invalidates the pixel. VH is never derived from VV. Scene medians over water are recorded; a
VH median not below VV is a warning (possible band swap or noise floor), not a refusal (D106).

**Two detectors**, always named in the result (`result.detector`, with the settings actually used
in `result.detector.inference`). Classical is the default; the pretrained model is experimental
(D107):

| | Classical `atlas-sar/dark-region-1` | Pretrained `atlas-sar/tidetrace-oil-unet@1e69cb7` |
|---|---|---|
| Input | One band: band 1, or declared VV | Declared VV and VH; 5-15 m pixels; at least 64 px a side |
| Method | Below | U-Net++ (`atlas_science.sar_model`), CPU, 512 px tiles |
| Output | Dark regions | Oil class (binary in practice; look-alike untrained) |

Both feed the same candidate step (`sar.candidates`): 4-connected components of at least 0.25 km²,
polygonization, existing geometry checks and characterization. Classical steps: dB, 3 px speckle median, mean water
background in a 5 km window, contrast at least 4 dB, 1 px opening, 2 px closing, 4-connected
components of at least 0.25 km², polygonization, existing geometry checks. Settings are provisional
and were fixed without labelled evaluation.

`POST /cases/{id}/detections` (`detector`: `classical` default, or `pretrained`) runs in the worker
pool. Stored under `cases/{case}/detections/{id}/`: `mask.tif` (candidate ranks), `classes.tif`
(pretrained: 0 not oil, 1 oil, 255 invalid), `overlay.png` with lon/lat corners (display only),
`result.json` last. The detection ID hashes raster, settings, detector, bands and model SHA-256.
A pretrained failure (model missing or altered, dependencies, contract, inference) is a `FAILED`
detection with a stable code; the classical detector is never run in its place. The model is loaded
in the worker for each detection, never in a request; `GET /detectors` only checks files and the
hash. A candidate enters an investigation only by being uploaded as a slick and accepted by an
analyst.

Limitations: low wind, biogenic films and rain cells also look dark; a slick that fills much of the
5 km window lowers its own background; pixel-edge outlines overstate perimeter (so compactness is
low); Sentinel-1 products must be calibrated and terrain-corrected beforehand (for example in SNAP).
Pretrained model: selection, licence, loading and evaluation in
[research/pretrained_sar_models.md](../research/pretrained_sar_models.md). It fills no-data with its
training mean, which is brighter than a dark scene, so it marks sea next to large no-data areas as
oil; candidates touching invalid pixels are flagged.

## Real-data adapters (M4.2)

`atlas_science.providers` and `scripts/normalize_provider_data.py` convert local files: ERA5 10 m
wind with Copernicus Marine surface currents (at most 6 h apart) to the forcing contract, and
MarineCadastre-style AIS CSV to the AIS contract. Nothing is downloaded. Getting the files needs the
user's own accounts: Climate Data Store (`reanalysis-era5-single-levels`, NetCDF) and Copernicus
Marine (`GLOBAL_ANALYSISFORECAST_PHY_001_024`, hourly dataset
`cmems_mod_glo_phy_anfc_0.083deg_PT1H-m`). **The adapters have been tested only on files built to
mimic these layouts; no real product has been loaded**, and the current variable names and surface
depth were not confirmed against provider documentation.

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
It runs as a stage of the run job.

## Dashboard (M4.1)

One investigation screen: case, intake, review and run control on the left; map and historical
timeline in the middle; decision, candidates and evidence on the right. It reads only the API and
computes no science. Map layers, the timeline and candidate values come from the stored slice for
the selected time; nothing is interpolated for display. The timeline's 30 and 60 minute steps skip
slices, they do not resample them. Unavailable values show as a dash. The methodology's validation
status is always in the header. The map is drawn from local data only (no tiles or fonts).

## Decision presentation (D110)

`atlas_science.presentation.present(state, supported)` gives `decision_label`, `lead_label`,
`notice` and `unverified_candidate_leads`. `GET /runs/{id}` and `/decision` (and so `summary.json`
in the package), the dashboard decision panel and the PDF report all show `SUPPORTED_LEADS` as
"UNVERIFIED CANDIDATE LEAD" with the notice. The stored decision state is never rewritten.

## Manual SAR annotation (D117)

`GET /cases/{id}/sar/{asset}/display` (bands, 2-98 percentile stretch values, lon/lat corners),
`GET .../image.png?band=&despeckle=0|3|5` (8-bit display image, cached in the artifact store),
`POST .../coverage` (`sar.annotation_coverage`: polygon inside the footprint, every covered pixel
valid). Display only; the stored raster is never changed. The dashboard panel draws on the map and
submits through the ordinary slick upload, so the result is a pending slick; acceptance is the
existing review action.

## Real-data acquisition

Scripts, all writing hashed manifests: `fetch_sentinel1_grd_window.py` (Sentinel-1 GRD window,
public), `fetch_marinecadastre_ais.py` (NOAA daily AIS, streamed and filtered), `fetch_matched_forcing.py`
(ERA5 and Copernicus Marine through the owner's accounts), `normalize_provider_data.py`,
`create_real_mc20_case.py` (real case through the API; never uploads or accepts a slick). Raw files
stay in ignored `data/raw/`. See [REAL_DATA_INTEGRATION.md](REAL_DATA_INTEGRATION.md).

## Validation status (C19)

A contract served by the run API and shown by the dashboard; evidence reports must follow it too
(M4.3). A run records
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

Job lifecycle is defined in amendment A06. Stages write immutable files under the run; nothing is
served unless the job is `SUCCEEDED`. Failed runs never overwrite completed ones.

## Evidence report and package (M4.3)

The job's `reporting` stage (`atlas_api/reporting/`) writes `report.pdf`, `evidence_manifest.json`
and `evidence_package.zip`, only from stored, hash-verified results. A reporting failure fails the
job. The zip holds the export set of V3 p14: report, `slick.geojson` (the uploaded bytes),
contours, origin slices, tracks, candidates, config, summary, `manifest.json`, forward evidence and
every other run artifact. The manifest lists each file's SHA-256 and size, input hashes and
licences, CRS, seed, settings, library versions, source commit and whether the tree was dirty.
Input forcing and AIS files are not included; their hashes are.

`verify.py` (standard library only) detects missing, added or altered files, unsafe names and mixed
run identifiers. A rewritten manifest is detected only against the manifest hash recorded in the
append-only audit log, which `GET /runs/{id}/integrity` does. This is tamper evidence, not
authentication: nothing is signed.

Endpoints: `GET /runs/{id}/report`, `/package`, `/manifest`, `/integrity`. Runs made before M4.3
have no package.

## Forward drift (M3.3, P1)

The job's `forecasting` stage seeds the observed slick at the observation time and drifts it forward
with the same transport engine (`atlas_science/forecast.py`), after a forward-window preflight: 12 h,
else 6 h, else UNAVAILABLE with reasons. It writes `forecast.json` and, when available,
`forecast_contours.geojson` and `forecast_slices.nc`. It is a retrospective simulation, is never
used in scoring, and is shown with its own control, apart from the historical timeline.
`GET /runs/{id}/forecast`.

## Truth isolation

- Neither `backend/` nor `science/` references truth paths; an evaluation test checks this.
- The M5.1 inference process was denied all reads of `evaluation/` by macOS `sandbox-exec`
  (`scripts/evaluation/infer.py`), so its predictions cannot have used truth.
- The product itself is **not** isolated: the API and workers run natively and a process pool does
  not restrict file access. Runtime isolation stays DEFERRED until there is an inference container.

## Evaluation (M5.1)

`scripts/evaluation/` (inference side): freeze record, API-driven inference, baselines, sensitivity.
`evaluation/src/atlas_evaluation/score.py` (truth side): metrics. Outputs in `docs/evaluation/`.

### Future inference container

Today the API runs natively on the host, so truth isolation is not enforced. When the inference
image is built: copy only `backend/` and `science/` into it, never `evaluation/`; mount no parent
directory that contains truth; and test the built image and running container for its absence.
The root `.dockerignore` is a first guard only.

## Security (p14)

Bounded uploads, path traversal protection, parameterized SQL, restricted local CORS. A SHA-256
match shows integrity against a trusted manifest, not truth or authenticity.
