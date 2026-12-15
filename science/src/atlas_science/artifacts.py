"""Backtracking artifacts (V3 p14). Built completely in memory, so nothing partial is published."""

import hashlib
import io
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path

import numpy as np
import xarray as xr
from shapely.geometry import mapping

from atlas_science.backtrack import BacktrackResult
from atlas_science.config import canonical_json
from atlas_science.density import Grid, OriginDensity, Quality
from atlas_science.forecast import KIND as FORECAST_KIND
from atlas_science.forecast import SEMANTICS as FORECAST_SEMANTICS
from atlas_science.forecast import ForecastResult
from atlas_science.validation import METHODOLOGY_ID

SEMANTICS = (
    "Model-conditional origin plausibility. Not a probability of the source location, not a "
    "confidence region, and not an estimate of slick age."
)
_PACKAGES = ("atlas-science", "numpy", "scipy", "shapely", "pyproj", "xarray")
_HOUR = timedelta(hours=1)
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


def read_origin_slices(content: bytes) -> tuple[tuple[datetime, ...], OriginDensity]:
    """The time-indexed density saved by `build_artifacts`, in its original time order."""
    with xr.open_dataset(io.BytesIO(content), engine="scipy", decode_times=False) as data:
        data = data.load()
    x, y = np.asarray(data.x.values), np.asarray(data.y.values)
    cell = float(data.attrs["cell_size_m"])
    grid = Grid(str(data.attrs["crs"]), cell, float(x[0]) - cell / 2, float(y[0]) - cell / 2,
                x.size, y.size)
    times = tuple(datetime.fromtimestamp(float(s), UTC) for s in data.time.values)
    density = OriginDensity(
        grid,
        np.asarray(data.density.values, float),
        np.asarray(data.surviving_fraction.values, float),
        np.asarray(data.grid_fraction.values, float),
        np.asarray(data.overflow_fraction.values, float),
        np.asarray(data.quality.values, np.int8),
    )
    return times, density


def build_ais_artifacts(
    vessels, records, config, provenance: Mapping[str, object]
) -> dict[str, bytes]:
    """ais_evidence.json and tracks.geojson (V3 p14). Paths are drawn only where interpolation
    is supported: never across a long gap or an implausible jump."""
    ordered = sorted(records, key=lambda r: (r.vessel_id, r.observed_at))
    by_vessel: dict[str, list] = {}
    for record in ordered:
        by_vessel.setdefault(record.vessel_id, []).append(record)
    features = []
    for item in vessels:
        points = by_vessel[item.vessel_id]
        blocked = [
            (a.start, a.end) for a in item.anomalies
            if a.type in ("REPORTING_GAP", "IMPLAUSIBLE_SPEED")
        ]
        segments = [
            [[p.lon, p.lat], [q.lon, q.lat]]
            for p, q in zip(points, points[1:], strict=False)
            if not any(start <= p.observed_at and q.observed_at <= end for start, end in blocked)
        ]
        common = {"vessel_id": item.vessel_id}
        features.append({
            "type": "Feature",
            "geometry": {"type": "MultiPoint", "coordinates": [[p.lon, p.lat] for p in points]},
            "properties": {**common, "kind": "observed",
                           "times": [p.observed_at.strftime("%Y-%m-%dT%H:%M:%SZ") for p in points],
                           "evidence": [p.point_id for p in points]},
        })
        features.append({
            "type": "Feature",
            "geometry": {"type": "MultiLineString", "coordinates": segments},
            "properties": {**common, "kind": "interpolation_supported"},
        })
    return {
        "ais_evidence.json": _json({
            "semantics": "Compatibility indices, not probabilities. Missing values are null. "
                         "Reporting gaps are missing data, not evidence of intent.",
            "config_sha256": config.sha256(),
            "matching": config.matching.model_dump(mode="json"),
            "provenance": json.loads(canonical_json(dict(provenance))),
            "vessels": [item.model_dump(mode="json") for item in vessels],
        }),
        "tracks.geojson": _json({"type": "FeatureCollection", "features": features}),
    }


def build_ranking_artifact(ranking, outcome, config, provenance: Mapping[str, object]) -> bytes:
    """ranking.json: preliminary evidence and, only if already determined, the decision."""
    return _json({
        "semantics": "Compatibility indices, not probabilities. Preliminary ranking: forward "
                     "consistency has not been tested. An unknown source is always possible.",
        "config_sha256": config.sha256(),
        "scoring": config.scoring.model_dump(mode="json"),
        "gates": config.gates.model_dump(mode="json"),
        "sensitivity": config.sensitivity.model_dump(mode="json"),
        "tolerance_radius_m": config.matching.tolerance_radius_m,
        "provenance": json.loads(canonical_json(dict(provenance))),
        "preliminary": ranking.model_dump(mode="json"),
        "decision": None if outcome is None else outcome.decision.model_dump(mode="json"),
    })


def final_ranking(ranking, result, config) -> dict:
    """R for tested candidates, under every final weight pair and tolerance radius."""
    evidence = {c.vessel_id: c.evidence for c in result.candidates}
    final = result.outcome.final_scores
    baseline = {s.vessel_id: s.preliminary_score for s in ranking.scores}
    radii = {"baseline": ranking.scores} | {
        v.name: v.scores for v in ranking.variants if v.name != "peak_only"
    }
    sensitivity = []
    for name, scores in radii.items():
        eligible = {s.vessel_id: s.preliminary_score for s in scores if not s.exclusions}
        for weight_r0, weight_f in config.sensitivity.final_weight_pairs:
            values = {
                v: weight_r0 * eligible[v] + weight_f * evidence[v].forward_median_iou
                for v in final if v in eligible
            }
            sensitivity.append({
                "tolerance": name, "weight_r0": weight_r0, "weight_f": weight_f,
                "order": sorted(values, key=lambda v: (-values[v], v)), "scores": values,
            })
    return {
        "preliminary_order": [s.vessel_id for s in ranking.scores if not s.exclusions],
        "final_order": sorted(final, key=lambda v: (-final[v], v)),
        "candidates": [
            {"vessel_id": c.vessel_id, "R0": baseline[c.vessel_id], "F": c.median_iou,
             "R": final.get(c.vessel_id)}
            for c in result.candidates
        ],
        "sensitivity": sensitivity,
        "rank_flip": ranking.rank_flip,
        "eligibility_instability": ranking.eligibility_instability,
        "plausible_untested": list(ranking.plausible_untested),
        "decision": result.outcome.decision.model_dump(mode="json"),
        "supported": list(result.outcome.supported),
    }


def build_forward_artifacts(
    ranking, result, config, provenance: Mapping[str, object]
) -> dict[str, bytes]:
    grid = result.grid
    masks = {"observed": (("y", "x"), result.observed.astype("i1"))}
    if result.masks:
        masks["simulated"] = (("hypothesis", "y", "x"), np.stack(result.masks).astype("i1"))
    data = xr.Dataset(
        masks,
        coords={"y": ("y", grid.y_centres, {"units": "m"}),
                "x": ("x", grid.x_centres, {"units": "m"})},
        attrs={"crs": grid.crs_proj4, "cell_size_m": grid.cell_m,
               "observed_rule": "cell centre inside the slick",
               "simulated_rule": "90% highest-density mass region of surviving particles",
               "hypotheses": json.dumps(result.simulated)},
    )
    header = {
        "semantics": "Shared-model consistency, not independent verification. Scores are "
                     "compatibility indices, not probabilities. A supported lead is a lead to "
                     "investigate, not an identified polluter. An unknown source remains possible.",
        "methodology_id": METHODOLOGY_ID,
        "config_sha256": config.sha256(),
        "provenance": json.loads(canonical_json(dict(provenance))),
    }
    return {
        "forward_evidence.json": _json({
            **header,
            "observed_cells": int(result.observed.sum()),
            "cell_size_m": grid.cell_m,
            "candidates": [c.model_dump(mode="json") for c in result.candidates],
        }),
        "forward_masks.nc": _netcdf(data),
        "final_ranking.json": _json({**header, **final_ranking(ranking, result, config)}),
    }


def build_forecast_artifacts(
    result: ForecastResult, provenance: Mapping[str, object]
) -> dict[str, bytes]:
    """`forecast.json` always; hourly contours and density only when the forecast ran."""

    def stamp(time) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ")

    document = {
        "status": "AVAILABLE" if result.available else "UNAVAILABLE",
        "kind": FORECAST_KIND,
        "semantics": FORECAST_SEMANTICS,
        "observation_time": stamp(result.observation_time),
        "hours": result.hours,
        "attempts": [
            {"hours": report.horizon_hours, "passed": report.passed,
             "failures": [f.model_dump(mode="json") for f in report.failures]}
            for report in result.preflights
        ],
        "seed": result.seed,
        "config_sha256": result.config.sha256(),
        "provenance": json.loads(canonical_json(dict(provenance))),
        "slices": [],
    }
    files: dict[str, bytes] = {}
    if result.available:
        density, grid = result.density, result.density.grid
        index = list(result.indices)
        document["slices"] = [
            {"time": stamp(time), "hours_after": (time - result.observation_time) / _HOUR,
             "surviving_fraction": float(density.surviving_fraction[i]),
             "grid_fraction": float(density.grid_fraction[i]),
             "quality": Quality(density.quality[i]).name.lower(),
             "area_m2": {str(r.level): r.area_m2 for r in regions}}
            for time, i, regions in zip(result.times, index, result.regions, strict=True)
        ]
        features = [
            {"type": "Feature", "geometry": mapping(r.geometry),
             "properties": {"time": stamp(time),
                            "hours_after": (time - result.observation_time) / _HOUR,
                            "level": r.level, "enclosed_mass": r.enclosed_mass,
                            "area_m2": r.area_m2}}
            for time, regions in zip(result.times, result.regions, strict=True) for r in regions
        ]
        files["forecast_contours.geojson"] = _json(
            {"type": "FeatureCollection", "semantics": FORECAST_SEMANTICS, "features": features})
        files["forecast_slices.nc"] = _netcdf(xr.Dataset(
            {"density": (("time", "y", "x"), density.density[index].astype("f4")),
             "surviving_fraction": ("time", density.surviving_fraction[index]),
             "quality": ("time", density.quality[index].astype("i1"))},
            coords={"time": ("time", np.array([t.timestamp() for t in result.times]), _EPOCH),
                    "y": ("y", grid.y_centres, {"units": "m"}),
                    "x": ("x", grid.x_centres, {"units": "m"})},
            attrs={"crs": grid.crs_proj4, "cell_size_m": grid.cell_m,
                   "semantics": FORECAST_SEMANTICS, "seed": str(result.seed),
                   "config_sha256": result.config.sha256()},
        ))
    files["forecast.json"] = _json(document)
    return files
