# Physics-aware SAR detection results (D126)

**Status:** experimental optional detector `atlas-sar/physics-1` (API kind `physics`); classical
stays the default. All comparisons are RETROSPECTIVE on previously inspected data, not fresh
validation. Detection PARTIAL; attribution FAILED; MVP NOT MET. Discussion:
`research/PHYSICS_AWARE_SAR.md`.

## Files

| File | Content |
|---|---|
| `selection_rule.json`, `selection.json`, `selection/` | Rule registered first; six-variant development grid; frozen choice |
| `garcia_val.json`, `garcia_test.json`, `nga_heldout.json`, `gulf_test.json` | Retrospective comparison: IoU, precision, recall, Dice, look-alike FP, missed oil objects, tiers, rejection, abstention, reliable coverage, runtime |
| `real_case_screening.json` | Criteria (registered before search), three screened cases and results |
| `real_hi20230712/`, `real_hb20211002/`, `real_mc20/`, `real_fl20240816/` | Real scenes: suitability, candidates GeoJSON with tiers, figure |

`docs/evaluation/real_hi20230712/case.json` records the prepared case.

## Headline numbers

| | Garcia test IoU | NGA held-out IoU | GulfOilSAR test look-alike FP |
|---|---|---|---|
| Classical x1 (VV validity) | 0.68 | 0.55 | 47.1% |
| physics-1, all candidates | 0.68 | 0.63 | 17.8% |
| physics-1, without UNSUPPORTED | 0.69 | 0.57 | 9.9% |

## Not measured

Oil lost by reliability tiers (no labelled oil with NESZ); scene-level clean-water false alarms;
fresh held-out performance.

## Licences

Contains modified Copernicus Sentinel data 2021, 2022, 2023 and 2024. GulfOilSAR CC BY 4.0;
Garcia-INPE CC BY 4.0; NGA-Spill CC BY 4.0; ERA5 CC BY 4.0; Copernicus Marine Service licence.
