# ATLAS: Maritime Spill Forensics & Source Attribution

Given an observed potential oil slick, ATLAS asks which historical locations and release times
are compatible with a surface-transport model, and which recorded vessels merit investigation.
It supports analysts; it does not enforce.

**Release boundary:** a testable scientific prototype, not a validated operational oil-fate model
or a legal attribution system. Compatibility scores are not probabilities.

## Status

Repository foundation only. There is no application code yet, and no scientific test has been run.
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

Run instructions will be added in M0.2, after they have been tested.
