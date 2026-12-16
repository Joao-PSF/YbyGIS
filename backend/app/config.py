from typing import Literal
import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=Path(__file__).parent.parent / ".env", env_prefix="YBY_", extra="ignore")

    database_url: str = "postgresql+psycopg://ybygis:ybygis@127.0.0.1:5433/ybygis"
    # Optional read-only source (e.g. a commercial view). Credentials live only here, never in the frontend.
    external_database_url: str | None = None
    external_max_rows: int = 50_000
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:4173"]
    # local: writes only from this machine; publico: read-only demo (writes need write_token). See app/guard.py
    mode: Literal["local", "publico"] = "local"
    write_token: str = ""
    # runs of the simulation engine (app/runs.py): its own SQLite file, independent of PostGIS
    runs_db: str = str(Path(__file__).parent.parent / "runs.sqlite")
    # {"project": "token"}: access to each project's runs. In publico mode a project without a token is refused.
    project_tokens: dict[str, str] = {}
    ribasim_home: str = ""  # folder of the official Ribasim package; without it the source balance is refused
    max_body_mb: int = 60  # largest request accepted (an import chunk of 5 000 records is ~1-2 MB)
    statement_timeout_ms: int = 60_000  # no single query may hold the database longer than this

    stac_url: str = "https://data.inpe.br/bdc/stac/v1"
    cbers_collection: str = "CB4A-WPM-PCA-FUSED-1"
    # only COGs under this prefix are ever opened (scene ids come from the client)
    cbers_data_prefix: str = "https://data.inpe.br/bdc/data/"
    # tiles read at the same time, one HTTP connection each (INPE serves ~0.5 MB/s per connection). Measured in
    # bench/bench_cbers.py: 12 serial readers finish a fresh screen in 10.8 s vs 16.3 s with 6, using fewer
    # connections than the 6 x ~4 parallel ranges of GDAL's default multi-range mode.
    cbers_max_concurrent: int = 12
    cbers_tile_cache_mb: int = 32  # rendered WEBP tiles kept in memory (~12 KB each)
    cbers_min_zoom: int = 9
    gdal_block_cache_mb: int = 64  # decoded raster blocks (memory)
    gdal_http_cache_mb: int = 96  # raw byte ranges fetched from INPE (memory), shared by every reader and zoom
    # SERIAL: one range per request, through /vsicurl's shared cache. GDAL's default (YES) fetches the blocks of
    # a read in parallel but bypasses that cache, so every tile re-downloads blocks its neighbours already read.
    gdal_http_multirange: str = "SERIAL"
    # Águas: official HidroWebService credentials (issued by ANA). Server-side only, never sent to the browser.
    hidro_identificador: str = ""
    hidro_senha: str = ""
    # a last record older than this many days is shown as outdated ("defasada"); conventional stations are read by
    # observers and consolidated later, telemetric ones report every 15 min to 1 h
    water_stale_days_conventional: int = 90
    water_stale_days_telemetric: int = 2


settings = Settings()
if settings.ribasim_home:
    os.environ["YBY_RIBASIM_HOME"] = settings.ribasim_home  # the engine and its processes read it from the environment

# GDAL reads remote COGs through /vsicurl with HTTP range requests. These keep every cache in memory
# and bounded; nothing is written to disk. Must be set before rasterio opens anything.
os.environ.update(
    {
        "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
        "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.TIF,.gpkg",  # CBERS COGs, BHO6 GeoPackages
        "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
        "GDAL_HTTP_MULTIRANGE": settings.gdal_http_multirange,
        "GDAL_HTTP_MULTIPLEX": "YES",
        "GDAL_HTTP_TIMEOUT": "25",
        "GDAL_HTTP_MAX_RETRY": "2",
        "GDAL_HTTP_RETRY_DELAY": "1",
        "GDAL_CACHEMAX": str(settings.gdal_block_cache_mb),
        "CPL_VSIL_CURL_CACHE_SIZE": str(settings.gdal_http_cache_mb * 1024 * 1024),
        "VSI_CACHE": "FALSE",
    }
)
