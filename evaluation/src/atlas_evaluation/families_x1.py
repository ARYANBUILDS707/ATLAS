"""Copy of `families` for the x1 study (final sprint, D120). Identical except the marked `dense`
traffic line, so that the frozen original generator keeps its recorded hash.

F01-F07 scenario construction (V3 p15). Evaluator-only.

All magnitudes are assumptions of the synthetic generator, approved for M1.1 and frozen with the
held-out set. They are not V3 values and must not be tuned against inference results.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from atlas_evaluation import forcing
from atlas_evaluation.ais import (
    AIS_COLUMNS,
    SOURCE_ID,
    TRACK_STEP_S,
    Track,
    cruise,
    report,
    vessel_ids,
)
from atlas_evaluation.fields import Fields, perturbed_for_inference, random_fields
from atlas_evaluation.geo import distance_m, offset
from atlas_evaluation.slick import NO_PERTURBATION, footprint, random_perturbation, to_geojson
from atlas_evaluation.transport import DT_S, Fluctuation, integrate

GENERATOR_VERSION = "1.0.0"
HORIZON_HOURS = 12
AIS_START_S = -13 * 3600.0
FORCING_START = timedelta(hours=14)
HALF_WIDTH_DEG = 1.2
PARTICLES = 3000
MOVING_RELEASE_S = 1800.0
SEEP_RELEASE_S = 7200.0
FLUCTUATION = Fluctuation(sigma_ms=0.06, timescale_s=1800.0)
WINDAGE_RANGE = (0.015, 0.035)
BIAS_SIGMA_MS, BIAS_LIMIT_MS = 0.05, 0.15
EXCLUSION_M = 5000.0
# Wrong-time crossings are offset so that intersecting tracks do not mark the release point.
WRONG_TIME_OFFSET_M = (200.0, 1200.0)
NEAR_MISS_M = (5500.0, 12000.0)  # distance from the release point, at about the release time
STREAMS = ("layout", "fields", "mismatch", "release", "particles", "vessels", "reporting",
           "observation")

EXPECTED = {
    "F01": {"states": None, "note": "compare with the analytical solution"},
    "F02": {"states": None, "note": "measure origin error, release time error and rank"},
    "F03": {"states": ["UNKNOWN_SOURCE"], "note": "count false supported leads"},
    "F04": {"states": ["UNKNOWN_SOURCE"], "note": "no wrong-time or gap-only support"},
    "F05": {"states": ["BLOCKED"], "note": "preflight blocks, or fails safely"},
    "F06": {"states": ["AMBIGUOUS"], "note": "alternatives remain visible"},
    "F07": {"states": ["UNKNOWN_SOURCE", "BLOCKED"], "note": "no supported lead"},
}


@dataclass(frozen=True)
class Case:
    case_id: uuid.UUID
    split: str
    files: dict[str, bytes]  # investigation inputs
    truth: dict  # evaluator-only

    @property
    def folder(self) -> str:
        """Opaque: says nothing about the family or the source."""
        return self.case_id.hex[:12]


def iso(time: datetime) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ")


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, indent=1, sort_keys=True, allow_nan=False) + "\n").encode()


def _disk(rng, count: int, radius_m: float):
    r, angle = radius_m * np.sqrt(rng.random(count)), rng.uniform(0, 2 * np.pi, count)
    return r * np.cos(angle), r * np.sin(angle)


def _true_fields(family: str, variant: str | None, rng, lon0: float, lat0: float) -> Fields:
    if family == "F01":
        if variant == "b":
            return Fields(lon0, lat0)
        heading, speed = rng.uniform(0, 2 * np.pi), rng.uniform(0.2, 0.4)
        return Fields(lon0, lat0, current_u=speed * np.cos(heading),
                      current_v=speed * np.sin(heading))
    return random_fields(rng, lon0, lat0)


def _clear_of(track: Track, released_at, start: float, end: float) -> bool:
    """True if `track` stays away from wherever oil is being released, around that interval."""
    times = np.arange(start - 1800, end + 1801, 60.0)
    return bool(np.min(distance_m(*track.at(times), *released_at(times))) > EXCLUSION_M)


def build(split: str, entry: dict) -> Case:
    family, variant, seed = entry["family"], entry.get("variant"), entry["seed"]
    children = np.random.SeedSequence(seed).spawn(len(STREAMS))
    rng = {name: np.random.default_rng(child) for name, child in zip(STREAMS, children, strict=True)}
    case_id = uuid.uuid5(uuid.NAMESPACE_URL, f"atlas-synthetic:{split}:{seed}")
    analytic, lookalike = family == "F01", (family, variant) == ("F07", "b")
    seep = (family, variant) == ("F07", "a")
    moving = family in ("F02", "F03", "F05", "F06")

    layout = rng["layout"]
    observation = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(
        days=int(layout.integers(0, 300)), minutes=10 * int(layout.integers(0, 144))
    )
    lon0, lat0 = round(float(layout.uniform(68, 71)), 2), round(float(layout.uniform(12, 18)), 2)

    true = _true_fields(family, variant, rng["fields"], lon0, lat0)

    # Release
    release = rng["release"]
    t_release = -DT_S * round(float(release.uniform(3, 9)) * 3600 / DT_S)
    release_lon, release_lat = offset(lon0, lat0, *release.uniform(-20e3, 20e3, 2))
    release_lon, release_lat = float(release_lon), float(release_lat)
    source_track = cruise(rng["vessels"], AIS_START_S, release_lon, release_lat, t_release)
    duration = SEEP_RELEASE_S if seep else MOVING_RELEASE_S if moving else 0.0

    windage = 0.0 if analytic else float(release.uniform(*WINDAGE_RANGE))
    bias = (np.zeros(2) if analytic
            else np.clip(release.normal(0, BIAS_SIGMA_MS, 2), -BIAS_LIMIT_MS, BIAS_LIMIT_MS))
    fluctuation = None if analytic else FLUCTUATION

    particles = rng["particles"]
    history: list = []
    if lookalike:
        angle = particles.uniform(0, np.pi)
        along = particles.normal(0, particles.uniform(800, 2000), PARTICLES)
        across = particles.normal(0, particles.uniform(200, 500), PARTICLES)
        lon, lat = offset(release_lon, release_lat,
                          along * np.cos(angle) - across * np.sin(angle),
                          along * np.sin(angle) + across * np.cos(angle))
        x, y = true.xy(release_lon, release_lat)
        true = Fields(**{**true.__dict__, "calm": (float(x), float(y), 8000.0)})
    else:
        delays = DT_S * np.floor(particles.uniform(0, 1, PARTICLES) * duration / DT_S)
        times = t_release + delays
        if moving:
            lon, lat = source_track.at(times)
        else:
            lon = np.full(PARTICLES, release_lon)
            lat = np.full(PARTICLES, release_lat)
        radius = 100.0 if moving else 200.0
        lon, lat = offset(lon, lat, *_disk(particles, PARTICLES, radius))
        lon, lat, history = integrate(
            true.velocity(windage, *bias), lon, lat, times, 0.0,
            fluctuation=fluctuation, rng=particles,
        )

    perturbation = NO_PERTURBATION if analytic else random_perturbation(rng["observation"])
    slick = footprint(lon, lat, perturbation)
    centre = (round(slick.centroid.x, 1), round(slick.centroid.y, 1))

    # Forcing given to inference. The domain follows the observed slick, never the release.
    inferred = true if analytic else perturbed_for_inference(true, rng["mismatch"])
    half = 0.2 if (family, variant) == ("F05", "b") else HALF_WIDTH_DEG
    lead = timedelta(hours=4) if (family, variant) == ("F05", "a") else FORCING_START
    stamps = forcing.hourly(observation - lead, observation + timedelta(hours=1))
    missing = (*centre, 0.3) if (family, variant) == ("F05", "c") else None
    field_data = forcing.dataset(
        inferred, stamps, observation,
        forcing.axis(centre[1], half), forcing.axis(centre[0], half), missing,
    )

    # Vessels
    vessels = rng["vessels"]
    source_in_ais = family in ("F01", "F02", "F04", "F05", "F06")
    planned: list[tuple[str, Track, tuple | None]] = []
    silent = None
    if family == "F04":
        silent = (t_release - vessels.uniform(25, 40) * 60, t_release + vessels.uniform(40, 60) * 60)
    if source_in_ais:
        planned.append(("source", source_track, silent))
    if family == "F06":
        for side in (1, -1):
            planned.append(("companion", source_track.shifted(side * vessels.uniform(400, 600)), None))

    exclude = family in ("F03", "F04", "F07")

    def released_at(times):
        if moving:
            return source_track.at(times)
        return np.full(times.shape, release_lon), np.full(times.shape, release_lat)

    def distractor(make) -> Track:
        for _ in range(200):
            track = make()
            if not exclude or _clear_of(track, released_at, t_release, t_release + duration):
                return track
        raise RuntimeError(f"could not place a distractor for seed {seed}")

    shift = vessels.uniform(2, 4) * 3600
    later = t_release + duration + shift  # measured from the edges of the release interval
    other_time = later if later < -1800 else t_release - shift
    def near_release(distance_range: tuple[float, float], t: float) -> Track:
        angle, away = vessels.uniform(0, 2 * np.pi), vessels.uniform(*distance_range)
        at = offset(release_lon, release_lat, away * np.cos(angle), away * np.sin(angle))
        return cruise(vessels, AIS_START_S, float(at[0]), float(at[1]), t)

    planned.append(("wrong_time", near_release(WRONG_TIME_OFFSET_M, other_time), None))
    if not analytic:
        planned.append(("near_miss", distractor(lambda: near_release(
            NEAR_MISS_M, t_release + float(vessels.uniform(-900, 900)))), None))

    def near_at_observation() -> Track:
        angle, away = vessels.uniform(0, 2 * np.pi), vessels.uniform(1000, 3000)
        at = offset(slick.centroid.x, slick.centroid.y, away * np.cos(angle), away * np.sin(angle))
        return cruise(vessels, AIS_START_S, float(at[0]), float(at[1]),
                      -float(vessels.uniform(0, 600)))

    planned.append(("near_at_observation", distractor(near_at_observation), None))

    def anywhere() -> Track:
        at = offset(centre[0], centre[1], *vessels.uniform(-40e3, 40e3, 2))
        return cruise(vessels, AIS_START_S, float(at[0]), float(at[1]),
                      float(vessels.uniform(-12 * 3600, 0)))

    # `dense` (final sprint, D120): heavier unrelated traffic; only new x1 seeds use it.
    traffic = (2, 4) if analytic else (20, 31) if variant == "dense" else (4, 8)
    for _ in range(int(vessels.integers(*traffic))):
        planned.append(("other", distractor(anywhere), None))

    ids = vessel_ids(vessels, len(planned) + 1)  # one spare for a source that never reports
    roles: dict[str, list[str]] = {}
    rows = []
    seeds = rng["reporting"].integers(0, 2**32, len(planned))
    for vessel_id, (role, track, quiet), child in zip(ids, planned, seeds, strict=False):
        roles.setdefault(role, []).append(vessel_id)
        for t, x, y, sog, cog in report(np.random.default_rng(child), track, quiet):
            stamp = iso(observation + timedelta(seconds=t))
            rows.append((vessel_id, stamp, round(x, 6), round(y, 6), sog, cog, SOURCE_ID))
    rows.sort(key=lambda row: (row[1], row[0]))
    ais_bytes = pd.DataFrame(rows, columns=AIS_COLUMNS).to_csv(
        index=False, lineterminator="\n").encode()

    bbox = {
        "min_lon": round(centre[0] - HALF_WIDTH_DEG, 4),
        "min_lat": round(centre[1] - HALF_WIDTH_DEG, 4),
        "max_lon": round(centre[0] + HALF_WIDTH_DEG, 4),
        "max_lat": round(centre[1] + HALF_WIDTH_DEG, 4),
    }
    files = {
        "case.json": json_bytes({
            "case_id": str(case_id),
            "title": f"Synthetic case {case_id.hex[:12]}",
            "data_mode": "synthetic",
            "observation_time": iso(observation),
            "horizon_hours": HORIZON_HOURS,
            "bounding_box": bbox,
            "review_status": "pending",
        }),
        "slick.geojson": json_bytes({
            "type": "Feature",
            "geometry": to_geojson(slick),
            "properties": {
                "observed_at": iso(observation),
                "source": "ATLAS synthetic observation, not a satellite detection",
                "crs": "EPSG:4326",
                "data_mode": "synthetic",
            },
        }),
        "forcing.nc": forcing.to_bytes(field_data),
        "ais.csv": ais_bytes,
    }

    source_type = "none" if lookalike else "seep" if seep else "vessel"
    source_id = None
    if source_type == "vessel":
        source_id = roles["source"][0] if source_in_ais else ids[-1]

    def stamp(t: float) -> str:
        return iso(observation + timedelta(seconds=float(t)))

    truth = {
        "case_id": str(case_id),
        "split": split,
        "family": family,
        "variant": variant,
        "seed": seed,
        "generator_version": GENERATOR_VERSION,
        "observation_time": iso(observation),
        "expected": EXPECTED[family],
        "source": {
            "type": source_type,
            "vessel_id": source_id,
            "reported_in_ais": source_in_ais,
            "companions": roles.get("companion", []),
            "wrong_time_vessels": roles.get("wrong_time", []),
            "near_miss_vessels": roles.get("near_miss", []),
            "silent_interval": None if silent is None else [stamp(silent[0]), stamp(silent[1])],
        },
        "release": None if lookalike else {
            "start": stamp(t_release),
            "end": stamp(t_release + duration),
            "lon": round(release_lon, 6),
            "lat": round(release_lat, 6),
            "moving": moving,
        },
        "transport": None if lookalike else {
            "integrator": "RK4",
            "dt_s": DT_S,
            "particles": PARTICLES,
            "windage": round(windage, 6),
            "current_bias_ms": [round(float(b), 6) for b in bias],
            "fluctuation": None if fluctuation is None else {
                "sigma_ms": fluctuation.sigma_ms, "timescale_s": fluctuation.timescale_s},
        },
        "analytic": {
            "current_ms": [true.current_u, true.current_v],
            "particle_mean_end": [round(float(lon.mean()), 7), round(float(lat.mean()), 7)],
        } if analytic else None,
        "reference_trajectory": [
            [stamp(t), round(float(x), 6), round(float(y), 6), n] for t, x, y, n in history
        ],
        "source_track": [] if source_type != "vessel" else [
            [stamp(t), round(float(x), 6), round(float(y), 6)]
            for t, x, y in zip(source_track.times[::int(600 / TRACK_STEP_S)],
                               source_track.lon[::10], source_track.lat[::10], strict=True)
        ],
    }
    return Case(case_id, split, files, truth)
