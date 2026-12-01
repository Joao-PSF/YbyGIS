"""dataset display mode: grouped clusters or individual points

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("datasets", sa.Column("display", sa.String(16), nullable=False, server_default="agrupar"))


def downgrade():
    op.drop_column("datasets", "display")
