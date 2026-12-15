# ATLAS: Maritime Spill Forensics & Source Attribution

Given an observed potential oil slick, ATLAS asks which historical locations and release times
are compatible with a surface-transport model, and which recorded vessels merit investigation.
It supports analysts; it does not enforce.

**Release boundary:** a testable scientific prototype, not a validated operational oil-fate model
or a legal attribution system. Compatibility scores are not probabilities.

## Status

The investigation chain runs as a background job behind an API and a dashboard: intake, review,
backtracking, AIS compatibility, ranking, forward consistency and a decision. Only synthetic data
has been investigated.

**Scientific validation: FAILED. Complete scientific MVP acceptance: NOT MET.** On 16 held-out
synthetic cases it produced 3 false supported leads and 1 correct one
([results](docs/evaluation/RESULTS.md)). `SUPPORTED_LEADS` is experimental algorithm
output, not a reliable identification of a responsible vessel.
See [docs/PROGRESS.md](docs/PROGRESS.md) and [the handover](docs/OVERNIGHT_HANDOVER.md).

## Layout

| Path | Purpose |
|---|---|
| `frontend/` | Next.js investigator UI |
| `backend/` | FastAPI service, persistence, job execution |
| `science/` | Scientific engine, independent of web and database code |
| `evaluation/` | Independent truth generator, baselines, metrics |
| `evaluation/truth/` | Evaluator-only ground truth |
| `data/fixtures/` | Small version-controlled fixtures |
| `data/raw/`, `data/processed/` | Local datasets, not committed |
| `artifacts/` | Run outputs, not committed |
| `scripts/`, `research/` | Utilities and exploratory work |

## Documents

- [V3 specification](docs/ATLAS_V3_SPECIFICATION.pdf): scientific source of truth
- [Implementation amendment](docs/IMPLEMENTATION_AMENDMENT.md): approved differences and precedence
- [Architecture](docs/ARCHITECTURE.md)
- [Development plan](docs/DEVELOPMENT_PLAN.md)
- [Progress](docs/PROGRESS.md)
- [Decisions and open questions](docs/DECISIONS.md)

## Running

Needs Docker, `uv`, Node 24 and `pnpm`. Ports: frontend 3000, API 8001, PostgreSQL 5435, all on
localhost. Run from the repository root unless a `cd` is shown.

### Install

```sh
cp .env.example .env                    # then set POSTGRES_PASSWORD
cp frontend/.env.example frontend/.env.local
(cd backend && uv sync --locked)
(cd frontend && pnpm install --frozen-lockfile)
(cd frontend && pnpm exec playwright install chromium)   # browser tests only
```

The password is applied when the database volume is first created; editing `.env` later does not
change it.

### Start

```sh
docker compose up -d --wait                       # database
(cd backend && uv run alembic upgrade head)
(cd backend && uv run uvicorn atlas_api.main:app --app-dir src --host 127.0.0.1 --port 8001)
(cd frontend && pnpm dev)                         # in a second terminal
```

The uvicorn command keeps running. Open http://localhost:3000; API docs are at
http://127.0.0.1:8001/docs.

```sh
curl -X POST http://127.0.0.1:8001/api/v1/cases -H 'Content-Type: application/json' \
  -d '{"title":"Demo","data_mode":"synthetic","observation_time":"2026-01-01T12:00:00Z","horizon_hours":12}'
```

### Test

```sh
(cd science && uv run pytest)                        # standalone, no database
(cd backend && uv run pytest -m "not integration")   # no database needed
(cd backend && uv run pytest)                        # needs the database; uses throwaway copies
(cd frontend && pnpm typecheck && pnpm lint && pnpm build)
(cd frontend && pnpm test:e2e)                       # ports 3100 and 8101; uses database atlas_e2e
(cd frontend && ATLAS_E2E_OUTAGE=1 pnpm test:e2e)    # also stops and restarts the ATLAS database
```

### Investigate

Open the dashboard, create a case (a fixture's `case.json` can prefill it), upload slick, forcing
and AIS, accept the slick and start the investigation. From the command line:

```sh
python3 scripts/demo_investigation.py data/fixtures/dev/3b6da7f53ef1
```

### Slick intake

Use the `id` returned when creating a case. `observed_at` in the file must equal the case
observation time.

```sh
curl -X POST "http://127.0.0.1:8001/api/v1/cases/$CASE_ID/assets?kind=slick_geojson&data_mode=synthetic" \
  -H 'Content-Type: application/geo+json' --data-binary @slick.geojson
curl -X POST http://127.0.0.1:8001/api/v1/cases/$CASE_ID/review \
  -H 'Content-Type: application/json' -d '{"slick_id":"...","decision":"accepted"}'
```

Uploads are stored under `artifacts/` (`ATLAS_ARTIFACT_ROOT`).

### Forcing and preflight

```sh
curl -X POST "http://127.0.0.1:8001/api/v1/cases/$CASE_ID/assets?kind=forcing_nc&data_mode=synthetic&provider=atlas-synthetic&product_id=forcing&license=synthetic" \
  -H 'Content-Type: application/x-netcdf' --data-binary @forcing.nc
curl -X POST http://127.0.0.1:8001/api/v1/cases/$CASE_ID/preflight -H 'Content-Type: application/json' \
  -d "{\"slick_id\":\"$SLICK_ID\",\"forcing_asset_id\":\"$FORCING_ID\",\"config\":$(cat docs/examples/scientific-config.json)}"
```

The response is 200 whether or not the inputs pass; read `report.passed`.

AIS files use `kind=ais_csv` with `-H 'Content-Type: text/csv' --data-binary @ais.csv`.

### Synthetic fixtures

```sh
(cd evaluation && uv sync --locked)
(cd evaluation && uv run python -m atlas_evaluation.verify)
(cd evaluation && uv run python -m atlas_evaluation.generate --check)
(cd evaluation && uv run pytest)
```

Equations, assumptions and regeneration rules: [evaluation/README.md](evaluation/README.md).

### Evaluation

```sh
(cd backend && SB="(version 1)(allow default)(deny file-read* (subpath \"$(cd .. && pwd)/evaluation\"))" \
  && sandbox-exec -p "$SB" .venv/bin/python ../scripts/evaluation/infer.py dev)
(cd evaluation && uv run python -m atlas_evaluation.score dev)
```

The held-out set has been used once and its predictions are refused a second time.

### Transport benchmark

```sh
(cd science && uv run python ../scripts/benchmark_transport.py)
(cd science && uv run python ../scripts/benchmark_backtrack.py)
```

### Stop

Press Ctrl+C in the API and frontend terminals, then:

```sh
docker compose down        # keeps data; adding -v permanently deletes the atlas_pgdata volume
```
