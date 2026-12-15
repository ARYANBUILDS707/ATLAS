# SAR detector evaluation: NGA-Spill sample (M4.2, D103)

**Status: PARTIAL.** One independent sample of 60 tiles from one region. Not a general accuracy
claim. Author-reported model metrics are not ATLAS results and are not used here. These are the
original results of the evaluated implementation; later reporting changes (D106) did not alter
detection on these inputs and the results were not rerun or replaced.

## Data and protocol

- **NGA-Spill** (Lateef et al., Zenodo 10.5281/zenodo.20111599, CC BY 4.0). REAL Sentinel-1 VV+VH
  patches, 515 × 515 at 10 m, UTM 32N, with manual oil masks; Niger Delta, 2015-2016.
- Independence: not among the model's documented training sources (Zenodo 8346860, 8253899,
  13761290). Image-level overlap with those sets was not checked.
- Sample fixed before any result: 60 of 1,058 image-mask pairs, `default_rng(20261214)`, read from
  the 5 GB archive by HTTP range requests (the 60 pairs take 285 MB; four earlier attempts were
  stopped by Zenodo errors or a script bug and resumed from the cache with the same sample).
- Identical inputs for both detectors: VV band 1, VH band 2, `sigma0_db`, all water. Shipped
  settings, nothing tuned. Scored: each detector's final candidate mask. Secondary: the model's raw
  oil pixels before the shared 0.25 km² minimum.
- Script: [`scripts/evaluation/sar_nga_spill.py`](../../scripts/evaluation/sar_nga_spill.py).
  Per-tile counts: [sar_nga_spill.json](sar_nga_spill.json).

## Results (pixels summed over 60 tiles; 1,053,774 oil of 15,913,500)

| Output | TP | FP | FN | IoU | Precision | Recall | Dice | Tiles with any detection |
|---|---|---|---|---|---|---|---|---|
| Classical candidates | 453,373 | 152,192 | 600,401 | 0.376 | 0.749 | 0.430 | 0.546 | 35 |
| Model candidates | 243,685 | 28 | 810,089 | 0.231 | 1.000 | 0.231 | 0.376 | 7 |
| Model raw oil pixels | 274,542 | 428 | 779,232 | 0.260 | 0.998 | 0.261 | 0.413 | 30 |

- The model almost never marks non-oil as oil here, but finds about a quarter of the labelled oil.
  Most of its raw detections are fragments below the 0.25 km² candidate minimum.
- The classical detector finds more oil, with more false positives: on 6 tiles its false positives
  exceed its true positives.
- On this sample the classical detector has the higher IoU and Dice. The model is not better.
- Median time per tile: classical 0.11 s, model 4.3 s (CPU, 4 threads, 4 tiles of 512 px each).

## Not measured

- **False alarms on clean scenes: NOT EVALUATED.** All 60 sampled tiles contain oil.
- **False alarms on look-alikes: NOT EVALUATED.** The dataset has no look-alike labels.
- Other regions, sea states and incidence angles; other calibrations.

## Limitations

- The record does not state calibration, thermal-noise handling or speckle filtering; values fit
  sigma0 in dB and were declared as such.
- No water mask: any land in a tile counts as water for both detectors.
- One region and 60 tiles; pixel totals are dominated by a few large slicks.
- The masks are one team's manual interpretation.
