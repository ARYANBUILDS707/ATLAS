"""Backtracking artifacts (V3 p14). Built completely in memory, so nothing partial is published."""

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from importlib.metadata import version
from pathlib import Path

import numpy as np
import xarray as xr
from shapely.geometry import mapping

from atlas_science.backtrack import BacktrackResult
from atlas_science.config import canonical_json
from atlas_science.density import Quality

SEMANTICS = (
    "Model-conditional origin plausibility. Not a probability of the source location, not a "
    "confidence region, and not an estimate of slick age."
)
_PACKAGES = ("atlas-science", "numpy", "scipy", "shapely", "pyproj", "xarray")
_EPOCH = {"units": "seconds since 1970-01-01 00:00:00", "calendar": "proleptic_gregorian"}


def dependency_versions() -> dict[str, str]:
    return {name: version(name) for name in _PACKAGES}


def _json(value: object) -> bytes:
    return (json.dumps(value, indent=1, sort_keys=True, allow_nan=False) + "\n").encode()


def _netcdf(data: xr.Dataset) -> bytes:
    return bytes(data.to_netcdf(engine="scipy", format="NETCDF3_64BIT"))


def _seconds(result: BacktrackResult) -> np.ndarray:
    return np.array([t.timestamp() for t in result.transport.times])


def _origin_slices(result: BacktrackResult) -> bytes:
    density, grid = result.density, result.density.grid
    x, y = np.meshgrid(grid.x_centres, grid.y_centres)
    lon, lat = grid.transformer().transform(x, y, direction="INVERSE")
    per_time = {
        "surviving_fraction": density.surviving_fraction,
        "grid_fraction": density.grid_fraction,
        "overflow_fraction": density.overflow_fraction,
        "quality": density.quality.astype("i1"),
    }
    return _netcdf(xr.Dataset(
        {
            "density": (("time", "y", "x"), density.density.astype("f4"),
                        {"long_name": "normalized particle mass per cell"}),
            "lon": (("y", "x"), lon, {"units": "degrees_east"}),
            "lat": (("y", "x"), lat, {"units": "degrees_north"}),
            **{name: ("time", values) for name, values in per_time.items()},
        },
        coords={"time": ("time", _seconds(result), _EPOCH),
                "y": ("y", grid.y_centres, {"units": "m"}),
                "x": ("x", grid.x_centres, {"units": "m"})},
        attrs={
            "crs": grid.crs_proj4,
            "cell_size_m": grid.cell_m,
            "smoothing_sigma_m": float(result.config.density.smoothing_m),
            "normalization": "each valid slice sums to 1; grid_fraction is the mass it stands for",
            "quality_values": " ".join(f"{q.value}={q.name.lower()}" for q in Quality),
            "semantics": SEMANTICS,
            "seed": str(result.seed),
            "config_sha256": result.config.sha256(),
        },
    ))


def _particles(result: BacktrackResult) -> bytes:
    run = result.transport
    return _netcdf(xr.Dataset(
        {
            "lon": (("time", "particle"), run.lon),
            "lat": (("time", "particle"), run.lat),
            "alive": (("time", "particle"), run.alive.astype("i1")),
            "member": ("particle", run.member.astype("i4")),
            "weight": ("particle", run.weight),
            "loss_reason": ("particle", run.reason.astype("i1")),
            "lost_at": ("particle", run.lost_at_s, {"units": _EPOCH["units"]}),
            "last_valid_lon": ("particle", run.last_lon),
            "last_valid_lat": ("particle", run.last_lat),
        },
        coords={"time": ("time", _seconds(result), _EPOCH),
                "particle": np.arange(run.weight.size, dtype="i4")},
        attrs={"seed": str(result.seed), "config_sha256": result.config.sha256()},
    ))


def _contours(result: BacktrackResult) -> bytes:
    features = [
        {
            "type": "Feature",
            "geometry": mapping(region.geometry),
            "properties": {
                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "level": region.level,
                "enclosed_mass": region.enclosed_mass,
                "area_m2": region.area_m2,
                "surviving_fraction": float(result.density.surviving_fraction[i]),
                "quality": Quality(result.density.quality[i]).name.lower(),
            },
        }
        for i, (time, regions) in enumerate(
            zip(result.transport.times, result.regions, strict=True))
        for region in regions
    ]
    return _json({"type": "FeatureCollection", "semantics": SEMANTICS, "features": features})


def _summary(result: BacktrackResult, provenance: Mapping[str, object]) -> bytes:
    run, density, grid = result.transport, result.density, result.density.grid
    return _json({
        "semantics": SEMANTICS,
        "observation_time": result.observation_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lookback_hours": result.config.transport.horizon_hours,
        "step_s": abs(run.dt_s),
        "slices": len(run.times),
        "slices_by_quality": {
            q.name.lower(): int((density.quality == q).sum()) for q in Quality
        },
        "surviving_fraction": density.surviving_fraction.tolist(),
        "max_overflow_fraction": float(density.overflow_fraction.max()),
        "lost_weight_by_member": {
            reason.name: weights.tolist() for reason, weights in run.lost_weight.items()
        },
        "members": {
            "windage": run.members.windage.tolist(),
            "current_bias_u_ms": run.members.bias_u.tolist(),
            "current_bias_v_ms": run.members.bias_v.tolist(),
            "diffusivity_m2_s": run.members.diffusivity_m2_s.tolist(),
        },
        "particles": int(run.weight.size),
        "seed": result.seed,
        "grid": {"crs": grid.crs_proj4, "cell_m": grid.cell_m, "x0": grid.x0, "y0": grid.y0,
                 "nx": grid.nx, "ny": grid.ny},
        "config": json.loads(result.config.canonical_json()),
        "config_sha256": result.config.sha256(),
        "preflight": result.preflight.model_dump(mode="json"),
        "dependency_versions": dependency_versions(),
        "provenance": json.loads(canonical_json(dict(provenance))),
    })


def build_artifacts(
    result: BacktrackResult, provenance: Mapping[str, object]
) -> dict[str, bytes]:
    """File name to content. `provenance` records input identifiers and hashes."""
    files = {
        "origin_slices.nc": _origin_slices(result),
        "particles.nc": _particles(result),
        "contours.geojson": _contours(result),
        "summary.json": _summary(result, provenance),
    }
    files["manifest.json"] = _json({
        "files": [
            {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            for name, data in sorted(files.items())
        ]
    })
    return files


def write_directory(files: Mapping[str, bytes], target: Path) -> None:
    """Create `target` with all files at once, or not at all."""
    target = Path(target)
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(dir=target.parent, prefix=".partial-"))
    try:
        for name, data in files.items():
            (temporary / name).write_bytes(data)
        os.rename(temporary, target)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
