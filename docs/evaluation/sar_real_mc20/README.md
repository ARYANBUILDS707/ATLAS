# Real Sentinel-1 scene through both detectors (M4.2, Task F)

**REAL data, no labels: this shows that inference runs and where it puts candidates, not accuracy.**

- Scene: `S1A_IW_GRDH_1SDV_20230924T000215_20230924T000240_050462_0613BB`, 2023-09-24 00:02:27 UTC,
  Gulf of Mexico, MC20 site (28.94 N, 88.97 W). Window 2048 × 2048 radar pixels, reprojected to
  UTM 16N at 10 m (2371 × 2353; 76% valid, the rest is the rotated footprint border).
- Processing (`scripts/fetch_sentinel1_grd_window.py`): original GRD COGs from Microsoft Planetary
  Computer, sigma0 calibration from the product LUTs, thermal noise kept (D105), GCP warp, dB.
- Licence: contains modified Copernicus Sentinel data 2023 (Copernicus legal notice: reproduction,
  distribution and modification permitted with this notice, no warranty). Model: TideTrace U-Net++,
  MIT.
- Files: `original_vv.png`, `original_vh.png` (every third pixel), `predicted_mask.png`,
  `overlay.png`, `candidates.geojson`, `characterization.json` (existing slick metrics per
  candidate), `run.json` (detector records, runtime, memory, provenance).

| | Pretrained model | Classical |
|---|---|---|
| Candidates | 20 | 0 |
| Oil-class pixels | 1,156,226 of 4,249,701 valid (27%) | - |
| Runtime | 35-60 s over three runs (36 tiles, CPU) | 1.1-1.5 s |
| Peak process memory | 1.37-1.42 GB | - |

What the figures show:

- The scene is very dark (VV median −24.8 dB, VH −29.7 dB; low wind), below the model's training
  mean (−20.9 dB).
- The model's largest regions follow the footprint edge and the 512 px tile grid: no-data is filled
  with the training mean, so real sea in mostly-empty tiles looks dark beside it. The top three
  candidates touch invalid pixels and are flagged. Measured: 52% of valid pixels within 500 m of
  no-data are marked oil, against 7% beyond 5 km (D108). The implementation is kept as evaluated.
- The thin dark linear streaks crossing the scene are detected by neither detector.
- With thermal noise removed instead (comparison only), 64% of VH is no-data and the model returns
  2 candidates.
