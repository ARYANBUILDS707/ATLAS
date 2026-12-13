# Implementation amendment to ATLAS V3

Approved 2026-12-13. Page numbers refer to `ATLAS_V3_SPECIFICATION.pdf`.

## Precedence

1. **This amendment**, for architecture, tooling, schedule, workflow and the approved scientific
   clarifications below (C01-C19).
2. **V3**, for all other science: models, equations, thresholds, uncertainty assumptions,
   decision gates, fixtures F01-F07, baselines B1-B4 and acceptance tests AC01-AC11.
3. All other project documents.

The clarifications settle points V3 leaves open or states inconsistently. Any further scientific
change needs explicit approval and a record in [DECISIONS.md](DECISIONS.md).

## Differences

| ID | Topic | V3 | Amendment |
|---|---|---|---|
| A01 | Schedule (p1, p17) | 48 hours | 96 hours |
| A02 | Team (p17) | Three contributors in parallel | One developer with Claude Code; modules run in sequence |
| A03 | Gates (p17) | Hour-based | Day 1-2: P0 pipeline. Day 3: P1 targets, only if mandatory features pass. Day 4: validation and delivery |
| A04 | Data (p5) | Real-data check at hour 4, synthetic fallback | Synthetic first behind replaceable providers; real adapters on Day 3 |
| A05 | Review (p6, p13) | Accept/reject slick geometry | Simplified, see below |
| A06 | Jobs (p4, p13) | Single database-polling worker with lease and heartbeat | `ProcessPoolExecutor`, see below |
| A07 | Decision states (p11, p14) | Includes "insufficient evidence" and "degraded" | Four states, see below |
| A08 | OpenDrift (p2, p8) | Optional P1 cross-check | Deferred; drift-model interface preserved |
| A09 | API paths (p13) | `/api/...` | `/api/v1/...` with the same contracts |
| A10 | Layout (p18) | `web/`, `api/`, `science/` | `frontend/`, `backend/`, `science/`, `evaluation/` |
| A11 | Stack (p4) | FastAPI, PostGIS, scientific libraries | Adds uv, SQLAlchemy 2.x, Alembic, Pandas, OpenCV, ReportLab, Matplotlib, Pytest, Playwright |
| A12 | ML (p6) | Verified pretrained weights may be used | No custom training; no calibrated real-world attribution claims |

## A05: review workflow

- One operator accepts or rejects a slick geometry, with notes. No roles or second reviewer.
- Each action writes an audit event with the geometry version.
- Unchanged from V3: unreviewed or rejected slicks cannot produce leads, and geometry repairs
  need explicit review.

## A06: job execution

Kept from V3: states `QUEUED → RUNNING → SUCCEEDED / FAILED / CANCELLED`, persisted in the
database; cooperative cancellation; timeout; frozen config and input hash; safe retry; no partial
results published.

Changed: the API process dispatches to a local process pool instead of a polling worker holding
leases. On startup, jobs left `RUNNING` are marked `FAILED`. This assumes a single API instance.

## A07: decision states

The states are `UNKNOWN_SOURCE`, `AMBIGUOUS`, `BLOCKED` and `SUPPORTED_LEADS`.

- V3 "insufficient evidence" is `UNKNOWN_SOURCE` with reason `INSUFFICIENT_EVIDENCE`, so the UI and
  report keep it distinct from having no usable candidate.
- "Degraded" is a quality flag, not a state. A degraded run or candidate cannot give
  `SUPPORTED_LEADS`; the state follows C06.

## Scientific clarifications

Approved 2026-12-13. All numerical defaults here are **provisional** and are frozen before
held-out evaluation.

| ID | Topic | Clarification |
|---|---|---|
| C01 | Slice survival (p8, p11) | ≥ 0.8: normal, subject to other gates. ≥ 0.5 and < 0.8: degraded, cannot support a strong lead. < 0.5: invalid, excluded from scoring |
| C02 | Abstention (p8, p11) | No valid relevant slice, or insufficient relevant temporal coverage: `UNKNOWN_SOURCE` with an explicit reason |
| C03 | Temporal support (p11) | S includes the peak bin |
| C04 | Stability and shortlist (p11, p12) | Rank flip: the leading candidate changes across approved sensitivity configurations. Plausible untested: passes preliminary evidence gates and lies within 0.1 of the shortlist cutoff. Separated release-time bins: ≥ 30 min apart |
| C05 | Density (p9) | Fixed 1 km metric histogram; Gaussian smoothing off by default in the documented example, one-cell sigma for sensitivity; display smoothing never affects scoring |
| C06 | Decision precedence (p11) | See below |
| C07 | Diffusivity (p7) | Sampled per member, uniform on 1-10 m²/s |
| C08 | Unreviewed or rejected slicks (p6) | Refused before scientific job execution, with a structured reason and an audit event. No run decision is produced |
| C09 | Buffer margins (p7) | Interpolation: 1 native grid cell. Stochastic: 5 √(2 K_max T). Bias magnitude: √2 × per-axis bound |
| C10 | Gaps and cadence (p7) | An interval over 1.5 × native cadence is unsupported; cadence over 6 h is refused |
| C11 | Land and coordinates (p7, p8) | A grid cell with any land corner is land; a slick touching land is blocked. Position updates are geodesic, holding heading over each step |
| C12 | Mass regions and overflow (p9) | Tied cells are included together. Mass off the grid counts against slice usability |
| C13 | Preliminary eligibility (p11) | `R0 ≥ 0.2`, local AIS coverage ≥ 0.5, at least 2 support bins, every support bin with survival ≥ 0.8. Cutoff is the third eligible `R0` |
| C14 | Temporal coverage (p11) | At least 50% of origin bins usable (provisional, not calibrated). Global AIS coverage excludes nothing |
| C15 | Sensitivity (p11, p16) | Per investigation: final weights 0.6/0.4, 0.4/0.6, 0.8/0.2; tolerance 0.5, 1, 2 km; peak-only. Particles, members, time step, seeds and smoothing only in evaluation |
| C16 | Rank flip and eligibility instability (p11; clarifies C04) | See below |
| C17 | Forward hypotheses (p11, p12) | Best hypothesis is the point release at the peak bin. Moving release is centred on the bin; unavailable ones count as scheduled. A degraded best hypothesis cannot support a lead |
| C18 | Ties and candidate sufficiency (p11; approved 2026-12-14) | See below |
| C19 | Validation status and supported leads (p18, p19; approved 2026-12-14) | See below |

**C06 precedence**, first match wins:

1. `BLOCKED`: invalid case inputs or forcing.
2. `UNKNOWN_SOURCE`: insufficient usable evidence.
3. `AMBIGUOUS`: competing or unstable plausible leads.
4. `SUPPORTED_LEADS`: only after all required gates pass.

A result that reaches step 4 but fails a required gate, such as a sole degraded leader, is
`UNKNOWN_SOURCE` with a reason.

**C16** (approved 2026-12-14):

- A **rank flip** is a change between two different eligible leading vessels across the approved
  sensitivity configurations.
- Leader to none, or none to leader, is **eligibility instability**, not a flip.
- Both are recorded and reported separately, with the original variant results, and each makes the
  decision `AMBIGUOUS` unless a higher state applies. Neither can give `SUPPORTED_LEADS`.
- Forward consistency does not remove either one.

Context: this was decided after M3.1 development results showed both kinds of change. It changes how
they are named and reported, not any weight, threshold, radius or fixture, and it does not make a
supported lead easier to obtain. It was fixed before any held-out run.

**C18** (decision, after forward testing):

- Sufficiency (`R0 ≥ 0.2`, `F ≥ 0.1`) is judged for each tested candidate on its own.
- Candidates within 0.1 of the top `R` contend for the lead. None sufficient: `UNKNOWN_SOURCE`.
  Two or more contenders with at least one sufficient: `AMBIGUOUS`.
- A sufficient candidate more than 0.1 behind an insufficient leader does not contend:
  `UNKNOWN_SOURCE`, as before.
- In sensitivity checks, vessels tied for the top are all leaders; a different set of leaders is a
  rank flip. Vessel IDs and input order never decide.
- `BLOCKED` precedence, the sensitivity settings and the other abstention gates are unchanged.

Context: it changed one development result (`UNKNOWN_SOURCE` to `AMBIGUOUS`) and no weight,
threshold or fixture. It does not make a supported lead easier to obtain.

**C19** (validation status):

- A decision is algorithm output. Whether the methodology is validated is a separate record
  (`atlas_science.validation`), keyed by the run's `methodology_id`; stored decisions and
  artifacts are never rewritten.
- Current methodology: scientific validation `FAILED`, complete scientific MVP acceptance
  `NOT_MET` (F03, F07, AC09).
- `SUPPORTED_LEADS` is shown as experimental algorithm output, never as a reliable identification
  of a responsible vessel.
- The V3 equations, thresholds, particle counts, grid, sensitivity settings and fixtures stay
  frozen. A later method gets a new ID and is evaluated without tuning on held-out truth.

## Scope and isolation

- PostgreSQL/PostGIS and the standalone scientific engine are retained.
- Ground truth is never mounted into, or copied into the image of, the inference container.
  `ProcessPoolExecutor` is not a security boundary. Small truth fixtures stay in Git for
  independent evaluation.
- Execution assumes one developer with Claude Code. Advanced feature targets are retained, but
  the complete scientific vertical slice comes first.

## Fallbacks (p17)

The V3 SQLite/file fallback for blocked PostGIS setup needs explicit approval before use and must
be disclosed, with no scale claim. The other V3 stop-loss rules apply unchanged.
