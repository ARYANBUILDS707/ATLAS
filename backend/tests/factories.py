"""Minimal rows for constraint tests. Values are arbitrary test input, not scientific data."""

import uuid
from datetime import UTC, datetime

from atlas_api.models import Asset, Case, Run, Slick

WHEN = datetime(2026, 1, 1, 12, tzinfo=UTC)
SQUARE = "SRID=4326;POLYGON((72 15, 72.1 15, 72.1 15.1, 72 15.1, 72 15))"


def add(db, row):
    db.add(row)
    db.flush()
    return row


def case(db, **values) -> Case:
    values = {"title": "t", "data_mode": "synthetic", "observation_time": WHEN,
              "horizon_hours": 12, **values}
    return add(db, Case(**values))


def asset(db, owner: Case, **values) -> Asset:
    values = {"case_id": owner.id, "kind": "slick_geojson", "data_mode": "synthetic",
              "storage_key": f"test/{uuid.uuid4()}", "sha256": uuid.uuid4().hex * 2,
              "size_bytes": 1, "media_type": "application/geo+json", **values}
    return add(db, Asset(**values))


def slick(db, owner: Case, source: Asset | None = None, **values) -> Slick:
    values = {"case_id": owner.id, "asset_id": (source or asset(db, owner)).id, "version": 1,
              "geometry": SQUARE, "observed_at": WHEN, "source": "test", **values}
    return add(db, Slick(**values))


def run(db, owner: Case, observed: Slick | None = None, **values) -> Run:
    values = {"case_id": owner.id, "slick_id": (observed or slick(db, owner)).id,
              "config": {}, "config_schema_version": "1.1", "config_hash": "a" * 64,
              "input_snapshot": {}, "input_hash": "b" * 64, "seed": 1, **values}
    return add(db, Run(**values))
