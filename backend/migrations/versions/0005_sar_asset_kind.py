"""Allow calibrated SAR rasters as case assets (M4.2).

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

KINDS = ("case_json", "slick_geojson", "forcing_nc", "ais_csv", "installations_geojson",
         "manifest_json")


def _set(kinds: tuple[str, ...]) -> None:
    op.drop_constraint(op.f("ck_assets_kind"), "assets", type_="check")
    values = ", ".join(f"'{kind}'" for kind in kinds)
    op.create_check_constraint(op.f("ck_assets_kind"), "assets", f"kind IN ({values})")


def upgrade() -> None:
    _set((*KINDS, "sar_geotiff"))


def downgrade() -> None:
    _set(KINDS)  # refused by PostgreSQL if any SAR asset exists
