# SAR preprocessing audit (2026-12-15, D125)

Branch `feature/scientific-improvement`, uncommitted. No model was trained or retrained. No
default changed. Existing results, files and weights are preserved. Numbers:
`docs/evaluation/sar_preprocessing/`.

## Summary

| Finding | Status |
|---|---|
| The original adapter writes NaN where noise-corrected power is <= 0, merging noise-floor-limited observations with missing data; bilinear warping spreads them into internal holes (MC20 VV 4.5% internal holes) | **Verified root cause of the holes** |
| The original reader intersects VV and VH validity when VH is declared, so invalid VH removes usable VV for VV-only detectors (VH is 43-64% noise floor in noise-removed data) | **Verified** (regression test); reader unchanged pending approval |
| The holes hid dark look-alikes: classical x1 marks 4.6% of GulfOilSAR validation look-alike pixels on hole-filled input (B) but 31.4% on noise-retained input (A) | **Verified** on development data; the earlier low x1 look-alike rate was an artefact |
| Filling holes the SNAP way (C) raises look-alike false alarms for every detector (v2 51.6%, classical x1 44.7%) | **Verified** on development data |
| Low-wind scenes sit at the instrument noise floor: MC20 VV 6% noise floor and 22% SNR < 0 dB (NESZ about -29.7 dB, VV median -26 dB) | **Verified**: a physical limit no preprocessing removes |
| Noise LUT interpolation (per block, by time, extrapolation) differs from SNAP | **Ruled out**: 0.000 dB difference on 14 real windows, incidence 29-47 deg |
| Calibration (DN^2 / A^2, bilinear LUT), noise not already applied (`thermalNoiseCorrectionPerformed` false), dB conversion | **Verified correct** |
| NGA-Spill tiles are heavily speckle-smoothed (ENL about 350 versus 6-12 for real GRDH); classical x1 thresholds were chosen there | **Suspected** contributor to x1 real-scene behaviour; not tested |
| Training (Garcia) is far brighter than the real scenes (VV median -18.8 versus -26.3 dB MC20; 0.08% versus 1.4% below -40 dB at 20 m) | **Verified** domain shift; its effect on v2 is suspected, not isolated |

## 1. Adapter audit (`scripts/fetch_sentinel1_grd_window.py`)

Reference: SNAP `Sentinel1RemoveThermalNoiseOp`, `S1NoiseLutBuilder.buildGRD` and
`NoiseSubtraction` (senbox-org/microwave-toolbox @`8dc6a77`, read as source, not run) and
SentiWiki S1 processing ("noise vector must be scaled by the corresponding calibration LUT";
"bilinear interpolation"). The SNAP help page did not answer (timeouts on two days).

| Step | Adapter | Reference | Verdict |
|---|---|---|---|
| Calibration LUT | bilinear in pixel then line | bilinear | same |
| Noise range LUT | interpolated across the whole window, clamped | per azimuth block, vectors selected by time, linear with end extrapolation | different method, **0.000 dB** difference on all 14 windows |
| Noise azimuth LUT | per block; 1 outside blocks | per block; noise 0 outside blocks | no pixel outside a block in any window |
| Power | DN^2 - N (DN^2 units), then / A^2 | same | same |
| Already corrected? | not checked | `thermalNoiseCorrectionPerformed` | false in both products (IPF 3.61, 3.80): no double correction |
| Non-positive corrected power | **NaN** | clipped to a floor (default 1e-5 DN^2; 0 under ESA MPC-0392 Eq-2), never no-data | **differs** |
| dB | 10 log10 of positive values | same | same |
| Georeferencing | GCP warp to UTM 10 m, bilinear on linear sigma0 | SNAP uses terrain correction | not compared (no SAFE product locally) |
| Footprint | DN == 0 -> NaN | DN == 0 no-data | same; border noise is removed in processing from IPF 2.90 |
| Validity per polarization | one NaN rule per band; reader intersects bands | per band | **differs** downstream |

Planetary Computer's `schema-product-*` assets point to the RFI annotation, not the product
annotation; the product annotation was read from the same container path.

## 2. Reference-compatible processing (`atlas-s1-grd/2`)

`science/src/atlas_science/s1_radiometry.py` computes, from the same DN window and LUTs:
A with-noise, B the original rule (reproduces the existing rasters to 0.000 dB on 14 windows),
and C SNAP-compatible noise removal with SNAP's default clip floor, written in linear units
because clipped pixels are below the dB reader's -100 dB limit. Every pixel also carries a
status: outside footprint, missing (enclosed DN 0), reliable (SNR >= 0 dB), SNR < 0 dB,
noise floor (corrected power <= 0), noise unknown. Status is kept even where C gives a finite value.

SNAP itself was not run: it needs the full SAFE product (about 1.7 GB per scene, not cached) and
a large install; disk had 9.3 GB free. The comparison is against SNAP's source logic.

Radar-geometry status fractions:

| | VV reliable / SNR<0 / floor | VH reliable / SNR<0 / floor | NESZ VV |
|---|---|---|---|
| MC20 2023-09-24 (41-44 deg, 3.4 m/s) | 72.2% / 21.8% / 6.0% | 4.4% / 42.6% / 53.0% | -29.7 dB |
| Florida 2024-08-16 (44-47 deg, 4.6 m/s) | 83.9% / 5.5% / 0.5% (10.1% outside footprint) | 5.4% / 41.4% / 43.0% | -26.9 dB |
| 12 GulfOilSAR validation windows | VV floor 0.1-27% | VH floor 24-64% | |

## 3. Validity masks

`validity_diagnostics` reports footprint, VV and VH valid, noise-floor, SNR < 0 dB, internal and
border invalid, and reliable common support. VV-only detectors are run with VV validity only.
TideTrace needs VH: on noise-removed data VH is mostly at the noise floor, so its VH channel is
largely noise; on with-noise data VH holds the noise floor itself. Neither is a reliable VH
measurement over dark water.

## 4. Dataset compatibility (`compatibility.json`)

| | Pixel | Noise | VV p1 / p5 / p50 dB | < -40 dB | Internal holes | ENL |
|---|---|---|---|---|---|---|
| Garcia train | about 20 m | SNAP NR, clip floor, TC | -30.6 / -26.0 / -18.8 | 0.08% | 0 | 4.8 |
| NGA held-out | 10 m | not stated | -28.5 / -24.8 / -18.9 | 0 | 0 | 348 (smoothed) |
| MC20 A / B / C | 10 m | kept / NaN / clip | -31.2 / -29.3 / -24.8; -37.4 / -33.4 / -26.2; -52.9 / -37.4 / -26.5 | 0 / 0.4% / 3.3% | 0 / 4.5% / 0 | 11 / 7 / 6 |
| Florida A / B / C | 10 m | kept / NaN / clip | -24.8 / -23.3 / -19.8; -27.8 / -25.4 / -20.8; -28.5 / -25.6 / -20.8 | 0 / 0 / 0.02% | 0 / 0.4% / 0 | 12 / 8 / 8 |

Incidence angle of the Garcia tiles is not recorded in the dataset. Only VV is available there.

ESSD 17, 6807 (2025) / PANGAEA 980773 (Yang and Singha, CC BY 4.0, Eastern Mediterranean 2019):
VV only, SNAP 8 border and thermal noise removal, distributed as 8-bit JPEG patches with a
sigmoid display stretch, oil as Pascal VOC boxes, look-alikes as image-level negatives
(1365 oil patches with 3225 objects; 2290 or 2990 no-oil patches, the paper is inconsistent).
Product ids are listed, so calibrated windows could be cut for a box- and scene-level oil and
look-alike test; it cannot give pixel-level masks. Archive size not stated; not downloaded.

## 5. Existing detectors on the variants (no retraining)

GulfOilSAR validation (development data, previously inspected), look-alike pixels marked oil:

| | A with-noise | B original | C SNAP clip |
|---|---|---|---|
| Classical | 2.2% | 2.6% | 17.7% |
| Classical x1 | **31.4%** | 4.6% | 44.7% |
| TideTrace | 9.7% | not run | 39.2% |
| v2 EfficientNet-B0 U-Net | 17.0% | 32.1% | 51.6% |

Real scenes (exploratory, no labels, nothing accepted):

| | MC20 A / B / C km² (share on SNR<0 or floor) | Florida A / B / C km² |
|---|---|---|
| Classical | 0 / 0 / 13.2 (90%) | 0 / 0 / 0 |
| Classical x1 | 20.9 (85%) / 16.2 / 46.0 (80%) | 0 / 0 / 0.6 |
| TideTrace | 110 (47%) / - / 143 | 23.8 / - / 90.0 |
| v2 | 14.0 (83%) / 29.3 / 61.8 (72%) | 0 / 0 / 0.3 |

Mask agreement between variants is low (MC20 IoU 0.20-0.45). On B, every flagged pixel is
within 500 m of a hole. The reported Florida streak is found under no variant.

## Conclusions

1. The holes are a preprocessing defect (NaN for noise-floor power), but removing them does not
   help: SNAP-style clipping turns the noise floor into strong dark evidence.
2. The defensible input for the current detectors is noise-retained VV with VV-only validity
   (A), plus the status flags to discount candidates on noise-limited pixels. Under A, classical
   x1's look-alike false-alarm rate is 31%, so its earlier advantage was not real.
3. The real scenes are largely noise-floor limited in the dark areas where slicks would be.
   Detection there needs wind- and NESZ-aware decisions, not a different preprocessing.

## Limitations

- SNAP not executed; terrain-corrected geometry not compared.
- Seam behaviour untested: no window crossed a sub-swath seam with a measurable difference.
- GulfOilSAR labels are partial; real scenes have no labels.
- Held-out sets are now previously inspected; nothing here is fresh validation.
