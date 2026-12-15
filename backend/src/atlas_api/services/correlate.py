"""Compare stored AIS tracks with a stored backtrack run. Computes evidence, not rankings.

Runs in the calling process; there is no job or endpoint yet (M3.4). Evidence is computed once per
run, with the run's own matching configuration.
"""

import hashlib
import uuid
from datetime import timedelta

import numpy as np
from atlas_science.artifacts import build_ais_artifacts, read_origin_slices
from atlas_science.config import ScientificConfig
from atlas_science.density import Grid
from atlas_science.matching import correlate
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.models import AuditEvent, Run
from atlas_api.repositories.slicks import SlickRepository
from atlas_api.repositories.tracks import (
    accepted_digest,
    asset_hashes,
    label_counts,
    relevant_tracks,
)
from atlas_api.services.eligibility import require_eligible_slick
from atlas_api.storage import LocalArtifactStore, run_artifact_key


def grid_envelope(grid: Grid, margin_m: float) -> tuple[float, float, float, float]:
    """Longitude/latitude bounds of the density grid, widened by the matching tolerance."""
    x = np.linspace(grid.x0 - margin_m, grid.x0 + grid.nx * grid.cell_m + margin_m, 50)
    y = np.linspace(grid.y0 - margin_m, grid.y0 + grid.ny * grid.cell_m + margin_m, 50)
    edge_x = np.concatenate([x, x, np.full(50, x[0]), np.full(50, x[-1])])
    edge_y = np.concatenate([np.full(50, y[0]), np.full(50, y[-1]), y, y])
    lon, lat = grid.transformer().transform(edge_x, edge_y, direction="INVERSE")
    return float(lon.min()), float(lat.min()), float(lon.max()), float(lat.max())


def _backtrack_run(session: Session, case_id, run_id, lock: bool = False) -> Run:
    query = select(Run).where(Run.case_id == case_id, Run.id == run_id)
    run = session.scalar(query.with_for_update() if lock else query)
    if run is None or (run.summary or {}).get("kind") != "backtrack":
        raise NotFound("backtrack run")
    if "correlation" in run.summary:
        raise Rejected(409, "conflict", "this run already has AIS evidence")
    return run


def correlate_stored_run(
    engine: Engine, store: LocalArtifactStore, case_id: uuid.UUID, run_id: uuid.UUID
) -> int:
    """Publish ais_evidence.json and tracks.geojson under the run; return the vessel count."""
    with Session(engine) as session, session.begin():
        run = _backtrack_run(session, case_id, run_id)
        slick_id = run.slick_id
        config = ScientificConfig.model_validate(run.config)
        expected = run.summary["artifacts"]["origin_slices.nc"]["sha256"]
        admitted_ais = run.input_snapshot.get("ais_points_sha256")
    require_eligible_slick(engine, case_id, slick_id)  # a rejected slick yields no leads

    content = store.read(run_artifact_key(case_id, run_id, "origin_slices.nc"))
    if hashlib.sha256(content).hexdigest() != expected:
        raise Rejected(409, "conflict", "the stored origin slices do not match their checksum")
    times, density = read_origin_slices(content)

    matching = config.matching
    with Session(engine) as session, session.begin():
        SlickRepository(session).lock_case(case_id)  # serializes with AIS intake
        if admitted_ais is not None and admitted_ais != accepted_digest(session, case_id):
            raise Rejected(409, "conflict", "the AIS data changed after the run was admitted")
        records, asset_ids = relevant_tracks(
            session, case_id, grid_envelope(density.grid, matching.tolerance_radius_m),
            min(times), max(times), timedelta(minutes=matching.max_gap_minutes),
        )
        labels = label_counts(session, case_id)
        assets = asset_hashes(session, case_id, asset_ids)

    vessels = correlate(times, density, records, config)  # no database access from here on
    files = build_ais_artifacts(vessels, records, config, {
        "case_id": str(case_id),
        "run_id": str(run_id),
        "origin_slices_sha256": expected,
        "ais_assets": assets,
        "ais_rows_by_status": labels,
    })

    published: list[str] = []
    try:
        with Session(engine) as session, session.begin():
            run = _backtrack_run(session, case_id, run_id, lock=True)
            artifacts = {}
            for name, data in files.items():
                key = run_artifact_key(case_id, run_id, name)
                store.publish(key, data)
                published.append(key)
                artifacts[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            run.summary = {**run.summary, "correlation": {
                "artifacts": artifacts, "ais_assets": assets, "vessels": len(vessels),
            }}
            session.add(AuditEvent(
                case_id=case_id, run_id=run_id, slick_id=slick_id,
                event_type="correlation_completed",
                details={"vessels": len(vessels), "reports": len(records)},
            ))
    except BaseException:
        for key in published:
            store.discard(key)
        raise
    return len(vessels)
