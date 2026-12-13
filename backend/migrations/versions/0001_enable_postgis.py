"""Enable PostGIS.

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.execute("SELECT PostGIS_Full_Version()")


def downgrade() -> None:
    # Deliberately keeps the extension: dropping it would cascade to spatial data.
    pass
