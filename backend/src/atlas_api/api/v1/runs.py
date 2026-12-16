"""Run execution, job status and result retrieval. No science is computed in a request.

The only computation here is the bounded input preflight at admission (D49, D50).
"""

import uuid
from datetime import datetime
from typing import Annotated

from atlas_science.methodology import approved_config
from atlas_science.validation import METHODOLOGY_ID, validation_status
from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atlas_api.db import get_session
from atlas_api.errors import NotFound, Rejected
from atlas_api.models import Asset, Case
from atlas_api.reporting import package, verify
from atlas_api.schemas.common import ApiError
from atlas_api.schemas.detection import (
    CoverageRequest,
    DetectionCreate,
    DetectionResponse,
    DetectorStatus,
)
from atlas_api.schemas.records import JobResponse
from atlas_api.schemas.runs import (
    AssetItem,
    AssetList,
    RunAccepted,
    RunCreate,
    RunList,
    RunResponse,
)
from atlas_api.services import detection, results, visuals
from atlas_api.services.admission import admit_run

router = APIRouter(
    responses={code: {"model": ApiError} for code in (404, 409, 415, 422, 429, 503)},
)

DbSession = Annotated[Session, Depends(get_session)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
ARTIFACT_TYPES = {".json": "application/json", ".geojson": "application/geo+json",
                  ".nc": "application/x-netcdf", ".pdf": "application/pdf",
                  ".zip": "application/zip"}


def require_json(request: Request) -> None:
    """A browser cannot send this cross-origin without a preflight, which CORS restricts."""
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise Rejected(415, "unsupported_media_type", "send application/json")


def _case(session: Session, case_id: uuid.UUID) -> None:
    if session.get(Case, case_id) is None:
        raise NotFound("case")


def published(run_id: uuid.UUID, request: Request, session: DbSession) -> results.Published:
    return results.Published(session, request.app.state.artifacts, run_id)


Result = Annotated[results.Published, Depends(published)]


@router.get("/methodology", tags=["runs"])
def methodology() -> dict:
    config = approved_config()
    return {"methodology_id": METHODOLOGY_ID, "config": config.model_dump(mode="json"),
            "config_sha256": config.sha256(),
            "validation": validation_status(METHODOLOGY_ID).model_dump(mode="json")}


@router.get("/cases/{case_id}/assets", response_model=AssetList, tags=["assets"])
def list_assets(case_id: uuid.UUID, session: DbSession, limit: Limit = 100,
                offset: Offset = 0) -> AssetList:
    _case(session, case_id)
    total = session.scalar(
        select(func.count()).select_from(Asset).where(Asset.case_id == case_id))
    assets = session.scalars(select(Asset).where(Asset.case_id == case_id)
                             .order_by(Asset.created_at, Asset.id)
                             .limit(limit).offset(offset)).all()
    return AssetList(items=[AssetItem.model_validate(a, from_attributes=True,
                                                     extra="ignore") for a in assets],
                     total=total, limit=limit, offset=offset)


@router.post("/cases/{case_id}/runs", status_code=202, response_model=RunAccepted, tags=["runs"],
             dependencies=[Depends(require_json)])
def create_run(case_id: uuid.UUID, data: RunCreate, request: Request,
               response: Response) -> RunAccepted:
    state = request.app.state
    accepted = admit_run(
        state.engine, state.artifacts, case_id, data,
        timeout_seconds=state.settings.job_timeout_seconds,
        max_active_jobs=state.settings.max_active_jobs,
    )
    state.executor.submit(accepted.job_id)
    response.headers["Location"] = f"/api/v1/runs/{accepted.run_id}"
    return accepted


@router.get("/cases/{case_id}/runs", response_model=RunList, tags=["runs"])
def list_runs(case_id: uuid.UUID, session: DbSession, limit: Limit = 50,
              offset: Offset = 0) -> RunList:
    _case(session, case_id)
    return results.list_runs(session, case_id, limit, offset)


@router.get("/jobs/{job_id}", response_model=JobResponse, tags=["jobs"])
def get_job(job_id: uuid.UUID, session: DbSession, response: Response) -> JobResponse:
    response.headers["Cache-Control"] = "no-store"
    return results.job_response(session, job_id)


@router.post("/jobs/{job_id}/cancel", response_model=JobResponse, tags=["jobs"],
             dependencies=[Depends(require_json)])
def cancel_job(job_id: uuid.UUID, request: Request, session: DbSession) -> JobResponse:
    request.app.state.executor.cancel(job_id)
    return results.job_response(session, job_id)


@router.get("/runs/{run_id}", response_model=RunResponse, tags=["runs"])
def get_run(run_id: uuid.UUID, session: DbSession) -> RunResponse:
    return results.get_run(session, run_id)


@router.get("/runs/{run_id}/decision", tags=["results"])
def get_decision(result: Result) -> dict:
    return result.decision()


@router.get("/runs/{run_id}/slices", tags=["results"])
def list_slices(result: Result) -> dict:
    return {"items": result.slices()}


@router.get("/runs/{run_id}/slices/{time}", tags=["results"])
def get_slice(time: datetime, result: Result) -> dict:
    return result.slice_at(time)


@router.get("/runs/{run_id}/contours", tags=["results"])
def get_contours(result: Result, time: datetime | None = None) -> dict:
    return result.contours(time)


@router.get("/runs/{run_id}/tracks", tags=["results"])
def get_tracks(result: Result, limit: Annotated[int, Query(ge=1, le=500)] = 200,
               offset: Offset = 0) -> dict:
    return result.tracks(limit, offset)


@router.get("/runs/{run_id}/candidates", tags=["results"])
def list_candidates(result: Result, limit: Annotated[int, Query(ge=1, le=200)] = 50,
                    offset: Offset = 0) -> dict:
    return result.candidates(limit, offset)


@router.get("/runs/{run_id}/candidates/{candidate_id}", tags=["results"])
def get_candidate(candidate_id: uuid.UUID, result: Result) -> dict:
    return result.candidate(candidate_id)


@router.get("/runs/{run_id}/candidates/{candidate_id}/behaviour", tags=["results"])
def get_candidate_behaviour(candidate_id: uuid.UUID, result: Result) -> dict:
    return result.behaviour(candidate_id)


@router.get("/runs/{run_id}/forward", tags=["results"])
def get_forward(result: Result) -> dict:
    return result.forward()


@router.get("/runs/{run_id}/forecast", tags=["results"])
def get_forecast(result: Result) -> dict:
    return result.forecast()


@router.get("/runs/{run_id}/sensitivity", tags=["results"])
def get_sensitivity(result: Result) -> dict:
    return result.sensitivity()


@router.get("/runs/{run_id}/artifacts/{name}", tags=["results"])
def download_artifact(name: str, result: Result) -> Response:
    content = result.read(name)  # only names the run recorded; never a path from the request
    media = ARTIFACT_TYPES.get(name[name.rfind("."):], "application/octet-stream")
    return Response(content, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "X-Content-Type-Options": "nosniff",
    })


# Evidence report and package (M4.3). Both are built by the job, never in a request.


@router.get("/runs/{run_id}/report", tags=["evidence"])
def download_report(result: Result) -> Response:
    return download_artifact(package.REPORT, result)


@router.get("/runs/{run_id}/presentation-report/info", tags=["evidence"])
def presentation_report_info(result: Result) -> dict:
    """Whether a regenerated presentation report exists, and how it was made. Not the run's own report."""
    info = result.presentation()
    return {"available": info is not None, **(info or {})}


@router.get("/runs/{run_id}/presentation-report", tags=["evidence"])
def download_presentation_report(result: Result) -> Response:
    return Response(result.presentation_pdf(), media_type="application/pdf", headers={
        "Content-Disposition": 'attachment; filename="presentation_report.pdf"',
        "X-Content-Type-Options": "nosniff"})


@router.get("/runs/{run_id}/package", tags=["evidence"])
def download_package(result: Result) -> Response:
    return download_artifact(package.ARCHIVE, result)


@router.get("/runs/{run_id}/manifest", tags=["evidence"])
def download_manifest(result: Result) -> Response:
    return download_artifact(package.MANIFEST, result)


@router.get("/runs/{run_id}/integrity", tags=["evidence"])
def check_integrity(result: Result, session: DbSession) -> dict:
    """Re-hash every stored file now, and the package against the hash in the audit log."""
    expected = package.recorded_manifest_sha256(session, result.run.id)
    if expected is None or not result.has(package.ARCHIVE):
        return {"status": "UNAVAILABLE", "problems": ["this run has no evidence package"],
                "manifest_sha256": None, "files_checked": 0}
    problems, contents = [], {}
    for name in sorted(result.files):
        try:
            contents[name] = result.read(name)
        except Rejected as error:
            problems.append(error.message)
    if package.ARCHIVE in contents:
        problems += verify.verify_package(contents[package.ARCHIVE], expected)
    return {"status": "FAILED" if problems else "VERIFIED", "problems": problems,
            "manifest_sha256": expected, "files_checked": len(result.files)}


# SAR detection (M4.2): extraction runs in the worker pool.


def _detection(request: Request, case_id: uuid.UUID, detection_id: str) -> DetectionResponse:
    finished = detection.stored(request.app.state.artifacts, case_id, detection_id)
    if finished is not None:
        return finished
    future = request.app.state.executor.detection(f"{case_id}/{detection_id}")
    if future is None:
        raise NotFound("detection")
    if not future.done():
        return DetectionResponse(detection_id=detection_id, state="RUNNING")
    failed = future.cancelled() or future.exception() is not None
    error = ({"code": "WORKER_ERROR", "message": "the detection did not finish"}
             if failed else future.result())
    if error is None:  # published between the two checks
        return detection.stored(request.app.state.artifacts, case_id, detection_id)
    return DetectionResponse(detection_id=detection_id, state="FAILED",
                             error_code=error["code"], error_message=error["message"])


@router.post("/cases/{case_id}/detections", status_code=202, response_model=DetectionResponse,
             dependencies=[Depends(require_json)])
def start_detection(case_id: uuid.UUID, body: DetectionCreate, request: Request,
                    session: DbSession) -> DetectionResponse:
    detection_id, record = detection.prepare(session, case_id, body)
    if detection.stored(request.app.state.artifacts, case_id, detection_id) is None:
        accepted = request.app.state.executor.submit_detection(
            f"{case_id}/{detection_id}", detection.run_detection,
            request.app.state.settings, case_id, record)
        if not accepted:
            raise Rejected(429, "queue_full", "too many unfinished detections")
    return _detection(request, case_id, detection_id)


@router.get("/cases/{case_id}/sar/{asset_id}/display")
def get_sar_display(case_id: uuid.UUID, asset_id: uuid.UUID, request: Request,
                    session: DbSession) -> dict:
    _case(session, case_id)
    return detection.sar_display(session, request.app.state.artifacts, case_id, asset_id)


@router.get("/cases/{case_id}/sar/{asset_id}/image.png")
def get_sar_image(case_id: uuid.UUID, asset_id: uuid.UUID, request: Request, session: DbSession,
                  band: Annotated[int, Query(ge=1, le=3)] = 1,
                  despeckle: Annotated[int, Query(ge=0, le=5)] = 0) -> Response:
    _case(session, case_id)
    return Response(detection.sar_image(session, request.app.state.artifacts, case_id, asset_id,
                                        band, despeckle), media_type="image/png")


@router.post("/cases/{case_id}/sar/{asset_id}/coverage", dependencies=[Depends(require_json)])
def check_sar_coverage(case_id: uuid.UUID, asset_id: uuid.UUID, body: CoverageRequest,
                       request: Request, session: DbSession) -> dict:
    _case(session, case_id)
    return detection.sar_coverage(session, request.app.state.artifacts, case_id, asset_id,
                                  body.geometry, body.polarizations)


@router.get("/detectors", response_model=list[DetectorStatus])
def list_detectors(request: Request) -> list[DetectorStatus]:
    return detection.statuses(request.app.state.settings)


@router.get("/cases/{case_id}/detections/{detection_id}/overlay.png")
def get_detection_overlay(case_id: uuid.UUID, detection_id: str, request: Request,
                          session: DbSession) -> Response:
    _case(session, case_id)
    return Response(detection.overlay(request.app.state.artifacts, case_id, detection_id),
                    media_type="image/png")


@router.get("/cases/{case_id}/detections/{detection_id}", response_model=DetectionResponse)
def get_detection(case_id: uuid.UUID, detection_id: str, request: Request,
                  session: DbSession) -> DetectionResponse:
    _case(session, case_id)
    return _detection(request, case_id, detection_id)


# Read-only display views for research mode (D132): bounded subsamples of stored, verified files.

@router.get("/cases/{case_id}/assets/{asset_id}/vectors", tags=["visuals"])
def get_vectors(case_id: uuid.UUID, asset_id: uuid.UUID, request: Request, session: DbSession,
                field: str = "wind", time: str | None = None,
                grid: Annotated[int, Query(ge=4, le=24)] = 16) -> dict:
    _case(session, case_id)
    return visuals.forcing_vectors(session, request.app.state.artifacts, case_id, asset_id,
                                   field, time, grid)


@router.get("/cases/{case_id}/assets/{asset_id}/tracks", tags=["visuals"])
def get_ais_tracks(case_id: uuid.UUID, asset_id: uuid.UUID, request: Request, session: DbSession,
                   max_points: Annotated[int, Query(ge=100, le=8000)] = 6000) -> dict:
    _case(session, case_id)
    return visuals.ais_tracks(session, request.app.state.artifacts, case_id, asset_id, max_points)


@router.get("/cases/{case_id}/detections", tags=["visuals"])
def list_detections(case_id: uuid.UUID, request: Request, session: DbSession) -> list[dict]:
    _case(session, case_id)
    return visuals.detections(request.app.state.artifacts, case_id)


@router.get("/runs/{run_id}/particles/{time}", tags=["visuals"])
def get_particles(time: datetime, result: Result) -> dict:
    return visuals.particles(result, time)
