"""Per-vessel AIS behaviour context for an investigation, `atlas-vessel-context/1` (D127).

Contextual evidence only: it explains why a vessel was considered and how its recorded track
relates to the reconstructed origin areas. It is not evidence of a discharge, it does not change
the V3 ranking or decision, and it never invents positions, metadata or vessels.

Inputs come from a finished run: the recorded AIS report times and positions of the vessel
(`tracks.geojson`, kind "observed"), its time samples (`ais_evidence.json`: position, observed or
interpolated status, origin fit) and the 50% origin mass regions per time (`contours.geojson`).
Speed and course are DERIVED from consecutive recorded positions; reported SOG/COG and vessel type
are not part of the run artifacts and are reported as not available here.
"""

import math
from datetime import datetime

import shapely
import shapely.ops
from shapely.geometry import shape

METHOD_ID = "atlas-vessel-context/1"
GAP_MINUTES = 30.0  # the matching rule's maximum interpolation gap (ais_evidence.json)
SPEED_CHANGE_KN = 3.0
COURSE_CHANGE_DEG = 30.0
STATIONARY_KN = 0.5


def _t(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _haversine_m(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def _bearing(a, b) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    y = math.sin(lon2 - lon1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def _distance_to_region_m(lon: float, lat: float, geometry) -> float:
    """Metres from a point to a lon/lat polygon (0 inside), in a local equirectangular frame."""
    k = math.cos(math.radians(lat))
    to_local = lambda x, y: ((x - lon) * 111_320 * k, (y - lat) * 110_540)  # noqa: E731
    region = shapely.ops.transform(to_local, geometry)
    return float(region.distance(shapely.Point(0, 0)))


def behaviour(report_times: list[str], report_coords: list[list[float]], samples: list[dict],
              regions: dict[str, dict], observation_time: str) -> dict:
    """Context for one vessel. `regions` maps sample time to a 50% region GeoJSON geometry."""
    reports = sorted(zip((_t(t) for t in report_times), report_coords, strict=True))
    legs = []
    for (t0, a), (t1, b) in zip(reports, reports[1:], strict=False):
        dt = (t1 - t0).total_seconds()
        if dt <= 0:
            continue
        d = _haversine_m(a, b)
        legs.append({"minutes": dt / 60, "knots": d / dt * 1.943844, "course": _bearing(a, b),
                     "moved_m": d})
    gaps = [leg["minutes"] for leg in legs]
    speeds = [leg["knots"] for leg in legs]
    moving = [leg for leg in legs if leg["knots"] >= STATIONARY_KN]
    speed_changes = sum(abs(b["knots"] - a["knots"]) >= SPEED_CHANGE_KN
                        for a, b in zip(legs, legs[1:], strict=False))
    course_changes = sum(min(abs(b["course"] - a["course"]), 360 - abs(b["course"] - a["course"]))
                         >= COURSE_CHANGE_DEG for a, b in zip(moving, moving[1:], strict=False))
    statuses = [s.get("status") for s in samples]
    known = [s for s in samples if s.get("lon") is not None and s.get("lat") is not None]
    approach = None
    for s in known:
        geometry = regions.get(s["time"])
        if geometry is None:
            continue
        d = _distance_to_region_m(s["lon"], s["lat"], shape(geometry))
        if approach is None or d < approach["distance_m"]:
            approach = {"time": s["time"], "distance_m": round(d), "status": s.get("status")}
    inside = sum(1 for s in known if (g := regions.get(s["time"])) is not None
                 and _distance_to_region_m(s["lon"], s["lat"], shape(g)) == 0)
    obs = _t(observation_time)
    result = {
        "method_id": METHOD_ID,
        "reports": len(reports),
        "first_report": reports[0][0].isoformat() if reports else None,
        "last_report": reports[-1][0].isoformat() if reports else None,
        "max_report_gap_minutes": round(max(gaps), 1) if gaps else None,
        "gaps_over_30_minutes": sum(g > GAP_MINUTES for g in gaps),
        "interpolated_sample_fraction": (round(statuses.count("INTERPOLATED") / len(statuses), 3)
                                         if statuses else None),
        "unavailable_samples": sum(1 for s in samples if s.get("unavailable")),
        "derived_speed_knots": ({"median": round(sorted(speeds)[len(speeds) // 2], 2),
                                 "max": round(max(speeds), 2)} if speeds else None),
        "stationary_fraction": (round(sum(s < STATIONARY_KN for s in speeds) / len(speeds), 3)
                                if speeds else None),
        "speed_changes_over_3_knots": speed_changes,
        "course_changes_over_30_degrees": course_changes,
        "closest_approach_to_origin_area": approach,
        "hours_before_observation_at_closest_approach": (
            round((obs - _t(approach["time"])).total_seconds() / 3600, 2) if approach else None),
        "samples_inside_origin_area": inside,
        "reported_sog_cog": "not available in run artifacts (speed and course are derived)",
        "vessel_type": "not available in run artifacts",
        "semantics": ("Context from recorded AIS positions: why the vessel was considered and how "
                      "its track meets the possible origin area. Not evidence of a discharge."),
    }
    return result
