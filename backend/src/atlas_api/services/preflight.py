"""Run the environmental preflight on stored inputs and record the outcome. Creates no run."""

import hashlib
import uuid

from atlas_science.forcing import NetcdfForcingProvider
from atlas_science.preflight import preflight
from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.models import Asset, AssetKind, AuditEvent, Case
from atlas_api.repositories.slicks import SlickRepository
from atlas_api.schemas.forcing import PreflightRequest, PreflightResponse
from atlas_api.storage import LocalArtifactStore


class PreflightService:
    def __init__(self, session: Session, store: LocalArtifactStore) -> None:
        self.session = session
        self.store = store

    def run(self, case_id: uuid.UUID, request: PreflightRequest) -> PreflightResponse:
        with self.session.begin():
            case = self.session.get(Case, case_id)
            if case is None:
                raise NotFound("case")
            row = SlickRepository(self.session).get(case_id, request.slick_id)
            if row is None:
                raise NotFound("slick")
            forcing = self.session.scalar(select(Asset).where(
                Asset.case_id == case_id, Asset.id == request.forcing_asset_id,
                Asset.kind == AssetKind.FORCING,
            ))
            if forcing is None:
                raise NotFound("forcing asset")
            if request.config.transport.horizon_hours > case.horizon_hours:
                raise Rejected(422, "validation_error", "exceeds the case horizon",
                               "config.transport.horizon_hours")
            slick = row[0]
            geometry, observed_at, status = (
                to_shape(slick.geometry), slick.observed_at, slick.review_status
            )
            key, digest = forcing.storage_key, forcing.sha256

        # Bounded validation of stored input, outside any transaction. No transport is computed.
        content = self.store.read(key)
        if hashlib.sha256(content).hexdigest() != digest:
            raise Rejected(409, "conflict", "the stored forcing file does not match its checksum")
        report = preflight(
            NetcdfForcingProvider(content).field, geometry, observed_at, request.config
        )
        response = PreflightResponse(
            case_id=case_id,
            slick_id=request.slick_id,
            slick_review_status=status,
            forcing_asset_id=request.forcing_asset_id,
            forcing_sha256=digest,
            config_hash=request.config.sha256(),
            report=report,
        )
        with self.session.begin():
            self.session.add(AuditEvent(
                case_id=case_id,
                slick_id=request.slick_id,
                event_type="preflight_passed" if report.passed else "preflight_failed",
                details={
                    "forcing_asset_id": str(request.forcing_asset_id),
                    "forcing_sha256": digest,
                    "config_hash": response.config_hash,
                    "horizon_hours": report.horizon_hours,
                    "buffer_m": report.buffer_m,
                    "failures": [finding.code.value for finding in report.failures],
                },
            ))
        return response
