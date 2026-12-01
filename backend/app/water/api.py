"""REST endpoints of YbyGIS Águas (/api/water): basins, drainage, stations and series, drought maps, intakes.

Every answer carries the source of its data. Diagnoses are built from the explicit rules in RULES; they organise
evidence and gaps and never estimate water availability or supply risk.
"""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..db import engine, get_db
from . import hydro, series as S
from .common import now, touch_source
from .drought import CLASSES

router = APIRouter(prefix="/api/water", tags=["Águas"])
Db = Annotated[Session, Depends(get_db)]
VARIABLE = Literal["cota", "vazao", "chuva"]
TILE_HEADERS = {"Cache-Control": "max-age=600"}
MAX_UPLOAD = 20 * 2**20
RULES = {
    "sem-estacao-vazao": "Nenhuma estação com vazão no mesmo curso d'água (montante, jusante ou mesma ottobacia, pela BHO6).",
    "vazao-defasada": "O último registro de vazão é mais antigo que o limite de atualização ({limit} dias).",
    "serie-curta": "Menos de 5 anos de registros válidos de vazão: insuficiente para comparar com anos anteriores.",
    "vazao-abaixo": "Média dos 90 dias até o último registro abaixo de 70% da média do mesmo período em anos anteriores (mínimo 3 anos).",
    "seca-no-ponto": "Classe S1 (moderada) ou mais severa no ponto, no mapa mais recente do Monitor de Secas.",
    "seca-na-bacia": "Mais de 25% da área da bacia em seca grave ou pior (S2-S4) no mapa mais recente.",
    "sem-operacionais": "Captação sem vazão captada nem vazão outorgada cadastradas.",
    "sem-series": "Estações relacionadas sem séries armazenadas: consulte as séries para avaliar.",
}
DISCLAIMER = ("Este diagnóstico organiza evidências e lacunas a partir de regras explícitas. Não estima disponibilidade "
              "hídrica, volume disponível nem risco de desabastecimento; a condição de seca descreve o observado no período.")


def fdate(d: date | None) -> str | None:
    return d.strftime("%d/%m/%Y") if d else None


def tile(db: Session, sql: str, params: dict[str, Any]) -> Response:
    if not (0 <= params["z"] <= 22 and 0 <= params["x"] < 2 ** params["z"] and 0 <= params["y"] < 2 ** params["z"]):
        raise HTTPException(400, "Tile inválido.")
    data = db.execute(text(sql), params).scalar() or b""
    return Response(bytes(data), media_type="application/vnd.mapbox-vector-tile", headers=TILE_HEADERS)


ENV = "WITH b AS (SELECT ST_TileEnvelope(:z, :x, :y) m, ST_Transform(ST_TileEnvelope(:z, :x, :y), 4326) w)"


def sources(db: Session, ids: list[str]) -> list[dict]:
    rows = db.execute(text("SELECT * FROM water_sources WHERE id = ANY(:ids) ORDER BY id"), {"ids": ids}).mappings().all()
    return [{k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in r.items()} for r in rows]


# ---------------------------------------------------------------- overview


@router.get("/overview")
def overview(db: Db):
    """What the module holds, for the Águas panel."""
    q = lambda sql: db.execute(text(sql)).all()  # noqa: E731
    return {
        "basins": {str(l): n for l, n in q("SELECT level, count(*) FROM water_basins GROUP BY 1 ORDER BY 1")},
        "rivers": db.execute(text("SELECT count(*) FROM water_rivers")).scalar(),
        "stations": {k: n for k, n in q("SELECT kind, count(*) FROM water_stations GROUP BY 1")},
        "stationsWithSeries": db.execute(text("SELECT count(DISTINCT station_code) FROM water_series")).scalar(),
        "drought": {
            "published": db.execute(text("SELECT count(*) FROM water_drought_maps")).scalar(),
            "stored": db.execute(text("SELECT count(*) FROM water_drought_maps WHERE imported_at IS NOT NULL")).scalar(),
        },
        "intakes": db.execute(text("SELECT count(*) FROM water_intakes")).scalar(),
        "maranhao": json.loads(db.execute(text("SELECT ST_AsGeoJSON(ST_Envelope(geom)) FROM water_states WHERE uf = 'MA'")).scalar() or "null"),
        "hidroWebService": bool(settings.hidro_identificador and settings.hidro_senha),
        "staleDays": {"convencional": settings.water_stale_days_conventional, "telemetrica": settings.water_stale_days_telemetric},
        "sources": sources(db, [r[0] for r in q("SELECT id FROM water_sources")]),
    }


@router.get("/states/geojson")
def states_geojson(db: Db, uf: str | None = Query(None, max_length=2)):
    rows = db.execute(text("SELECT uf, ST_AsGeoJSON(ST_Simplify(geom, 0.005), 5) g FROM water_states WHERE CAST(:uf AS text) IS NULL OR uf = :uf"), {"uf": uf}).all()
    return {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"uf": u}, "geometry": json.loads(g)} for u, g in rows]}


# ---------------------------------------------------------------- basins


@router.get("/basins")
def list_basins(db: Db, level: int | None = Query(None, ge=1, le=7)):
    rows = db.execute(
        text("""SELECT code, level, area_km2, states, ma_share, main_river FROM water_basins
                WHERE CAST(:level AS int) IS NULL OR level = :level ORDER BY level, area_km2 DESC"""),
        {"level": level},
    ).mappings().all()
    return [basin_out(r) for r in rows]


def basin_out(r) -> dict:
    return {"code": r["code"], "level": r["level"], "areaKm2": r["area_km2"], "states": r["states"], "maShare": r["ma_share"],
            "mainRiver": r["main_river"], "name": basin_name(r)}


def basin_name(r) -> str:
    """Even Otto codes are the basin of one tributary; odd codes are inter-basins (a stretch of the main river and its
    small tributaries), never named after a single river."""
    river, code = r["main_river"], r["code"]
    if river:
        return f"Bacia do {river}"
    return f"Interbacia {code}" if r["level"] > 1 and int(code[-1]) % 2 else f"Ottobacia {code}"


@router.get("/basins/tiles/{z}/{x}/{y}.pbf")
def basin_tiles(z: int, x: int, y: int, db: Db, level: int = Query(2, ge=1, le=4)):
    col = "geom_low" if z < 8 else "geom"
    return tile(db, f"""{ENV}
        SELECT ST_AsMVT(t, 'b', 4096, 'g') FROM (
          SELECT ST_AsMVTGeom(ST_Transform({col}, 3857), b.m, 4096, 64, true) g, code, level, area_km2 AS area,
                 coalesce(main_river, CASE WHEN level > 1 AND right(code, 1) IN ('1','3','5','7','9') THEN 'Interbacia ' ELSE 'Ottobacia ' END || code) AS name
          FROM water_basins, b WHERE level = :level AND {col} && b.w) t""", {"z": z, "x": x, "y": y, "level": level})


@router.get("/basins/at")
def basins_at(db: Db, lon: float = Query(ge=-180, le=180), lat: float = Query(ge=-90, le=90)):
    rows = db.execute(
        text("""SELECT code, level, area_km2, states, ma_share, main_river FROM water_basins
                WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)) ORDER BY level"""),
        {"lon": lon, "lat": lat},
    ).mappings().all()
    return [basin_out(r) for r in rows]


def get_basin(db: Session, code: str):
    r = db.execute(text("SELECT code, level, area_km2, states, ma_share, main_river, source_id FROM water_basins WHERE code = :c"), {"c": code}).mappings().first()
    if not r:
        raise HTTPException(404, "Bacia não encontrada entre as unidades importadas.")
    return r


@router.get("/basins/{code}")
def basin_detail(code: str, db: Db):
    r = get_basin(db, code)
    p = {"c": code}
    parents = db.execute(text("SELECT code, level, area_km2, states, ma_share, main_river FROM water_basins WHERE :c LIKE code || '%' AND code <> :c ORDER BY level"), p).mappings().all()
    children = db.execute(text("SELECT code, level, area_km2, states, ma_share, main_river FROM water_basins WHERE code LIKE :c || '_' ORDER BY code"), p).mappings().all()
    state_areas = db.execute(
        text("""SELECT st.uf, ST_Area(ST_Intersection(st.geom, b.geom)::geography) / 1e6 km2
                FROM water_basins b JOIN water_states st ON ST_Intersects(st.geom, b.geom) WHERE b.code = :c ORDER BY 2 DESC"""), p,
    ).all()
    rivers = db.execute(
        text("""SELECT name, max(area_upstream_km2) area, count(*) n FROM water_rivers
                WHERE cobacia LIKE :c || '%' AND name IS NOT NULL GROUP BY name ORDER BY 2 DESC LIMIT 10"""), p,
    ).all()
    river_count = db.execute(text("SELECT count(*) FROM water_rivers WHERE cobacia LIKE :c || '%'"), p).scalar()
    st = db.execute(
        text("""SELECT s.kind, count(*) n, count(*) FILTER (WHERE s.measures ? 'vazao') vazao,
                       count(*) FILTER (WHERE s.measures ? 'telemetria') telem,
                       count(*) FILTER (WHERE EXISTS (SELECT 1 FROM water_series w WHERE w.station_code = s.code)) with_series
                FROM water_stations s JOIN water_basins b ON ST_Intersects(b.geom, s.geom) WHERE b.code = :c GROUP BY s.kind"""), p,
    ).mappings().all()
    intakes = db.execute(
        text("""SELECT i.id, i.name, i.municipality, i.uf, i.synthetic FROM water_intakes i JOIN water_basins b
                ON ST_Intersects(b.geom, i.geom) WHERE b.code = :c ORDER BY i.name"""), p,
    ).mappings().all()
    bbox = db.execute(text("SELECT ST_XMin(geom), ST_YMin(geom), ST_XMax(geom), ST_YMax(geom) FROM water_basins WHERE code = :c"), p).one()
    return {
        **basin_out(r),
        "hierarchy": {"parents": [basin_out(x) for x in parents], "children": [basin_out(x) for x in children]},
        "stateAreas": [{"uf": u, "km2": round(k)} for u, k in state_areas],
        "rivers": {"stored": river_count, "main": [{"name": n, "areaUpstreamKm2": a, "segments": c} for n, a, c in rivers]},
        "stations": [dict(x) for x in st],
        "intakes": [dict(x) for x in intakes],
        "bbox": list(bbox),
        "drought": drought_for_basin(db, code),
        "sources": sources(db, [r["source_id"], "ibge-ufs", "ana-bho6-trechos", "ana-snirh-estacoes", "ana-monitor-secas"]),
        "note": "Unidade oficial da BHO6 (ottobacia de nível %s). A área total de uma bacia não equivale à área que contribui "
                "para um ponto específico dentro dela." % r["level"],
    }


@router.get("/basins/{code}/geojson")
def basin_geojson(code: str, db: Db, detail: Literal["low", "full"] = "low"):
    get_basin(db, code)
    col = "geom_low" if detail == "low" else "geom"
    g = db.execute(text(f"SELECT ST_AsGeoJSON({col}, 6) FROM water_basins WHERE code = :c"), {"c": code}).scalar()
    return {"type": "Feature", "properties": {"code": code}, "geometry": json.loads(g)}


# ---------------------------------------------------------------- drainage


@router.get("/rivers/tiles/{z}/{x}/{y}.pbf")
def river_tiles(z: int, x: int, y: int, db: Db):
    # zoomed out, only the large rivers: the network grows with the zoom level
    min_area = 50_000 if z < 6 else 10_000 if z < 7 else 2_000 if z < 9 else 500 if z < 10 else 0
    return tile(db, f"""{ENV}
        SELECT ST_AsMVT(t, 'r', 4096, 'g') FROM (
          SELECT ST_AsMVTGeom(ST_Transform(geom, 3857), b.m, 4096, 64, true) g, cotrecho, name, area_upstream_km2 AS area, strahler
          FROM water_rivers, b WHERE area_upstream_km2 >= :min AND geom && b.w) t""", {"z": z, "x": x, "y": y, "min": min_area})


# ---------------------------------------------------------------- drought


@router.get("/drought/maps")
def drought_maps(db: Db):
    rows = db.execute(text("""SELECT id, year, month, name, published_at, imported_at, report_url FROM water_drought_maps
                              ORDER BY year DESC, month DESC""")).mappings().all()
    return {
        "maps": [{"id": r["id"], "year": r["year"], "month": r["month"], "name": r["name"], "stored": r["imported_at"] is not None,
                  "publishedAt": r["published_at"].isoformat() if r["published_at"] else None, "report": r["report_url"]} for r in rows],
        "classes": CLASSES,
        "note": "Mapas mensais publicados pela ANA. O mais recente é o último mês efetivamente publicado, não o mês corrente.",
    }


def drought_map(db: Session, year: int, month: int):
    r = db.execute(text("SELECT id, imported_at FROM water_drought_maps WHERE year = :y AND month = :m"), {"y": year, "m": month}).first()
    if not r:
        raise HTTPException(404, f"Não há mapa do Monitor de Secas publicado para {month:02d}/{year}.")
    return r


@router.post("/drought/maps/{year}/{month}/import")
def drought_import(year: int, month: int, db: Db):
    """Store the polygons of a published month (downloads the official zip once, keeps only the study area)."""
    from .drought import import_month

    drought_map(db, year, month)
    try:
        with engine.begin() as c:
            out = import_month(c, year, month)
    except (httpx.HTTPError, LookupError, ValueError) as e:
        raise HTTPException(503, f"Não foi possível obter o mapa no Monitor de Secas ({type(e).__name__}).")
    _drought_cache.clear()
    return out


@router.get("/drought/tiles/{z}/{x}/{y}.pbf")
def drought_tiles(z: int, x: int, y: int, db: Db, year: int, month: int = Query(ge=1, le=12)):
    m = drought_map(db, year, month)
    tol = 0.02 if z < 6 else 0.005 if z < 8 else 0
    return tile(db, f"""{ENV}
        SELECT ST_AsMVT(t, 'd', 4096, 'g') FROM (
          SELECT ST_AsMVTGeom(ST_Transform(ST_SimplifyPreserveTopology(geom, :tol), 3857), b.m, 4096, 64, true) g, category AS c
          FROM water_drought_areas, b WHERE map_id = :id AND geom && b.w) t""", {"z": z, "x": x, "y": y, "id": m.id, "tol": tol})


@router.get("/drought/at")
def drought_at(db: Db, lon: float, lat: float, year: int, month: int):
    m = drought_map(db, year, month)
    if not m.imported_at:
        return {"stored": False, "category": None}
    cat = db.execute(text("SELECT category FROM water_drought_areas WHERE map_id = :id AND ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)) LIMIT 1"),
                     {"id": m.id, "lon": lon, "lat": lat}).scalar()
    return {"stored": True, "category": cat, "label": CLASSES.get(cat) if cat else "fora da área do mapa"}


_drought_cache: dict[tuple[str, int], dict] = {}


def drought_shares(db: Session, code: str, map_id: int) -> dict:
    """Area of the basin in each class (geodesic km² and %). The basin is split, never given a single class."""
    key = (code, map_id)
    if key not in _drought_cache:
        rows = db.execute(
            text("""SELECT a.category, ST_Area(ST_Intersection(a.geom, b.geom)::geography) / 1e6 km2
                    FROM water_drought_areas a JOIN water_basins b ON b.code = :c AND ST_Intersects(a.geom, b.geom)
                    WHERE a.map_id = :m"""), {"c": code, "m": map_id},
        ).all()
        total = sum(k for _, k in rows) or 1
        _drought_cache[key] = {c: {"km2": round(k), "pct": round(100 * k / total, 1)} for c, k in rows}
    return _drought_cache[key]


def drought_for_basin(db: Session, code: str) -> dict:
    maps = db.execute(text("SELECT id, year, month FROM water_drought_maps WHERE imported_at IS NOT NULL ORDER BY year DESC, month DESC")).all()
    history = [{"year": y, "month": m, "classes": drought_shares(db, code, i)} for i, y, m in maps]
    return {"history": history, "latest": history[0] if history else None,
            "note": "Percentual da área da bacia em cada classe do Monitor de Secas (área geodésica da interseção)."}


@router.get("/basins/{code}/drought")
def basin_drought(code: str, db: Db):
    get_basin(db, code)
    return drought_for_basin(db, code)


# ---------------------------------------------------------------- stations


@router.get("/stations/tiles/{z}/{x}/{y}.pbf")
def station_tiles(z: int, x: int, y: int, db: Db):
    return tile(db, f"""{ENV}
        SELECT ST_AsMVT(t, 's', 4096, 'g') FROM (
          SELECT ST_AsMVTGeom(ST_Transform(s.geom, 3857), b.m, 4096, 64, true) g, s.code, s.name, s.kind,
                 (s.measures ? 'telemetria') AS telem, (s.measures ? 'vazao') AS vazao, coalesce(s.operating, false) AS op,
                 EXISTS (SELECT 1 FROM water_series w WHERE w.station_code = s.code) AS series
          FROM water_stations s, b WHERE s.geom && b.w) t""", {"z": z, "x": x, "y": y})


def station_row(db: Session, code: int):
    r = db.execute(text("""SELECT s.*, ST_X(geom) lon, ST_Y(geom) lat FROM water_stations s WHERE code = :c"""), {"c": code}).mappings().first()
    if not r:
        raise HTTPException(404, "Estação não encontrada no inventário importado.")
    return r


def series_summary(db: Session, code: int, telemetric: bool) -> dict:
    limit = settings.water_stale_days_telemetric if telemetric else settings.water_stale_days_conventional
    out = {}
    today = date.today()
    rows = db.execute(
        text("""SELECT variable, consistency, min(obs_date) FILTER (WHERE value IS NOT NULL) first,
                       max(obs_date) FILTER (WHERE value IS NOT NULL) last, count(value) valid, count(*) days
                FROM water_series WHERE station_code = :c GROUP BY 1, 2"""), {"c": code},
    ).mappings().all()
    for var in S.VARIABLES:
        mine = [r for r in rows if r["variable"] == var]
        if not mine:
            continue
        last = max((r["last"] for r in mine if r["last"]), default=None)
        cons = {1: "bruto", 2: "consistido"}
        last_row = db.execute(
            text("""SELECT obs_date, value, consistency, status, source_id FROM water_series
                    WHERE station_code = :c AND variable = :v AND value IS NOT NULL ORDER BY obs_date DESC, consistency DESC LIMIT 1"""),
            {"c": code, "v": var},
        ).mappings().first()
        last_cons = max((r["last"] for r in mine if r["consistency"] == 2 and r["last"]), default=None)
        imports = db.execute(text("""SELECT i.source_id, i.origin, i.imported_at FROM water_imports i
                                     WHERE station_code = :c AND variable = :v ORDER BY imported_at DESC LIMIT 3"""),
                             {"c": code, "v": var}).mappings().all()
        out[var] = {
            "unit": S.VARIABLES[var][1],
            "first": min((r["first"] for r in mine if r["first"]), default=None),
            "last": last,
            "lastConsistent": last_cons,
            "lastValue": last_row["value"] if last_row else None,
            "lastValueConsistency": cons.get(last_row["consistency"]) if last_row else None,
            "lastValueStatus": S.STATUS.get(last_row["status"]) if last_row and last_row["status"] is not None else None,
            "valid": sum(r["valid"] for r in mine),
            "staleness": S.staleness(last, today, limit),
            "imports": [{"source": i["source_id"], "origin": i["origin"], "at": i["imported_at"].isoformat()} for i in imports],
            "label": (f"Último registro de {var}: {fdate(last)}" if last else f"Sem registros de {var}"),
        }
    return out


def availability(r) -> dict:
    kinds = r["measures"] or {}
    fluvio = r["kind"] == "fluviometrica"
    return {
        "cota": {"github": fluvio, "hidroWebService": bool(settings.hidro_identificador), "inventory": "nivel" in kinds},
        "vazao": {"github": fluvio, "hidroWebService": bool(settings.hidro_identificador), "inventory": "vazao" in kinds},
        "chuva": {"github": False, "hidroWebService": bool(settings.hidro_identificador), "inventory": "chuva" in kinds},
    }


@router.get("/stations/{code}")
def station_detail(code: int, db: Db):
    r = station_row(db, code)
    basins = db.execute(text("""SELECT code, level, area_km2, states, ma_share, main_river FROM water_basins
                                WHERE ST_Intersects(geom, (SELECT geom FROM water_stations WHERE code = :c)) ORDER BY level"""), {"c": code}).mappings().all()
    telem = "telemetria" in (r["measures"] or {})
    return {
        "code": r["code"], "name": r["name"], "kind": r["kind"], "operating": r["operating"], "measures": r["measures"],
        "river": r["river"], "subbasin": r["subbasin"], "uf": r["uf"], "municipality": r["municipality"],
        "drainageKm2": r["drainage_km2"], "operator": r["operator"], "responsible": r["responsible"],
        "inventoryUpdatedAt": r["updated_at"].isoformat() if r["updated_at"] else None,
        "lon": r["lon"], "lat": r["lat"], "basins": [basin_out(b) for b in basins], "bho": r["bho"],
        "series": series_summary(db, code, telem), "availability": availability(r),
        "staleLimitDays": settings.water_stale_days_telemetric if telem else settings.water_stale_days_conventional,
        "sources": sources(db, ["ana-snirh-estacoes", "ana-github-convencionais", "ana-hidroweb-arquivo", "ana-hidrowebservice"]),
    }


def store_series(c, obs: list[S.Obs], source_id: str, origin: str) -> dict:
    t = now()
    rows = [{"s": o.station, "v": o.variable, "d": o.day, "k": o.consistency, "val": o.value, "st": o.status, "src": source_id, "t": t} for o in obs]
    for i in range(0, len(rows), 5000):
        c.execute(
            text("""INSERT INTO water_series (station_code, variable, obs_date, consistency, value, status, source_id, imported_at)
                    VALUES (:s, :v, :d, :k, :val, :st, :src, :t)
                    ON CONFLICT (station_code, variable, obs_date, consistency) DO UPDATE SET value = excluded.value,
                      status = excluded.status, source_id = excluded.source_id, imported_at = excluded.imported_at"""),
            rows[i : i + 5000],
        )
    by_station: dict[tuple[int, str], list[S.Obs]] = {}
    for o in obs:
        by_station.setdefault((o.station, o.variable), []).append(o)
    for (st, var), lst in by_station.items():
        valid = [o.day for o in lst if o.value is not None]
        c.execute(
            text("""INSERT INTO water_imports (station_code, variable, source_id, origin, rows, first_date, last_date, imported_at)
                    VALUES (:s, :v, :src, :o, :n, :f, :l, :t)"""),
            {"s": st, "v": var, "src": source_id, "o": origin, "n": len(lst), "f": min(valid, default=None), "l": max(valid, default=None), "t": t},
        )
    return {"rows": len(rows), "stations": sorted({k[0] for k in by_station}), "variables": sorted({k[1] for k in by_station}),
            "first": min((o.day for o in obs if o.value is not None), default=None),
            "last": max((o.day for o in obs if o.value is not None), default=None),
            "gaps": sum(o.value is None for o in obs)}


@router.post("/stations/{code}/series/fetch")
def fetch_series(code: int, db: Db, variable: VARIABLE):
    """Bring a station's series from the official sources: HidroWebService when configured, else the ANA publication."""
    r = station_row(db, code)
    with httpx.Client(headers={"User-Agent": "YbyGIS/0.3"}, follow_redirects=True) as client:
        raw, source, origin = None, None, None
        if settings.hidro_identificador and settings.hidro_senha:
            try:
                svc = S.HidroWebService(settings.hidro_identificador, settings.hidro_senha, client)
                items = svc.series(code, variable, date(1900, 1, 1), date.today())
                raw, source, origin = S.rows_to_csv(items), "ana-hidrowebservice", "HidroWebService"
            except (httpx.HTTPError, RuntimeError):
                raw = None  # falls back to the public publication below
        if not raw:
            try:
                raw = S.fetch_github(client, code, variable)
            except httpx.HTTPError as e:
                raise HTTPException(503, f"Fonte oficial indisponível no momento ({type(e).__name__}).")
            source, origin = "ana-github-convencionais", S.github_url(code, variable)
    if not raw:
        hint = "Chuva não é publicada em CSV nesse repositório; importe o arquivo baixado no HidroWeb." if variable == "chuva" else \
            "A estação não tem esse arquivo na publicação da ANA; importe o arquivo baixado no HidroWeb."
        raise HTTPException(404, f"Sem série de {variable} disponível para a estação {code} nas fontes automáticas. {hint}")
    try:
        var, obs = S.parse_hidroweb(raw)
    except S.SeriesFormatError as e:
        raise HTTPException(502, f"A fonte devolveu um arquivo fora do formato esperado: {e}")
    if var != variable:
        raise HTTPException(502, f"A fonte devolveu uma série de {var}, não de {variable}.")
    obs = [o for o in obs if o.station == code]
    with engine.begin() as c:
        touch_source(c, source)
        out = store_series(c, obs, source, origin)
    return {**out, "source": source, "station": r["name"]}


@router.post("/series/import")
async def import_series_file(db: Db, file: UploadFile = File(...)):
    """A series file downloaded from HidroWeb (CSV or TXT of the Séries Históricas page)."""
    raw = await file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "Arquivo maior que 20 MB: envie uma estação e uma variável por vez.")
    try:
        var, obs = S.parse_hidroweb(raw)
    except S.SeriesFormatError as e:
        raise HTTPException(422, str(e))
    with engine.begin() as c:
        touch_source(c, "ana-hidroweb-arquivo")
        out = store_series(c, obs, "ana-hidroweb-arquivo", file.filename or "arquivo")
    known = {r[0] for r in db.execute(text("SELECT code FROM water_stations WHERE code = ANY(:c)"), {"c": out["stations"]})}
    return {**out, "variable": var, "unknownStations": [s for s in out["stations"] if s not in known]}


@router.get("/stations/{code}/series")
def station_series(
    code: int, db: Db, variable: VARIABLE, period: Literal["30d", "90d", "12m", "5a", "custom"] = "12m",
    start: date | None = None, end: date | None = None,
):
    """Daily values over a period counted back from the last record (gaps stay null), with descriptive statistics."""
    station_row(db, code)
    rows = db.execute(text("SELECT obs_date, consistency, value, status FROM water_series WHERE station_code = :c AND variable = :v"),
                      {"c": code, "v": variable}).all()
    if not rows:
        return {"variable": variable, "points": [], "stats": None, "note": "Sem série armazenada para esta variável."}
    values = S.best_by_day((d, k, v) for d, k, v, _ in rows)
    last = max((d for d, v in values.items() if v is not None), default=None)
    if not last:
        return {"variable": variable, "points": [], "stats": None, "note": "A série só tem dias sem valor."}
    s, e = S.window(period, last, (start, end) if start and end else None)
    if s > e:
        raise HTTPException(400, "Início depois do fim do período.")
    st = S.describe(values, s, e)
    points, d = [], s
    while d <= e:
        points.append([d.isoformat(), values.get(d)])
        d = date.fromordinal(d.toordinal() + 1)
    prev = S.same_window_previous_years(values, s, e)
    consist = sum(1 for dd, k, v, _ in rows if s <= dd <= e and k == 2 and v is not None)
    return {
        "variable": variable, "unit": S.VARIABLES[variable][1], "period": period, "start": s, "end": e, "points": points,
        "stats": {**st.__dict__, "range": st.range_, "consistentDays": consist},
        "previousYears": prev,
        "previousMean": sum(p["mean"] for p in prev) / len(prev) if prev else None,
        "method": "Médias diárias (dado consistido quando existe, senão bruto). Período contado a partir do último registro. "
                  "Tendência: reta de mínimos quadrados em unidades por ano, só para períodos de 3 anos ou mais; não é teste "
                  "estatístico. Anos anteriores: mesma janela do calendário, apenas anos com 80% de dias válidos.",
        "note": f"Período de {fdate(s)} a {fdate(e)} (até o último registro, não até hoje).",
    }


# ---------------------------------------------------------------- intakes


class IntakeIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    municipality: str | None = Field(default=None, max_length=200)
    uf: str | None = Field(default=None, max_length=2)
    kind: str | None = Field(default=None, max_length=100)
    water_body: str | None = Field(default=None, max_length=200, alias="waterBody")
    supply_system: str | None = Field(default=None, max_length=200, alias="supplySystem")
    flow_captured_m3s: float | None = Field(default=None, ge=0, alias="flowCapturedM3s")
    flow_granted_m3s: float | None = Field(default=None, ge=0, alias="flowGrantedM3s")
    status: str | None = Field(default=None, max_length=100)
    source: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=2000)
    synthetic: bool = False
    model_config = {"populate_by_name": True}


INTAKE_COLS = "id, name, municipality, uf, kind, water_body, supply_system, flow_captured_m3s, flow_granted_m3s, status, source, notes, synthetic, bho, created_at, updated_at, ST_X(geom) lon, ST_Y(geom) lat"


def intake_out(r) -> dict:
    return {"id": r["id"], "name": r["name"], "municipality": r["municipality"], "uf": r["uf"], "kind": r["kind"],
            "waterBody": r["water_body"], "supplySystem": r["supply_system"], "flowCapturedM3s": r["flow_captured_m3s"],
            "flowGrantedM3s": r["flow_granted_m3s"], "status": r["status"], "source": r["source"], "notes": r["notes"],
            "synthetic": r["synthetic"], "lon": r["lon"], "lat": r["lat"], "bho": r["bho"],
            "updatedAt": r["updated_at"].isoformat()}


def save_intake(c, id: str, body: IntakeIn) -> None:
    if (body.lat is None) != (body.lon is None):
        raise HTTPException(422, "Informe latitude e longitude juntas, ou nenhuma.")
    t = now()
    c.execute(
        text("""INSERT INTO water_intakes (id, name, municipality, uf, kind, water_body, supply_system, flow_captured_m3s,
                  flow_granted_m3s, status, source, notes, synthetic, geom, created_at, updated_at)
                VALUES (:id, :name, :municipality, :uf, :kind, :water_body, :supply_system, :flow_captured_m3s, :flow_granted_m3s,
                  :status, :source, :notes, :synthetic,
                  CASE WHEN CAST(:lon AS float) IS NULL THEN NULL ELSE ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) END, :t, :t)
                ON CONFLICT (id) DO UPDATE SET name = excluded.name, municipality = excluded.municipality, uf = excluded.uf,
                  kind = excluded.kind, water_body = excluded.water_body, supply_system = excluded.supply_system,
                  flow_captured_m3s = excluded.flow_captured_m3s, flow_granted_m3s = excluded.flow_granted_m3s,
                  status = excluded.status, source = excluded.source, notes = excluded.notes, synthetic = excluded.synthetic,
                  bho = CASE WHEN water_intakes.geom IS NOT DISTINCT FROM excluded.geom THEN water_intakes.bho END,
                  geom = excluded.geom, updated_at = excluded.updated_at"""),
        {"id": id, **body.model_dump(by_alias=False), "t": t},
    )


@router.get("/intakes")
def list_intakes(db: Db):
    rows = db.execute(text(f"SELECT {INTAKE_COLS} FROM water_intakes ORDER BY name")).mappings().all()
    return [intake_out(r) for r in rows]


@router.post("/intakes", status_code=201)
def create_intake(body: IntakeIn, db: Db):
    id = str(uuid.uuid4())
    with engine.begin() as c:
        save_intake(c, id, body)
    return get_intake(id, db)


class IntakesImport(BaseModel):
    rows: list[dict[str, Any]] = Field(max_length=5000)


@router.post("/intakes/import")
def import_intakes(body: IntakesImport, db: Db):
    """Rows already read in the browser (CSV, XLSX or GeoJSON). Invalid rows are reported, never repositioned."""
    imported, rejected = [], []
    with engine.begin() as c:
        for i, row in enumerate(body.rows):
            try:
                item = IntakeIn.model_validate(row)
            except Exception as e:  # noqa: BLE001 - validation message goes back to the user
                rejected.append({"row": i + 1, "reason": str(e).splitlines()[1] if "\n" in str(e) else str(e)})
                continue
            id = str(row.get("id") or uuid.uuid4())[:64]
            save_intake(c, id, item)
            imported.append(id)
    return {"imported": len(imported), "rejected": rejected, "withoutLocation": sum(1 for r in body.rows if r.get("lat") is None)}


def get_intake(id: str, db: Session) -> dict:
    r = db.execute(text(f"SELECT {INTAKE_COLS} FROM water_intakes WHERE id = :id"), {"id": id}).mappings().first()
    if not r:
        raise HTTPException(404, "Captação não encontrada.")
    return intake_out(r)


@router.get("/intakes/{id}")
def read_intake(id: str, db: Db):
    return get_intake(id, db)


@router.put("/intakes/{id}")
def update_intake(id: str, body: IntakeIn, db: Db):
    get_intake(id, db)
    with engine.begin() as c:
        save_intake(c, id, body)
    return get_intake(id, db)


@router.delete("/intakes/{id}", status_code=204)
def delete_intake(id: str, db: Db):
    db.execute(text("DELETE FROM water_intakes WHERE id = :id"), {"id": id})
    db.commit()


def located(table: str, key: str, value: Any, lon: float, lat: float, cached: dict | None) -> dict | None:
    """BHO6 location of a point, cached in the row (a remote query takes a few seconds)."""
    if cached and cached.get("cobacia"):
        return cached
    try:
        loc = hydro.locate(lon, lat)
    except Exception:  # noqa: BLE001 - remote source failure: the relation stays undetermined, never guessed
        return None
    with engine.begin() as c:
        c.execute(text(f"UPDATE {table} SET bho = CAST(:b AS jsonb) WHERE {key} = :v"), {"b": json.dumps(loc), "v": value})
    return loc


@router.get("/intakes/{id}/assessment")
def assessment(id: str, db: Db, stations: int = Query(8, ge=1, le=20)):
    """Acompanhamento hídrico of an intake: location, related stations, drought, operations and an informative diagnosis."""
    it = get_intake(id, db)
    if it["lon"] is None:
        return {"intake": it, "diagnosis": {"summary": ["A captação não tem localização: não é possível relacioná-la à bacia."],
                                             "alerts": [], "gaps": ["Coordenadas da captação"], "disclaimer": DISCLAIMER}}
    lon, lat = it["lon"], it["lat"]
    basins = basins_at(db, lon, lat)
    near = db.execute(
        text("""SELECT code, name, kind, measures, river, bho, drainage_km2, ST_X(geom) lon, ST_Y(geom) lat,
                       ST_Distance(geom::geography, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) / 1000 km
                FROM water_stations WHERE code IN (
                  (SELECT code FROM water_stations ORDER BY geom <-> ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) LIMIT :n)
                  UNION  -- plus the nearest river stations that measure discharge (100 km), so a gauge upstream is not left out
                  (SELECT code FROM water_stations WHERE kind = 'fluviometrica' AND measures ? 'vazao'
                     AND ST_DWithin(geom::geography, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography, 100000)
                   ORDER BY geom <-> ST_SetSRID(ST_MakePoint(:lon, :lat), 4326) LIMIT 5))
                ORDER BY 10"""),
        {"lon": lon, "lat": lat, "n": stations},
    ).mappings().all()
    with ThreadPoolExecutor(4) as ex:
        loc_f = ex.submit(located, "water_intakes", "id", id, lon, lat, it["bho"])
        st_f = [ex.submit(located, "water_stations", "code", s["code"], s["lon"], s["lat"], s["bho"]) for s in near]
        loc = loc_f.result()
        st_locs = [f.result() for f in st_f]
        availability = intake_balance(id, lon, lat, ((loc or {}).get("trecho") or {}).get("name"), it["bho"])
    codes = [b["code"] for b in basins]
    out_st = []
    for s, sl in zip(near, st_locs):
        s_basins = {r[0] for r in db.execute(text("SELECT code FROM water_basins WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:x, :y), 4326))"),
                                             {"x": s["lon"], "y": s["lat"]})}
        shared = [b for b in basins if b["code"] in s_basins]
        telem = "telemetria" in (s["measures"] or {})
        out_st.append({
            "code": s["code"], "name": s["name"], "kind": s["kind"], "measures": s["measures"], "river": s["river"],
            "distanceKm": round(s["km"], 1), "sharedBasin": shared[-1] if shared else None,
            "relation": validate_relation(hydro.relation(sl, loc), hydro.area_check(s["drainage_km2"], sl), loc),
            "bho": sl, "series": series_summary(db, s["code"], telem),
        })
    upstream = upstream_area(db, loc)
    upstream["validation"] = validate_upstream(upstream, out_st)
    maps = db.execute(text("SELECT id, year, month FROM water_drought_maps WHERE imported_at IS NOT NULL ORDER BY year DESC, month DESC")).all()
    drought_hist = []
    for mid, y, m in maps:
        cat = db.execute(text("SELECT category FROM water_drought_areas WHERE map_id = :id AND ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:x, :y), 4326)) LIMIT 1"),
                         {"id": mid, "x": lon, "y": lat}).scalar()
        drought_hist.append({"year": y, "month": m, "category": cat, "label": CLASSES.get(cat) if cat else None})
    ref_basin = next((b for b in reversed(basins) if b["level"] <= 3), basins[-1] if basins else None)
    basin_drought = drought_for_basin(db, ref_basin["code"]) if ref_basin else None
    result = {
        "intake": it,
        "location": {"basins": basins, "bho": loc, "upstream": upstream},
        "stations": out_st,
        "availability": availability,
        "drought": {"atIntake": drought_hist, "basin": ref_basin, "basinShares": basin_drought},
        "operational": {
            "flowCapturedM3s": it["flowCapturedM3s"], "flowGrantedM3s": it["flowGrantedM3s"], "supplySystem": it["supplySystem"],
            "note": "Vazão captada: valor informado no cadastro (medido ou declarado). Vazão outorgada: valor autorizado. Nenhuma é estimada pelo YbyGIS.",
        },
        "sources": sources(db, ["ana-bho6", "ana-bho6-trechos", "ana-snirh-estacoes", "ana-github-convencionais", "ana-monitor-secas", "ibge-ufs",
                                "ana-balanco-quantitativo"]),
    }
    result["diagnosis"] = intake_diagnosis(result)
    return result


BALANCE_POOL = ThreadPoolExecutor(2)
BALANCE_WAIT_S = 45


def intake_balance(id: str, lon: float, lat: float, river: str | None, cached: dict | None) -> dict:
    """ANA balance at the intake, stored in its row once read. The remote national file can be slow: the request waits
    BALANCE_WAIT_S at most, and a lookup still running keeps going and stores its result for the next assessment."""
    if (cached or {}).get("anaBalance"):
        return cached["anaBalance"]

    def store(fut):
        try:
            b = fut.result()
        except Exception:  # noqa: BLE001 - nothing stored; the next assessment tries again
            return
        with engine.begin() as c:
            c.execute(text("UPDATE water_intakes SET bho = COALESCE(bho, '{}'::jsonb) || jsonb_build_object('anaBalance', CAST(:b AS jsonb)) WHERE id = :id"),
                      {"b": json.dumps(b), "id": id})

    fut = BALANCE_POOL.submit(hydro.balance_at, lon, lat, river)
    fut.add_done_callback(store)
    try:
        return fut.result(timeout=BALANCE_WAIT_S)
    except TimeoutError:
        return {"available": False, "pending": True, "note": "Consulta ao balanço hídrico da ANA ainda em andamento (arquivo nacional remoto lento): "
                "abra a avaliação de novo em alguns minutos."}
    except Exception as e:  # noqa: BLE001 - remote source failure is reported, never guessed
        return {"available": False, "note": f"Balanço hídrico da ANA indisponível no momento ({type(e).__name__})."}


SNAP_MAX_M = 500  # an intake farther than this from its BHO6 reach may be on another watercourse


def validate_relation(rel: dict, check: dict, intake_loc: dict | None) -> dict:
    """A montante/jusante relation counts as validated only when the gauge's BHO6 reach has the drainage area HidroWeb
    publishes for it and the intake sits close to its own reach; otherwise it is shown as not validated."""
    snap = ((intake_loc or {}).get("trecho") or {}).get("distanceM")
    ok = rel["kind"] in ("montante", "jusante") and check["status"] == "confere" and snap is not None and snap <= SNAP_MAX_M
    why = []
    if check["status"] == "diverge":
        why.append(f"a área do trecho BHO6 da estação ({check['bhoKm2']:.0f} km²) difere da área oficial do HidroWeb ({check['officialKm2']:.0f} km²)")
    elif check["status"] == "sem-referencia":
        why.append("a estação não tem área de drenagem oficial para conferir a localização")
    if snap is None or snap > SNAP_MAX_M:
        why.append(f"a captação está a {snap if snap is not None else '?'} m do trecho BHO6 mais próximo (limite {SNAP_MAX_M} m)")
    return {**rel, "areaCheck": check, "validated": ok,
            "validation": "validada: área da estação confere com o HidroWeb e captação junto ao trecho" if ok else
                          "relação não validada" + (f": {'; '.join(why)}" if why else "")}


def validate_upstream(up: dict, stations: list[dict]) -> dict:
    """The intake's upstream area is confirmed when a validated gauge on the same watercourse has an official area in the
    right order (smaller if upstream, larger if downstream)."""
    area = up.get("segmentAreaKm2")
    if not area:
        return {"validated": False, "label": "área de contribuição não validada (trecho não identificado)"}
    for s in stations:
        r = s["relation"]
        if not (r.get("validated") and r.get("sameCourse")):
            continue
        off = r["areaCheck"]["officialKm2"]
        if (r["kind"] == "montante" and off <= area) or (r["kind"] == "jusante" and off >= area):
            return {"validated": True, "station": s["code"],
                    "label": f"coerente com a estação {s['code']} ({s['name']}, {off:.0f} km² oficiais, {r['kind']} no mesmo rio)"}
    return {"validated": False, "label": "área de contribuição não validada: nenhuma estação validada no mesmo rio para conferir"}


def upstream_area(db: Session, loc: dict | None) -> dict:
    """Upstream contribution of the intake: official BHO6 value of its segment, and the stored basins that drain into it."""
    if not loc or not loc.get("cobacia"):
        return {"available": False, "note": "Ottobacia da captação não identificada na BHO6: área de contribuição não determinada."}
    code = loc["cobacia"]
    rows = db.execute(text("SELECT code, level, area_km2 FROM water_basins ORDER BY level")).all()
    ups = [(c, l, a) for c, l, a in rows if hydro.drains_through(c, code)]
    # keep the largest units only (a level-3 basin already includes its level-4 children)
    maximal = [u for u in ups if not any(o[0] != u[0] and u[0].startswith(o[0]) for o in ups)]
    tr = loc.get("trecho") or {}
    geom = None
    if maximal:
        geom = db.execute(text("SELECT ST_AsGeoJSON(ST_Union(geom_low), 5) FROM water_basins WHERE code = ANY(:c)"), {"c": [m[0] for m in maximal]}).scalar()
    return {
        "available": True,
        "segmentAreaKm2": tr.get("areaUpstreamKm2"),
        "segmentName": tr.get("name"),
        "segmentDistanceM": tr.get("distanceM"),
        "storedUpstreamBasins": [{"code": c, "level": l, "areaKm2": a} for c, l, a in maximal],
        "storedUpstreamKm2": sum(a for _, _, a in maximal),
        "geometry": json.loads(geom) if geom else None,
        "note": "Área a montante oficial do trecho BHO6 mais próximo dentro da ottobacia da captação (nuareamont). As ottobacias "
                "armazenadas que drenam para a captação formam uma aproximação por baixo: a parte local da própria ottobacia "
                "e unidades não importadas ficam de fora. A bacia inteira não é usada como área de contribuição.",
    }


def intake_diagnosis(a: dict) -> dict:
    it, stations = a["intake"], a["stations"]
    basins = a["location"]["basins"]
    summary, evidence, gaps, alerts = [], [], [], []
    stale = settings.water_stale_days_conventional
    if basins:
        main = next((b for b in reversed(basins) if b["level"] <= 3), basins[-1])
        summary.append(f"A captação {it['name']} está na {main['name']} (ottobacia {main['code']}, nível {main['level']} da BHO6), "
                       f"que abrange {', '.join(main['states'])}.")
    else:
        gaps.append("A captação está fora das bacias importadas.")
    up = a["location"]["upstream"]
    if up.get("segmentAreaKm2"):
        area = f"{up['segmentAreaKm2']:,.0f}".replace(",", ".")
        summary.append(f"Pela BHO6, o trecho de drenagem mais próximo ({up.get('segmentName') or 'sem nome'}, a {up['segmentDistanceM']} m) "
                       f"tem {area} km² de área a montante ({(up.get('validation') or {}).get('label', 'não validada')}).")
    related = [s for s in stations if s["relation"]["kind"] in ("montante", "jusante", "mesma-ottobacia")]
    flows = [s for s in related if "vazao" in s["series"]]
    if not [s for s in related if s["kind"] == "fluviometrica"]:
        alerts.append({"rule": "sem-estacao-vazao", "text": RULES["sem-estacao-vazao"]})
    for s in flows:
        v = s["series"]["vazao"]
        evidence.append(f"Estação {s['code']} — {s['name']} ({s['relation']['kind']}, {s['relation'].get('validation', 'relação não validada')}, {s['distanceKm']} km): "
                        f"última vazão registrada em {fdate(v['last'])} ({v['lastValue']:.1f} m³/s, dado {v['lastValueConsistency']}).")
        if v["staleness"]["state"] == "defasada":
            alerts.append({"rule": "vazao-defasada", "text": f"Estação {s['code']}: último registro de vazão em {fdate(v['last'])}, "
                           f"há {v['staleness']['days']} dias (limite {stale} dias). Não representa a condição atual."})
        if v["valid"] < 5 * 365:
            alerts.append({"rule": "serie-curta", "text": f"Estação {s['code']}: {v['valid']} dias válidos de vazão. {RULES['serie-curta']}"})
    if related and not flows:
        gaps.append("As estações relacionadas ainda não têm séries de vazão armazenadas: use 'Consultar séries' em cada estação.")
        alerts.append({"rule": "sem-series", "text": RULES["sem-series"]})
    if not related:
        gaps.append("Nenhuma estação próxima tem ligação comprovada pela BHO6 com a captação (montante, jusante ou mesma ottobacia).")
    others = [s for s in stations if s["relation"]["kind"] == "outro-ramo"]
    if others:
        evidence.append(f"{len(others)} estação(ões) próximas estão em outros ramos da drenagem: a proximidade não indica ligação hidrológica.")
    bal = a.get("availability") or {}
    if bal.get("available"):
        fmt2 = lambda v: f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        summary.append(f"Balanço hídrico quantitativo da ANA (cenário atual): Q95 {fmt2(bal['q95M3s'])} m³/s, demanda acumulada "
                       f"{fmt2(bal['demandAccM3s'])} m³/s, comprometimento {fmt2(bal['balancePct'])}% (classe {bal['classe']}) na "
                       f"microbacia de {bal['river'] or 'curso sem nome'} — {bal['validation']}. Escala 1:1.000.000.")
        if not bal["matched"]:
            alerts.append({"rule": "balanco-nao-validado", "text": "Balanço hídrico da ANA: " + bal["validation"] + "."})
    else:
        gaps.append(bal.get("note") or "Balanço hídrico da ANA não consultado.")
    hist = a["drought"]["atIntake"]
    if hist and hist[0]["category"]:
        h = hist[0]
        summary.append(f"No Monitor de Secas de {h['month']:02d}/{h['year']}, o ponto da captação está na classe {h['category']} ({h['label']}).")
        if h["category"] in ("S1", "S2", "S3", "S4"):
            alerts.append({"rule": "seca-no-ponto", "text": RULES["seca-no-ponto"]})
    elif not hist:
        gaps.append("Nenhum mapa do Monitor de Secas armazenado.")
    shares = (a["drought"]["basinShares"] or {}).get("latest")
    if shares:
        severe = sum(v["pct"] for k, v in shares["classes"].items() if k in ("S2", "S3", "S4"))
        if severe > 25:
            alerts.append({"rule": "seca-na-bacia", "text": f"{severe:.0f}% da bacia em S2 ou pior em {shares['month']:02d}/{shares['year']}."})
    if it["flowCapturedM3s"] is None and it["flowGrantedM3s"] is None:
        alerts.append({"rule": "sem-operacionais", "text": RULES["sem-operacionais"]})
        gaps.append("Vazão captada e vazão outorgada da captação.")
    gaps.append("Para avaliar a disponibilidade efetiva ainda são necessários: vazões de referência calculadas com metodologia "
                "validada, demandas e outorgas a montante, e dados operacionais atualizados da captação.")
    if it["synthetic"]:
        summary.insert(0, "Captação de DEMONSTRAÇÃO (dados sintéticos de cadastro; dados hidrológicos e de seca são oficiais).")
    return {"summary": summary, "evidence": evidence, "alerts": alerts, "gaps": gaps, "rules": RULES, "disclaimer": DISCLAIMER}


@router.get("/basins/{code}/diagnosis")
def basin_diagnosis(code: str, db: Db):
    d = basin_detail(code, db)
    area = f"{d['areaKm2']:,.0f}".replace(",", ".")
    summary = [f"{d['name']} — ottobacia {code}, nível {d['level']} da BHO6, {area} km² em {', '.join(d['states'])}."]
    ma = d["maShare"]
    if ma < 0.99:
        summary.append(f"{100 * ma:.0f}% da área está no Maranhão; o restante pertence a outros estados e entra na análise.")
    evidence, gaps, alerts = [], [], []
    st = {r["kind"]: r for r in d["stations"]}
    fl = st.get("fluviometrica", {})
    evidence.append(f"Estações no inventário: {sum(r['n'] for r in d['stations'])} "
                    f"({fl.get('n', 0)} fluviométricas, {fl.get('vazao', 0)} com medição de descarga; "
                    f"{sum(r['telem'] for r in d['stations'])} telemétricas). Séries armazenadas: {sum(r['with_series'] for r in d['stations'])}.")
    if not d["stations"]:
        gaps.append("Nenhuma estação do inventário dentro da bacia (ou o inventário não foi importado).")
    elif not sum(r["with_series"] for r in d["stations"]):
        gaps.append("Nenhuma série histórica armazenada para estações desta bacia.")
    latest = d["drought"]["latest"]
    if latest:
        parts = ", ".join(f"{k} {v['pct']:.0f}%" for k, v in sorted(latest["classes"].items()))
        summary.append(f"Monitor de Secas {latest['month']:02d}/{latest['year']}: {parts} da área.")
        severe = sum(v["pct"] for k, v in latest["classes"].items() if k in ("S2", "S3", "S4"))
        if severe > 25:
            alerts.append({"rule": "seca-na-bacia", "text": f"{severe:.0f}% da área em S2 ou pior."})
        if len(d["drought"]["history"]) > 1:
            prev = d["drought"]["history"][1]
            dry_now = sum(v["pct"] for k, v in latest["classes"].items() if k != "SI")
            dry_prev = sum(v["pct"] for k, v in prev["classes"].items() if k != "SI")
            evidence.append(f"Área com alguma seca (S0-S4): {dry_now:.0f}% em {latest['month']:02d}/{latest['year']} contra "
                            f"{dry_prev:.0f}% em {prev['month']:02d}/{prev['year']}.")
    else:
        gaps.append("Nenhum mapa do Monitor de Secas armazenado.")
    if not d["rivers"]["stored"]:
        gaps.append("Rede de drenagem da BHO6 ainda não importada para esta bacia.")
    if d["intakes"]:
        evidence.append(f"Captações cadastradas na bacia: {len(d['intakes'])}.")
    gaps.append("Disponibilidade hídrica: requer vazões de referência com metodologia validada e o balanço entre oferta e demandas.")
    return {"summary": summary, "evidence": evidence, "alerts": alerts, "gaps": gaps, "rules": RULES, "disclaimer": DISCLAIMER,
            "sources": d["sources"]}
