"""Slick intake and review. Synthetic, real and (later) SAR-derived slicks share this path."""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from atlas_science.geometry import GeometryError, SlickMetrics, characterize, parse_geometry
from geoalchemy2 import WKBElement
from geoalchemy2.shape import to_shape
from pydantic import ValidationError
from shapely.geometry import mapping
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.models import (
    Asset,
    AssetKind,
    AuditEvent,
    Case,
    DataMode,
    ReviewStatus,
    Slick,
)
from atlas_api.repositories.slicks import SlickRepository
from atlas_api.schemas.slicks import ReviewRequest, SlickDetail, SlickList, SlickProperties
from atlas_api.storage import LocalArtifactStore, asset_key

MEDIA_TYPE = "application/geo+json"


@dataclass(frozen=True)
class Provenance:
    data_mode: DataMode
    provider: str | None = None
    product_id: str | None = None
    license: str | None = None
    expected_sha256: str | None = None


def _invalid(message: str, field: str) -> Rejected:
    return Rejected(422, "validation_error", message, field)


def _no_constants(name: str):
    raise _invalid("NaN and Infinity are not valid JSON", "body")


def check_data_mode(case: Case, data_mode: DataMode) -> None:
    if case.data_mode != DataMode.MIXED and data_mode != case.data_mode:
        raise _invalid("does not match the case data mode", "data_mode")


def read_feature(raw: bytes) -> tuple[SlickProperties, object]:
    """(properties, parsed geometry) of an uploaded GeoJSON Feature."""
    try:
        feature = json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
    except (ValueError, RecursionError):
        raise _invalid("body must be UTF-8 JSON", "body") from None
    if not isinstance(feature, dict) or feature.get("type") != "Feature":
        raise _invalid("body must be a GeoJSON Feature", "body")
    try:
        properties = SlickProperties.model_validate(feature.get("properties"))
    except ValidationError as error:
        first = error.errors()[0]
        name = ".".join(["properties", *(str(part) for part in first["loc"])])
        raise _invalid(first["msg"], name) from None
    try:
        return properties, parse_geometry(feature.get("geometry"))
    except GeometryError as error:
        raise Rejected(422, "invalid_geometry", str(error), "geometry") from None


def detail(slick: Slick, asset: Asset) -> SlickDetail:
    return SlickDetail(
        id=slick.id,
        case_id=slick.case_id,
        asset_id=asset.id,
        version=slick.version,
        geometry=mapping(to_shape(slick.geometry)),
        observed_at=slick.observed_at,
        source=slick.source,
        review_status=slick.review_status,
        review_notes=slick.review_notes,
        reviewed_at=slick.reviewed_at,
        metrics=None if slick.metrics is None else SlickMetrics.model_validate(slick.metrics),
        data_mode=asset.data_mode,
        sha256=asset.sha256,
        provider=asset.provider,
        product_id=asset.product_id,
        license=asset.license,
        created_at=slick.created_at,
    )


class SlickService:
    def __init__(self, session: Session, store: LocalArtifactStore | None = None) -> None:
        self.session = session
        self.store = store
        self.slicks = SlickRepository(session)

    def intake(self, case_id: uuid.UUID, raw: bytes, provenance: Provenance) -> SlickDetail:
        """Original bytes, asset, slick version, metrics and audit event: all or nothing."""
        digest = hashlib.sha256(raw).hexdigest()
        if provenance.expected_sha256 not in (None, digest):
            raise _invalid("content does not match the stated sha256", "sha256")
        properties, geometry = read_feature(raw)
        metrics = characterize(geometry)

        published = None
        try:
            with self.session.begin():
                case = self.slicks.lock_case(case_id)
                if case is None:
                    raise NotFound("case")
                if properties.observed_at != case.observation_time:
                    raise _invalid(
                        "must equal the case observation time", "properties.observed_at"
                    )
                check_data_mode(case, provenance.data_mode)
                if self.slicks.has_asset(case_id, AssetKind.SLICK, digest):
                    raise Rejected(409, "conflict", "this file is already attached to the case")

                asset_id = uuid.uuid4()
                key = asset_key(case_id, asset_id, AssetKind.SLICK)
                self.store.publish(key, raw)
                published = key
                asset = Asset(
                    id=asset_id,
                    case_id=case_id,
                    kind=AssetKind.SLICK,
                    data_mode=provenance.data_mode,
                    storage_key=key,
                    sha256=digest,
                    size_bytes=len(raw),
                    media_type=MEDIA_TYPE,
                    provider=provenance.provider,
                    product_id=provenance.product_id,
                    license=provenance.license,
                )
                self.session.add(asset)
                self.session.flush()
                slick = Slick(
                    case_id=case_id,
                    asset_id=asset_id,
                    version=self.slicks.next_version(case_id),
                    geometry=WKBElement(geometry.wkb, srid=4326),  # exact submitted coordinates
                    observed_at=properties.observed_at,
                    source=properties.source,
                    metrics=metrics.model_dump(mode="json"),
                )
                self.session.add(slick)
                self.session.flush()
                self.session.add(
                    AuditEvent(
                        case_id=case_id,
                        slick_id=slick.id,
                        event_type="slick_uploaded",
                        details={"version": slick.version, "sha256": digest},
                    )
                )
                self.session.flush()
                self.session.refresh(slick)
                self.session.refresh(asset)
                response = detail(slick, asset)
        except BaseException:
            if published is not None:
                self.store.discard(published)
            raise
        return response

    def review(self, case_id: uuid.UUID, request: ReviewRequest) -> SlickDetail:
        with self.session.begin():
            row = self.slicks.get(case_id, request.slick_id, lock=True)
            if row is None:
                raise NotFound("slick")
            slick, asset = row
            previous = slick.review_status
            if previous == request.decision:
                raise Rejected(409, "conflict", f"slick is already {previous}")
            slick.review_status = request.decision
            slick.review_notes = request.notes
            slick.reviewed_at = datetime.now(UTC)
            self.session.add(
                AuditEvent(
                    case_id=case_id,
                    slick_id=slick.id,
                    event_type="slick_reviewed",
                    details={
                        "version": slick.version,
                        "from": previous,
                        "to": ReviewStatus(request.decision).value,
                        "notes": request.notes,
                    },
                )
            )
            self.session.flush()
            response = detail(slick, asset)
        return response

    def get(self, case_id: uuid.UUID, slick_id: uuid.UUID) -> SlickDetail:
        row = self.slicks.get(case_id, slick_id)
        if row is None:
            raise NotFound("slick")
        return detail(*row)

    def page(self, case_id: uuid.UUID, limit: int, offset: int) -> SlickList:
        if self.session.get(Case, case_id) is None:
            raise NotFound("case")
        rows, total = self.slicks.page(case_id, limit, offset)
        return SlickList(
            items=[detail(*row) for row in rows], total=total, limit=limit, offset=offset
        )
