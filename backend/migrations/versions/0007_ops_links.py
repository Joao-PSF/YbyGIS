"""Operational graph: links between assets (source -> target, connection kind, transfer capacity)

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ops_links",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("source_id", sa.String(64), sa.ForeignKey("ops_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_id", sa.String(64), sa.ForeignKey("ops_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),  # aducao_bruta | aducao_tratada | distribuicao | transferencia
        sa.Column("capacity_ls", sa.Float),  # transfer capacity, when known
        sa.Column("system", sa.String(64)),  # supply system the link belongs to (e.g. italuis)
        sa.Column("attrs", JSONB),
        sa.Column("synthetic", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("source", sa.Text),
    )
    op.create_index("ix_ops_links_source", "ops_links", ["source_id"])
    op.create_index("ix_ops_links_target", "ops_links", ["target_id"])


def downgrade():
    op.drop_table("ops_links")
