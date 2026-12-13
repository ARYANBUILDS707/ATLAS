# Progress

Status values: NOT STARTED, IN PROGRESS, COMPLETE. Test values: NOT RUN, PASS, FAIL, DEFERRED.
A test is PASS only with recorded evidence.

## Modules

| Module | Priority | Status |
|---|---|---|
| M0.1 Repository foundation | P0 | COMPLETE, approved |
| M0.2 Backend, frontend, PostGIS | P0 | COMPLETE, awaiting approval (uncommitted); truth isolation DEFERRED |
| M0.3 Database models and API contracts | P0 | NOT STARTED |
| M1.1 Synthetic truth generator | P0 | NOT STARTED |
| M1.2 Slick intake and geometry | P0 | NOT STARTED |
| M1.3 Environmental providers and preflight | P0 | NOT STARTED |
| M2.1 Vectorized transport solver | P0 | NOT STARTED |
| M2.2 Backtracking and origin surfaces | P0 | NOT STARTED |
| M2.3 AIS ingestion and matching | P0 | NOT STARTED |
| M3.1 Ranking, anomalies, abstention | P0 | NOT STARTED |
| M3.2 Forward consistency | P0 | NOT STARTED |
| M3.3 Forward forecasting | P1 | NOT STARTED |
| M4.1 Dashboard and timeline | P0 | NOT STARTED |
| M4.2 SAR extraction and data integration | P1 | NOT STARTED |
| M4.3 Evidence reports and integrity | P0 | NOT STARTED |
| M5.1 Evaluation, integration, release | P0 | NOT STARTED |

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

## Scientific tests

| Item | Result | Evidence |
|---|---|---|
| F01 | NOT RUN | |
| F02 | NOT RUN | |
| F03 | NOT RUN | |
| F04 | NOT RUN | |
| F05 | NOT RUN | |
| F06 | NOT RUN | |
| F07 | NOT RUN | |
| B1 | NOT RUN | |
| B2 | NOT RUN | |
| B3 | NOT RUN | |
| B4 | NOT RUN | |
| AC01 | NOT RUN | |
| AC02 | NOT RUN | |
| AC03 | NOT RUN | |
| AC04 | NOT RUN | |
| AC05 | NOT RUN | |
| AC06 | NOT RUN | |
| AC07 | NOT RUN | |
| AC08 | NOT RUN | |
| AC09 | NOT RUN | |
| AC10 | NOT RUN | |
| AC11 | NOT RUN | |

## Defects

| Found | Defect | State |
|---|---|---|
| M0.2 | Alembic autogenerate proposed dropping the image's `tiger` and `topology` tables | Fixed (D23), regression test added |
| M0.2 | `next dev` wrote an `AGENTS.md` into `frontend/` | Disabled in `next.config.ts`, file removed |
| M0.2 | Frontend servers listened on the local network | Fixed: bound to 127.0.0.1 |

## Limitations and prerequisites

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
- Open science questions Q5-Q7 and Q9-Q11 are in [DECISIONS.md](DECISIONS.md).
