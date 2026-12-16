"""Read-only, bounded views of stored data for research-mode visualizations (D132).

Display only: every response is a subsample of an existing, checksum-verified file. Nothing here
computes a scientific result, changes stored data or enters a score.
"""

import csv
import hashlib
import io
import uuid
from datetime import UTC, datetime

import numpy as np
import xarray as xr
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.models import Asset, AssetKind
from atlas_api.services import detection
from atlas_api.services.results import Published, stamp
from atlas_api.storage import LocalArtifactStore

FIELDS = {"wind": ("u_wind", "v_wind"), "current": ("u_current", "v_current")}
MAX_GRID = 24  # arrows per side, at most
MAX_TRACK_POINTS = 8000
MAX_PARTICLES = 2000


def _asset(session: Session, store: LocalArtifactStore, case_id: uuid.UUID, asset_id: uuid.UUID,
           kind: AssetKind) -> bytes:
    asset = session.get(Asset, asset_id)
    if asset is None or asset.case_id != case_id or asset.kind != kind:
        raise NotFound(f"{kind} asset")
    content = store.read(asset.storage_key)
    if hashlib.sha256(content).hexdigest() != asset.sha256:
        raise Rejected(409, "conflict", "the stored file no longer matches its checksum")
    return content


def _iso(seconds: float) -> str:
    return datetime.fromtimestamp(float(seconds), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def forcing_vectors(session: Session, store: LocalArtifactStore, case_id: uuid.UUID,
                    asset_id: uuid.UUID, field: str, time: str | None, grid: int) -> dict:
    """Wind or current vectors at the stored time nearest `time`, on a strided grid."""
    if field not in FIELDS:
        raise Rejected(422, "validation_error", "must be wind or current", "field")
    content = _asset(session, store, case_id, asset_id, AssetKind.FORCING)
    with xr.open_dataset(io.BytesIO(content), engine="scipy", decode_times=False) as data:
        times = np.asarray(data["time"].values, dtype=float)
        index = len(times) - 1 if time is None else int(np.argmin(np.abs(
            times - datetime.fromisoformat(time.replace("Z", "+00:00")).timestamp())))
        lat, lon = np.asarray(data["lat"].values), np.asarray(data["lon"].values)
        step = max(1, int(np.ceil(max(len(lat), len(lon)) / min(max(grid, 4), MAX_GRID))))
        u_name, v_name = FIELDS[field]
        u = np.asarray(data[u_name].values[index, ::step, ::step], dtype=float)
        v = np.asarray(data[v_name].values[index, ::step, ::step], dtype=float)
        valid = np.asarray(data["valid_mask"].values[index, ::step, ::step]) == 1
        if field == "current":
            valid &= np.asarray(data["water_mask"].values[::step, ::step]) == 1
    usable = valid & np.isfinite(u) & np.isfinite(v)
    rows, cols = np.nonzero(usable)
    speed = np.hypot(u, v)
    vectors = [[round(float(lon[::step][c]), 4), round(float(lat[::step][r]), 4),
                round(float(u[r, c]), 3), round(float(v[r, c]), 3)] for r, c in zip(rows, cols, strict=True)]
    return {
        "field": field, "time": _iso(times[index]), "times": [_iso(t) for t in times],
        "vectors": vectors,  # [lon, lat, u east m/s, v north m/s]
        "max_speed": round(float(speed[usable].max()), 3) if usable.any() else None,
        "grid_step_deg": round(float(abs(lat[1] - lat[0]) * step), 4) if len(lat) > 1 else None,
        "semantics": "Display subsample of the stored, normalized environmental file; every "
                     f"{step}th grid point. Not used in any score.",
    }


def ais_tracks(session: Session, store: LocalArtifactStore, case_id: uuid.UUID,
               asset_id: uuid.UUID, max_points: int) -> dict:
    """Recorded vessel tracks from a stored AIS file, thinned evenly to at most `max_points`."""
    content = _asset(session, store, case_id, asset_id, AssetKind.AIS)
    tracks: dict[str, list[tuple[str, float, float]]] = {}
    reports = 0
    for row in csv.DictReader(io.StringIO(content.decode("utf-8", errors="replace"))):
        try:
            point = (row["timestamp"], float(row["lon"]), float(row["lat"]))
        except (KeyError, TypeError, ValueError):
            continue
        tracks.setdefault(row.get("vessel_id", ""), []).append(point)
        reports += 1
    stride = max(1, int(np.ceil(reports / max(min(max_points, MAX_TRACK_POINTS), 100))))
    features, times = [], []
    for vessel, points in tracks.items():
        points.sort()
        kept = points[::stride] + ([points[-1]] if (len(points) - 1) % stride else [])
        times += [points[0][0], points[-1][0]]
        if len(kept) >= 2:
            features.append({"type": "Feature", "properties": {"vessel_id": vessel},
                             "geometry": {"type": "LineString",
                                          "coordinates": [[round(p[1], 5), round(p[2], 5)] for p in kept]}})
    return {"type": "FeatureCollection", "features": features, "vessels": len(tracks),
            "reports": reports, "time_start": min(times) if times else None,
            "time_end": max(times) if times else None,
            "semantics": "Recorded AIS positions joined per vessel for display; every "
                         f"{stride}th report is drawn. Not interpolated."}


def detections(store: LocalArtifactStore, case_id: uuid.UUID) -> list[dict]:
    """Every stored detection of a case, newest first."""
    folder = store.root / "cases" / str(case_id) / "detections"
    found = []
    if folder.is_dir():
        for entry in folder.iterdir():
            result = entry / "result.json"
            if result.is_file():
                stored = detection.stored(store, case_id, entry.name)
                if stored is not None:
                    found.append((result.stat().st_mtime, stored.model_dump(mode="json")))
    return [document | {"stored_at": _iso(when)} for when, document in sorted(found, key=lambda x: x[0], reverse=True)]


def particles(result: Published, time: datetime) -> dict:
    """Particle positions of the backtrack at one stored time, as recorded."""
    with xr.open_dataset(io.BytesIO(result.read("particles.nc")), engine="scipy") as data:
        times = [stamp(t.astype("datetime64[s]").astype(datetime).replace(tzinfo=UTC))
                 for t in data["time"].values]
        wanted = stamp(time)
        if wanted not in times:
            raise NotFound("time slice")
        index = times.index(wanted)
        lon = np.asarray(data["lon"].values[index], dtype=float)
        lat = np.asarray(data["lat"].values[index], dtype=float)
        alive = np.asarray(data["alive"].values[index]) == 1
        member = np.asarray(data["member"].values)
    keep = np.nonzero(alive & np.isfinite(lon) & np.isfinite(lat))[0][:MAX_PARTICLES]
    return {"time": wanted, "total": int(alive.size), "alive": int(alive.sum()),
            "points": [[round(float(lon[i]), 5), round(float(lat[i]), 5), int(member[i])] for i in keep],
            "semantics": "Recorded particle positions of the backward ensemble at this time."}
