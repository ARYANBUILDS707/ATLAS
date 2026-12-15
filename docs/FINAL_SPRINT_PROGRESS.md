# Final sprint progress (2026-12-15)

Branch `feature/job-execution`, nothing committed. Summary and acceptance: `docs/FINAL_HANDOVER.md`. Decisions D118-D122.

| Phase | Status | Evidence |
|---|---|---|
| 1 SAR detection | Done. Multi-scale classical x1: held-out IoU 0.55 vs 0.33, precision 0.85 vs 0.94; added as an experimental detector, original kept as default. Pretrained variants: no gain; edge artefact not fixed | `docs/evaluation/sar_experimental/` |
| 2 Real data | Florida NOAA MPSR case loaded with all real inputs, verified. No defensible automatic candidate on either real scene, so no observation and no investigation. Benchmark detection demo created | `docs/evaluation/real_fl_20240816/`, `benchmark_demo/` |
| 3 Attribution | x1 study complete. Ranking and stability improved slightly with more members; decisions unsolved; validation FAILED | `docs/evaluation/attribution_x1/` |
| 4 Frontend | Redesign done. Basemaps (OSM dark/street, EOX non-commercial imagery, offline grid), workflow steps, collapsible panels, upload and detector cards, candidate table with map selection, compact validation status, evidence cards | `docs/screenshots/final-*.png` |
| 5 Hardening | Offline truth-denied run, isolated DB outage, kill and restart, static checks: all PASS | `docs/evaluation/hardening.json`, `static_checks.json` |
| 6 Release | Handover written | `docs/FINAL_HANDOVER.md` |

Background processes started in this session were stopped at the end: preview API 8011 and preview web 3111.
