"""YbyGIS Águas: sources, BHO6 basins and drainage, stations, hydrological series, drought maps, intakes

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "water_sources",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("institution", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("url", sa.Text),
        sa.Column("version", sa.Text),
        sa.Column("collected_at", sa.DateTime(timezone=True)),
        sa.Column("reference_date", sa.Text),
        sa.Column("unit", sa.Text),
        sa.Column("coverage", sa.Text),
        sa.Column("notes", sa.Text),
    )
    op.create_table(
        "water_states",  # IBGE state limits: which states a basin covers, and the Maranhão outline on the map
        sa.Column("code", sa.String(2), primary_key=True),  # IBGE code
        sa.Column("uf", sa.String(2), nullable=False),
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.Column("geom", Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_water_states_geom", "water_states", ["geom"], postgresql_using="gist")
    op.create_table(
        "water_basins",
        sa.Column("code", sa.String(16), primary_key=True),  # Otto Pfafstetter code (BHO6 wts_cd_pfafstetterbasin)
        sa.Column("level", sa.SmallInteger, nullable=False),
        sa.Column("area_km2", sa.Float, nullable=False),  # official area from the source (wts_gm_area)
        sa.Column("states", ARRAY(sa.String(2)), nullable=False),
        sa.Column("ma_share", sa.Float, nullable=False),
        sa.Column("main_river", sa.Text),  # from BHO6 drainage (largest upstream area), when imported
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.Column("geom", Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False),
        sa.Column("geom_low", Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_water_basins_geom", "water_basins", ["geom"], postgresql_using="gist")
    op.create_index("ix_water_basins_geom_low", "water_basins", ["geom_low"], postgresql_using="gist")
    op.create_index("ix_water_basins_level", "water_basins", ["level"])
    op.create_table(
        "water_rivers",
        sa.Column("cotrecho", sa.BigInteger, primary_key=True),
        sa.Column("cobacia", sa.String(32), nullable=False),
        sa.Column("cocursodag", sa.String(32)),
        sa.Column("name", sa.Text),
        sa.Column("area_upstream_km2", sa.Float, nullable=False),  # nuareamont
        sa.Column("strahler", sa.SmallInteger),
        sa.Column("downstream", sa.BigInteger),  # nutrjus
        sa.Column("dominial", sa.Text),
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.Column("geom", Geometry("MULTILINESTRING", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_water_rivers_geom", "water_rivers", ["geom"], postgresql_using="gist")
    op.create_index("ix_water_rivers_area", "water_rivers", ["area_upstream_km2"])
    op.create_index("ix_water_rivers_cobacia", "water_rivers", ["cobacia"])
    op.create_table(
        "water_stations",
        sa.Column("code", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),  # fluviometrica | pluviometrica (official TipoEstacao)
        sa.Column("operating", sa.Boolean),
        sa.Column("measures", JSONB, nullable=False),  # {"nivel": {"since":..,"until":..}, "vazao":..., "chuva":..., "telemetria":...}
        sa.Column("river", sa.Text),
        sa.Column("subbasin", sa.Text),
        sa.Column("uf", sa.String(2)),
        sa.Column("municipality", sa.Text),
        sa.Column("drainage_km2", sa.Float),
        sa.Column("operator", sa.Text),
        sa.Column("responsible", sa.Text),
        sa.Column("updated_at", sa.DateTime(timezone=True)),  # DataAlteracao in the inventory
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.Column("geom", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_water_stations_geom", "water_stations", ["geom"], postgresql_using="gist")
    op.create_table(
        "water_series",
        sa.Column("station_code", sa.Integer, nullable=False),
        sa.Column("variable", sa.String(8), nullable=False),  # cota (cm) | vazao (m3/s) | chuva (mm)
        sa.Column("obs_date", sa.Date, nullable=False),
        sa.Column("consistency", sa.SmallInteger, nullable=False),  # 1 bruto, 2 consistido (HidroWeb NivelConsistencia)
        sa.Column("value", sa.Float),  # NULL: the day exists in the source with no value (a gap, never zero)
        sa.Column("status", sa.SmallInteger),  # HidroWeb status (0 branco, 1 normal, 2 estimado, 3 duvidoso, ...)
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("station_code", "variable", "obs_date", "consistency"),
    )
    op.create_table(
        "water_imports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("station_code", sa.Integer, nullable=False),
        sa.Column("variable", sa.String(8), nullable=False),
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.Column("origin", sa.Text),  # file name or URL
        sa.Column("rows", sa.Integer, nullable=False),
        sa.Column("first_date", sa.Date),
        sa.Column("last_date", sa.Date),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_water_imports_station", "water_imports", ["station_code", "variable"])
    op.create_table(
        "water_drought_maps",
        sa.Column("id", sa.Integer, primary_key=True),  # id in the Monitor de Secas API
        sa.Column("year", sa.SmallInteger, nullable=False),
        sa.Column("month", sa.SmallInteger, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("shape_url", sa.Text),
        sa.Column("report_url", sa.Text),
        sa.Column("area_stats", JSONB),  # official km2 per class per UF/region, as published
        sa.Column("imported_at", sa.DateTime(timezone=True)),  # NULL: listed, polygons not stored yet
        sa.Column("source_id", sa.String(64), sa.ForeignKey("water_sources.id"), nullable=False),
        sa.UniqueConstraint("year", "month", name="uq_water_drought_month"),
    )
    op.create_table(
        "water_drought_areas",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("map_id", sa.Integer, sa.ForeignKey("water_drought_maps.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category", sa.String(4), nullable=False),  # S0..S4
        sa.Column("impact", sa.Text),
        sa.Column("geom", Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_water_drought_areas_geom", "water_drought_areas", ["geom"], postgresql_using="gist")
    op.create_index("ix_water_drought_areas_map", "water_drought_areas", ["map_id"])
    op.create_table(
        "water_intakes",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("municipality", sa.Text),
        sa.Column("uf", sa.String(2)),
        sa.Column("kind", sa.Text),  # superficial, subterrânea, reservatório...
        sa.Column("water_body", sa.Text),
        sa.Column("supply_system", sa.Text),
        sa.Column("flow_captured_m3s", sa.Float),  # medida/informada
        sa.Column("flow_granted_m3s", sa.Float),  # outorgada
        sa.Column("status", sa.Text),
        sa.Column("source", sa.Text),
        sa.Column("notes", sa.Text),
        sa.Column("synthetic", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("extra", JSONB),
        sa.Column("geom", Geometry("POINT", srid=4326, spatial_index=False)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_water_intakes_geom", "water_intakes", ["geom"], postgresql_using="gist")


def downgrade():
    for t in ("water_intakes", "water_drought_areas", "water_drought_maps", "water_imports", "water_series",
              "water_stations", "water_rivers", "water_basins", "water_states", "water_sources"):
        op.drop_table(t)
