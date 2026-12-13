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

| D24 | `atlas_science` is its own uv project; the backend depends on it by editable path | Installs and tests alone; no `sys.path` changes | Two lockfiles | Publish a versioned package |
| D25 | Composite foreign keys, restricted deletes, preservation triggers | Integrity holds for any client of the database | No ordinary delete of AIS, audit or run rows; Alembic does not compare triggers | Retention procedure with its own migration |
| D26 | Decision stored on the run, nullable, separate from job state | A pending or failed run is not a scientific outcome | The service must keep the two consistent | Separate decisions table if history is needed |
| D27 | Configuration has no defaults; canonical JSON and SHA-256; schema version required | No silent scientific values; reproducible hashes | Callers must state every value | New schema version alongside 1.0 |
| D28 | Job transitions include `QUEUED → FAILED`, with a required error code | A process pool loses queued work on restart | Retry creates a new job | Queue with leases |
| D29 | Database tests run on per-session `atlas_test_*` databases that mimic the image's extensions | The development database is never migrated or filled by tests | Needs `CREATE DATABASE` rights | Separate test server |

| D30 | A run on an unreviewed or rejected slick is refused before scientific job execution, with a structured reason and audit event (C08, resolves Q12). Implement in M1.2 and the execution workflow | A refusal is not an attribution outcome | Every path that starts a job must apply the gate | Move the gate into a shared run-admission service |
| D31 | Published scientific decisions become immutable. Enforce when result publication is implemented | Exported evidence must not change afterwards | Corrections need a new run | Superseding-run links |

| D32 | Synthetic mismatch and perturbation magnitudes as listed in `evaluation/README.md` (approved with the M1.1 plan) | Creates controlled, reproducible mismatch | Not calibrated; shapes how hard evaluation is | New generator version with a new held-out set |
| D33 | 12 development and 16 held-out cases; held-out manifest and truth hashes frozen 2026-12-13 | Fixed before inference code exists | Same developer can read truth; protection is procedural | Held-out set kept by another person |
| D34 | Opaque case folders; no seed or family in investigation inputs | A seed plus the generator rebuilds truth | Mapping needs the truth file | Private truth store |
| D35 | `forcing.nc` is NetCDF3 written by SciPy | No HDF5 dependency; byte-reproducible | Real products are usually NetCDF4 | Add a NetCDF4 backend with real-data adapters |
| D36 | Added during M1.1, before freezing: wrong-time crossings offset 200-1200 m, and a vessel passing 5.5-12 km from the release at release time | Exact crossings revealed the release point; source-present cases were nearly trivial | Departs from the approved plan by one extra vessel | Revisit only with a new held-out set |

| D37 | Slick upload is a raw GeoJSON body on `POST /cases/{id}/assets`; two slick read endpoints added | Original bytes and hash preserved; no multipart dependency | Metadata travels in query parameters; reads are not in V3's table | Multipart or a manifest upload |
| D38 | Invalid geometry is rejected; no repair is offered | No silent change to an observation | The operator must correct and re-upload | Explicit reviewed repair keeping the original |
| D39 | Area and perimeter geodesic; centroid and axes from second moments in LAEA | Accurate, independent of vertex density | Projected edges differ slightly from lon/lat lines on large shapes | New `metrics_version` |
| D40 | Provisional limits: ±80° latitude, 10° extent, 1 m² area, 5 MB, 50,000 vertices | Bounded input | Valid high-latitude slicks are refused | Revisit with real data |
| D41 | Slick observation time equals the case observation time | Backtracking starts from the case time | A second acquisition needs its own case | Per-slick times when multiple observations are supported |
| D42 | A review decision can be changed, audited, never back to pending | Corrects operator mistakes | A slick accepted at job start can later be rejected | Freeze review once a run exists |
| D43 | Migration 0003: asset rows immutable; slicks immutable except review fields | Preserves observations and provenance | No ordinary delete | Retention procedure with its own migration |
| D44 | `installations.geojson` intake deferred | No fixture or consumer before M3.2 | M1.2 plan item not delivered | Add with fixed-source hypotheses |

| D45 | Scientific configuration 1.1: `interpolation_margin_cells` and `stochastic_margin_sigmas` replace the unset margin fields (C09) | Margins depend on grid and horizon, so rules are declared rather than distances | 1.0 is no longer accepted; no stored run used it | New schema version |
| D46 | Geodesic position updates (resolves Q9) | East/north velocities need no rotation; differs from the truth generator's method | A geodesic call per step | Local projection with rotated vectors |
| D47 | Gap limit 1.5 × median cadence; cadence ceiling 6 h (C10) | No interpolation across holes; daily means never treated as hourly | Provisional | Per-product limits from provider metadata |
| D48 | Node-based conservative land rule (C11) | Consistent with interpolation support | Coastline only as fine as the grid; near-shore slicks are blocked | Vector coastline data |
| D49 | Preflight endpoint, not in V3's table; returns a report, creates no run | Operator sees why inputs are unsupported before any job | Must be repeated at job admission | Fold into run creation |
| D50 | Preflight runs inside the request | Bounded validation (tens of ms), not transport | Large real grids may be slow | Run it as a job |
| D51 | NetCDF3 only; uploads at most 64 MB | No new backend; bounded input | NetCDF4 products need conversion | NetCDF4 backend with M4.2 |
| D52 | Speed maxima taken over the whole file | Conservative and simple | A strong current far away enlarges the buffer | Maxima over an iterated domain |

| D53 | Geodesic steps turn the azimuth back by half the meridian convergence (refines D46) | A plain geodesic drifts off a constant heading and misses AC03 at 60° | Approximation valid for short steps | Exact rhumb-line direct solution |
| D54 | `simulate` requires a preflight clearance and stays inside its window and domain | Coverage assumptions cannot be bypassed by the caller | Forecasting past the observation needs its own preflight (M3.3) | Add a forward preflight |
| D55 | One random stream per (seed, member) for parameters and for noise; noise drawn for lost particles too | Adding members or losing particles changes nothing else | Paired 600/300 s runs do not share noise | Counter-based keyed noise |
| D56 | Lost particles are NaN in trajectories; last valid position, reason and time kept separately | Lost mass cannot be used by accident | Consumers must use the alive mask | Masked arrays |

| D57 | Q7: 1 km histogram, smoothing off unless stated; `smoothing_m` must be given (0 = off) | Primary density is what was simulated | Sparse, noisy slices with about 1000 particles | Sensitivity with a one-cell Gaussian |
| D58 | Mass regions include all tied cells; overflow counts against usability (C12) | Independent of cell order; missing mass is never hidden | Enclosed mass can exceed the level (90-93% seen for 90%) | Split ties by a documented spatial rule |
| D59 | Seeding by constrained triangulation with stratified area sampling | Exact area uniformity, holes and parts handled | Denser edges add triangles for large shapes | Other low-discrepancy sampling |
| D60 | The stored-case entry point records a run without a job | Every published result has an immutable record | Runs exist before the job system | M3.4 creates the run at admission |
| D61 | New module M3.4: job execution and run API, before M4.1 | No module scheduled the executor, and AC10 needs real job status | One more module in the schedule | None |

| D62 | Disk compatibility on 200 m sub-cells of the 1 km grid, same operator for value and maximum | A 0.5 km radius cannot be expressed on 1 km cells | Vessel position is quantized to 200 m | Finer sub-cells |
| D63 | All rows in a vessel-time conflict are quarantined, including an earlier accepted one | No basis to prefer one | A bad later file can withdraw a good report | Operator adjudication |
| D64 | Rows lacking a usable ID, time or source are listed on the asset, not stored as observations | The table requires them | Not queryable | Staging table |
| D65 | Coverage, best-time and eligible-bin definitions as in `ARCHITECTURE.md` | V3 leaves them open | Definitions affect the M3.1 gates | New evidence version |
| D66 | Abrupt course change: 45°, legs ≤ 10 min, ≥ 3 kn (provisional; anomalies only) | V3 gives no threshold | Uncalibrated | Vessel-class aware rules |
| D67 | Evidence is computed once per backtrack run with its matching config | Immutable evidence per run | Sensitivity needs another run or the pure function | M3.4 run variants |

| D68 | Q5, Q10, Q11 settled (C13-C15); scientific configuration 1.2 replaces the unset `rank_flip_variants` | Gates are stated in every run's snapshot | 1.1 runs cannot be ranked (none exist outside tests) | New schema version |
| D69 | "Relevant survival" = every usable bin within ±20 min of the peak | Those bins carry the score | A degraded bin elsewhere is tolerated | Apply to the whole local window |
| D70 | M3.1 publishes only abstentions forward testing cannot change; migration 0004 makes published decisions immutable | No premature decision | Most runs stay undecided until M3.2 | M3.2 publishes the rest |
| D71 | Superseded by D72: a variant with no eligible vessel was counted as a rank flip | Conservative first reading | Mixed two different things | See D72 |
| D72 | Q13: rank flips and eligibility instability are separate (C16); both prevent `SUPPORTED_LEADS`, and forward evidence removes neither. Decided after seeing development results, before any held-out run | A vessel dropping out is not a competing vessel, but the result still depends on the settings | Supported leads stay rare when 0.5 km finds no eligible vessel | Calibrate tolerance on independent incidents |

| D73 | Forward hypothesis rules (C17), fixed before any development run | No hypothesis is chosen from its IoU | A centred window may not match a real release | New hypothesis set with a new config version |
| D74 | Common random numbers and identical members for every vessel | Vessels differ only by release time and place | Member draws are not independent of the backtrack | Independent forward ensemble |
| D75 | 1 km mask grid kept | One grid and definition for all comparisons (p12) | Slicks without a cell centre (about 1 km²) cannot be tested | Finer mask grid as a declared methodology change |
| D76 | The final manifest is a new file; the backtrack manifest is not rewritten | Published files are never overwritten | Two manifests per run | Versioned manifests |
| D77 | No gate was changed after the development false lead | Tuning on development cases would invalidate the evaluation | The known failure ships into M5.1 | Calibrate on new development cases, then evaluate on held-out |
| D78 | Q14 approved (C18): sufficiency is judged per candidate, among those within the ambiguity margin of the top `R`; tied leaders are all leaders in sensitivity checks. Made after seeing development results, before any held-out run | A decision must not depend on vessel IDs or ordering, and a tied alternative must not be dropped | One development case moves from `UNKNOWN_SOURCE` to `AMBIGUOUS`; a tie under a variant now counts as a rank flip | Earlier rule under an earlier methodology ID |
| D79 | Q15 approved (C19): V3 methodology frozen; scientific validation FAILED; MVP acceptance NOT MET; validation status is a separate contract, looked up by `methodology_id`. Recalibration deferred until after the application integration milestones | Tuning now would hide the failure; a status stored in immutable runs would go stale | The known false lead stays in the product, labelled experimental | A new versioned methodology, evaluated without tuning on held-out truth |

## Open questions

Resolve with approval before the named module; do not decide in code. Q1-Q4, Q8 and Q12 were settled
on 2026-12-13 (D13, D14, D16, D17, D30); Q6 and Q9 in M1.3 (D45, D46); Q7 in M2.2 (D57); Q5, Q10 and Q11 in M3.1 (D68); Q13 at M3.1 approval (D72); Q14 and Q15 at M3.2 closure (D78, D79).

None open.
