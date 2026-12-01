"""Águas: finest BHO6 ottobasin code and drainage segment looked up for stations and intakes (cached point queries)

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    # {"cobacia": "7321735", "level": 7, "trecho": {"cotrecho":.., "name":.., "areaUpstreamKm2":.., "distanceM":..}, "checkedAt":..}
    op.add_column("water_stations", sa.Column("bho", JSONB))
    op.add_column("water_intakes", sa.Column("bho", JSONB))


def downgrade():
    op.drop_column("water_intakes", "bho")
    op.drop_column("water_stations", "bho")
