# Experimental SAR detectors (final sprint, D118)

REAL labelled data (NGA-Spill, Niger Delta 2015-16, CC BY 4.0) plus two unlabelled real scenes. The evaluated detectors `atlas-sar/dark-region-1` and TideTrace `@1e69cb7` are unchanged and stay the defaults.

## Protocol

1. Splits were registered before any run (`splits.json`, seed 20261215). From the 998 pairs not in the D103 sample: 40 development and 60 held-out tiles.
2. Thirteen variants were scored on development only (`development.json`).
3. The selection was frozen in `selection.json` before the held-out split was opened.
4. The held-out split is scored once, for the two originals and the two selected variants (`heldout.json`).
5. Metrics are pixel micro-averages over all tiles of a split, with TP/FP/FN denominators.

Limits:
- Every sampled tile contains oil, so false alarms on clean water and look-alike rates are **NOT MEASURABLE** here.
- No other source was usable: PANGAEA 980773 is VV-only 8-bit JPEG with no dB values and no pixel masks.
- The splits come from the same region and sensor as D103: fresh, not independent.

## Development (40 tiles, 1,061 km², 825,320 oil pixels)

| Variant | IoU | Precision | Recall | Dice | FP pixels | Candidates |
|---|---|---|---|---|---|---|
| classical (original) | 0.391 | 0.910 | 0.406 | 0.562 | 32,984 | 29 |
| cx: median 3 only | 0.391 | 0.910 | 0.406 | 0.562 | 32,984 | 29 |
| cx: median 5 only | 0.390 | 0.911 | 0.406 | 0.561 | 32,914 | 29 |
| cx: Lee 7 only | 0.391 | 0.910 | 0.407 | 0.562 | 33,061 | 29 |
| cx: multi-scale, no hysteresis | 0.503 | 0.872 | 0.543 | 0.669 | 65,527 | 30 |
| cx: multi-scale + hysteresis + detrend | 0.560 | 0.857 | 0.618 | 0.718 | 85,405 | 38 |
| **cx_default: multi-scale + hysteresis** | **0.642** | 0.847 | 0.726 | 0.782 | 108,005 | 34 |
| pretrained (original) | 0.088 | 1.000 | 0.088 | 0.161 | 0 | 8 |
| px: support weighting / denser stride / nearest fill | 0.088 | 1.000 | 0.088 | 0.161 | 0 | 8 |
| px: range detrend | 0.032 | 1.000 | 0.032 | 0.062 | 0 | 6 |
| px: scene offset | 0.000 | 0.000 | 0.000 | 0.000 | 3,508 | 1 |

The NGA tiles have no no-data, so the no-data-aware pretrained variants cannot differ there.

## Real scenes (unlabelled: candidate burden and edge behaviour only)

Flagged fraction of valid pixels by distance to no-data or the raster edge (`real_fl/`, `real_mc20/`).

| Scene | Detector | Candidates | Within 500 m | 500 m-5 km | Beyond 5 km |
|---|---|---|---|---|---|
| Florida 2024-08-16 | classical / cx_default | 0 / 0 | 0 | 0 | 0 |
| Florida | pretrained / px_support | 5 / 5 | 9.9% / 13.0% | 4.0% / 4.2% | 0 / 0 |
| MC20 2023-09-24 | classical | 0 | 0 | 0 | 0 |
| MC20 | cx_default | 20 (cap) | 1.6% | 3.8% | 8.9% |
| MC20 | pretrained / px_support | 20 / 20 | 50.8% / 50.8% | 30.6% / 30.6% | 5.3% / 5.3% |

Findings:
- **No-data-aware stitching did not remove the edge artefact.** It was unchanged on MC20 and slightly worse on Florida. The artefact comes from the model's response to mostly valid tiles near no-data, not from the blending.
- **cx_default** marks large dark low-wind patches on MC20, which are likely look-alikes. It still misses the thin linear streaks on both scenes, and the Florida streak (2-3.5 dB) stays below threshold.
- Neither detector classifies look-alikes.

## Held-out (60 tiles)

See `heldout.json` and the table in `docs/FINAL_HANDOVER.md`.

## Licences

NGA-Spill tiles and labels: Lateef et al., Zenodo 10.5281/zenodo.20111599, CC BY 4.0. The MC20 and Florida figures and candidate files contain modified Copernicus Sentinel data 2023 and 2024.
