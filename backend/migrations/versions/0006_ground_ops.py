"""Groundwater (SGB domains, SIAGAS/RIMAS/own wells, levels, balance components), operations (assets, field events),
facade images and saved scenarios

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "gw_units",  # hydrogeological domains / units (SGB)
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("code", sa.Text),
        sa.Column("name", sa.Text),
        sa.Column("domain", sa.Text),
        sa.Column("subdomain", sa.Text),
        sa.Column("potential", sa.Text),  # productivity class as published
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.Column("geom", Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_gw_units_geom", "gw_units", ["geom"], postgresql_using="gist")
    op.create_table(
        "gw_wells",
        sa.Column("id", sa.String(64), primary_key=True),  # siagas:<idt_ponto>, rimas:<idt_ponto>, own:<uuid>
        sa.Column("origin", sa.String(16), nullable=False),  # siagas | rimas | proprio
        sa.Column("name", sa.Text),
        sa.Column("municipality", sa.Text),
        sa.Column("uf", sa.String(2)),
        sa.Column("nature", sa.Text),  # poço tubular, cacimba, fonte...
        sa.Column("situation", sa.Text),  # as registered: equipado, abandonado, ... (not "in operation" by default)
        sa.Column("use", sa.Text),
        sa.Column("aquifer", sa.Text),
        sa.Column("depth_m", sa.Float),
        sa.Column("static_level_m", sa.Float),
        sa.Column("dynamic_level_m", sa.Float),
        sa.Column("specific_flow", sa.Float),  # m³/h/m as registered
        sa.Column("test_flow_m3h", sa.Float),  # stabilisation/test flow, never the extracted volume
        sa.Column("granted_flow_m3h", sa.Float),
        sa.Column("drilled_at", sa.Date),
        sa.Column("rimas", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("synthetic", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("extra", JSONB),
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.Column("geom", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_gw_wells_geom", "gw_wells", ["geom"], postgresql_using="gist")
    op.create_index("ix_gw_wells_mun", "gw_wells", ["municipality"])
    op.create_table(
        "gw_levels",
        sa.Column("well_id", sa.String(64), sa.ForeignKey("gw_wells.id", ondelete="CASCADE"), nullable=False),
        sa.Column("obs_date", sa.Date, nullable=False),
        sa.Column("level_m", sa.Float),  # depth to water from the reference point; NULL = date listed without value
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.PrimaryKeyConstraint("well_id", "obs_date"),
    )
    op.create_table(
        "gw_balance",  # components registered by the user from identified studies (never estimated by the app)
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("scope", sa.Text, nullable=False),  # basin code or aquifer unit id ("basin:732", "unit:12")
        sa.Column("component", sa.String(24), nullable=False),  # recarga, entrada, descarga, bombeamento, armazenamento
        sa.Column("value", sa.Float, nullable=False),
        sa.Column("unit", sa.String(16), nullable=False),  # hm3/ano
        sa.Column("reference", sa.Text, nullable=False),  # study, year, author
        sa.Column("hypothetical", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "ops_assets",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(24), nullable=False),  # captacao, eta, reservatorio, rede, setor, valvula, hidrometro, outro
        sa.Column("name", sa.Text),
        sa.Column("attrs", JSONB, nullable=False),  # material, diametro_mm, ano_instalacao, pressao_mca, capacidade...
        sa.Column("synthetic", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("source", sa.Text),
        sa.Column("geom", Geometry("GEOMETRY", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_ops_assets_geom", "ops_assets", ["geom"], postgresql_using="gist")
    op.create_table(
        "ops_events",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(24), nullable=False),  # vazamento, rompimento, manutencao, falta_agua, outro
        sa.Column("occurred_at", sa.Date),
        sa.Column("asset_id", sa.String(64)),
        sa.Column("attrs", JSONB, nullable=False),
        sa.Column("synthetic", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("source", sa.Text),
        sa.Column("geom", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_ops_events_geom", "ops_events", ["geom"], postgresql_using="gist")
    op.create_table(
        "facade_images",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("dataset_id", sa.String(64), nullable=False),
        sa.Column("matricula", sa.Text, nullable=False),
        sa.Column("mime", sa.String(32), nullable=False),
        sa.Column("data", sa.LargeBinary, nullable=False),  # resized in the browser, at most 300 KB
        sa.Column("classification", sa.Text),  # e.g. residencial, comercial, imóvel vazio, em obra
        sa.Column("method", sa.String(16), nullable=False, server_default="manual"),  # manual (no automatic model)
        sa.Column("notes", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_facade_prop", "facade_images", ["dataset_id", "matricula"])
    op.create_table(
        "scenarios",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("params", JSONB, nullable=False),
        sa.Column("result", JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    for t in ("scenarios", "facade_images", "ops_events", "ops_assets", "gw_balance", "gw_levels", "gw_wells", "gw_units"):
        op.drop_table(t)
