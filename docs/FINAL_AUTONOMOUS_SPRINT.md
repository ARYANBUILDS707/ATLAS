# Final autonomous sprint log

Start 2026-12-15 17:59 IST; target window about two hours. Branch `feature/scientific-improvement`
(HEAD `92480c0`, uncommitted research work preserved). 8 GB RAM, 5.7 GB disk free. The owner's API
(8001) and Next dev server (3000) were running and were not touched; this sprint used 8011/3111.

## 18:05 Model qualification (Phase 2A)

| Repository | Weights in repo | Licence | Decision |
|---|---|---|---|
| haziqlandge/satellite-oilSpill-detection | none found in tree (only land-mask bins) | none | blocked |
| sailesh-12/SpillTrace | none | none | blocked |
| FARISH3010/-OilSlick-SAR-Forensics | `oil_spill_v1.pt` 6.8 MB (pickle) | none | blocked: no licence, unsafe format |
| AnavKatwal/OilSpillNet | two `.h5` 52.6 MB | none | blocked: no licence |
| mittalyash616/oasis-platform | none | none | reference only, no code copied |
| adus09/Oil-Spill-Detection | none | none | reference only |

No weights downloaded. Ideas used independently: candidate verification after segmentation
(OASIS), adaptive local contrast with geometry and texture (Adaptive SAR) - already in physics-1.

## 18:06 Published reference cases (Phase 4)

Zhao et al., Marine Pollution Bulletin 222 (2026) 118608, DOI 10.1016/j.marpolbul.2025.118608.
Full text blocked (HTTP 403); Crossref gives no abstract and no open licence. Case locations and
acquisition identities for 9 Apr, 15 May and 5 Dec 2023 cannot be read, so they cannot be
matched: BLOCKED. The prepared High Island 2023-07-12 case (D126) remains the real case; its AIS
needs about 820 MB (owner approval pending; 5.7 GB disk free).

## 18:20 Frontend structure and plain language (Phase 5/6)

- New primary destinations: Overview (`/`, real stored cases by type, latest result, counts from
  the API only), Investigations (`/investigations`, the workspace; `?case=` deep link), Reports
  (`/reports`, PDF report and evidence package per completed run).
- Case types shown everywhere: real incident investigation, real satellite detection benchmark,
  controlled synthetic investigation (from data mode and title).
- Plain-language labels: workflow steps, section titles, tabs (Result / Vessels / Report) and map
  layers (possible origin area, vessel tracks, possible future movement); decision states as
  sentences. Scientific terms stay in details.
- Tests: tsc and lint clean; e2e selectors updated for the new labels and routes.

## 18:35 Vessel context (Phase 3A/E)

- `science/.../vessel_behaviour.py` (`atlas-vessel-context/1`, D127): from recorded AIS positions
  of a finished run: reports, gaps, interpolation share, derived speed and course changes,
  closest approach to the 50% origin area and its time before the observation. Reported SOG/COG
  and vessel type are not in run artifacts and are stated as not available. Context only; V3
  ranking and decision unchanged.
- API `GET /runs/{id}/candidates/{cid}/behaviour`; workspace shows "Why this vessel was considered".
- Tests: science 2 new passed; backend runs API test extended (14 passed).

## 18:40 Detection evidence labels (Phase 2C)

- physics-1 tiers shown as evidence descriptions: Oil-like candidate / Possible look-alike or weak
  slick / Limited observation quality / Insufficient evidence, with reasons on hover, plus the
  scene's observation quality. Presentation of existing heuristic diagnostics, not a classifier.

## 18:45 Browser verification and fixes (Phase 8)

- Full Playwright run (production build, real API and workers, own database and ports):
  13 passed, 2 failed, 1 skipped. Both failures were selectors for the renamed manual annotation
  section; fixed and re-run: 2 passed. Showcase and affected tests re-run after later UI fixes:
  all passed. Net: 15 passed, 1 skipped (the outage test stops the shared database by design).
- Found and fixed during verification: Overview showed "0 completed" while run data was still
  loading; Florida candidates were labelled "Oil-like" although no noise annotation was available
  (now "Dark candidate (quality not assessed)").
- Added: plain decision sentence in the Result panel; "Possible future movement" bar title.

## 18:50 Regression and integrity

| Check | Result |
|---|---|
| science (ml extra) | 453 passed |
| evaluation | 42 passed |
| backend | 371 passed |
| Playwright | 15 passed, 1 skipped |
| tsc, lint, production build | clean (build ran inside Playwright) |
| fixtures / generator check | intact / passes |
| V3 PDF SHA-256 | 76b06ec3... unchanged |
| evaluation truth in runtime code | none |

## Not done (with reasons)

- Experimental attribution scoring (bidirectional similarity, pre-registered): not attempted in
  this window; the vessel context is explanatory only. The cited paper (PubMed 39146713) was not
  reviewed.
- OpenDrift comparison: not attempted (new dependency stack; 5.7 GB disk free).
- Real full investigation: High Island prepared without AIS (about 820 MB, needs approval); no
  real slick accepted, so no real ranking exists.
- The owner's API on 8001 runs pre-sprint code: restart it to serve the physics detector and
  vessel context.

## High Island completion (owner-approved AIS)

- AIS: 2 MarineCadastre archives (774 MB) streamed, hashed and filtered; 184,216 rows, 558 vessels,
  uploaded as one asset. Disk after: 4.1 GB free.
- Observation: physics-1 candidate #2 (1.17 km²) sent to review as PENDING; not accepted.
- Preflight passed on the pending slick; readiness shows only "observation accepted" missing.
- Investigation NOT RUN: the backend requires an accepted observation and has no exploratory mode.
- Verified in the UI (own API 8011 and frontend 3111): screenshots `hi-01` to `hi-04`.

## Product interface release

- High Island run `c72cbe24` preserved; case title corrected through an audited endpoint (old and
  new titles in the audit log); the run's stored evidence still verifies (18 files).
- Operator mode built on existing APIs; research mode keeps the full workspace; old `/investigations`
  redirects to `/research`.
- Report: executive summary first, findings, maps, shortlisted vessels, limitations, provenance,
  appendices (all vessels, AIS coverage, anomaly logs). Regenerated High Island report written
  separately with its provenance; the original stays in the evidence package.
- Release commit NOT made: the owner asked not to commit before review.
