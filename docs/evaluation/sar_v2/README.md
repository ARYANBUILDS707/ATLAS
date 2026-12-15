# SAR detection v2 evaluation (D124)

**Status: EXPERIMENTAL, not integrated.** The selected ATLAS-trained model (U-Net with an
EfficientNet-B0 encoder, VV only) failed the pre-registered integration gate. Classical stays the
default. Detection validation PARTIAL; attribution validation FAILED; MVP acceptance NOT MET.
Method and discussion: `research/SAR_DETECTION_V2.md`.

## Files

| File | Content |
|---|---|
| `splits.json` | Frozen Garcia (acquisition-grouped) and GulfOilSAR (product-grouped) splits |
| `selection_rule.json` | Score and integration gate, registered before the final training runs |
| `train_*.json` | Training record per variant: checkpoint SHA-256, normalization, history, threshold sweep |
| `garcia_val.json`, `gulf_val.json`, `gulf_val_vv.json` | Validation, all detectors (selection inputs) |
| `selection.json` | Frozen selection, gate result, and the support correction |
| `garcia_test.json`, `gulf_test.json`, `gulf_test_vv.json`, `nga_heldout.json` | Held-out, scored once |
| `*_SUPERSEDED_unequal_support.json` | Earlier GulfOilSAR scoring that credited dual-pol detectors for pixels without VH |
| `real_mc20/`, `real_fl20240816/` | Unlabelled real scenes: candidates GeoJSON, v2 mask, overlay, diagnostics |

Metrics are pixel micro-totals of each detector's candidate mask (shared ATLAS candidate steps,
0.25 km² minimum) over valid labelled pixels. Intervals are bootstrap 95% over acquisitions or
products and over tiles. `--support=common` scores pixels where every band is valid;
`--support=vv` scores VV-valid pixels for VV-only detectors.

## Held-out summary

| | Garcia test IoU (22 tiles, 4 acq.) | GulfOilSAR test look-alike FP (247 polygons) | NGA held-out IoU (not fresh) |
|---|---|---|---|
| Classical | 0.404 | 7.0% | 0.330 |
| Classical x1 | 0.679 | 29.8% | 0.553 |
| TideTrace | not eligible | 17.7% | 0.225 |
| v2 EfficientNet-B0 U-Net | 0.695 | 40.6% | 0.515 |

Runtime (median per sample, CPU): classical 0.1 s, classical x1 0.24 s, v2 2.3 s per Garcia tile;
TideTrace 8.3 s per GulfOilSAR window. Peak resident memory: about 1 GB in training, 1.5 GB for a
real-scene run with all four detectors.

## Not measured

Scene-level clean-water false-alarm rate (no labelled clean scenes). Real-scene accuracy (no labels).

## Licences

Garcia-INPE dataset and pipelines (CC BY 4.0, INPE); GulfOilSAR (CC BY 4.0); NGA-Spill (CC BY 4.0,
Lateef et al.); encoder weights `timm/efficientnet_b0.ra_in1k` (Apache-2.0). Figures and windows
contain modified Copernicus Sentinel data 2022, 2023 and 2024.
