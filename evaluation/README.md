# Synthetic truth generator (evaluator-only)

Builds the F01-F07 fixtures of V3 p15. It shares no code with the inference engine. Never mount or
copy this directory into an inference runtime. **Synthetic results are not real-world validation.**

## Commands

```sh
uv sync --locked
uv run python -m atlas_evaluation.verify                     # manifests and frozen registry
uv run python -m atlas_evaluation.generate --check           # regenerate in memory and compare
uv run python -m atlas_evaluation.generate --split dev       # rewrite development cases
uv run pytest
```

Held-out cases are frozen. `--split heldout` refuses to overwrite them without `--refreeze`, which
needs a reason recorded in `docs/DECISIONS.md`.

## Outputs

| Path | Content |
|---|---|
| `../data/fixtures/<split>/<id>/` | `case.json`, `slick.geojson`, `forcing.nc`, `ais.csv`, `manifest.json` |
| `truth/<split>/<id>/truth.json` | family, seed, source, release, trajectories, expected behaviour, input hashes |
| `seeds.toml`, `frozen.json` | pre-registered seeds; manifest and truth hashes |

`<id>` is opaque. The manifest holds no seed, family or release information.

## Equations and units

Positions are WGS84 degrees, velocities m/s toward east and north, times UTC.

```
dlat/dt = v / M(lat)        dlon/dt = u / (N(lat) cos lat)
(u, v)  = current + windage * wind + bias + (u', v')
u'[n+1] = a u'[n] + s sqrt(1 - a^2) xi,     a = exp(-dt / T)
```

M and N are the meridional and prime-vertical radii of curvature. Integration is classical RK4,
dt = 60 s, all particles at once.

- **Current:** uniform flow + three Gaussian stream-function eddies (divergence-free) + a rotating
  12.42 h oscillation.
- **Wind:** slowly veering flow with a linear spatial gradient; a low-wind patch in the look-alike.
- **Releases:** instantaneous (disk, 200 m), moving (30 min along the vessel track) or a fixed
  2 h seep. 3000 particles.
- **Slick:** particle density on a 100 m grid, 200 m Gaussian smoothing, mass-fraction threshold,
  union of cells, then perturbation.
- **forcing.nc:** 0.1 degree, hourly, NetCDF3. `water_mask` is all water; `valid_mask` is 0 where
  values are missing (NaN).

## Assumptions (generator choices, not V3 values)

| Quantity | Value |
|---|---|
| Uniform current / eddy peak / oscillation | 0.1-0.3 / 0.05-0.2 / 0.02-0.1 m/s |
| Wind speed, veer | 3-8 m/s, up to 4 degrees per hour, ±15% per 100 km per axis |
| Release age before observation | 3-9 h |
| True windage | 0.015-0.035 |
| Current bias (truth only) | σ 0.05 m/s per axis, clipped at 0.15 |
| Eddy error in forcing.nc | σ 3.5 km per axis, strength ×0.85-1.15 |
| Wind error in forcing.nc | σ 0.5 m/s per axis |
| Velocity fluctuation | s = 0.06 m/s, T = 1800 s |
| Slick perturbation | mass fraction 0.92-0.97, edge -50 to +100 m, offset σ 140 m per axis |
| AIS | reports every 2-6 min, 15 m noise, 5% dropout, 3% without SOG/COG, random 35-90 min gaps |

F01 uses a constant or zero current, no wind, bias, fluctuation, mismatch or slick perturbation.

## Vessels

Every vessel uses the same track and reporting code. Besides random traffic, each case has a vessel
crossing 200-1200 m from the release point at another time and one near the slick at observation
time. Variable-forcing cases also have one passing 5.5-12 km from the release point at about the
release time.

## Limitations

Open water without coastline; gently curving tracks; sparse traffic; mismatch of moderate size;
byte-identical regeneration only on the same platform and locked versions.
