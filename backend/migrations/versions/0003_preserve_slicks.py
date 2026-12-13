"""Preserve stored observations: asset rows are immutable, and so is everything about a slick
except its review fields.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Geometry is compared as EWKB so that no precision is lost. Metrics may be filled in once.
PRESERVE_SLICK = """
CREATE FUNCTION atlas_preserve_slick() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' OR
       ROW(OLD.id, OLD.case_id, OLD.asset_id, OLD.version, ST_AsEWKB(OLD.geometry),
           OLD.observed_at, OLD.source, OLD.created_at)
       IS DISTINCT FROM
       ROW(NEW.id, NEW.case_id, NEW.asset_id, NEW.version, ST_AsEWKB(NEW.geometry),
           NEW.observed_at, NEW.source, NEW.created_at)
       OR (OLD.metrics IS NOT NULL AND OLD.metrics IS DISTINCT FROM NEW.metrics)
    THEN
        RAISE EXCEPTION 'slick observations cannot be overwritten or deleted'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END $$
"""


def upgrade() -> None:
    op.execute(PRESERVE_SLICK)
    op.execute(
        "CREATE TRIGGER atlas_preserve_slick BEFORE UPDATE OR DELETE ON slicks "
        "FOR EACH ROW EXECUTE FUNCTION atlas_preserve_slick()"
    )
    op.execute(
        "CREATE TRIGGER atlas_preserve_record BEFORE UPDATE OR DELETE ON assets "
        "FOR EACH ROW EXECUTE FUNCTION atlas_preserve_record()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER atlas_preserve_record ON assets")
    op.execute("DROP TRIGGER atlas_preserve_slick ON slicks")
    op.execute("DROP FUNCTION atlas_preserve_slick()")
