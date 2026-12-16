from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .config import settings  # sets the GDAL environment before rasterio loads
from . import cbers, data, external
from .water import api as water
from . import analysis, availability, elnino, reservoir, consumers, flood, forecast, hyd_edit, ground, hydraulics, imports, ops, remote, runs, scenarios, system
from .db import engine
from .guard import Guard, can_write


@asynccontextmanager
async def lifespan(_: FastAPI):
    runs.start()
    yield
    runs.stop()
    await cbers.client.aclose()
    engine.dispose()


app = FastAPI(
    title="YbyGIS API",
    version="0.2.0",
    description=(
        "Imóveis, zonas, camadas e imagens CBERS-4A (INPE) para o YbyGIS. Sem login. "
        "Modo local (padrão): leitura para todos, alterações só a partir deste computador. "
        "Modo público (YBY_MODE=publico): somente leitura; alterações exigem o cabeçalho X-YbyGIS-Token."
    ),
    lifespan=lifespan,
)
app.add_middleware(Guard)
methods = ["GET", "HEAD", "OPTIONS"] if settings.mode == "publico" else ["*"]
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=methods, allow_headers=["*"])
app.add_middleware(GZipMiddleware, minimum_size=2048)
app.include_router(data.router)
app.include_router(cbers.router)
app.include_router(external.router)
app.include_router(water.router)
for r in (elnino.router, reservoir.router, availability.router, consumers.router, flood.router, hyd_edit.router, hyd_edit.stat_router, ground.router, hydraulics.router, ops.router, analysis.router, forecast.router, imports.router, remote.router, runs.router, scenarios.router, system.router):
    app.include_router(r)


@app.get("/api/health")
def health(request: Request):
    """`writable`: whether this client may change data (the app goes read-only when it may not)."""
    mode = {"mode": settings.mode, "writable": can_write(request)}
    try:
        with engine.connect() as c:
            postgis = c.execute(text("SELECT postgis_lib_version()")).scalar()
        return {"status": "ok", "database": True, "postgis": postgis, **mode}
    except SQLAlchemyError:
        return {"status": "degraded", "database": False, **mode}
