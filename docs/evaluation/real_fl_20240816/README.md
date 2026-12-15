# Real case: Sentinel-1 off Florida, 2024-08-16 23:28 UTC (D119)

**Data mode: REAL. No slick accepted. No investigation run.** NOAA reports this as possible oil,
"unconfirmed as oil". Nothing here identifies a polluter.

## Selection

Criteria, fixed before any ATLAS step ran on any candidate:
1. Independent documentation: a NOAA NESDIS Marine Pollution Surveillance Report (MPSR) with an exact image time.
2. Sentinel-1 IW mode with VV and VH (about 10 m pixels, as the model needs).
3. High confidence and a slick of at least 5 nm.
4. More than 20 km offshore, so coarse current grids are not dominated by land.
5. Inside the US EEZ in 2024 (MarineCadastre AIS, ERA5, CMEMS hourly).

| MPSR image | Region | Outcome |
|---|---|---|
| 20240816_2328 S1A IW | Florida Atlantic coast, 27.759 N 80.020 W, 5.93 nm, high | **Selected**: about 33 km offshore |
| 20240925_2258 S1A IW | Mid-Atlantic, 37.048 N 74.069 W, 7.0 nm, medium-high | Reserve: about 110 km offshore, AIS coverage doubtful |
| 20240614_2306 S1A IW | Chesapeake mouth, 14.2 nm, high | Excluded: about 8 km from land |
| 20240524_2328 | Straits of Florida, 16.5 nm, high | Excluded: no Sentinel-1 GRD item found on Planetary Computer for that time |
| 20240921_2328 S1A EW | Straits of Florida | Excluded: EW mode (20 x 40 m) is outside the model's pixel range |
| 20240910_2234 | Wreck 1487 | Excluded: wreck source, 1.2 nm |

MPSR source: `https://ospo.noaa.gov/data/ocean/marinepollution/2024/20240816_2328_SENTINEL1A_OIL.txt`.

## Inputs (all REAL)

| Input | Product | Notes |
|---|---|---|
| SAR | `S1A_IW_GRDH_1SDV_20240816T232846_20240816T232911_055245_06BC08` | Window of 3755 x 3731 px at 10 m, sigma0 dB with thermal noise kept; 34% of the pixels are no-data (rotation) |
| AIS | NOAA MarineCadastre 2024-08-16 and 2024-08-17 | 2024-08-16 09:00 to 08-17 01:00 UTC, box lon -81.6 to -78.6, lat 26.2 to 29.3; 133,283 rows, 608 vessels, uploaded as 1 part |
| Wind | ERA5 u10/v10 | CC-BY 4.0 |
| Currents | CMEMS `cmems_mod_glo_phy_anfc_0.083deg_PT1H-m` | Gulf Stream: max 1.93 m/s |

Raw files live under `data/raw/*_fl_20240816/` (ignored); hashes are in their manifests.

## Results

- **Case** `7e2b038d-71bc-460e-8237-ffb7aa25c170`, with SAR, AIS and forcing assets attached (`case.json`).
- **Classical detector** (default): 0 candidates.
- **Pretrained model:** 5 candidates. All lie on the scene's no-data border (the edge artefact documented in D108); 0% of the flagged pixels are more than 5 km from no-data. None is defensible.
- **Reported streak:** a thin dark line trailing about 3 km northwest from a bright target near the MPSR position. It is about 200-300 m wide with at most 2-3.5 dB of local contrast, below both detectors' fixed thresholds. A dark trail behind a ship can also be its turbulent wake (a look-alike).
- **Preflight diagnostic** (`preflight_diagnostic.json`): run on a 1 km square at the MPSR position. It is not an observation, and it PASSES.

Figures: `ais_tracks.png`, `forcing_vectors.png`, plus the experimental detector comparison (see `docs/evaluation/sar_experimental/`).

## What remains for the owner

The investigation needs an observation polygon. That can be a reviewed detector candidate, or a manual annotation of the visible streak that you draw and accept yourself. Nothing is accepted automatically.

Licences: "Contains modified Copernicus Sentinel data 2024"; ERA5 CC-BY 4.0; E.U. Copernicus Marine Service Information; MarineCadastre AIS, public domain.
