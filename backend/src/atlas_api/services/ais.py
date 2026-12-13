"""AIS intake: keep the original file, label every row, never overwrite an observation."""

import hashlib
import uuid

from atlas_science.ais import (
    ACCEPTED,
    CONFLICT,
    DUPLICATE,
    QUARANTINED,
    AisFileError,
    AisRow,
    Existing,
    parse_ais_csv,
    reconcile,
)
from sqlalchemy import func, insert, select, update
from sqlalchemy.orm import Session

from atlas_api.errors import NotFound, Rejected
from atlas_api.models import AisPoint, Asset, AssetKind, AuditEvent
from atlas_api.repositories.slicks import SlickRepository
from atlas_api.schemas.ais import AisAssetDetail, AisIntakeSummary, RejectedRow
from atlas_api.services.slicks import Provenance, check_data_mode
from atlas_api.storage import LocalArtifactStore, asset_key

MEDIA_TYPE = "text/csv"
BATCH = 5000
LISTED = 100  # rejected rows and relabelled IDs kept in records; the file holds all rows


def _values(case_id: uuid.UUID, asset_id: uuid.UUID, row: AisRow) -> dict:
    return {
        "case_id": case_id,
        "asset_id": asset_id,
        "vessel_id": row.vessel_id,
        "observed_at": row.observed_at,
        "position": None if row.lon is None else f"SRID=4326;POINT({row.lon!r} {row.lat!r})",
        "sog_knots": row.sog_knots,
        "cog_degrees": row.cog_degrees,
        "source_id": row.source_id,
        "status": row.status,
        "quarantine_reason": row.reason if row.status == QUARANTINED else None,
        "raw_record": None if row.raw is None else dict(row.raw),
    }


class AisService:
    def __init__(self, session: Session, store: LocalArtifactStore) -> None:
        self.session = session
        self.store = store

    def intake(self, case_id: uuid.UUID, raw: bytes, provenance: Provenance) -> AisAssetDetail:
        digest = hashlib.sha256(raw).hexdigest()
        if provenance.expected_sha256 not in (None, digest):
            raise Rejected(422, "validation_error", "content does not match the stated sha256",
                           "sha256")
        try:
            parsed = parse_ais_csv(raw)
        except AisFileError as error:
            raise Rejected(422, "validation_error", str(error), "body") from None

        cases = SlickRepository(self.session)  # case lock and duplicate check are shared
        published = None
        try:
            with self.session.begin():
                case = cases.lock_case(case_id)
                if case is None:
                    raise NotFound("case")
                check_data_mode(case, provenance.data_mode)
                if cases.has_asset(case_id, AssetKind.AIS, digest):
                    raise Rejected(409, "conflict", "this file is already attached to the case")

                rows, relabel = reconcile(parsed.rows, self._existing(case_id, parsed.rows))
                asset_id = uuid.uuid4()
                key = asset_key(case_id, asset_id, AssetKind.AIS)
                self.store.publish(key, raw)
                published = key
                summary = self._summary(parsed, rows, relabel)
                asset = Asset(
                    id=asset_id,
                    case_id=case_id,
                    kind=AssetKind.AIS,
                    data_mode=provenance.data_mode,
                    storage_key=key,
                    sha256=digest,
                    size_bytes=len(raw),
                    media_type=MEDIA_TYPE,
                    provider=provenance.provider,
                    product_id=provenance.product_id,
                    license=provenance.license,
                    coverage=summary.model_dump(mode="json"),
                )
                self.session.add(asset)
                self.session.flush()
                if relabel:  # only the label changes; the observation is preserved
                    self.session.execute(
                        update(AisPoint)
                        .where(AisPoint.case_id == case_id,
                               AisPoint.id.in_([uuid.UUID(i) for i in relabel]))
                        .values(status=QUARANTINED, quarantine_reason=CONFLICT)
                    )
                for start in range(0, len(rows), BATCH):
                    self.session.execute(
                        insert(AisPoint.__table__),
                        [_values(case_id, asset_id, row) for row in rows[start : start + BATCH]],
                    )
                self.session.add(
                    AuditEvent(
                        case_id=case_id,
                        event_type="ais_uploaded",
                        details={
                            "asset_id": str(asset_id),
                            "sha256": digest,
                            "accepted": summary.accepted,
                            "duplicate": summary.duplicate,
                            "quarantined": summary.quarantined,
                            "rejected": summary.rejected,
                            "relabelled": summary.relabelled,
                            "relabelled_ids": relabel[:LISTED],
                        },
                    )
                )
                self.session.flush()
                self.session.refresh(asset)
                response = AisAssetDetail(
                    id=asset.id, case_id=case_id, kind=asset.kind, data_mode=asset.data_mode,
                    sha256=digest, size_bytes=len(raw), media_type=MEDIA_TYPE,
                    provider=asset.provider, product_id=asset.product_id, license=asset.license,
                    summary=summary, created_at=asset.created_at,
                )
        except BaseException:
            if published is not None:
                self.store.discard(published)
            raise
        return response

    def _existing(self, case_id: uuid.UUID, rows) -> list[Existing]:
        """Stored observations of the same vessels in the same period."""
        if not rows:
            return []
        times = [row.observed_at for row in rows]
        query = select(
            AisPoint.id, AisPoint.vessel_id, AisPoint.observed_at,
            func.ST_X(AisPoint.position), func.ST_Y(AisPoint.position),
            AisPoint.status, AisPoint.quarantine_reason,
        ).where(
            AisPoint.case_id == case_id,
            AisPoint.vessel_id.in_({row.vessel_id for row in rows}),
            AisPoint.observed_at.between(min(times), max(times)),
            AisPoint.status.in_((ACCEPTED, QUARANTINED)),
        )
        return [
            Existing(str(i), vessel, observed, lon, lat, status, reason)
            for i, vessel, observed, lon, lat, status, reason in self.session.execute(query)
        ]

    @staticmethod
    def _summary(parsed, rows, relabel) -> AisIntakeSummary:
        count = {s: sum(row.status == s for row in rows) for s in (ACCEPTED, DUPLICATE,
                                                                   QUARANTINED)}
        times = [row.observed_at for row in rows]
        return AisIntakeSummary(
            rows=len(parsed.rows) + len(parsed.rejected),
            accepted=count[ACCEPTED],
            duplicate=count[DUPLICATE],
            quarantined=count[QUARANTINED],
            rejected=len(parsed.rejected),
            relabelled=len(relabel),
            vessels=len({row.vessel_id for row in rows}),
            time_start=min(times) if times else None,
            time_end=max(times) if times else None,
            rejected_rows=[RejectedRow(line=n, reason=r) for n, r in parsed.rejected[:LISTED]],
        )
