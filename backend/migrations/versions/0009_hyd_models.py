"""Hydraulic network models (EPANET .inp kept once, as text) and the stable map element -> YbyGIS asset/link/sector

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "hyd_models",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("system", sa.String(64), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("inp", sa.Text, nullable=False),  # EPANET input file, the only copy of the model
        sa.Column("map", JSONB, nullable=False, server_default="{}"),  # {element id: {asset, link, sector}}
        sa.Column("synthetic", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("source", sa.Text),
        sa.Column("rev", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_hyd_models_system", "hyd_models", ["system"])


def downgrade():
    op.drop_table("hyd_models")
