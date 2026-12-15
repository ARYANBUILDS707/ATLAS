"""Forward drift of the observed slick for a run (M3.3, P1).

Runs inside the job for every investigation. Forcing that does not cover a forward horizon is an
ordinary UNAVAILABLE result with its reasons, never a failure of the historical investigation.
"""

import hashlib
import json
import uuid
from collections.abc import Callable

from atlas_science.artifacts import build_forecast_artifacts
from atlas_science.config import ScientificConfig
from atlas_science.forcing import NetcdfForcingProvider
from atlas_science.forecast import forecast
from geoalchemy2.shape import to_shape
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from atlas_api.models import Asset, AuditEvent, Run, Slick
from atlas_api.services.eligibility import require_eligible_slick
from atlas_api.storage import LocalArtifactStore, run_artifact_key


def forecast_stored_run(
    engine: Engine, store: LocalArtifactStore, case_id: uuid.UUID, run_id: uuid.UUID,
    *, should_cancel: Callable[[], bool] | None = None,
) -> str:
    """Return "AVAILABLE" or "UNAVAILABLE"."""
    with Session(engine) as session:
        run = session.get(Run, run_id)
        slick_id, snapshot, seed = run.slick_id, run.input_snapshot, run.seed
        config = ScientificConfig.model_validate(run.config)
        slick = session.get(Slick, slick_id)
        geometry, observed_at = to_shape(slick.geometry), slick.observed_at
        forcing_key = session.scalar(select(Asset.storage_key).where(
            Asset.case_id == case_id, Asset.id == uuid.UUID(snapshot["forcing_asset_id"])))
    require_eligible_slick(engine, case_id, slick_id)
    forcing = store.read(forcing_key)
    if hashlib.sha256(forcing).hexdigest() != snapshot["forcing_sha256"]:
        raise RuntimeError("the stored forcing file no longer matches its checksum")

    # Computation happens outside any database transaction.
    result = forecast(NetcdfForcingProvider(forcing).field, geometry, observed_at, config, seed,
                      should_cancel=should_cancel)
    files = build_forecast_artifacts(result, {
        "case_id": str(case_id), "run_id": str(run_id),
        "input_sha256": {"forcing.nc": snapshot["forcing_sha256"]},
    })
    for name, data in files.items():
        store.publish(run_artifact_key(case_id, run_id, name), data)
    status = json.loads(files["forecast.json"])["status"]
    with Session(engine) as session, session.begin():
        run = session.get(Run, run_id, with_for_update=True)
        run.summary = {**run.summary, "forecast": {
            "status": status,
            "hours": result.hours,
            "artifacts": {
                name: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
                for name, data in files.items()
            },
        }}
        session.add(AuditEvent(case_id=case_id, run_id=run_id, slick_id=slick_id,
                               event_type="forecast_completed",
                               details={"status": status, "hours": result.hours}))
    return status
