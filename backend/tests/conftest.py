import os

# tests use their own database in the same PostGIS container; set before the app creates its engine
BASE = os.environ.get("YBY_TEST_SERVER", "postgresql+psycopg://ybygis:ybygis@127.0.0.1:5433")
TEST_URL = f"{BASE}/ybygis_test"
os.environ["YBY_DATABASE_URL"] = TEST_URL
os.environ["YBY_EXTERNAL_DATABASE_URL"] = ""  # ignore a developer backend/.env

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    admin = create_engine(f"{BASE}/ybygis", isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS ybygis_test WITH (FORCE)"))
        c.execute(text("CREATE DATABASE ybygis_test"))
    admin.dispose()
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.attributes["url"] = TEST_URL
    command.upgrade(cfg, "head")  # the real migration, not create_all
    yield


@pytest.fixture()
def client():
    from app.db import engine
    from app.main import app

    with engine.begin() as c:
        c.execute(text("TRUNCATE datasets, properties, zones, zone_tombstones, layers, layer_features, workspace, water_series, water_imports, water_stations, water_basins, water_states, water_drought_areas, water_drought_maps, water_intakes, water_sources, gw_levels, gw_wells, gw_units, gw_balance, ops_assets, ops_events, ops_links, sim_scenarios, hyd_models, facade_images, scenarios CASCADE"))
    with TestClient(app) as tc:
        yield tc
