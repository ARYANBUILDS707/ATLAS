# Decisions

All accepted 2026-12-13 with the M0.1 plan.

| ID | Decision | Rationale | Tradeoff | Migration path |
|---|---|---|---|---|
| D01 | Single modular monorepo | One history and contract set | Boundaries rely on discipline | Split packages into services |
| D02 | `science/` standalone, with no FastAPI, ORM or UI imports | Testable and reusable | Mapping code between models | Reuse in distributed workers |
| D03 | Truth generator in `evaluation/`, sharing no solver code; truth neither mounted nor copied into the inference container; small truth fixtures kept in Git. `ProcessPoolExecutor` is not a security boundary | Independent evaluation (V3 p15) | Some duplicated code; truth visible to repository readers | Separate evaluation service or private truth store |
| D04 | Interfaces for forcing, AIS, slick, drift model, storage, executor | Swap synthetic for real; add OpenDrift | Some upfront abstraction | New implementations |
| D05 | PostgreSQL + PostGIS, SQLAlchemy 2.x, Alembic; numerics in memory | Spatial queries, fast computation | Needs a container | Managed Postgres |
| D06 | `ProcessPoolExecutor`, with job state in the database | No broker to run | Single host, limited recovery | Queue and workers behind executor interface |
| D07 | Local artifact store with atomic publish | Failed runs cannot overwrite completed ones | Local disk only | Object storage |
| D08 | Versioned `/api/v1` and scientific config, hashed per run | Reproducibility | Version upkeep | Add v2 alongside v1 |
| D09 | Next.js, TypeScript, Tailwind, MapLibre, offline neutral basemap | Offline demonstration | Less map detail | Cached tiles |
| D10 | Python 3.12 pinned through uv | Default `python3` is 3.13 | Requires uv | Planned upgrade |
| D11 | Insufficient evidence is `UNKNOWN_SOURCE` with a reason code | Keeps four states and V3's distinction | Consumers must read the reason | Promote to its own state in a new API version |
| D12 | Single-user slick review | Solo project | No separation of duties | Add roles and a second reviewer |
| D13 | Survival bands and abstention (C01, C02) | Reconciles p8 with p11 | Thresholds uncalibrated | Recalibrate on independent incidents |
| D14 | Peak bin in S; definitions of rank flip, plausible untested, bin separation (C03, C04) | Deterministic ranking and gates | Results depend on the chosen sensitivity set | New scientific config version |
| D15 | Fixed metric histogram with explicit, configurable smoothing (C05) | Simple and reproducible | Grid-sensitive | Add kernel density as a config option |
| D16 | K sampled per member, uniform on 1-10 m²/s (C07) | Spans V3's range without favouring a value, as V3 does for windage | Not calibrated; log-uniform would weight low K more | Change distribution by config version |
| D17 | Decision precedence (C06) | One state for every outcome | Higher state hides lower conditions unless reasons are listed | Record all triggered reasons |
| D18 | All new numerical defaults provisional, frozen before held-out evaluation | Prevents tuning on test cases | Poor defaults stay for that evaluation | New held-out set after any change |
| D19 | Solo + Claude Code; advanced targets retained, scientific vertical slice first | One developer, 96 hours | P1 may be cut | Add contributors; follow the roadmap |

| D20 | Database image `imresamu/postgis:17-3.6-bookworm`, pinned by digest `sha256:b7bc74aa…75afe2` | Official `postgis/postgis` images are amd64 only; this one is native arm64 | Community image whose publisher calls the repository a test repo and arm64 support experimental; not an official PostGIS release | Own image from official `postgres:17` plus PGDG PostGIS packages |
| D21 | Ports on localhost: frontend 3000, API 8001, PostgreSQL 5435 | 8000, 5433 and 5434 were in use | Non-default ports | Change in env files |
| D22 | Held below newest: MapLibre 5.24 (not 6), TypeScript 5.9 (not 7), ESLint 9 (not 10); Tailwind through PostCSS; Cache Components not enabled | MapLibre 6 needs a separately hosted ESM worker; TypeScript 7 and ESLint 10 exceed lint tooling peer ranges | Upgrades needed later; ESLint 9 is marked deprecated | Revisit when peers support them |
| D23 | Migration connections use `search_path=public`; PostGIS downgrade is a no-op | The image adds `tiger` and `topology` to the search path, so autogenerate proposed dropping their tables; dropping PostGIS would cascade to data | Models in other schemas need explicit handling | Own image without the extra extensions |

## Open questions

Resolve with approval before the named module; do not decide in code. Q1-Q4 and Q8 were settled
on 2026-12-13 (D13, D14, D16, D17).

| ID | Question | Module |
|---|---|---|
| Q5 | Which R0 is the "shortlist cutoff", and which checks are the "preliminary evidence gates"? (p12, C04) | M3.1, M3.2 |
| Q6 | Values of the interpolation and stochastic spread margins. (p7) | M1.3 |
| Q7 | Default smoothing for the histogram density, including whether it is off. (p9, C05) | M2.2 |
| Q9 | Local metric projection or geodesic updates? (p8) | M2.1 |
| Q10 | Which slices are "relevant", and what temporal coverage is "insufficient"? (C02) | M3.1 |
| Q11 | Which sensitivity configurations run for each investigation to detect rank flips, and which only in evaluation? (C04, AC08) | M3.1 |
