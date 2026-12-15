"""The eight V3 entities (p13). Deletes are restricted: evidence is never removed by cascade.

Scores L, S, R0, F and R are compatibility indices, not probabilities. NULL means the evidence is
unavailable, which is different from zero.
"""

import uuid
from datetime import datetime
from enum import StrEnum

from atlas_science.decisions import DecisionState
from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, column_property, mapped_column

from atlas_api.jobs import JobState

NAMING = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}


class DataMode(StrEnum):
    REAL = "real"
    SYNTHETIC = "synthetic"
    MIXED = "mixed"


class AssetKind(StrEnum):
    """Input files of V3 p5. truth.json is deliberately not a kind: it never enters inference."""

    CASE = "case_json"
    SLICK = "slick_geojson"
    FORCING = "forcing_nc"
    AIS = "ais_csv"
    INSTALLATIONS = "installations_geojson"
    MANIFEST = "manifest_json"
    SAR = "sar_geotiff"  # M4.2 (P1)


class ReviewStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class AisStatus(StrEnum):
    ACCEPTED = "accepted"
    QUARANTINED = "quarantined"
    DUPLICATE = "duplicate"


class CandidateKind(StrEnum):
    VESSEL = "vessel"
    FIXED_SOURCE = "fixed_source"


def one_of(column: str, values: type[StrEnum]) -> str:
    return f"{column} IN ({', '.join(repr(item.value) for item in values)})"


def fraction(column: str) -> CheckConstraint:
    return CheckConstraint(f"{column} >= 0 AND {column} <= 1", name=f"{column}_fraction")


def within_wgs84(column: str) -> str:
    return (
        f"ST_XMin({column}) >= -180 AND ST_XMax({column}) <= 180 "
        f"AND ST_YMin({column}) >= -90 AND ST_YMax({column}) <= 90"
    )


def geometry(kind: str) -> Geometry:
    # Spatial indexes are declared explicitly so migrations show them.
    return Geometry(kind, srid=4326, spatial_index=False)


def gist(table: str, column: str) -> Index:
    return Index(f"ix_{table}_{column}_gist", column, postgresql_using="gist")


def same_case(column: str, target: str) -> ForeignKeyConstraint:
    """Composite key: the referenced row must belong to the same case."""
    return ForeignKeyConstraint(
        ["case_id", column], [f"{target}.case_id", f"{target}.id"], ondelete="RESTRICT"
    )


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map = {
        uuid.UUID: UUID(as_uuid=True),
        datetime: DateTime(timezone=True),
        dict: JSONB,
        list: JSONB,
    }


class Record(Base):
    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


def case_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("cases.id", ondelete="RESTRICT"))


class Case(Record):
    __tablename__ = "cases"

    title: Mapped[str] = mapped_column(String(200))
    data_mode: Mapped[str] = mapped_column(Text)
    observation_time: Mapped[datetime]
    horizon_hours: Mapped[float]
    bounding_box: Mapped[object | None] = mapped_column(geometry("POLYGON"))

    min_lon: Mapped[float | None] = column_property(func.ST_XMin(bounding_box.column))
    min_lat: Mapped[float | None] = column_property(func.ST_YMin(bounding_box.column))
    max_lon: Mapped[float | None] = column_property(func.ST_XMax(bounding_box.column))
    max_lat: Mapped[float | None] = column_property(func.ST_YMax(bounding_box.column))

    __table_args__ = (
        CheckConstraint("length(btrim(title)) > 0", name="title_not_blank"),
        CheckConstraint(one_of("data_mode", DataMode), name="data_mode"),
        CheckConstraint("horizon_hours > 0 AND horizon_hours <= 24", name="horizon"),
        CheckConstraint(within_wgs84("bounding_box"), name="bounding_box_wgs84"),
        Index("ix_cases_created_at_id", "created_at", "id"),
        gist("cases", "bounding_box"),
    )


class Asset(Record):
    __tablename__ = "assets"

    case_id: Mapped[uuid.UUID] = case_fk()
    kind: Mapped[str] = mapped_column(Text)
    data_mode: Mapped[str] = mapped_column(Text)
    storage_key: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    media_type: Mapped[str] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(Text)
    product_id: Mapped[str | None] = mapped_column(Text)
    license: Mapped[str | None] = mapped_column(Text)
    coverage: Mapped[dict | None]
    transforms: Mapped[list | None]

    __table_args__ = (
        UniqueConstraint("case_id", "id"),
        UniqueConstraint("case_id", "kind", "sha256"),
        UniqueConstraint("storage_key"),
        CheckConstraint(one_of("kind", AssetKind), name="kind"),
        CheckConstraint(one_of("data_mode", DataMode), name="data_mode"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_hex"),
        CheckConstraint("size_bytes >= 0", name="size"),
        CheckConstraint(
            r"storage_key <> '' AND left(storage_key, 1) <> '/' AND position('..' in storage_key) = 0"
            r" AND position(chr(92) in storage_key) = 0",
            name="storage_key_relative",
        ),
    )


class Slick(Record):
    __tablename__ = "slicks"

    case_id: Mapped[uuid.UUID] = case_fk()
    asset_id: Mapped[uuid.UUID]
    version: Mapped[int]
    geometry: Mapped[object] = mapped_column(geometry("GEOMETRY"))
    observed_at: Mapped[datetime]
    source: Mapped[str] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(Text, server_default=ReviewStatus.PENDING.value)
    review_notes: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None]
    metrics: Mapped[dict | None]

    __table_args__ = (
        same_case("asset_id", "assets"),
        UniqueConstraint("case_id", "id"),
        UniqueConstraint("case_id", "version"),
        CheckConstraint("version > 0", name="version"),
        CheckConstraint(
            "GeometryType(geometry) IN ('POLYGON', 'MULTIPOLYGON')", name="geometry_type"
        ),
        CheckConstraint(
            "NOT ST_IsEmpty(geometry) AND ST_IsValid(geometry) AND ST_Area(geometry) > 0",
            name="geometry_valid",
        ),
        CheckConstraint(within_wgs84("geometry"), name="geometry_wgs84"),
        CheckConstraint(one_of("review_status", ReviewStatus), name="review_status"),
        CheckConstraint(
            "(review_status = 'pending') = (reviewed_at IS NULL)", name="review_time"
        ),
        gist("slicks", "geometry"),
    )


class AisPoint(Record):
    """Observations are append-only; conflicting and duplicate rows are kept and labelled."""

    __tablename__ = "ais_points"

    case_id: Mapped[uuid.UUID] = case_fk()
    asset_id: Mapped[uuid.UUID]
    vessel_id: Mapped[str] = mapped_column(Text)
    observed_at: Mapped[datetime]
    position: Mapped[object | None] = mapped_column(geometry("POINT"))
    sog_knots: Mapped[float | None]
    cog_degrees: Mapped[float | None]
    source_id: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    quarantine_reason: Mapped[str | None] = mapped_column(Text)
    raw_record: Mapped[dict | None]

    __table_args__ = (
        same_case("asset_id", "assets"),
        CheckConstraint("length(btrim(vessel_id)) > 0", name="vessel_id_not_blank"),
        CheckConstraint(one_of("status", AisStatus), name="status"),
        CheckConstraint("status <> 'accepted' OR position IS NOT NULL", name="accepted_position"),
        CheckConstraint(
            "status <> 'quarantined' OR quarantine_reason IS NOT NULL", name="quarantine_reason"
        ),
        CheckConstraint(within_wgs84("position"), name="position_wgs84"),
        CheckConstraint("sog_knots >= 0 AND sog_knots < 'Infinity'", name="sog"),
        CheckConstraint("cog_degrees >= 0 AND cog_degrees < 360", name="cog"),
        Index("ix_ais_points_case_vessel_time", "case_id", "vessel_id", "observed_at"),
        Index(
            "uq_ais_points_accepted",
            "case_id",
            "vessel_id",
            "observed_at",
            unique=True,
            postgresql_where=text("status = 'accepted'"),
        ),
        gist("ais_points", "position"),
    )


class Run(Record):
    """Configuration and inputs are immutable snapshots (database trigger).

    A NULL decision_state means no decision has been computed. It is not UNKNOWN_SOURCE.
    """

    __tablename__ = "runs"

    case_id: Mapped[uuid.UUID] = case_fk()
    slick_id: Mapped[uuid.UUID]
    config: Mapped[dict]
    config_schema_version: Mapped[str] = mapped_column(Text)
    config_hash: Mapped[str] = mapped_column(String(64))
    input_snapshot: Mapped[dict]
    input_hash: Mapped[str] = mapped_column(String(64))
    seed: Mapped[int] = mapped_column(BigInteger)
    code_commit: Mapped[str | None] = mapped_column(Text)
    dependency_versions: Mapped[dict | None]
    decision_state: Mapped[str | None] = mapped_column(Text)
    reason_codes: Mapped[list] = mapped_column(server_default=text("'[]'::jsonb"))
    decided_at: Mapped[datetime | None]
    quality: Mapped[dict | None]
    summary: Mapped[dict | None]

    __table_args__ = (
        same_case("slick_id", "slicks"),
        UniqueConstraint("case_id", "id"),
        CheckConstraint("config_hash ~ '^[0-9a-f]{64}$'", name="config_hash_hex"),
        CheckConstraint("input_hash ~ '^[0-9a-f]{64}$'", name="input_hash_hex"),
        CheckConstraint(one_of("decision_state", DecisionState), name="decision_state"),
        CheckConstraint("(decision_state IS NULL) = (decided_at IS NULL)", name="decision_time"),
        CheckConstraint("jsonb_typeof(reason_codes) = 'array'", name="reason_codes_array"),
        CheckConstraint(
            "CASE WHEN decision_state IS NULL THEN reason_codes = '[]'::jsonb"
            " WHEN decision_state = 'SUPPORTED_LEADS' THEN true"
            " ELSE jsonb_array_length(reason_codes) > 0 END",
            name="reasons_match_decision",
        ),
        Index("ix_runs_case_id_created_at", "case_id", "created_at"),
    )


class Job(Record):
    __tablename__ = "jobs"

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="RESTRICT"))
    state: Mapped[str] = mapped_column(Text, server_default=JobState.QUEUED.value)
    stage: Mapped[str | None] = mapped_column(Text)
    counters: Mapped[dict | None]
    error_code: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    cancel_requested: Mapped[bool] = mapped_column(server_default=text("false"))
    timeout_seconds: Mapped[int | None]
    attempt: Mapped[int] = mapped_column(server_default=text("1"))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

    __table_args__ = (
        CheckConstraint(one_of("state", JobState), name="state"),
        CheckConstraint("state <> 'FAILED' OR error_code IS NOT NULL", name="failure_reason"),
        CheckConstraint("timeout_seconds > 0", name="timeout"),
        CheckConstraint("attempt > 0", name="attempt"),
        Index("ix_jobs_run_id", "run_id"),
        Index(
            "uq_jobs_active_run",
            "run_id",
            unique=True,
            postgresql_where=text("state IN ('QUEUED', 'RUNNING')"),
        ),
    )


class Candidate(Record):
    """Preliminary (L, S, R0) and forward (F, R) evidence are stored separately."""

    __tablename__ = "candidates"

    case_id: Mapped[uuid.UUID] = case_fk()
    run_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(Text)
    vessel_id: Mapped[str | None] = mapped_column(Text)
    installation_ref: Mapped[str | None] = mapped_column(Text)
    peak_fit: Mapped[float | None]
    support_fit: Mapped[float | None]
    preliminary_score: Mapped[float | None]
    forward_median_iou: Mapped[float | None]
    final_score: Mapped[float | None]
    peak_time: Mapped[datetime | None]
    local_coverage: Mapped[float | None]
    global_coverage: Mapped[float | None]
    eligible_bins: Mapped[int | None]
    total_bins: Mapped[int | None]
    fit_series: Mapped[list | None]
    forward_metrics: Mapped[dict | None]
    anomalies: Mapped[list | None]
    evidence: Mapped[dict | None]

    __table_args__ = (
        same_case("run_id", "runs"),
        CheckConstraint(one_of("kind", CandidateKind), name="kind"),
        CheckConstraint(
            "CASE kind WHEN 'vessel' THEN vessel_id IS NOT NULL AND installation_ref IS NULL"
            " ELSE installation_ref IS NOT NULL AND vessel_id IS NULL END",
            name="identity",
        ),
        fraction("peak_fit"),
        fraction("support_fit"),
        fraction("preliminary_score"),
        fraction("forward_median_iou"),
        fraction("final_score"),
        fraction("local_coverage"),
        fraction("global_coverage"),
        CheckConstraint(
            "final_score IS NULL OR"
            " (preliminary_score IS NOT NULL AND forward_median_iou IS NOT NULL)",
            name="final_needs_both",
        ),
        CheckConstraint(
            "eligible_bins >= 0 AND total_bins >= 0 AND eligible_bins <= total_bins", name="bins"
        ),
        Index(
            "uq_candidates_run_vessel",
            "run_id",
            "vessel_id",
            unique=True,
            postgresql_where=text("vessel_id IS NOT NULL"),
        ),
        Index(
            "uq_candidates_run_installation",
            "run_id",
            "installation_ref",
            unique=True,
            postgresql_where=text("installation_ref IS NOT NULL"),
        ),
        Index("ix_candidates_case_id_run_id", "case_id", "run_id"),
    )


class AuditEvent(Record):
    """Append-only (database trigger)."""

    __tablename__ = "audit_events"

    case_id: Mapped[uuid.UUID] = case_fk()
    run_id: Mapped[uuid.UUID | None]
    slick_id: Mapped[uuid.UUID | None]
    event_type: Mapped[str] = mapped_column(Text)
    details: Mapped[dict | None]

    __table_args__ = (
        same_case("run_id", "runs"),
        same_case("slick_id", "slicks"),
        CheckConstraint("length(btrim(event_type)) > 0", name="event_type_not_blank"),
        Index("ix_audit_events_case_id_created_at", "case_id", "created_at"),
    )
