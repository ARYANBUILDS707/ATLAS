# Real Sentinel-1 test fixture

`s1_mc20_20230924_vv_vh_384.tif` is **REAL** data: a 384 × 384 crop (10 m, UTM 16N) of
Sentinel-1A IW GRDH `S1A_IW_GRDH_1SDV_20230924T000215_20230924T000240_050462_0613BB`, acquired
2023-09-24 00:02 UTC over the Gulf of Mexico MC20 site. Band 1 VV, band 2 VH, sigma0 in dB, thermal
noise kept, no speckle filter. Provenance, processing and SHA-256 are in the `.json` beside it.

Licence: contains modified Copernicus Sentinel data 2023. Checked against the European Commission's
"Legal notice on the use of Copernicus Sentinel Data and Service Information" (Regulation (EU)
No 1159/2013): reproduction, distribution, communication to the public and modification are
permitted, without warranty, provided copies carry the notice above. Microsoft Planetary Computer
only hosted the product; ESA is the licensor.

No labels exist for this scene. Tests use it to show that loading, preprocessing, inference and
georeferencing work on real input, never to measure accuracy.

Regenerate (from `science/`):

```sh
uv run python ../scripts/fetch_sentinel1_grd_window.py \
  S1A_IW_GRDH_1SDV_20230924T000215_20230924T000240_050462_0613BB -88.97 28.94 2048 \
  with-noise ../data/raw/s1_mc20_20230924_with-noise
uv run python ../scripts/make_real_sar_fixture.py
```
