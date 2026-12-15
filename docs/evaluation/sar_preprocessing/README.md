# SAR preprocessing audit results (D125)

**Status:** no default changed, nothing retrained. Detection validation PARTIAL; attribution
validation FAILED; MVP acceptance NOT MET. Discussion: `research/SAR_PREPROCESSING_AUDIT.md`.

Variants of the same radar window (`science/src/atlas_science/s1_radiometry.py`,
`atlas-s1-grd/2`): **A** with noise; **B** the original noise removal (NaN where corrected power
<= 0); **C** SNAP-compatible noise removal with SNAP's default clip floor (linear units). Status
per pixel: outside footprint, missing, reliable, SNR < 0 dB, noise floor, noise unknown.

## Files

| File | Content |
|---|---|
| `compatibility.json` | Training versus deployment VV statistics (percentiles, holes, ENL) |
| `detectors_mc20.json`, `detectors_fl20240816.json` | Detectors on A/B/C: area, noise-limited area, edge burden, validity diagnostics, variant agreement |
| `gulf_val/*.json`, `gulf_val_summary.json` | 12 GulfOilSAR validation windows (development data): look-alike pixels marked oil per detector and variant |
| `real_mc20/`, `real_fl20240816/` | Imagery and status figures, detector masks figure, candidate GeoJSON per detector and variant (each candidate with its noise-floor and SNR < 0 dB fractions) |

Radar-geometry comparisons (status fractions, noise-grid and sigma0 differences by incidence angle
and distance to the footprint, reproduction of the existing rasters) are in
`data/processed/sar_preprocessing/*/comparison.json` with the processed rasters (not in Git).
The figures are 4x downsampled: single-pixel holes of B are not visible at that scale.

## Key numbers

- B reproduces the existing rasters exactly; noise-LUT interpolation differs from SNAP by 0.000 dB
  on 14 windows.
- MC20 VV: 6.0% noise floor, 21.8% SNR < 0 dB; VH 53% noise floor. Florida VV 0.5% / 5.5%; VH 43%.
- Look-alike pixels marked oil (GulfOilSAR validation), A / B / C: classical x1 31.4% / 4.6% /
  44.7%; v2 17.0% / 32.1% / 51.6%.

## Tests

`science/tests/test_s1_radiometry.py`: 7 tests on hand-computed inputs (calibration, three
methods, status codes, enclosed missing data, SNAP block noise grid, validity diagnostics, the
VV/VH validity intersection of the original reader). Science suite 443 passed.

## Licences

Contains modified Copernicus Sentinel data 2022, 2023 and 2024. GulfOilSAR labels CC BY 4.0.
