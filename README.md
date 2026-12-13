# ATLAS: Maritime Spill Forensics & Source Attribution

Given an observed potential oil slick, ATLAS asks which historical locations and release times
are compatible with a surface-transport model, and which recorded vessels merit investigation.
It supports analysts; it does not enforce.

**Release boundary:** a testable scientific prototype, not a validated operational oil-fate model
or a legal attribution system. Compatibility scores are not probabilities.

## Status

Application foundation (M0.2): API health checks, PostGIS and a frontend shell. There is no domain model
or science yet, and no scientific test has been run.
See [docs/PROGRESS.md](docs/PROGRESS.md).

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
(cd backend && uv run python -m atlas_api)        # API, keep running
(cd frontend && pnpm dev)                         # in a second terminal
```

Open http://localhost:3000.

### Test

```sh
(cd backend && uv run pytest -m "not integration")   # no database needed
(cd backend && uv run pytest)                        # needs the database
(cd frontend && pnpm typecheck && pnpm lint && pnpm build)
(cd frontend && pnpm test:e2e)                       # ports 3000 and 8001 must be free
(cd frontend && ATLAS_E2E_OUTAGE=1 pnpm test:e2e)    # also stops and restarts the ATLAS database
```

### Stop

Press Ctrl+C in the API and frontend terminals, then:

```sh
docker compose down        # keeps data; adding -v permanently deletes the atlas_pgdata volume
```
