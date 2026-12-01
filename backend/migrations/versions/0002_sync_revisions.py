"""sync: zone revisions, zone tombstones, dataset content fingerprint

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    # server-owned revision: a write must name the revision it was based on, so stale offline edits are detected
    op.add_column("zones", sa.Column("rev", sa.Integer, nullable=False, server_default="1"))
    # deleted zones are remembered, so an old browser copy cannot bring them back
    op.create_table(
        "zone_tombstones",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("rev", sa.Integer, nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    # hash of the records as first uploaded: the same base from another browser origin is recognised, not duplicated
    op.add_column("datasets", sa.Column("fingerprint", sa.String(32)))
    op.create_index("ix_datasets_fingerprint", "datasets", ["fingerprint"])


def downgrade():
    op.drop_index("ix_datasets_fingerprint", "datasets")
    op.drop_column("datasets", "fingerprint")
    op.drop_table("zone_tombstones")
    op.drop_column("zones", "rev")
