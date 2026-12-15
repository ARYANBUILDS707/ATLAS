# Real-world matched data: MC20, 2023-09-24

**Status: all inputs real and attached; investigation NOT RUN, waiting for the owner's slick
annotation and acceptance.** Nothing here is scientific validation. Attribution validation remains
FAILED, detection validation PARTIAL, scientific MVP acceptance NOT MET.

MC20 (Taylor Energy site, Mississippi Canyon block 20) is a **non-vessel-source** context: a
long-running release from a damaged platform. It is not a known vessel-caused release. Any lead the
method produces here is an UNVERIFIED CANDIDATE LEAD, not a responsible vessel.

## Case

| Item | Value |
|---|---|
| ATLAS case | `16ea624d-6433-4f24-a44f-1b016af5e8eb`, data mode `real`, local `atlas` database |
| Observation | Sentinel-1A `S1A_IW_GRDH_1SDV_20230924T000215_20230924T000240_050462_0613BB`, 2023-09-24 00:02:27.8 UTC (case time 00:02:27Z) |
| SAR window | 89.093–88.848 °W, 28.831–29.049 °N (UTM 16N, 10 m, 2371 × 2353) |
| Required forcing window | 2023-09-23 12:02:27 to 2023-09-24 00:02:27 UTC |
| Assets | SAR `2eaca049…`; AIS `9fc1e9da…`, `4a13eaf8…`, `7a607bf3…`; forcing `a77eefd4…` |
| Slick | **None. Owner action** (below) |

## Sources

| Data | Kind | Product | Native | Licence | SHA-256 |
|---|---|---|---|---|---|
| SAR | measured | Sentinel-1 IW GRDH (Planetary Computer) | 10 m | Contains modified Copernicus Sentinel data 2023 | window `34e5a39f…` |
| AIS | measured | NOAA MarineCadastre `AIS_2023_09_23.zip`, `AIS_2023_09_24.zip` | as broadcast | public domain | `bf6bdd1e…`, `5b6612af…` |
| Wind | model-derived | ERA5 `reanalysis-era5-single-levels`, u10/v10 (DOI 10.24381/cds.adbb2d47) | 0.25°, hourly | CC-BY 4.0 | `8be3ccaf95170b00a1a693c848529232471c9f36468c0cc4f3c3a34edb0166cf` |
| Currents | model-derived | `GLOBAL_ANALYSISFORECAST_PHY_001_024`, `cmems_mod_glo_phy_anfc_0.083deg_PT1H-m` v202406, uo/vo | 1/12°, hourly means, 0.494 m | Copernicus Marine Service licence | `d5033a6d2783d1cf…` (full value in manifest) |

ERA5 and Copernicus Marine files were downloaded by the owner with their own accounts (2026-12-14);
credentials were not read or recorded. Full provenance, requests and transforms:
[evaluation/real_mc20/forcing_provenance.json](evaluation/real_mc20/forcing_provenance.json).

## Forcing verification

| Check | ERA5 | Currents | Normalized (`atlas_forcing_v2.nc`) |
|---|---|---|---|
| Format | NetCDF4 (cfgrib) | NetCDF4 (copernicusmarine 2.5.2) | NetCDF3 |
| Variables, dims | u10, v10 (valid_time, latitude, longitude) | uo, vo (time, depth, latitude, longitude) | 4 velocities (time, lat, lon), water_mask, valid_mask |
| Times (UTC) | 2023-09-23 00:00 to 09-24 23:00, 48, hourly | 09-23 10:00 to 09-24 02:00, 17, hourly | 09-23 10:00 to 09-24 02:00, 17, hourly |
| Grid | 91.0–87.0 °W, 27.0–30.75 °N, 0.25° (lat descending) | 90.75–87.25 °W, 27.417–30.5 °N, 1/12° | current grid |
| Units | m s**-1 | m s-1 | m/s |
| Range | u −6.87 to 3.54, v −4.95 to 5.64 | uo −0.78 to 0.90, vo −0.92 to 0.62 | max speed: current 0.95, wind 6.33 m/s |
| Missing | none | 290 of 1634 nodes, identical at all 17 times | land 17.7%; missing water 0 |
| Depth | - | 0.494 m (within the 1 m rule) | 0.494 m |

- **Land.** The 290 always-missing current nodes are the ocean model's land mask (Mississippi
  delta and coast, see [forcing_mask.png](evaluation/real_mc20/forcing_mask.png)). Treating them as
  land is consistent; at 1/12° the coast is coarse.
- **Defect found and fixed (D116).** The owner's first normalized file (`atlas_forcing.nc`,
  `dbfc73d5…`) marked 65 coastal water nodes as missing at every time although the currents there
  are finite: the 3-D interpolator spread NaN from land even on exact grid points. With it,
  preflight refused every MC20 geometry with `MISSING_DATA`. The adapter now interpolates currents
  in time only on their own grid, exact at sample times. Re-normalized: `atlas_forcing_v2.nc`,
  `0c35bb0c045f61795f53d4c3878f79a987273b64b2a7cc66e53445faeff50b42`. Values are identical wherever
  both files were valid; all 1,344 water nodes are valid; currents equal the source exactly (times
  coincide). The first file is kept for comparison and was not uploaded.
- **Interpolation.** Wind is bilinear from 0.25° to 1/12° (a regridding of reanalysis, not added
  detail). Currents need no time interpolation here. Nothing is extrapolated or filled; tides and
  Stokes drift are not included; hourly means are used as hourly values (disclosed).
- **Preflight diagnostic** (stand-in geometries, not the investigation): a small slick at MC20
  passes with an 84.4 km buffer inside the grid; a slick covering the whole SAR window is refused
  `SLICK_ON_LAND` because the window's north-west corner reaches a land-flagged forcing cell
  (89.167–89.083 °W, 29.000–29.083 °N). Thresholds were not changed.

Figures (model-derived fields): [wind_vectors.png](evaluation/real_mc20/wind_vectors.png),
[current_vectors.png](evaluation/real_mc20/current_vectors.png),
[forcing_coverage.png](evaluation/real_mc20/forcing_coverage.png),
[forcing_mask.png](evaluation/real_mc20/forcing_mask.png).

## AIS verification

| Part | Accepted | MMSIs | First | Last |
|---|---|---|---|---|
| 1 | 189,993 | 1,278 | 09-23 11:00:00 | 15:56:48 |
| 2 | 189,997 | 1,255 | 15:56:48 | 20:58:25 |
| 3 | 153,192 | 1,248 | 20:58:25 | 09-24 01:00:00 |
| Case total | 533,182 | 1,390 | 11:00:00 | 01:00:00 |

11 exact duplicates are labelled `duplicate`; none rejected or quarantined. Correlation reads every
accepted point of the case in the run's window, so all three parts are used. Download, filtering and
normalization details: [evaluation/real_mc20/ais_manifest.json](evaluation/real_mc20/ais_manifest.json).
Missing reports do not show that no vessel was present.

## Manual annotation workflow (D117)

Dashboard panel **Manual SAR annotation**: the stored raster is shown on the map (8-bit stretch,
2nd-98th percentile, corners placed approximately); VV/VH switch; brightness, contrast and opacity
(display only); optional 3 or 5 px median smoothing (display only); detection pixels and candidates
toggle under Layers. Drawing: click to add points, drag to move, undo, clear, finish. The polygon is
checked against valid raster pixels (inside the footprint, every covered pixel valid in VV and VH).
**Download GeoJSON** exports the WGS84 Feature. **Submit for review** stores it as a slick version
awaiting review, with `source` "MANUAL ANNOTATION by <name> …; not an AI detection" and an
`annotation` block (annotator, notes, time, SAR asset and hash, display settings, coverage result)
kept in the stored original. Submitting never accepts: acceptance is the separate Accept action.

## Owner instructions

1. **Restart the servers** (the API on 8001 has run since 09:36 with older code): stop it in its
   terminal, then `cd backend && uv run uvicorn atlas_api.main:app --app-dir src --host 127.0.0.1
   --port 8001`. Restart `cd frontend && pnpm dev` if it was already running. Open
   <http://localhost:3000>.
2. Select **"REAL Sentinel-1 MC20 (Taylor Energy site, non-vessel source context), 2023-09-24"**.
3. In **Manual SAR annotation**: band **VV**, speckle **3 px median**, raise contrast as needed.
   Press **Fit to case** on the map and zoom in on the dark feature you judge to be the slick.
4. **Start drawing**, click around its outline, drag points to adjust, **Finish polygon**. Keep it
   east of 89.083 °W or south of 29.000 °N in the north-west corner (forcing land cell).
5. Enter your name as **Annotator**, add notes, press **Check raster coverage** (must pass);
   optionally **Download GeoJSON**; then **Submit annotation for review**.
6. In the slick panel, inspect the polygon and its metrics, then **Accept** (or Reject). This is your
   decision; ATLAS does not make it.
7. In the investigation panel choose the environmental dataset (`a77eefd4…`), horizon 12 h, seed 1;
   **Check coverage**. A refusal is a result: keep it and note the reason. If it passes, **Start
   investigation**.
8. Read the decision with its validation warning. A `SUPPORTED_LEADS` result is shown as an
   UNVERIFIED CANDIDATE LEAD and must not be reported as a responsible vessel, least of all here.
   Download the report and evidence package from **Evidence**.

## Tests

| Test | Result |
|---|---|
| Real ERA5 + Copernicus Marine through the adapter; source and normalized hashes; masks; units; times | PASS (inspection above) |
| Coastal-water regression test (`test_providers.py`) | PASS |
| Real AIS excerpt through adapter and intake; real AIS through the API | PASS |
| Forcing upload to the real case through the API | PASS |
| Annotation coverage (science), display/image/coverage endpoints and pending-only review path (backend), drawing workflow (browser, real crop) | PASS |
| Investigation, report, package on the real case | NOT RUN (owner annotation and acceptance pending) |

## Second real case: Florida, 2024-08-16 (final sprint, D119)

Case `7e2b038d-71bc-460e-8237-ffb7aa25c170`. All inputs are REAL and verified against their raw files:
- Sentinel-1 VV/VH.
- MarineCadastre AIS: 133,283 rows, 608 vessels.
- ERA5 + CMEMS.

Selection criteria, the tested scenes and detector results: `docs/evaluation/real_fl_20240816/README.md`. No automatic candidate is defensible.

To investigate it:
1. Annotate the visible streak in step 6 of the dashboard (manual annotation), submit it, and accept it yourself.
2. Check coverage, then start the investigation.

Reproduce from scratch (from `backend/`, with your own Copernicus accounts configured):
```sh
(cd ../science && uv run python ../scripts/fetch_sentinel1_grd_window.py S1A_IW_GRDH_1SDV_20240816T232846_20240816T232911_055245_06BC08 -80.0203 27.7592 3200 with-noise ../data/raw/s1_fl_20240816/with-noise)
(cd ../science && uv run python ../scripts/fetch_marinecadastre_ais.py ../data/raw/ais_fl_20240816 -81.6 26.2 -78.6 29.3 2024-08-16T09:00:00 2024-08-17T01:00:00 2024-08-16 2024-08-17)
(cd ../science && uv run --with cdsapi python ../scripts/fetch_matched_forcing.py era5 ../data/raw/forcing_fl_20240816 fl20240816)
(cd ../science && uv run --with copernicusmarine python ../scripts/fetch_matched_forcing.py cmems ../data/raw/forcing_fl_20240816 fl20240816)
uv run python ../scripts/create_real_fl_case.py http://127.0.0.1:8001/api/v1
```
The AIS and forcing files must first be normalized with `scripts/normalize_provider_data.py`; see `docs/evaluation/real_fl_20240816/README.md`.
