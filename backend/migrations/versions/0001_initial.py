"""initial schema: datasets, properties, zones, layers, workspace

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.create_table(
        "datasets",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("origin", sa.Text),
        sa.Column("imported_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("visible", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("opacity", sa.Float, nullable=False, server_default="1"),
        sa.Column("color_mode", sa.String(16), nullable=False, server_default="categoria"),
        sa.Column("color", sa.String(16), nullable=False, server_default="#2f7cf6"),
        sa.Column("scope", sa.String(16), nullable=False, server_default="mapa"),
        sa.Column("rev", sa.Integer, nullable=False, server_default="1"),
    )
    op.create_table(
        "properties",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("dataset_id", sa.String(64), sa.ForeignKey("datasets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("matricula", sa.Text, nullable=False),
        sa.Column("cat", sa.String(16), nullable=False),
        sa.Column("categoria", sa.Text),
        sa.Column("economias", sa.Float),
        sa.Column("situacao", sa.Text),
        sa.Column("consumo", sa.Float),
        sa.Column("faturamento", sa.Float),
        sa.Column("competencia", sa.Text),
        sa.Column("comp_key", sa.Text),
        sa.Column("extra", JSONB),
        sa.Column("geom", Geometry("POINT", srid=4326, spatial_index=False)),
        sa.UniqueConstraint("dataset_id", "matricula", name="uq_properties_dataset_matricula"),
    )
    op.create_index("ix_properties_geom", "properties", ["geom"], postgresql_using="gist")
    op.create_index("ix_properties_dataset_cat", "properties", ["dataset_id", "cat"])
    # prefix search on matrícula (lower(matricula) LIKE 'abc%')
    op.execute("CREATE INDEX ix_properties_matricula_lower ON properties (lower(matricula) text_pattern_ops)")
    op.create_table(
        "zones",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("color", sa.String(16), nullable=False),
        sa.Column("visible", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("geom", Geometry("POLYGON", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_zones_geom", "zones", ["geom"], postgresql_using="gist")
    op.create_table(
        "layers",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("visible", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("opacity", sa.Float, nullable=False, server_default="1"),
        sa.Column("color", sa.String(16), nullable=False, server_default="#e8ad42"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "layer_features",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("layer_id", sa.String(64), sa.ForeignKey("layers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("properties", JSONB),
        sa.Column("geom", Geometry("GEOMETRY", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_layer_features_layer_id", "layer_features", ["layer_id"])
    op.create_index("ix_layer_features_geom", "layer_features", ["geom"], postgresql_using="gist")
    op.create_table(
        "workspace",
        sa.Column("key", sa.String(32), primary_key=True),
        sa.Column("settings", JSONB, nullable=False, server_default="{}"),
    )


def downgrade():
    for t in ("workspace", "layer_features", "layers", "zones", "properties", "datasets"):
        op.drop_table(t)
