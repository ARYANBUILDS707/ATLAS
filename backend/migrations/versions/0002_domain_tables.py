"""Domain tables: the eight V3 entities (p13).

Adds triggers Alembic cannot autogenerate: AIS observations, audit events and run snapshots are
preserved. Downgrade drops only what this revision created.

Revision ID: 0002
Revises: 0001
"""

from alembic import op
import sqlalchemy as sa
from geoalchemy2 import Geometry
from sqlalchemy.dialects import postgresql

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


# Position is compared as EWKB so that no precision is lost.
PRESERVATION = """
CREATE FUNCTION atlas_preserve_record() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% rows cannot be changed or deleted', TG_TABLE_NAME
        USING ERRCODE = 'restrict_violation';
END $$;

CREATE FUNCTION atlas_preserve_ais() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' OR
       ROW(OLD.id, OLD.case_id, OLD.asset_id, OLD.vessel_id, OLD.observed_at,
           ST_AsEWKB(OLD.position), OLD.sog_knots, OLD.cog_degrees, OLD.source_id,
           OLD.raw_record, OLD.created_at)
       IS DISTINCT FROM
       ROW(NEW.id, NEW.case_id, NEW.asset_id, NEW.vessel_id, NEW.observed_at,
           ST_AsEWKB(NEW.position), NEW.sog_knots, NEW.cog_degrees, NEW.source_id,
           NEW.raw_record, NEW.created_at)
    THEN
        RAISE EXCEPTION 'AIS observations cannot be overwritten or deleted'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION atlas_preserve_run_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' OR
       ROW(OLD.id, OLD.case_id, OLD.slick_id, OLD.config, OLD.config_schema_version,
           OLD.config_hash, OLD.input_snapshot, OLD.input_hash, OLD.seed, OLD.created_at)
       IS DISTINCT FROM
       ROW(NEW.id, NEW.case_id, NEW.slick_id, NEW.config, NEW.config_schema_version,
           NEW.config_hash, NEW.input_snapshot, NEW.input_hash, NEW.seed, NEW.created_at)
    THEN
        RAISE EXCEPTION 'run configuration and input snapshots are immutable'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END $$;
"""

TRIGGERS = {
    "audit_events": "atlas_preserve_record",
    "ais_points": "atlas_preserve_ais",
    "runs": "atlas_preserve_run_snapshot",
}


def upgrade() -> None:
    op.create_table('cases',
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('data_mode', sa.Text(), nullable=False),
    sa.Column('observation_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('horizon_hours', sa.Double(), nullable=False),
    sa.Column('bounding_box', Geometry(geometry_type='POLYGON', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("data_mode IN ('real', 'synthetic', 'mixed')", name=op.f('ck_cases_data_mode')),
    sa.CheckConstraint('ST_XMin(bounding_box) >= -180 AND ST_XMax(bounding_box) <= 180 AND ST_YMin(bounding_box) >= -90 AND ST_YMax(bounding_box) <= 90', name=op.f('ck_cases_bounding_box_wgs84')),
    sa.CheckConstraint('horizon_hours > 0 AND horizon_hours <= 24', name=op.f('ck_cases_horizon')),
    sa.CheckConstraint('length(btrim(title)) > 0', name=op.f('ck_cases_title_not_blank')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_cases'))
    )
    op.create_index('ix_cases_bounding_box_gist', 'cases', ['bounding_box'], unique=False, postgresql_using='gist')
    op.create_index('ix_cases_created_at_id', 'cases', ['created_at', 'id'], unique=False)
    op.create_table('assets',
    sa.Column('case_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('data_mode', sa.Text(), nullable=False),
    sa.Column('storage_key', sa.Text(), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('size_bytes', sa.BigInteger(), nullable=False),
    sa.Column('media_type', sa.Text(), nullable=False),
    sa.Column('provider', sa.Text(), nullable=True),
    sa.Column('product_id', sa.Text(), nullable=True),
    sa.Column('license', sa.Text(), nullable=True),
    sa.Column('coverage', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('transforms', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("data_mode IN ('real', 'synthetic', 'mixed')", name=op.f('ck_assets_data_mode')),
    sa.CheckConstraint("kind IN ('case_json', 'slick_geojson', 'forcing_nc', 'ais_csv', 'installations_geojson', 'manifest_json')", name=op.f('ck_assets_kind')),
    sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f('ck_assets_sha256_hex')),
    sa.CheckConstraint("storage_key <> '' AND left(storage_key, 1) <> '/' AND position('..' in storage_key) = 0 AND position(chr(92) in storage_key) = 0", name=op.f('ck_assets_storage_key_relative')),
    sa.CheckConstraint('size_bytes >= 0', name=op.f('ck_assets_size')),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], name=op.f('fk_assets_case_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_assets')),
    sa.UniqueConstraint('case_id', 'id', name=op.f('uq_assets_case_id_id')),
    sa.UniqueConstraint('case_id', 'kind', 'sha256', name=op.f('uq_assets_case_id_kind_sha256')),
    sa.UniqueConstraint('storage_key', name=op.f('uq_assets_storage_key'))
    )
    op.create_table('ais_points',
    sa.Column('case_id', sa.UUID(), nullable=False),
    sa.Column('asset_id', sa.UUID(), nullable=False),
    sa.Column('vessel_id', sa.Text(), nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('position', Geometry(geometry_type='POINT', srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry'), nullable=True),
    sa.Column('sog_knots', sa.Double(), nullable=True),
    sa.Column('cog_degrees', sa.Double(), nullable=True),
    sa.Column('source_id', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('quarantine_reason', sa.Text(), nullable=True),
    sa.Column('raw_record', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("sog_knots >= 0 AND sog_knots < 'Infinity'", name=op.f('ck_ais_points_sog')),
    sa.CheckConstraint("status <> 'accepted' OR position IS NOT NULL", name=op.f('ck_ais_points_accepted_position')),
    sa.CheckConstraint("status <> 'quarantined' OR quarantine_reason IS NOT NULL", name=op.f('ck_ais_points_quarantine_reason')),
    sa.CheckConstraint("status IN ('accepted', 'quarantined', 'duplicate')", name=op.f('ck_ais_points_status')),
    sa.CheckConstraint('ST_XMin(position) >= -180 AND ST_XMax(position) <= 180 AND ST_YMin(position) >= -90 AND ST_YMax(position) <= 90', name=op.f('ck_ais_points_position_wgs84')),
    sa.CheckConstraint('cog_degrees >= 0 AND cog_degrees < 360', name=op.f('ck_ais_points_cog')),
    sa.CheckConstraint('length(btrim(vessel_id)) > 0', name=op.f('ck_ais_points_vessel_id_not_blank')),
    sa.ForeignKeyConstraint(['case_id', 'asset_id'], ['assets.case_id', 'assets.id'], name=op.f('fk_ais_points_case_id_asset_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], name=op.f('fk_ais_points_case_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_ais_points'))
    )
    op.create_index('ix_ais_points_case_vessel_time', 'ais_points', ['case_id', 'vessel_id', 'observed_at'], unique=False)
    op.create_index('ix_ais_points_position_gist', 'ais_points', ['position'], unique=False, postgresql_using='gist')
    op.create_index('uq_ais_points_accepted', 'ais_points', ['case_id', 'vessel_id', 'observed_at'], unique=True, postgresql_where=sa.text("status = 'accepted'"))
    op.create_table('slicks',
    sa.Column('case_id', sa.UUID(), nullable=False),
    sa.Column('asset_id', sa.UUID(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('geometry', Geometry(srid=4326, dimension=2, spatial_index=False, from_text='ST_GeomFromEWKT', name='geometry', nullable=False), nullable=False),
    sa.Column('observed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('source', sa.Text(), nullable=False),
    sa.Column('review_status', sa.Text(), server_default='pending', nullable=False),
    sa.Column('review_notes', sa.Text(), nullable=True),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(review_status = 'pending') = (reviewed_at IS NULL)", name=op.f('ck_slicks_review_time')),
    sa.CheckConstraint("GeometryType(geometry) IN ('POLYGON', 'MULTIPOLYGON')", name=op.f('ck_slicks_geometry_type')),
    sa.CheckConstraint("review_status IN ('pending', 'accepted', 'rejected')", name=op.f('ck_slicks_review_status')),
    sa.CheckConstraint('NOT ST_IsEmpty(geometry) AND ST_IsValid(geometry) AND ST_Area(geometry) > 0', name=op.f('ck_slicks_geometry_valid')),
    sa.CheckConstraint('ST_XMin(geometry) >= -180 AND ST_XMax(geometry) <= 180 AND ST_YMin(geometry) >= -90 AND ST_YMax(geometry) <= 90', name=op.f('ck_slicks_geometry_wgs84')),
    sa.CheckConstraint('version > 0', name=op.f('ck_slicks_version')),
    sa.ForeignKeyConstraint(['case_id', 'asset_id'], ['assets.case_id', 'assets.id'], name=op.f('fk_slicks_case_id_asset_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], name=op.f('fk_slicks_case_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_slicks')),
    sa.UniqueConstraint('case_id', 'id', name=op.f('uq_slicks_case_id_id')),
    sa.UniqueConstraint('case_id', 'version', name=op.f('uq_slicks_case_id_version'))
    )
    op.create_index('ix_slicks_geometry_gist', 'slicks', ['geometry'], unique=False, postgresql_using='gist')
    op.create_table('runs',
    sa.Column('case_id', sa.UUID(), nullable=False),
    sa.Column('slick_id', sa.UUID(), nullable=False),
    sa.Column('config', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('config_schema_version', sa.Text(), nullable=False),
    sa.Column('config_hash', sa.String(length=64), nullable=False),
    sa.Column('input_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('input_hash', sa.String(length=64), nullable=False),
    sa.Column('seed', sa.BigInteger(), nullable=False),
    sa.Column('code_commit', sa.Text(), nullable=True),
    sa.Column('dependency_versions', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('decision_state', sa.Text(), nullable=True),
    sa.Column('reason_codes', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('quality', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('summary', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("CASE WHEN decision_state IS NULL THEN reason_codes = '[]'::jsonb WHEN decision_state = 'SUPPORTED_LEADS' THEN true ELSE jsonb_array_length(reason_codes) > 0 END", name=op.f('ck_runs_reasons_match_decision')),
    sa.CheckConstraint("config_hash ~ '^[0-9a-f]{64}$'", name=op.f('ck_runs_config_hash_hex')),
    sa.CheckConstraint("decision_state IN ('BLOCKED', 'UNKNOWN_SOURCE', 'AMBIGUOUS', 'SUPPORTED_LEADS')", name=op.f('ck_runs_decision_state')),
    sa.CheckConstraint("input_hash ~ '^[0-9a-f]{64}$'", name=op.f('ck_runs_input_hash_hex')),
    sa.CheckConstraint("jsonb_typeof(reason_codes) = 'array'", name=op.f('ck_runs_reason_codes_array')),
    sa.CheckConstraint('(decision_state IS NULL) = (decided_at IS NULL)', name=op.f('ck_runs_decision_time')),
    sa.ForeignKeyConstraint(['case_id', 'slick_id'], ['slicks.case_id', 'slicks.id'], name=op.f('fk_runs_case_id_slick_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], name=op.f('fk_runs_case_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_runs')),
    sa.UniqueConstraint('case_id', 'id', name=op.f('uq_runs_case_id_id'))
    )
    op.create_index('ix_runs_case_id_created_at', 'runs', ['case_id', 'created_at'], unique=False)
    op.create_table('audit_events',
    sa.Column('case_id', sa.UUID(), nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=True),
    sa.Column('slick_id', sa.UUID(), nullable=True),
    sa.Column('event_type', sa.Text(), nullable=False),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('length(btrim(event_type)) > 0', name=op.f('ck_audit_events_event_type_not_blank')),
    sa.ForeignKeyConstraint(['case_id', 'run_id'], ['runs.case_id', 'runs.id'], name=op.f('fk_audit_events_case_id_run_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['case_id', 'slick_id'], ['slicks.case_id', 'slicks.id'], name=op.f('fk_audit_events_case_id_slick_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], name=op.f('fk_audit_events_case_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_events'))
    )
    op.create_index('ix_audit_events_case_id_created_at', 'audit_events', ['case_id', 'created_at'], unique=False)
    op.create_table('candidates',
    sa.Column('case_id', sa.UUID(), nullable=False),
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('vessel_id', sa.Text(), nullable=True),
    sa.Column('installation_ref', sa.Text(), nullable=True),
    sa.Column('peak_fit', sa.Double(), nullable=True),
    sa.Column('support_fit', sa.Double(), nullable=True),
    sa.Column('preliminary_score', sa.Double(), nullable=True),
    sa.Column('forward_median_iou', sa.Double(), nullable=True),
    sa.Column('final_score', sa.Double(), nullable=True),
    sa.Column('peak_time', sa.DateTime(timezone=True), nullable=True),
    sa.Column('local_coverage', sa.Double(), nullable=True),
    sa.Column('global_coverage', sa.Double(), nullable=True),
    sa.Column('eligible_bins', sa.Integer(), nullable=True),
    sa.Column('total_bins', sa.Integer(), nullable=True),
    sa.Column('fit_series', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('forward_metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('anomalies', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('evidence', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("CASE kind WHEN 'vessel' THEN vessel_id IS NOT NULL AND installation_ref IS NULL ELSE installation_ref IS NOT NULL AND vessel_id IS NULL END", name=op.f('ck_candidates_identity')),
    sa.CheckConstraint("kind IN ('vessel', 'fixed_source')", name=op.f('ck_candidates_kind')),
    sa.CheckConstraint('eligible_bins >= 0 AND total_bins >= 0 AND eligible_bins <= total_bins', name=op.f('ck_candidates_bins')),
    sa.CheckConstraint('final_score >= 0 AND final_score <= 1', name=op.f('ck_candidates_final_score_fraction')),
    sa.CheckConstraint('final_score IS NULL OR (preliminary_score IS NOT NULL AND forward_median_iou IS NOT NULL)', name=op.f('ck_candidates_final_needs_both')),
    sa.CheckConstraint('forward_median_iou >= 0 AND forward_median_iou <= 1', name=op.f('ck_candidates_forward_median_iou_fraction')),
    sa.CheckConstraint('global_coverage >= 0 AND global_coverage <= 1', name=op.f('ck_candidates_global_coverage_fraction')),
    sa.CheckConstraint('local_coverage >= 0 AND local_coverage <= 1', name=op.f('ck_candidates_local_coverage_fraction')),
    sa.CheckConstraint('peak_fit >= 0 AND peak_fit <= 1', name=op.f('ck_candidates_peak_fit_fraction')),
    sa.CheckConstraint('preliminary_score >= 0 AND preliminary_score <= 1', name=op.f('ck_candidates_preliminary_score_fraction')),
    sa.CheckConstraint('support_fit >= 0 AND support_fit <= 1', name=op.f('ck_candidates_support_fit_fraction')),
    sa.ForeignKeyConstraint(['case_id', 'run_id'], ['runs.case_id', 'runs.id'], name=op.f('fk_candidates_case_id_run_id'), ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['case_id'], ['cases.id'], name=op.f('fk_candidates_case_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_candidates'))
    )
    op.create_index('ix_candidates_case_id_run_id', 'candidates', ['case_id', 'run_id'], unique=False)
    op.create_index('uq_candidates_run_installation', 'candidates', ['run_id', 'installation_ref'], unique=True, postgresql_where=sa.text('installation_ref IS NOT NULL'))
    op.create_index('uq_candidates_run_vessel', 'candidates', ['run_id', 'vessel_id'], unique=True, postgresql_where=sa.text('vessel_id IS NOT NULL'))
    op.create_table('jobs',
    sa.Column('run_id', sa.UUID(), nullable=False),
    sa.Column('state', sa.Text(), server_default='QUEUED', nullable=False),
    sa.Column('stage', sa.Text(), nullable=True),
    sa.Column('counters', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('error_code', sa.Text(), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('cancel_requested', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('timeout_seconds', sa.Integer(), nullable=True),
    sa.Column('attempt', sa.Integer(), server_default=sa.text('1'), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("state <> 'FAILED' OR error_code IS NOT NULL", name=op.f('ck_jobs_failure_reason')),
    sa.CheckConstraint("state IN ('QUEUED', 'RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED')", name=op.f('ck_jobs_state')),
    sa.CheckConstraint('attempt > 0', name=op.f('ck_jobs_attempt')),
    sa.CheckConstraint('timeout_seconds > 0', name=op.f('ck_jobs_timeout')),
    sa.ForeignKeyConstraint(['run_id'], ['runs.id'], name=op.f('fk_jobs_run_id'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_jobs'))
    )
    op.create_index('ix_jobs_run_id', 'jobs', ['run_id'], unique=False)
    op.create_index('uq_jobs_active_run', 'jobs', ['run_id'], unique=True, postgresql_where=sa.text("state IN ('QUEUED', 'RUNNING')"))

    op.execute(PRESERVATION)
    for table, function in TRIGGERS.items():
        op.execute(
            f"CREATE TRIGGER {function} BEFORE UPDATE OR DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {function}()"
        )


def downgrade() -> None:
    op.drop_index('uq_jobs_active_run', table_name='jobs', postgresql_where=sa.text("state IN ('QUEUED', 'RUNNING')"))
    op.drop_index('ix_jobs_run_id', table_name='jobs')
    op.drop_table('jobs')
    op.drop_index('uq_candidates_run_vessel', table_name='candidates', postgresql_where=sa.text('vessel_id IS NOT NULL'))
    op.drop_index('uq_candidates_run_installation', table_name='candidates', postgresql_where=sa.text('installation_ref IS NOT NULL'))
    op.drop_index('ix_candidates_case_id_run_id', table_name='candidates')
    op.drop_table('candidates')
    op.drop_index('ix_audit_events_case_id_created_at', table_name='audit_events')
    op.drop_table('audit_events')
    op.drop_index('ix_runs_case_id_created_at', table_name='runs')
    op.drop_table('runs')
    op.drop_index('ix_slicks_geometry_gist', table_name='slicks', postgresql_using='gist')
    op.drop_table('slicks')
    op.drop_index('uq_ais_points_accepted', table_name='ais_points', postgresql_where=sa.text("status = 'accepted'"))
    op.drop_index('ix_ais_points_position_gist', table_name='ais_points', postgresql_using='gist')
    op.drop_index('ix_ais_points_case_vessel_time', table_name='ais_points')
    op.drop_table('ais_points')
    op.drop_table('assets')
    op.drop_index('ix_cases_created_at_id', table_name='cases')
    op.drop_index('ix_cases_bounding_box_gist', table_name='cases', postgresql_using='gist')
    op.drop_table('cases')
    for function in TRIGGERS.values():
        op.execute(f"DROP FUNCTION {function}()")
