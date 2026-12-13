"""Forcing intake: validate, keep the original bytes, record coverage and provenance."""

import hashlib
import uuid

from atlas_science.forcing import ForcingError, ForcingSummary, NetcdfForcingProvider, summarize
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.models import Asset, AssetKind, AuditEvent
from atlas_api.repositories.slicks import SlickRepository
from atlas_api.schemas.forcing import ForcingAssetDetail
from atlas_api.services.slicks import Provenance, check_data_mode
from atlas_api.storage import LocalArtifactStore, asset_key

MEDIA_TYPE = "application/x-netcdf"


class ForcingService:
    def __init__(self, session: Session, store: LocalArtifactStore) -> None:
        self.session = session
        self.store = store

    def intake(
        self, case_id: uuid.UUID, raw: bytes, provenance: Provenance
    ) -> ForcingAssetDetail:
        digest = hashlib.sha256(raw).hexdigest()
        if provenance.expected_sha256 not in (None, digest):
            raise Rejected(422, "validation_error", "content does not match the stated sha256",
                           "sha256")
        for name in ("provider", "product_id", "license"):
            if getattr(provenance, name) is None:
                raise Rejected(422, "validation_error", "is required for forcing", name)
        try:
            summary = summarize(NetcdfForcingProvider(raw).field)
        except ForcingError as error:
            raise Rejected(422, "invalid_forcing", str(error), "body") from None

        assets = SlickRepository(self.session)  # case lock and duplicate check are shared
        published = None
        try:
            with self.session.begin():
                case = assets.lock_case(case_id)
                if case is None:
                    raise NotFound("case")
                check_data_mode(case, provenance.data_mode)
                if assets.has_asset(case_id, AssetKind.FORCING, digest):
                    raise Rejected(409, "conflict", "this file is already attached to the case")
                asset_id = uuid.uuid4()
                key = asset_key(case_id, asset_id, AssetKind.FORCING)
                self.store.publish(key, raw)
                published = key
                asset = Asset(
                    id=asset_id,
                    case_id=case_id,
                    kind=AssetKind.FORCING,
                    data_mode=provenance.data_mode,
                    storage_key=key,
                    sha256=digest,
                    size_bytes=len(raw),
                    media_type=MEDIA_TYPE,
                    provider=provenance.provider,
                    product_id=provenance.product_id,
                    license=provenance.license,
                    coverage=summary.model_dump(mode="json"),
                    transforms=list(summary.normalizations),
                )
                self.session.add(asset)
                self.session.add(
                    AuditEvent(
                        case_id=case_id,
                        event_type="forcing_uploaded",
                        details={"asset_id": str(asset_id), "sha256": digest},
                    )
                )
                self.session.flush()
                self.session.refresh(asset)
                response = detail(asset)
        except BaseException:
            if published is not None:
                self.store.discard(published)
            raise
        return response


def detail(asset: Asset) -> ForcingAssetDetail:
    return ForcingAssetDetail(
        id=asset.id, case_id=asset.case_id, kind=asset.kind, data_mode=asset.data_mode,
        sha256=asset.sha256, size_bytes=asset.size_bytes, media_type=asset.media_type,
        provider=asset.provider, product_id=asset.product_id, license=asset.license,
        coverage=ForcingSummary.model_validate(asset.coverage), created_at=asset.created_at,
    )
