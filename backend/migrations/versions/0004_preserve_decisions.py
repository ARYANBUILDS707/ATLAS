"""A published scientific decision cannot be changed (D31).

Runs stay editable otherwise (summary, quality) and a pending run can be decided once.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

PRESERVE_DECISION = """
CREATE FUNCTION atlas_preserve_decision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.decision_state IS NOT NULL AND
       ROW(OLD.decision_state, OLD.reason_codes, OLD.decided_at)
       IS DISTINCT FROM ROW(NEW.decision_state, NEW.reason_codes, NEW.decided_at)
    THEN
        RAISE EXCEPTION 'a published decision cannot be changed'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END $$
"""


def upgrade() -> None:
    op.execute(PRESERVE_DECISION)
    op.execute(
        "CREATE TRIGGER atlas_preserve_decision BEFORE UPDATE ON runs "
        "FOR EACH ROW EXECUTE FUNCTION atlas_preserve_decision()"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER atlas_preserve_decision ON runs")
    op.execute("DROP FUNCTION atlas_preserve_decision()")
