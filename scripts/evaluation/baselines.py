"""Baselines B1-B4 (V3 p15) and the two ablations, from inference inputs and artifacts only.

Every method returns {vessel_id: score}; a higher score ranks first and equal scores are tied.
A vessel a method cannot assess is absent from its result.
"""

from datetime import timedelta

import numpy as np
import shapely
from atlas_science.interfaces import AisRecord, MemberEnsemble
from atlas_science.matching import PositionStatus, positions_at
from atlas_science.preflight import clear
from atlas_science.seeding import seed_particles
from atlas_science.transport import simulate
from scipy.spatial import cKDTree

B2_RADIUS_M = 5_000.0  # provisional (D95): V3 names a fixed radius without a value


def _supported(records, seconds, config):
    status, lon, lat = positions_at(records, seconds, config)
    return status != PositionStatus.UNAVAILABLE, lon, lat


def spatial(tracks: dict[str, list[AisRecord]], slick, observed_at, times, to_xy, config):
    """B1 (last report at the observation) and B2 (closest approach during the lookback).

    B1 takes each vessel's latest report at or before the observation, no older than the maximum
    interpolation gap (D96): AIS ends at the observation, and nothing is extrapolated.
    """
    area = shapely.transform(slick, to_xy, interleaved=False)
    centre = area.centroid
    seconds = np.array([t.timestamp() for t in times])
    b1, b2 = {}, {}
    oldest = observed_at - timedelta(minutes=config.matching.max_gap_minutes)

    def score(lon, lat):
        points = shapely.points(*to_xy(lon, lat))
        return [-float(shapely.distance(points, area).min()),
                -float(shapely.distance(points, centre).min())]

    for vessel, records in tracks.items():
        recent = [r for r in records if oldest <= r.observed_at <= observed_at]
        if recent:
            last = max(recent, key=lambda r: r.observed_at)
            b1[vessel] = score(np.array([last.lon]), np.array([last.lat]))
        usable, lon, lat = _supported(records, seconds, config)
        if usable.any():
            closest = score(lon[usable], lat[usable])
            if -closest[0] <= B2_RADIUS_M:
                b2[vessel] = closest
    return b1, b2


def deterministic(field, tracks, slick, observed_at, to_xy, config, seed):
    """B3: one backward drift with mid-range windage, no current bias and no spreading."""
    transport = config.transport
    count = transport.members * transport.particles_per_member
    members = MemberEnsemble(
        windage=np.array([(transport.windage_min + transport.windage_max) / 2]),
        bias_u=np.zeros(1), bias_v=np.zeros(1), diffusivity_m2_s=np.zeros(1))
    particles = seed_particles(slick, 1, count, seed)
    start = observed_at.timestamp() - transport.horizon_hours * 3600
    run = simulate(clear(field, slick, observed_at, config), particles, members, observed_at,
                   type(observed_at).fromtimestamp(start, observed_at.tzinfo), seed=seed)
    seconds = np.array([t.timestamp() for t in run.times])
    result = {}
    for vessel, records in tracks.items():
        usable, lon, lat = _supported(records, seconds, config)
        best = None
        for i in np.flatnonzero(usable):
            alive = run.alive[i]
            if not alive.any():
                continue
            cloud = np.column_stack(to_xy(run.lon[i, alive], run.lat[i, alive]))
            point = np.array(to_xy(lon[i], lat[i]))
            score = [-float(cKDTree(cloud).query(point)[0]),
                     -float(np.linalg.norm(cloud.mean(axis=0) - point))]
            best = score if best is None else max(best, score)
        if best is not None:
            result[vessel] = best
    return result


def peak_only(evidence: list[dict]):
    """B4: the ensemble density with the best single time only."""
    peaks = {v["vessel_id"]: max((s["fit"] or 0.0 for s in v["samples"]), default=0.0)
             for v in evidence}
    return {vessel: [peak] for vessel, peak in peaks.items() if peak > 0}


def atlas(candidates: list[dict], config):
    """The V3 ranking and its ablations, over eligible candidates only.

    Forward-tested candidates come first (by R), then eligible untested ones (by R0).
    """
    eligible = [c for c in candidates if c["selection"] != "EXCLUDED"]
    scoring = config.scoring

    def ranked(base, combine):
        result = {}
        for c in eligible:
            tested = combine and c["final_score"] is not None
            if tested:
                value = scoring.preliminary_weight * base(c) + scoring.forward_weight * (
                    c["forward_median_iou"])
            else:
                value = base(c)
            result[c["vessel_id"]] = [int(tested), value]
        return result

    return {
        "ATLAS": {c["vessel_id"]: [int(c["final_score"] is not None),
                                   c["final_score"] if c["final_score"] is not None
                                   else c["preliminary_score"]] for c in eligible},
        "ablate_forward": ranked(lambda c: c["preliminary_score"], False),
        "ablate_support": ranked(lambda c: c["peak_fit"], True),
    }
