# SAR detection v2: ATLAS-trained segmentation (2026-12-15, D124)

Branch `feature/scientific-improvement`, uncommitted. **Result: the selected model did not pass
the pre-registered integration gate and is not integrated.** The existing detectors are unchanged;
classical stays the default. Detection validation stays PARTIAL. Numbers: `docs/evaluation/sar_v2/`.

## Data

| Source | Content | Use | Licence |
|---|---|---|---|
| Garcia-INPE `oilspill-detection-dataset` @`1b9a62c` | 173 tiles, 800×600, Cantarell (Gulf of Mexico), Jan-Sep 2020, 24 Sentinel-1A IW GRDH acquisitions. `RASTER/IMG-TIFF/16-BIT` is **float32 sigma0 dB** (SNAP `NR_Orb_Cal_TC`: thermal noise removed, calibrated, terrain corrected), single band, EPSG:4326, about 20 m. Polarization not stated; VV inferred from values (background median about -18.6 dB). Masks: 0 sea, >0 slick (oil spill and seepage) | Train, validation, test | CC BY 4.0 (data and pipelines) |
| GulfOilSAR (Zenodo 23261453) | **Vector polygons and features only, no imagery.** Every polygon names its Sentinel-1 product | 47 windows of real Sentinel-1 cut for 48 planned products (one not on Planetary Computer): look-alike hard negatives and look-alike false-alarm test | CC BY 4.0 |
| NGA-Spill held-out (D118) | 60 dual-pol dB tiles, Niger Delta | Secondary test; **not fresh** (used in D118) | CC BY 4.0 |

Downloaded: Garcia dB tiles and masks 319 MB (LFS, SHA-256 checked; no RGB, vectors or history);
GulfOilSAR 2022 oil and look-alike GeoPackages 892 MB (MD5 match); 47 windows about 7 MB each;
Florida noise-removed window about 65 MB. Total about 1.6 GB, under the 2 GB budget. All under
`data/raw/` (ignored). The 9.86 GB Trujillo Part III was not downloaded.

Data findings:
- The upstream TinyUNet trains on 8-bit PNG renderings (`/255`), so its reported test IoU 0.605 is
  for a different representation and is not comparable.
- 20 of 173 Garcia tiles contain exact 0.0 fill (up to 74% of a tile) with no declared no-data.
  ATLAS derives copies with that fill as NaN (`garcia_nodata.py`); all detectors and training use them.
- GulfOilSAR ids carry a 4-character suffix that Planetary Computer does not use.

## Splits (frozen before training, `splits.json`)

- Garcia: the upstream acquisition-grouped split, unchanged: train 108 tiles / 16 acquisitions,
  validation 43 / 4, test 22 / 4. All Cantarell: temporal, not geographic, independence.
- GulfOilSAR: 48 of 85 products drawn with seed 20261215, split by product 24 / 12 / 12; one window
  per product centred on a random look-alike polygon. Labels: 0 inside look-alikes, 1 inside oil
  polygons, 255 elsewhere (annotations are not known to be exhaustive).

## Models (`science/src/atlas_science/sar_v2.py`, `scripts/sar_v2/`)

- TinyUNet (after the upstream architecture, 0.47 M parameters) and U-Net with an
  EfficientNet-B0 encoder (5.8 M; ImageNet weights `timm/efficientnet_b0.ra_in1k@1b5383e`,
  Apache-2.0).
- Input on a 20 m grid: [standardized VV dB, VV local contrast against a valid-weighted 3 km mean,
  validity]. Scenes at 10 m are block-averaged in linear power. Normalization from the training
  split: mean -18.98 dB, std 4.17 dB, contrast std 2.93 dB.
- Training on MPS: 256 px crops (half centred on oil), batch 4, 60 steps per epoch, at most 20
  epochs, patience 5, AdamW, class-weighted BCE (weight 10) plus Dice; invalid and unlabelled pixels
  excluded. Augmentation: rotations, flips, a ±4 dB gain on absolute dB, and synthetic straight
  no-data edges. Optional: 25% of crops from 23 GulfOilSAR training windows (negatives only).
- Checkpoint selection and threshold (0.50-0.99) on Garcia validation only, on the CPU. Inference
  on the CPU with no-data-aware 256 px tiles; candidates from the shared ATLAS steps.
- Weights in `models/sar_v2/` (ignored); hashes in `train_*.json`.

Two corrections made during development, both on validation data and recorded here:
1. An absolute-dB network marked whole low-wind validation scenes as oil (validation background
   2.4 dB darker than training). The local-contrast channel and wider gain augmentation fixed it.
2. Exact-zero fill was first treated as valid data; all runs were repeated after the fix.

## Results

Validation (selection inputs; GulfOilSAR scored on pixels where every band is valid):

| | Garcia val IoU | Look-alike pixels marked oil | Score (pre-registered) |
|---|---|---|---|
| Classical | 0.236 | 0.0% | 0.236 |
| Classical x1 | 0.689 | 4.1% | 0.648 |
| TideTrace | not eligible (no VH) | 14.1% | - |
| TinyUNet | 0.661 | 36.7% | 0.294 |
| **EfficientNet-B0 U-Net** | **0.733** | 33.5% | **0.398** (selected) |
| TinyUNet + Gulf negatives | 0.634 | 25.1% | 0.383 |
| EfficientNet-B0 + Gulf negatives | 0.653 | 45.0% | 0.203 |

**Gate: FAIL.** IoU margin over classical x1 0.044 (required 0.05); look-alike rate 33.5% versus
4.1%. Hard negatives from 23 windows did not reduce look-alike false alarms consistently.

Held-out, scored once after the selection:

| | Garcia test IoU (P / R) | 95% CI, acquisitions | Look-alike pixels marked oil, test (both bands / VV) | NGA held-out IoU (not fresh) |
|---|---|---|---|---|
| Classical | 0.404 (1.00 / 0.40) | 0.00-0.55 | 7.0% / 5.0% | 0.330 |
| Classical x1 | 0.679 (0.94 / 0.71) | 0.05-0.85 | 29.8% / 27.1% | 0.553 |
| TideTrace | not eligible | - | 17.7% / - | 0.225 |
| EfficientNet-B0 U-Net | 0.695 (0.89 / 0.76) | 0.19-0.81 | 40.6% / 28.0% | 0.515 |

The new model matches classical x1 on Garcia (4 acquisitions; intervals overlap widely), transfers
slightly worse to the Niger Delta, and has the highest look-alike false-alarm rate. Look-alike
rates vary strongly between product sets (classical x1: 4% on validation, 27-30% on test).

Not measurable: scene-level clean-water false alarms (no labelled clean scenes; Garcia and NGA
tiles all contain oil; only pixel-level background false positives are reported).

## Real scenes (exploratory, no labels, nothing accepted)

Each detector ran on its own input: the baselines on the with-noise window, v2 on the noise-removed
VV band of the same radar window.
- **MC20** (wind 3.4 m/s): classical 0, classical x1 20 candidates (21 km², low-wind patches,
  contrast about 3.6 dB), TideTrace 20 (110 km², half of its flagged area within 500 m of
  no-data), v2 20 (29 km²).
- **Florida** (wind 4.6-4.9 m/s): classical 0, classical x1 0, TideTrace 5 (24 km², contrast
  about 0 dB), v2 0. The reported weak streak (200-300 m, 2-3.5 dB) was found by no detector.
- **Representation mismatch (blocker):** the ATLAS noise-removal leaves non-positive power as
  no-data, so the noise-removed VV has holes throughout dark water (MC20 72% valid; every valid
  pixel within 500 m of a hole). Garcia training tiles have no such holes. The v2 MC20 candidates
  all touch holes, so they are out-of-distribution output, not evidence of oil.

## Blockers and recommendation

1. Look-alike false alarms: a supervised model trained on 16 oil-only acquisitions learns dark-patch
   segmentation; 23 negative windows were not enough. More labelled look-alikes with imagery are needed.
2. Noise-removal mismatch between SNAP training data and the ATLAS adapter on real scenes.
3. Small held-out sets (4 Garcia acquisitions, 12 GulfOilSAR products): wide uncertainty.

Recommendation: keep classical as the default and classical x1 as the experimental option. Do
not integrate v2.
