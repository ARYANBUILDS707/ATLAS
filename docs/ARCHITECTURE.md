# Architecture

Planned design. Implemented so far (M0.3): health and case endpoints, the database schema, API
contracts, job state rules, interfaces, the frontend shell, the synthetic truth generator and
slick intake with geometry and review. Science is defined by V3; differences are in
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
broken by ID), `GET /cases/{id}`, `POST /cases/{id}/assets` (slick GeoJSON only),
`POST /cases/{id}/review`, `GET /cases/{id}/slicks[/{slick_id}]` and the two health checks. The other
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
