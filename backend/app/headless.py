"""The engine's API alone: no PostGIS, no map, no satellite images.

  uvicorn app.headless:app --host 127.0.0.1 --port 8010
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import runs
from .guard import Guard


@asynccontextmanager
async def lifespan(_: FastAPI):
    runs.start()
    yield
    runs.stop()


app = FastAPI(title="YbyGIS Engine API", version="1.0", lifespan=lifespan)
app.add_middleware(Guard)
app.include_router(runs.router)
