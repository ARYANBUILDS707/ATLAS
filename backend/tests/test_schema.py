"""Migration and schema inspection on disposable databases."""

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

pytestmark = pytest.mark.integration

DOMAIN = ("cases", "assets", "slicks", "ais_points", "runs", "jobs", "candidates", "audit_events")


def rows(databases, name, sql):
    engine = create_engine(databases.url(name), poolclass=NullPool)
    with engine.connect() as connection:
        result = [tuple(row) for row in connection.execute(text(sql))]
    engine.dispose()
    return result


def test_eight_tables_with_uuid_keys_and_aware_timestamps(databases, migrated):
    columns = rows(databases, migrated,
        "SELECT table_name, column_name, udt_name FROM information_schema.columns"
        " WHERE table_schema = 'public'")
    types = {(table, column): udt for table, column, udt in columns}
    for table in DOMAIN:
        assert types[table, "id"] == "uuid"
        assert types[table, "created_at"] == "timestamptz"
    assert "timestamp" not in set(types.values())  # no naive timestamps anywhere
    assert types["ais_points", "vessel_id"] == "text"
    assert types["runs", "config"] == "jsonb"


def test_geometry_types_and_srid(databases, migrated):
    found = rows(databases, migrated,
        "SELECT f_table_name, f_geometry_column, type, srid FROM geometry_columns"
        " WHERE f_table_schema = 'public' ORDER BY 1")
    assert found == [
        ("ais_points", "position", "POINT", 4326),
        ("cases", "bounding_box", "POLYGON", 4326),
        ("slicks", "geometry", "GEOMETRY", 4326),
    ]


def test_spatial_and_temporal_indexes(databases, migrated):
    indexes = dict(rows(databases, migrated,
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'"))
    for name in ("ix_cases_bounding_box_gist", "ix_slicks_geometry_gist",
                 "ix_ais_points_position_gist"):
        assert "USING gist" in indexes[name]
    assert "(case_id, vessel_id, observed_at)" in indexes["ix_ais_points_case_vessel_time"]
    accepted = indexes["uq_ais_points_accepted"]
    assert accepted.startswith("CREATE UNIQUE INDEX") and "status = 'accepted'" in accepted
    assert "(created_at, id)" in indexes["ix_cases_created_at_id"]


def test_all_domain_foreign_keys_restrict_deletes(databases, migrated):
    actions = rows(databases, migrated,
        "SELECT conname, confdeltype FROM pg_constraint"
        " WHERE contype = 'f' AND connamespace = 'public'::regnamespace")
    assert actions and {action for _, action in actions} == {"r"}


PROTECTED = """
SELECT c.table_schema, c.table_name, c.column_name, c.udt_name
FROM information_schema.columns c
WHERE c.table_schema IN ('tiger', 'topology') OR c.table_name = 'spatial_ref_sys'
ORDER BY 1, 2, 3
"""
EXTENSIONS = "SELECT extname, extversion FROM pg_extension ORDER BY 1"
TRIGGER_FUNCTIONS = "SELECT proname FROM pg_proc WHERE proname LIKE 'atlas\\_%' ORDER BY 1"


def test_downgrade_and_reupgrade_leave_postgis_objects_untouched(databases):
    name = databases.create()
    config = databases.alembic(name)

    def protected():
        return (
            rows(databases, name, PROTECTED),
            rows(databases, name, EXTENSIONS),
            rows(databases, name, "SELECT count(*) FROM spatial_ref_sys"),
        )

    def domain_tables():
        found = rows(databases, name,
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        return {table for (table,) in found} & set(DOMAIN)

    before = protected()
    assert len(before[0]) > 100  # tiger and topology really are present
    for expected, action in (
        (set(DOMAIN), lambda: command.upgrade(config, "head")),
        (set(), lambda: command.downgrade(config, "0001")),
        (set(DOMAIN), lambda: command.upgrade(config, "head")),
    ):
        action()
        assert domain_tables() == expected
        assert protected() == before
        assert len(rows(databases, name, TRIGGER_FUNCTIONS)) == (5 if expected else 0)
    command.check(config)
