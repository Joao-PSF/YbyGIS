"""Saved supply-system simulation scenarios (one map layer each): parameters, state and results by reference to the
registered assets and sectors (no copy of assets, network or consumers)

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sim_scenarios",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("system", sa.String(64), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("event", sa.String(32), nullable=False),  # normal | estiagem | falha | estiagem_falha | mitigacao | demanda
        sa.Column("reference_id", sa.String(64), sa.ForeignKey("sim_scenarios.id", ondelete="SET NULL")),
        sa.Column("params", JSONB, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),  # aguardando | calculado | desatualizado
        sa.Column("result", JSONB),  # per asset, link and sector (ids of existing objects) + totals and alerts
        sa.Column("data_version", sa.String(32)),  # fingerprint of the registered values the result was computed from
        sa.Column("rev", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_sim_scenarios_system", "sim_scenarios", ["system"])


def downgrade():
    op.drop_table("sim_scenarios")
