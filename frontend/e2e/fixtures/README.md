# Synthetic SAR-like raster

`3b6da7f53ef1_synthetic_sigma0_db.tif` is **synthetic**, not SAR data: the slick outline of
development case `3b6da7f53ef1` darkened by 8 dB on noisy sea (UTM 42N, 100 m). It tests the
software path only. Regenerate with `scripts/make_sar_fixture.py` (run from `science/`).

`3b6da7f53ef1_synthetic_forcing_extended.nc`: SYNTHETIC. The development forcing with its last
field repeated to 12 h past the observation, only to exercise forward drift. Not a forecast or a
measurement. Regenerate with `scripts/make_forecast_fixture.py`.
