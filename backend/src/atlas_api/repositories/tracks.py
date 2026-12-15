"""Accepted AIS observations of the vessels relevant to a domain and time window (V3 p10)."""

import hashlib
import uuid
from datetime import datetime, timedelta

from atlas_science.interfaces import AisRecord
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from atlas_api.models import AisPoint, Asset

# A vessel is relevant if it reported inside the envelope, or if a supported segment between two
# consecutive reports crosses it even though both ends are outside.
RELEVANT = text("""
WITH envelope AS (
    SELECT ST_MakeEnvelope(:min_lon, :min_lat, :max_lon, :max_lat, 4326) AS area
), steps AS (
    SELECT vessel_id, observed_at, position,
           lead(position) OVER w AS next_position, lead(observed_at) OVER w AS next_at
    FROM ais_points
    WHERE case_id = :case_id AND status = 'accepted' AND observed_at BETWEEN :low AND :high
    WINDOW w AS (PARTITION BY vessel_id ORDER BY observed_at)
), relevant AS (
    SELECT vessel_id FROM ais_points, envelope
    WHERE case_id = :case_id AND status = 'accepted' AND observed_at BETWEEN :low AND :high
      AND position && area
    UNION
    SELECT vessel_id FROM steps, envelope
    WHERE next_at - observed_at <= :gap
      AND ST_Intersects(ST_MakeLine(position, next_position), area)
)
SELECT p.id, p.vessel_id, p.observed_at, ST_X(p.position), ST_Y(p.position),
       p.sog_knots, p.cog_degrees, p.source_id, p.asset_id
FROM ais_points p JOIN relevant USING (vessel_id)
WHERE p.case_id = :case_id AND p.status = 'accepted' AND p.observed_at BETWEEN :low AND :high
ORDER BY p.vessel_id, p.observed_at
""")


def relevant_tracks(
    session: Session,
    case_id: uuid.UUID,
    envelope: tuple[float, float, float, float],
    start: datetime,
    end: datetime,
    max_gap: timedelta,
) -> tuple[list[AisRecord], set[uuid.UUID]]:
    """(records including bracketing reports, IDs of the source assets). One query."""
    rows = session.execute(RELEVANT, {
        "case_id": case_id,
        **dict(zip(("min_lon", "min_lat", "max_lon", "max_lat"), envelope, strict=True)),
        "low": start - max_gap,
        "high": end + max_gap,
        "gap": max_gap,
    }).all()
    records = [
        AisRecord(vessel, observed, lon, lat, sog, cog, source, str(point_id))
        for point_id, vessel, observed, lon, lat, sog, cog, source, _ in rows
    ]
    return records, {row[-1] for row in rows}


def label_counts(session: Session, case_id: uuid.UUID) -> dict[str, int]:
    query = select(AisPoint.status, func.count()).where(AisPoint.case_id == case_id)
    return {status: count for status, count in session.execute(query.group_by(AisPoint.status))}


def asset_hashes(session: Session, case_id: uuid.UUID, ids: set[uuid.UUID]) -> dict[str, str]:
    query = select(Asset.id, Asset.sha256).where(Asset.case_id == case_id, Asset.id.in_(ids))
    return {str(i): digest for i, digest in session.execute(query)}


def accepted_digest(session: Session, case_id: uuid.UUID) -> str:
    """Identifies the set of accepted observations: observations never change, only their label."""
    query = select(AisPoint.id).where(AisPoint.case_id == case_id, AisPoint.status == "accepted")
    digest = hashlib.sha256()
    for point_id in session.scalars(query.order_by(AisPoint.id).execution_options(yield_per=5000)):
        digest.update(point_id.bytes)
    return digest.hexdigest()
