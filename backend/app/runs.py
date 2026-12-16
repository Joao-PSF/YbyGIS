"""API of the YbyGIS Engine (v1): validate, run, follow, read, compare and export. Everything physical happens in
`ybygis_engine`; this file only does access, HTTP and scheduling.

Access, for every route: a project listed in YBY_PROJECT_TOKENS needs `Authorization: Bearer <token>`. A project without
a token follows the mode of the server (app/guard.py): local = read for all, write from this computer; publico = refused.
"""

import asyncio
import hmac
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, Field, ValidationError

from ybygis_engine.contract import RunRequest, Strict, input_hash, issues_of
from ybygis_engine.epanet import CAPABILITIES, VARIABLES, EngineError, Model
from ybygis_engine.runner import execute
from ybygis_engine.store import CLOSED, Conflict, CursorAhead, NotFound, Store

from .config import settings
from .guard import WRITE_METHODS, is_loopback

WORKERS, MAX_QUEUED = 2, 50
POLL_S, HEARTBEAT_S = 0.2, 15
_stop = threading.Event()
_pool: ThreadPoolExecutor | None = None


@lru_cache
def store() -> Store:
    return Store(settings.runs_db)


def start() -> None:
    """shortcut: the engine runs in threads of the server, which share one core of Python; if large networks slow the API
    down, move `execute` to worker processes (the store is already shared between processes)."""
    global _pool
    _stop.clear()
    _pool = ThreadPoolExecutor(WORKERS, "ybygis-engine")
    for project, run_id in store().recover():
        _pool.submit(execute, store(), project, run_id, _stop.is_set)


def stop() -> None:
    _stop.set()
    if _pool:
        _pool.shutdown(cancel_futures=True)  # queued runs stay queued and start again with the server


def visible(project: str, authorization: str) -> bool:
    token = settings.project_tokens.get(project)
    return hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()) if token else settings.mode != "publico"


def allowed(project: Annotated[str, Path(max_length=64)], request: Request, authorization: Annotated[str, Header()] = "") -> str:
    token = settings.project_tokens.get(project)
    if token:
        if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "Token do projeto ausente ou inválido.", {"WWW-Authenticate": "Bearer"})
    elif settings.mode == "publico":
        raise HTTPException(401, "Este projeto não tem acesso configurado neste servidor.", {"WWW-Authenticate": "Bearer"})
    elif request.method in WRITE_METHODS and not is_loopback(request.client.host if request.client else None):
        raise HTTPException(403, "Alterações só são aceitas a partir deste computador (modo local).")
    return project


router = APIRouter(prefix="/api/v1", tags=["Motor de simulação (v1)"])
Project = Annotated[str, Depends(allowed)]
Period = Literal["total", "day", "week", "month"]
Variables = Annotated[list[str] | None, Query(alias="variable", description="Repita para várias variáveis; ver /engine")]


def found(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except NotFound as e:
        raise HTTPException(404, f"Não encontrado neste projeto: {e}.") from None


def known(variables: list[str] | None) -> list[str] | None:
    if bad := [v for v in variables or () if v not in VARIABLES]:
        raise HTTPException(422, {"message": "Variável sem suporte neste motor.", "unsupported": bad, "supported": list(VARIABLES)})
    return variables


def checked(project: str, raw: Any) -> tuple[RunRequest, list[dict], dict]:
    """The request as a model, with its warnings and elements; 422 with one issue per element and field otherwise."""
    try:
        req = RunRequest.model_validate(raw)
        if req.project_id != project:
            raise HTTPException(422, {"message": "project_id do corpo difere do projeto da rota.", "issues": []})
        with Model(req) as m:
            return req, m.issues, m.elements()
    except ValidationError as e:
        issues = issues_of(e, raw)
    except EngineError as e:
        issues = e.issues
    raise HTTPException(422, {"message": "A entrada tem erros; nada foi executado.", "issues": issues[:500], "total": len(issues)})


@lru_cache(64)
def to_wgs84(crs: str):
    from pyproj import Transformer
    from pyproj.exceptions import CRSError
    try:
        return Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    except CRSError:
        raise HTTPException(422, f"Sistema de coordenadas desconhecido: {crs}.") from None


def geographic(elements: dict) -> dict:
    """Longitude and latitude for a web map. Without a CRS the coordinates stay out: a guessed place would be wrong."""
    crs = elements["crs"]
    tr = to_wgs84(crs) if crs and crs != "EPSG:4326" else None

    def at(p):
        if p is None or not crs:
            return None
        x, y = tr.transform(*p) if tr else p
        return [x, y] if abs(x) <= 180 and abs(y) <= 90 else None  # out of the area of use, infinity included

    return {**elements, "crs": "EPSG:4326" if crs else None, "nodes": [{**n, "coordinates": at(n["coordinates"])} for n in elements["nodes"]],
            "links": [{**k, "vertices": [q for p in k["vertices"] if (q := at(p))]} for k in elements["links"]]}


# the body is read as plain JSON and validated here, so that each issue names its element; OpenAPI points to the contract
CONTRACT = {"requestBody": {"required": True, "content": {"application/json": {"schema": {"$ref": "/api/v1/schemas/run-request"}}}}}


@router.get("/engine")
def engine() -> dict:
    """Variables, units, sign conventions, quality codes and what the engine does not compute."""
    return CAPABILITIES


@router.get("/schemas/run-request")
def schema() -> dict:
    """JSON Schema of the input contract."""
    return RunRequest.model_json_schema()


class ProjectIn(Strict):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    input: dict[str, Any] | None = None  # a run request: the working input of the project
    new: bool = False  # refuse an id already in use


def project_out(p: dict, issues: list[dict], elements: dict | None) -> dict:
    return {**p, "issues": issues, "elements": elements and geographic(elements)}


@router.get("/projects")
def projects(authorization: Annotated[str, Header()] = "") -> list[dict]:
    """Projects this client may open, most recent first. Nothing is opened or calculated."""
    return [p for p in store().projects() if visible(p["project_id"], authorization)]


@router.get("/projects/{project}")
def project(project: Project) -> dict:
    """Working input, its warnings and the elements it describes, before any run."""
    p = found(store().project, project)
    _, issues, elements = checked(project, p["input"]) if p["input"] else (None, [], None)
    return project_out(p, issues, elements)


@router.put("/projects/{project}")
def save_project(project: Project, body: ProjectIn) -> dict:
    """Creates or updates the project. An input with errors is refused (422) and the saved one stays."""
    if not re.fullmatch(r"[A-Za-z0-9_\-.]+", project):
        raise HTTPException(422, "Identificador do projeto: use letras, números, ponto, hífen e sublinhado.")
    req, issues, elements = checked(project, body.input) if body.input is not None else (None, [], None)
    if elements:
        geographic(elements)  # an unknown CRS is refused here, before saving
    try:
        p = store().save_project(project, body.name, req, body.new)
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    return project_out(p, issues, elements)


@router.post("/projects/{project}/validate", openapi_extra=CONTRACT)
def validate(project: Project, body: Annotated[Any, Body()]) -> dict:
    """`input_hash` equal to the one of a run means that run used exactly this input."""
    req, issues, _ = checked(project, body)
    return {"ok": True, "issues": issues, "input_hash": input_hash(req)}


@router.post("/projects/{project}/runs", status_code=202, openapi_extra=CONTRACT)
def create(project: Project, body: Annotated[Any, Body()], response: Response, idempotency_key: Annotated[str | None, Header(max_length=128)] = None) -> dict:
    """Queues a run and returns its run_id. Repeating the request with the same Idempotency-Key returns the same run (200)."""
    req, issues, _ = checked(project, body)
    if store().pending() >= MAX_QUEUED:
        raise HTTPException(429, "Fila cheia: aguarde o término das execuções pendentes.", {"Retry-After": "30"})
    try:
        run, new = store().create(req, idempotency_key)
    except Conflict as e:
        raise HTTPException(409, str(e)) from None
    if new:
        _pool.submit(execute, store(), project, run["run_id"], _stop.is_set)
    else:
        response.status_code = 200
    return {**run, "warnings": issues}


@router.get("/projects/{project}/runs")
def runs(project: Project, limit: Annotated[int, Query(ge=1, le=500)] = 100) -> list[dict]:
    return store().runs(project, limit)


@router.get("/projects/{project}/runs/{run_id}")
def run(project: Project, run_id: str) -> dict:
    return found(store().get, project, run_id)


@router.post("/projects/{project}/runs/{run_id}/cancel")
def cancel(project: Project, run_id: str) -> dict:
    """Stops after the instant being written; what was confirmed stays readable, marked as partial."""
    return found(store().cancel, project, run_id)


@router.get("/projects/{project}/runs/{run_id}/input")
def run_input(project: Project, run_id: str) -> dict:
    """The copy of the inputs this run used."""
    return found(store().input, project, run_id)


@router.get("/projects/{project}/runs/{run_id}/map")
def run_map(project: Project, run_id: str, crs: Annotated[Literal["EPSG:4326"] | None, Query(description="EPSG:4326 para mapas Web; sem ele, as coordenadas do modelo")] = None) -> dict:
    """Geometry of the elements and their correspondence with the source register. Fixed for the run: read it once."""
    out = found(store().map, project, run_id)
    return geographic(out) if crs else out


def page(project: str, run_id: str, after: int, limit: int, values: bool):
    try:
        return found(store().events, project, run_id, after, limit, values)
    except CursorAhead as e:
        raise HTTPException(409, {"message": str(e), "resume_from": e.last}) from None


@router.get("/projects/{project}/runs/{run_id}/events")
def events(project: Project, run_id: str, after: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=1000)] = 100, values: bool = True) -> dict:
    """Incremental reading by cursor: pass the `next_cursor` of the previous answer in `after`. Finished when `done`."""
    out, state = page(project, run_id, after, limit, values)
    return {"run_id": run_id, "state": state, "events": out, "next_cursor": out[-1]["sequence"] if out else after, "done": state in CLOSED and len(out) < limit}


@router.get("/projects/{project}/runs/{run_id}/stream", response_class=StreamingResponse)
async def stream(project: Project, run_id: str, request: Request, after: Annotated[int, Query(ge=0)] = 0, values: bool = True, last_event_id: Annotated[int | None, Header(ge=0)] = None):
    """The same events by SSE. The `id` of each one is its sequence: reconnect with Last-Event-ID (or `after`) to continue."""
    cursor = after if last_event_id is None else last_event_id
    first = await asyncio.to_thread(page, project, run_id, cursor, 20, values)  # errors answer before the stream opens

    async def send():
        nonlocal cursor
        (out, state), quiet = first, 0.0
        while not await request.is_disconnected():
            for e in out:
                cursor = e["sequence"]
                yield f"id: {cursor}\nevent: {e['event']}\ndata: {json.dumps(e, ensure_ascii=False, separators=(',', ':'))}\n\n"
            if out:
                quiet = 0.0
            elif state in CLOSED or _stop.is_set():
                return
            else:
                await asyncio.sleep(POLL_S)
                quiet += POLL_S
                if quiet >= HEARTBEAT_S:
                    quiet = 0.0
                    yield ": \n\n"
            out, state = await asyncio.to_thread(store().events, project, run_id, cursor, 20, values)

    return StreamingResponse(send(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/projects/{project}/runs/{run_id}/instant")
def instant(project: Project, run_id: str, at: AwareDatetime | None = None, variable: Variables = None, offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=50_000)] = 5000) -> dict:
    """Every element at one instant (without `at`, the last confirmed one), in pages. Never mixes two instants."""
    return found(store().instant, project, run_id, at, known(variable), offset, limit)


@router.get("/projects/{project}/runs/{run_id}/series")
def series(project: Project, run_id: str, variable: str, element_id: str, since: AwareDatetime | None = None, until: AwareDatetime | None = None) -> dict:
    known([variable])
    return found(store().series, project, run_id, variable, element_id, since, until)


@router.get("/projects/{project}/runs/{run_id}/export.csv")
def export(project: Project, run_id: str, variable: Variables = None, since: AwareDatetime | None = None, until: AwareDatetime | None = None):
    found(store().get, project, run_id)
    return StreamingResponse(store().csv(project, run_id, known(variable), since, until), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{run_id}.csv"'})


@router.get("/projects/{project}/runs/{run_id}/summary")
def summary(project: Project, run_id: str, period: Period = "total") -> dict:
    """Volumes, deficit, service, minimum pressure and interruption of the system, by period."""
    return found(store().summary, project, run_id, period)


@router.get("/projects/{project}/compare/summary")
def compare_summary(project: Project, base: str, alternative: str, period: Period = "total") -> dict:
    """The indicators of two runs side by side: base, alternative and difference (alternative − base)."""
    return found(store().compare_summary, project, base, alternative, period)


@router.get("/projects/{project}/compare")
def compare(project: Project, base: str, alternative: str, variable: str, element_id: str) -> dict:
    """Base, alternative and difference (alternative − base) of one series, with the inputs that changed."""
    known([variable])
    return found(store().compare, project, base, alternative, variable, element_id)
