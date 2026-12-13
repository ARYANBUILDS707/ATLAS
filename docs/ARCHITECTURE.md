# Architecture

Planned design. M0.2 implements the API health checks, database connection and frontend shell only. Science is defined by V3; differences are in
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

- `science/` takes in-memory arrays and typed config, and returns typed results. It imports no
  web, database or UI code.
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

## API (`/api/v1`)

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
accepted record per case, vessel and time.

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
