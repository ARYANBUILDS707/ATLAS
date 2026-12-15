"""Assemble a finished run's evidence package from stored, hash-verified artifacts.

Runs inside the job, before the run can become SUCCEEDED. Nothing scientific is recomputed. The
manifest hash is also written to the append-only audit table, which a later file edit cannot change.
"""

import hashlib
import io
import json
import platform
import uuid
import zipfile
from datetime import UTC, datetime
from importlib.metadata import version

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from atlas_api.models import Asset, AuditEvent, Case, Run, Slick
from atlas_api.reporting.report import build_report
from atlas_api.services.results import Published, recorded, stamp
from atlas_api.storage import LocalArtifactStore, run_artifact_key

PACKAGE_VERSION = 1
REPORT, MANIFEST, ARCHIVE = "report.pdf", "evidence_manifest.json", "evidence_package.zip"
# Run artifacts whose names the package uses for its own files.
RENAMED = {"manifest.json": "backtrack_manifest.json", "summary.json": "backtrack_summary.json",
           "final_manifest.json": "forward_manifest.json"}
EXPORTED_EVENT = "evidence_published"


def _json(value: object) -> bytes:
    return (json.dumps(value, indent=1, sort_keys=True, allow_nan=False) + "\n").encode()


def _digest(data: bytes) -> dict:
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def _zip(files: dict[str, bytes]) -> bytes:
    """Deterministic: sorted names and a fixed timestamp."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[name])
    return out.getvalue()


def report_context(session: Session, store: LocalArtifactStore, run_id: uuid.UUID,
                   require_success: bool = False) -> tuple[Published, dict, bytes]:
    """(view, build_report context, original slick bytes) from stored, hash-checked artifacts."""
    view = Published(session, store, run_id, require_success=require_success)
    run = view.run
    case = session.get(Case, run.case_id)
    slick = session.get(Slick, run.slick_id)
    slick_asset = session.get(Asset, slick.asset_id)
    snapshot = run.input_snapshot
    wanted = [slick_asset.id, uuid.UUID(snapshot["forcing_asset_id"])]
    wanted += [uuid.UUID(a["id"]) for a in snapshot.get("ais_assets", [])]
    assets = session.scalars(select(Asset).where(Asset.id.in_(wanted))).all()
    inputs = sorted(
        ({"kind": a.kind, "sha256": a.sha256, "data_mode": a.data_mode,
          "provider": a.provider, "product_id": a.product_id, "license": a.license}
         for a in assets), key=lambda item: (item["kind"], item["sha256"]))
    original_slick = store.read(slick_asset.storage_key)
    if hashlib.sha256(original_slick).hexdigest() != slick_asset.sha256:
        raise RuntimeError("the stored slick no longer matches its checksum")

    identity = {"case_id": str(case.id), "run_id": str(run.id)}
    validation = view.validation()
    decision = view.decision()
    candidates = view.candidates(10_000, 0)["items"]
    software = {
        "code_commit": run.code_commit,
        "uncommitted_changes": None if run.code_commit is None
        else run.code_commit.endswith("-dirty"),
        "python": platform.python_version(),
        "dependencies": (run.dependency_versions or {})
        | {name: version(name) for name in ("atlas-backend", "matplotlib", "reportlab")},
    }
    summary = identity | {
        "case_title": case.title, "data_mode": case.data_mode,
        "observation_time": stamp(case.observation_time), "seed": run.seed,
        "methodology_id": validation["methodology_id"], "validation": validation,
        "decision": decision, "quality": run.quality,
        "preflight": view.document("summary.json").get("preflight")
        if view.has("summary.json") else None,
        "ranking": run.summary.get("ranking"), "forward": run.summary.get("forward"),
        "forecast": run.summary.get("forecast"),
    }
    context = {"summary": summary, "case": case, "slick": slick, "inputs": inputs,
               "candidates": candidates, "software": software, "identity": identity}
    return view, context, original_slick


def publish_evidence(engine: Engine, store: LocalArtifactStore, run_id: uuid.UUID) -> None:
    with Session(engine) as session:
        view, context, original_slick = report_context(session, store, run_id)
        run = view.run
        summary, inputs, candidates = context["summary"], context["inputs"], context["candidates"]
        software, identity = context["software"], context["identity"]
        validation = summary["validation"]
        report = build_report(view, context)

        files = {RENAMED.get(name, name): view.read(name) for name in view.files}
        files |= {
            REPORT: report,
            "slick.geojson": original_slick,
            "config.json": _json(run.config),
            "summary.json": _json(summary),
            "candidates.json": _json(identity | {"candidates": candidates}),
        }
        manifest = _json(identity | {
            "package_version": PACKAGE_VERSION, "created_at": stamp(datetime.now(UTC)),
            "methodology_id": validation["methodology_id"], "validation": validation,
            "data_modes": sorted({item["data_mode"] for item in inputs}),
            "crs": "EPSG:4326", "seed": run.seed, "config_hash": run.config_hash,
            "input_hash": run.input_hash, "inputs": inputs, "software": software,
            "files": [{"name": name, **_digest(data)} for name, data in sorted(files.items())],
        })
        archive = _zip(files | {"manifest.json": manifest})

    published = {REPORT: report, MANIFEST: manifest, ARCHIVE: archive}
    for name, data in published.items():
        store.publish(run_artifact_key(run.case_id, run.id, name), data)
    with Session(engine) as session, session.begin():
        row = session.get(Run, run_id, with_for_update=True)
        row.summary = row.summary | {
            "report": {"artifacts": {name: _digest(data) for name, data in published.items()}}}
        session.add(AuditEvent(
            case_id=row.case_id, run_id=run_id, event_type=EXPORTED_EVENT,
            details={name: _digest(data)["sha256"] for name, data in published.items()}))


def recorded_manifest_sha256(session: Session, run_id: uuid.UUID) -> str | None:
    details = session.scalar(select(AuditEvent.details).where(
        AuditEvent.run_id == run_id, AuditEvent.event_type == EXPORTED_EVENT).limit(1))
    return None if details is None else details[MANIFEST]


__all__ = ["ARCHIVE", "MANIFEST", "REPORT", "publish_evidence", "recorded",
           "recorded_manifest_sha256"]
