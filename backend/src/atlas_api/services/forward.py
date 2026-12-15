"""Forward-test a ranked run's shortlist and publish its decision.

Runs in the calling process; no job or endpoint yet (M3.4). Once per run: new artifacts are added,
earlier ones are never rewritten, null forward columns are filled, and the decision is immutable.
"""

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from atlas_science.artifacts import build_forward_artifacts, read_origin_slices
from atlas_science.config import ScientificConfig
from atlas_science.forcing import NetcdfForcingProvider
from atlas_science.forward import forward_consistency
from atlas_science.interfaces import AisRecord
from atlas_science.matching import VesselEvidence
from atlas_science.ranking import PreliminaryRanking
from atlas_science.validation import METHODOLOGY_ID
from geoalchemy2.shape import to_shape
from pydantic import ValidationError
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.models import Asset, AuditEvent, Candidate, Run, Slick
from atlas_api.services.eligibility import require_eligible_slick
from atlas_api.storage import LocalArtifactStore, run_artifact_key

# Which run.summary entry records each input artifact.
INPUTS = {
    "origin_slices.nc": None,
    "ais_evidence.json": "correlation",
    "tracks.geojson": "correlation",
    "ranking.json": "ranking",
}


def _conflict(message: str) -> Rejected:
    return Rejected(409, "conflict", message)


def _run(session: Session, case_id, run_id, lock: bool = False) -> Run:
    query = select(Run).where(Run.case_id == case_id, Run.id == run_id)
    run = session.scalar(query.with_for_update() if lock else query)
    if run is None or (run.summary or {}).get("kind") != "backtrack":
        raise NotFound("backtrack run")
    if "ranking" not in run.summary:
        raise _conflict("a preliminary ranking is required before forward testing")
    if "forward" in run.summary or run.decision_state is not None:
        raise _conflict("this run already has a published result")
    return run


def _recorded(summary: dict) -> dict[str, dict]:
    """Every artifact published under the run so far, with its hash."""
    files = dict(summary["artifacts"])
    for stage in ("correlation", "ranking"):
        files |= summary[stage]["artifacts"]
    return files


def _verified(store: LocalArtifactStore, key: str, expected: str, name: str) -> bytes:
    content = store.read(key)
    if hashlib.sha256(content).hexdigest() != expected:
        raise _conflict(f"the stored {name} does not match its checksum")
    return content


def _reports(tracks: bytes) -> list[AisRecord]:
    records = []
    for feature in json.loads(tracks)["features"]:
        properties = feature["properties"]
        if properties["kind"] != "observed":
            continue
        records += [
            AisRecord(properties["vessel_id"], datetime.fromisoformat(time), lon, lat, None,
                      None, "", point_id)
            for (lon, lat), time, point_id in zip(
                feature["geometry"]["coordinates"], properties["times"],
                properties["evidence"], strict=True)
        ]
    return records


def forward_stored_run(
    engine: Engine, store: LocalArtifactStore, case_id: uuid.UUID, run_id: uuid.UUID,
    *, should_cancel: Callable[[], bool] | None = None,
) -> dict:
    """Return the published decision."""
    with Session(engine) as session, session.begin():
        run = _run(session, case_id, run_id)
        slick_id, summary, snapshot, seed = (
            run.slick_id, run.summary, run.input_snapshot, run.seed
        )
        try:
            config = ScientificConfig.model_validate(run.config)
        except ValidationError:
            raise _conflict("the run uses an older configuration version") from None
        slick = session.get(Slick, slick_id)
        geometry, observed_at = to_shape(slick.geometry), slick.observed_at
        forcing_key = session.scalar(select(Asset.storage_key).where(
            Asset.case_id == case_id, Asset.id == uuid.UUID(snapshot["forcing_asset_id"])))
    require_eligible_slick(engine, case_id, slick_id)

    recorded = _recorded(summary)
    content = {
        name: _verified(store, run_artifact_key(case_id, run_id, name), recorded[name]["sha256"],
                        name)
        for name in INPUTS
    }
    forcing = _verified(store, forcing_key, snapshot["forcing_sha256"], "forcing file")

    _, density = read_origin_slices(content["origin_slices.nc"])
    vessels = [VesselEvidence.model_validate(item)
               for item in json.loads(content["ais_evidence.json"])["vessels"]]
    ranking = PreliminaryRanking.model_validate(
        json.loads(content["ranking.json"])["preliminary"])

    # Computation happens outside any database transaction.
    result = forward_consistency(
        ranking, vessels, _reports(content["tracks.geojson"]),
        NetcdfForcingProvider(forcing).field, geometry, observed_at, density.grid, config, seed,
        should_cancel=should_cancel)
    provenance = {
        "case_id": str(case_id),
        "run_id": str(run_id),
        "input_sha256": {name: recorded[name]["sha256"] for name in INPUTS}
        | {"forcing.nc": snapshot["forcing_sha256"]},
    }
    files = build_forward_artifacts(ranking, result, config, provenance)
    added = {
        name: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
        for name, data in files.items()
    }
    manifest = {"files": [{"name": name, **item} for name, item in sorted((recorded | added)
                                                                          .items())]}
    files["final_manifest.json"] = (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode()
    added["final_manifest.json"] = {
        "sha256": hashlib.sha256(files["final_manifest.json"]).hexdigest(),
        "bytes": len(files["final_manifest.json"]),
    }

    decision = result.outcome.decision
    published: list[str] = []
    try:
        with Session(engine) as session, session.begin():
            run = _run(session, case_id, run_id, lock=True)
            status = session.scalar(
                select(Slick.review_status).where(Slick.id == slick_id).with_for_update())
            if status != "accepted":
                raise _conflict("the slick was rejected while the run was being tested")
            for name, data in files.items():
                key = run_artifact_key(case_id, run_id, name)
                store.publish(key, data)
                published.append(key)
            for candidate in result.candidates:
                session.execute(
                    update(Candidate)
                    .where(Candidate.run_id == run_id, Candidate.vessel_id == candidate.vessel_id)
                    .values(
                        forward_median_iou=candidate.median_iou,
                        final_score=result.outcome.final_scores.get(candidate.vessel_id),
                        forward_metrics=candidate.model_dump(mode="json"),
                    )
                )
            run.summary = {**run.summary, "forward": {
                "methodology_id": METHODOLOGY_ID,
                "artifacts": added,
                "supported": list(result.outcome.supported),
                "final_scores": result.outcome.final_scores,
            }}
            run.decision_state = decision.state.value
            run.reason_codes = [code.value for code in decision.reason_codes]
            run.decided_at = datetime.now(UTC)
            run.quality = {**(run.quality or {}), "degraded": decision.degraded}
            for event, details in (
                ("forward_completed", {"candidates": len(result.candidates),
                                       "hypotheses": len(result.simulated)}),
                ("decision_published", decision.model_dump(mode="json")),
            ):
                session.add(AuditEvent(case_id=case_id, run_id=run_id, slick_id=slick_id,
                                       event_type=event, details=details))
    except BaseException:
        for key in published:
            store.discard(key)
        raise
    return decision.model_dump(mode="json")
