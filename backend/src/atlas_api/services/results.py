"""Read a finished run. Everything scientific comes from hash-verified artifacts or stored rows.

A run is served only when its job is SUCCEEDED, so partial, failed and cancelled investigations
are never presented as results.
"""

import hashlib
import io
import json
import uuid
from datetime import UTC, datetime

import numpy as np
import shapely
import xarray as xr
from atlas_science.artifacts import read_origin_slices
from atlas_science.config import ScientificConfig
from atlas_science.decisions import Decision
from atlas_science.density import Quality
from atlas_science.presentation import present
from atlas_science.validation import validation_status
from geoalchemy2.shape import to_shape
from pyproj import CRS, Transformer
from shapely.geometry import mapping
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.jobs import JobState
from atlas_api.models import Candidate, Job, Run, Slick
from atlas_api.models import Case as CaseRow
from atlas_api.schemas.records import CandidateEvidence, JobResponse
from atlas_api.schemas.runs import ArtifactInfo, RunItem, RunList, RunResponse
from atlas_api.storage import LocalArtifactStore, run_artifact_key

STAGES = ("correlation", "ranking", "forward", "forecast", "report")


def stamp(time: datetime) -> str:
    return time.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _latest_job(session: Session, run_id: uuid.UUID) -> Job | None:
    return session.scalar(
        select(Job).where(Job.run_id == run_id).order_by(Job.created_at.desc()).limit(1))


def job_response(session: Session, job_id: uuid.UUID) -> JobResponse:
    job = session.get(Job, job_id)
    if job is None:
        raise NotFound("job")
    return JobResponse.model_validate(job)


def recorded(summary: dict | None) -> dict[str, dict]:
    """Every artifact published under a run, with its hash."""
    if not summary:
        return {}
    files = dict(summary.get("artifacts", {}))
    for stage in STAGES:
        files |= summary.get(stage, {}).get("artifacts", {})
    return files


def _decision(run: Run) -> Decision | None:
    if run.decision_state is None:
        return None
    return Decision(state=run.decision_state, reason_codes=tuple(run.reason_codes),
                    degraded=bool((run.quality or {}).get("degraded")))


def _methodology(run: Run) -> str | None:
    return (run.summary or {}).get("forward", {}).get("methodology_id")


def _run(session: Session, run_id: uuid.UUID) -> tuple[Run, Job]:
    run = session.get(Run, run_id)
    job = None if run is None else _latest_job(session, run_id)
    if job is None:  # a run without a job has no publication boundary and is not served
        raise NotFound("run")
    return run, job


def get_run(session: Session, run_id: uuid.UUID) -> RunResponse:
    run, job = _run(session, run_id)
    done = job.state == JobState.SUCCEEDED
    methodology = _methodology(run) if done else None
    return RunResponse(
        id=run.id, case_id=run.case_id, slick_id=run.slick_id, created_at=run.created_at,
        job=JobResponse.model_validate(job),
        config=ScientificConfig.model_validate(run.config), config_hash=run.config_hash,
        input_hash=run.input_hash, input_snapshot=run.input_snapshot, seed=run.seed,
        code_commit=run.code_commit, dependency_versions=run.dependency_versions,
        methodology_id=methodology,
        decision=_decision(run) if done else None,
        decided_at=run.decided_at if done else None,
        quality=run.quality if done else None,
        supported=run.summary.get("forward", {}).get("supported", []) if done else [],
        presentation=present(run.decision_state if done else None,
                             run.summary.get("forward", {}).get("supported", []) if done else []),
        artifacts=[ArtifactInfo(name=name, sha256=item["sha256"], bytes=item["bytes"])
                   for name, item in sorted(recorded(run.summary).items())] if done else [],
        validation=validation_status(methodology),
    )


def list_runs(session: Session, case_id: uuid.UUID, limit: int, offset: int) -> RunList:
    query = select(Run).join(Job, Job.run_id == Run.id).where(Run.case_id == case_id)
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    runs = session.scalars(
        query.order_by(Run.created_at.desc(), Run.id).limit(limit).offset(offset)).all()
    items = []
    for run in runs:
        job = _latest_job(session, run.id)
        items.append(RunItem(
            run_id=run.id, created_at=run.created_at, seed=run.seed,
            horizon_hours=run.config["transport"]["horizon_hours"],
            job=JobResponse.model_validate(job),
            decision=_decision(run) if job.state == JobState.SUCCEEDED else None,
        ))
    return RunList(items=items, total=total, limit=limit, offset=offset)


class Published:
    """A SUCCEEDED run and its verified artifacts.

    `require_success=False` is for the job itself, which assembles the report before succeeding.
    """

    def __init__(self, session: Session, store: LocalArtifactStore, run_id: uuid.UUID,
                 *, require_success: bool = True) -> None:
        run, job = _run(session, run_id)
        if require_success and job.state != JobState.SUCCEEDED:
            raise Rejected(409, "result_unavailable", f"the job is {job.state}; no result exists")
        self.session, self.store, self.run = session, store, run
        self.files = recorded(run.summary)

    def has(self, name: str) -> bool:
        return name in self.files

    def read(self, name: str) -> bytes:
        if name not in self.files:  # allowlist: only names this run recorded
            raise NotFound("artifact")
        key = run_artifact_key(self.run.case_id, self.run.id, name)
        try:
            content = self.store.read(key)
        except OSError:
            raise Rejected(409, "conflict", f"the stored {name} is missing") from None
        if hashlib.sha256(content).hexdigest() != self.files[name]["sha256"]:
            raise Rejected(409, "conflict", f"the stored {name} does not match its checksum")
        return content

    def document(self, name: str) -> dict:
        return json.loads(self.read(name))

    # A regenerated presentation report (D128) is stored beside the run, never among its recorded
    # artifacts, so the run's manifest, evidence package and integrity check do not change.
    PRESENTATION = ("presentation_report.pdf", "presentation_report.json")

    def presentation(self) -> dict | None:
        pdf, meta = (run_artifact_key(self.run.case_id, self.run.id, n) for n in self.PRESENTATION)
        if not (self.store.exists(pdf) and self.store.exists(meta)):
            return None
        info = json.loads(self.store.read(meta))
        content = self.store.read(pdf)
        if hashlib.sha256(content).hexdigest() != info["sha256"]:
            raise Rejected(409, "conflict", "the stored presentation report does not match its checksum")
        return info | {"bytes": len(content)}

    def presentation_pdf(self) -> bytes:
        if self.presentation() is None:
            raise NotFound("presentation report")
        return self.store.read(run_artifact_key(self.run.case_id, self.run.id, self.PRESENTATION[0]))

    def slick_geometry(self) -> dict:
        return mapping(to_shape(self.session.get(Slick, self.run.slick_id).geometry))

    def validation(self) -> dict:
        return validation_status(_methodology(self.run)).model_dump(mode="json")

    # Origin surfaces

    def slices(self) -> list[dict]:
        times, density = read_origin_slices(self.read("origin_slices.nc"))
        items = [
            {"time": stamp(time),
             "surviving_fraction": float(density.surviving_fraction[i]),
             "grid_fraction": float(density.grid_fraction[i]),
             "quality": Quality(density.quality[i]).name.lower()}
            for i, time in enumerate(times)
        ]
        return sorted(items, key=lambda item: item["time"])

    def slice_at(self, time: datetime) -> dict:
        times, density = read_origin_slices(self.read("origin_slices.nc"))
        wanted = stamp(time)
        index = next((i for i, t in enumerate(times) if stamp(t) == wanted), None)
        if index is None:
            raise NotFound("time slice")
        grid, values = density.grid, density.density[index]
        cells = []
        rows, columns = np.nonzero(np.nan_to_num(values) > 0)
        if rows.size:
            x0, y0 = grid.x0 + columns * grid.cell_m, grid.y0 + rows * grid.cell_m
            corners_x = np.stack([x0, x0 + grid.cell_m, x0 + grid.cell_m, x0, x0], axis=1)
            corners_y = np.stack([y0, y0, y0 + grid.cell_m, y0 + grid.cell_m, y0], axis=1)
            lon, lat = grid.transformer().transform(corners_x, corners_y, direction="INVERSE")
            peak = float(np.nanmax(values))
            cells = [
                {"type": "Feature",
                 "geometry": {"type": "Polygon", "coordinates": [
                     np.round(np.column_stack([lon[k], lat[k]]), 6).tolist()]},
                 "properties": {"density": float(values[r, c]),
                                "relative": float(values[r, c]) / peak}}
                for k, (r, c) in enumerate(zip(rows, columns, strict=True))
            ]
        vessels = []
        if self.has("ais_evidence.json"):
            for vessel in self.document("ais_evidence.json")["vessels"]:
                sample = next((s for s in vessel["samples"]
                               if _same_time(s["time"], wanted)), None)
                if sample:
                    vessels.append({"vessel_id": vessel["vessel_id"], **{
                        key: sample[key] for key in
                        ("status", "unavailable", "lon", "lat", "fit", "fit_state")}})
        regions = self.contours(time)
        return {
            "time": wanted,
            "surviving_fraction": float(density.surviving_fraction[index]),
            "grid_fraction": float(density.grid_fraction[index]),
            "quality": Quality(density.quality[index]).name.lower(),
            "density": {"type": "FeatureCollection", "features": cells},
            "regions": regions,
            "vessels": vessels,
            "semantics": "Model-conditional origin plausibility and ensemble mass regions; "
                         "not probability or confidence regions.",
        }

    def contours(self, time: datetime | None = None) -> dict:
        data = self.document("contours.geojson")
        if time is not None:
            data["features"] = [f for f in data["features"]
                                if f["properties"]["time"] == stamp(time)]
        return data

    # Vessels and candidates

    def tracks(self, limit: int, offset: int) -> dict:
        features = self.document("tracks.geojson")["features"] if self.has(
            "tracks.geojson") else []
        vessels = sorted({f["properties"]["vessel_id"] for f in features})
        chosen = set(vessels[offset:offset + limit])
        return {"type": "FeatureCollection", "total": len(vessels), "limit": limit,
                "offset": offset,
                "features": [f for f in features if f["properties"]["vessel_id"] in chosen]}

    def candidates(self, limit: int, offset: int) -> dict:
        rows = self.session.scalars(
            select(Candidate).where(Candidate.run_id == self.run.id)).all()
        rows = sorted(rows, key=lambda row: (row.evidence or {}).get("order", 10**9))
        return {"total": len(rows), "limit": limit, "offset": offset,
                "items": [_candidate(row) for row in rows[offset:offset + limit]]}

    def candidate(self, candidate_id: uuid.UUID) -> dict:
        row = self.session.get(Candidate, candidate_id)
        if row is None or row.run_id != self.run.id:
            raise NotFound("candidate")
        samples = next((v["samples"] for v in self.document("ais_evidence.json")["vessels"]
                        if v["vessel_id"] == row.vessel_id), [])
        return {**_candidate(row), "fit_series": row.fit_series,
                "forward_metrics": row.forward_metrics, "samples": samples}

    def behaviour(self, candidate_id: uuid.UUID) -> dict:
        """AIS behaviour context for one vessel (D127). Context only; ranking unchanged."""
        from atlas_science.vessel_behaviour import behaviour

        row = self.session.get(Candidate, candidate_id)
        if row is None or row.run_id != self.run.id:
            raise NotFound("candidate")
        tracks = self.document("tracks.geojson")["features"] if self.has("tracks.geojson") else []
        observed = next((f for f in tracks if f["properties"]["vessel_id"] == row.vessel_id
                         and f["properties"]["kind"] == "observed"), None)
        samples = next((v["samples"] for v in self.document("ais_evidence.json")["vessels"]
                        if v["vessel_id"] == row.vessel_id), [])
        regions = {f["properties"]["time"]: f["geometry"]
                   for f in self.document("contours.geojson")["features"]
                   if f["properties"]["level"] == 0.5}
        case = self.session.get(CaseRow, self.run.case_id)
        return {"vessel_id": row.vessel_id, **behaviour(
            observed["properties"]["times"] if observed else [],
            observed["geometry"]["coordinates"] if observed else [],
            samples, regions, stamp(case.observation_time))}

    # Forward drift of the observed slick (M3.3); never mixed with the origin surfaces

    def forecast(self) -> dict:
        if not self.has("forecast.json"):
            return {"status": "NOT_RUN", "hours": None, "attempts": [], "slices": [],
                    "contours": {"type": "FeatureCollection", "features": []},
                    "kind": None, "semantics": "This run was made before forward drift existed."}
        document = self.document("forecast.json")
        contours = (self.document("forecast_contours.geojson")
                    if self.has("forecast_contours.geojson")
                    else {"type": "FeatureCollection", "features": []})
        return {key: document[key] for key in
                ("status", "hours", "attempts", "slices", "kind", "semantics",
                 "observation_time")} | {"contours": contours}

    # Forward tests, sensitivity and decision

    def forward(self) -> dict:
        if not self.has("forward_evidence.json"):
            return {"available": False,
                    "reason": "no candidate was forward tested: the decision was reached at ranking",
                    "candidates": [], "observed_footprint": None}
        evidence = self.document("forward_evidence.json")
        with xr.open_dataset(io.BytesIO(self.read("forward_masks.nc")), engine="scipy") as data:
            masks = data.load()
        back = Transformer.from_crs(CRS.from_proj4(masks.attrs["crs"]), "EPSG:4326",
                                    always_xy=True)
        cell, x, y = float(masks.attrs["cell_size_m"]), masks.x.values, masks.y.values

        def footprint(mask: np.ndarray, **properties) -> dict:
            rows, columns = np.nonzero(mask)
            squares = shapely.box(x[columns] - cell / 2, y[rows] - cell / 2,
                                  x[columns] + cell / 2, y[rows] + cell / 2)
            outline = shapely.transform(shapely.union_all(squares), back.transform,
                                        interleaved=False)
            return {"type": "Feature", "geometry": mapping(outline) if rows.size else None,
                    "properties": properties}

        simulated = {
            tuple(key): masks.simulated.values[i].astype(bool)
            for i, key in enumerate(json.loads(masks.attrs["hypotheses"]))
        }
        for candidate in evidence["candidates"]:
            for item in candidate["hypotheses"]:
                hypothesis = item["hypothesis"]
                key = (candidate["vessel_id"], hypothesis["bin_order"], hypothesis["shape"])
                item["footprint"] = None if key not in simulated else footprint(
                    simulated[key], vessel_id=key[0], bin_order=key[1], shape=key[2])
        return {
            "available": True,
            "semantics": evidence["semantics"],
            "observed_cells": evidence["observed_cells"],
            "cell_size_m": evidence["cell_size_m"],
            "observed_footprint": footprint(masks.observed.values.astype(bool), kind="observed"),
            "candidates": evidence["candidates"],
        }

    def sensitivity(self) -> dict:
        summary = self.run.summary
        ranking = self.document("ranking.json") if self.has("ranking.json") else None
        final = self.document("final_ranking.json") if self.has("final_ranking.json") else None
        return {
            "rank_flip": summary.get("ranking", {}).get("rank_flip"),
            "eligibility_instability": summary.get("ranking", {}).get("eligibility_instability"),
            "plausible_untested": summary.get("ranking", {}).get("plausible_untested", []),
            "shortlist": summary.get("ranking", {}).get("shortlist", []),
            "preliminary": None if ranking is None else ranking["preliminary"],
            "final": None if final is None else {
                key: final[key] for key in ("preliminary_order", "final_order", "sensitivity")},
        }

    def decision(self) -> dict:
        decision = _decision(self.run)
        ranking = self.run.summary.get("ranking", {})
        return {
            "decision": None if decision is None else decision.model_dump(mode="json"),
            "decided_at": None if self.run.decided_at is None else stamp(self.run.decided_at),
            "supported": self.run.summary.get("forward", {}).get("supported", []),
            "rank_flip": ranking.get("rank_flip"),
            "eligibility_instability": ranking.get("eligibility_instability"),
            "plausible_untested": ranking.get("plausible_untested", []),
            "unknown_source_possible": True,
            "presentation": present(
                None if decision is None else decision.state.value,
                self.run.summary.get("forward", {}).get("supported", [])).model_dump(mode="json"),
            "validation": self.validation(),
        }


def _same_time(value: str, wanted: str) -> bool:
    return value[:19] == wanted[:19]


def _candidate(row: Candidate) -> dict:
    data = CandidateEvidence.model_validate(row).model_dump(mode="json")
    evidence = row.evidence or {}
    return {
        **data,
        "selection": evidence.get("selection"),
        "exclusions": evidence.get("exclusions", []),
        "preliminary_rank": evidence.get("order"),
        "isolated": evidence.get("isolated"),
        "support_bins": evidence.get("support_bins"),
        "min_support_survival": evidence.get("min_support_survival"),
        "missing_fraction": evidence.get("missing_fraction"),
        "variant_scores": evidence.get("variant_scores", {}),
        "anomalies": row.anomalies or [],
        "forward_summary": None if row.forward_metrics is None else {
            key: row.forward_metrics[key] for key in
            ("scheduled", "valid", "invalid", "unavailable", "median_iou", "best_iou", "min_iou")},
    }
