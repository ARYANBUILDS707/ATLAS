# Progress

Status values: NOT STARTED, IN PROGRESS, COMPLETE. Test values: NOT RUN, PASS, FAIL, DEFERRED.
A test is PASS only with recorded evidence.

## Modules

| Module | Priority | Status |
|---|---|---|
| M0.1 Repository foundation | P0 | COMPLETE, approved (uncommitted) |
| M0.2 Backend, frontend, PostGIS | P0 | NOT STARTED |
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

None recorded; no application code exists.

## Limitations and prerequisites

- No matched real incident, Indian historical AIS rights, trained SAR weights or empirical
  accuracy (V3 p19).
- The 96-hour start time is not recorded.
- M0.2: PostGIS arm64 image and scientific wheels not yet verified.
- M0.2 prerequisite: port 8000 was in use by a `python -m http.server` process on 2026-12-13.
  Do not kill existing processes.
- Docker is 29.10.1; the project brief listed 29.9.3.
- Truth isolation is enforced only when the API runs in a container.
- Synthetic results will not be real-world validation.
- Open science questions Q5-Q7 and Q9-Q11 are in [DECISIONS.md](DECISIONS.md).
