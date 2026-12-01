"""YbyGIS Águas subterrâneas: SGB hydrogeological domains, SIAGAS and RIMAS wells, own well registers, water-level
series and a groundwater balance that is only computed when every component is known (never estimated here).

Loaders (from backend/):  .venv\\Scripts\\python -m app.ground units|siagas|rimas
"""

import json
import logging
import sys
import time
import uuid
from datetime import date, datetime, timezone
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from .db import engine, get_db
from .water.api import ENV, sources, tile
from .water.common import now, touch_source
from .water.series import decode, number

log = logging.getLogger("ybygis.ground")
router = APIRouter(prefix="/api/ground", tags=["Águas subterrâneas"])
Db = Annotated[Session, Depends(get_db)]
SGB = "https://geoportal.sgb.gov.br/server/rest/services/hidrologia"
MA_BOX = (-48.8, -10.3, -41.8, -1.0)
COMPONENTS = {
    "recarga": "Recarga",
    "entrada": "Entradas subterrâneas laterais",
    "descarga": "Descargas naturais (rios, nascentes, evapotranspiração)",
    "bombeamento": "Bombeamento (volume efetivamente extraído)",
    "armazenamento": "Variação de armazenamento observada",
}


def arcgis_pages(client: httpx.Client, url: str, params: dict) -> list[dict]:
    out, offset = [], 0
    while True:
        p = {**params, "resultOffset": offset, "resultRecordCount": 1000, "f": "json"}
        for attempt in range(4):
            try:
                r = client.get(url + "/query", params=p, timeout=120)
                r.raise_for_status()
                d = r.json()
                if "error" in d:
                    raise httpx.HTTPError(str(d["error"]))
                break
            except (httpx.HTTPError, ValueError):
                if attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
        feats = d.get("features", [])
        out += feats
        if len(feats) < 1000 and not d.get("exceededTransferLimit"):
            return out
        offset += len(feats)


def box(b) -> str:
    return ",".join(f"{v:.4f}" for v in b)


def ms_date(v):
    if v in (None, ""):
        return None
    try:
        return datetime.fromtimestamp(v / 1000, tz=timezone.utc).date()
    except (TypeError, ValueError, OSError):
        return None


def load_units(c: Connection) -> dict:
    touch_source(c, "sgb-dominios")
    bb = c.execute(text("SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) FROM (SELECT ST_Extent(geom)::geometry e FROM water_basins WHERE level <= 2) x")).one()
    with httpx.Client() as cl:
        feats = arcgis_pages(cl, f"{SGB}/Dominios_hidrogeologicos_Brasil/FeatureServer/0", {
            "where": "1=1", "geometry": box(bb), "geometryType": "esriGeometryEnvelope", "inSR": 4326, "outSR": 4326,
            "outFields": "cod_unidad,sigla_unid,nome_unida,dom,subdom,potenc", "returnGeometry": "true", "geometryPrecision": 4,
            "maxAllowableOffset": 0.005})
    c.execute(text("DELETE FROM gw_units"))
    n = 0
    for f in feats:
        a, g = f["attributes"], f.get("geometry")
        if not g or not g.get("rings"):
            continue
        gj = {"type": "Polygon", "coordinates": g["rings"]}
        n += c.execute(text("""INSERT INTO gw_units (code, name, domain, subdomain, potential, source_id, geom)
            SELECT :code, :name, :dom, :sub, :pot, 'sgb-dominios', ST_Multi(ST_CollectionExtract(ST_MakeValid(ST_GeomFromGeoJSON(:g)), 3))
            WHERE ST_IsValid(ST_MakeValid(ST_GeomFromGeoJSON(:g)))"""),
            {"code": a.get("sigla_unid") or a.get("cod_unidad"), "name": a.get("nome_unida"), "dom": a.get("dom"),
             "sub": a.get("subdom"), "pot": a.get("potenc"), "g": json.dumps(gj)}).rowcount
    return {"units": n}


SIAGAS_FIELDS = ("idt_ponto,num_latitude_decimal,num_longitude_decimal,str_municipio,str_uf,str_nome_ponto,str_natureza_ponto,"
                 "str_tipo_situacao,str_uso_agua,str_aquifero,num_profundidade,nd,ne,num_vazao_especifica,data_perfuracao,status_rimas,"
                 "num_ph,num_condutividade_eletrica,data_cadastro")


def load_siagas(c: Connection, bbox=MA_BOX) -> dict:
    touch_source(c, "sgb-siagas")
    with httpx.Client() as cl:
        feats = arcgis_pages(cl, f"{SGB}/SIAGAS_MODDAD/FeatureServer/0", {
            "where": "1=1", "geometry": box(bbox), "geometryType": "esriGeometryEnvelope", "inSR": 4326,
            "outFields": SIAGAS_FIELDS, "returnGeometry": "false", "orderByFields": "objectid"})
    rows = []
    for f in feats:
        a = f["attributes"]
        lat, lon = a.get("num_latitude_decimal"), a.get("num_longitude_decimal")
        if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue  # no valid position: the well is not placed anywhere
        rows.append({
            "id": f"siagas:{a['idt_ponto']}", "origin": "siagas", "name": a.get("str_nome_ponto"), "mun": a.get("str_municipio"),
            "uf": a.get("str_uf"), "nat": a.get("str_natureza_ponto"), "sit": a.get("str_tipo_situacao"), "use": a.get("str_uso_agua"),
            "aq": a.get("str_aquifero"), "depth": a.get("num_profundidade"), "ne": a.get("ne"), "nd": a.get("nd"),
            "qs": a.get("num_vazao_especifica"), "drilled": ms_date(a.get("data_perfuracao")),
            "rimas": str(a.get("status_rimas") or "").strip().lower() in ("sim", "s", "1", "true"),
            "extra": json.dumps({k: a.get(k) for k in ("num_ph", "num_condutividade_eletrica") if a.get(k) is not None}),
            "src": "sgb-siagas", "lon": lon, "lat": lat,
        })
    insert_wells(c, rows)
    return {"read": len(feats), "stored": len(rows)}


def insert_wells(c: Connection, rows: list[dict]) -> None:
    for i in range(0, len(rows), 2000):
        c.execute(text("""INSERT INTO gw_wells (id, origin, name, municipality, uf, nature, situation, use, aquifer, depth_m,
                static_level_m, dynamic_level_m, specific_flow, test_flow_m3h, granted_flow_m3h, drilled_at, rimas, synthetic, extra, source_id, geom)
            VALUES (:id, :origin, :name, :mun, :uf, :nat, :sit, :use, :aq, :depth, :ne, :nd, :qs, :qt, :qg, :drilled, :rimas, :syn,
                CAST(:extra AS jsonb), :src, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
            ON CONFLICT (id) DO UPDATE SET name = excluded.name, municipality = excluded.municipality, situation = excluded.situation,
              use = excluded.use, aquifer = excluded.aquifer, depth_m = excluded.depth_m, static_level_m = excluded.static_level_m,
              dynamic_level_m = excluded.dynamic_level_m, specific_flow = excluded.specific_flow, test_flow_m3h = excluded.test_flow_m3h,
              granted_flow_m3h = excluded.granted_flow_m3h, rimas = excluded.rimas or gw_wells.rimas, extra = excluded.extra, geom = excluded.geom"""),
            [{"qt": None, "qg": None, "syn": False, **r} for r in rows[i:i + 2000]])


def load_rimas(c: Connection) -> dict:
    touch_source(c, "sgb-rimas")
    bb = c.execute(text("SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) FROM (SELECT ST_Extent(geom)::geometry e FROM water_basins WHERE level <= 2) x")).one()
    with httpx.Client() as cl:
        feats = arcgis_pages(cl, f"{SGB}/rimas/FeatureServer/0", {
            "where": "1=1", "geometry": box(bb), "geometryType": "esriGeometryEnvelope", "inSR": 4326, "outFields": "*", "returnGeometry": "false"})
    rows = []
    for f in feats:
        a = f["attributes"]
        if a.get("num_latitude_decimal") is None:
            continue
        rows.append({
            "id": f"rimas:{a['idt_ponto']}", "origin": "rimas", "name": a.get("str_nome_ponto"), "mun": a.get("str_municipio"),
            "uf": a.get("str_uf"), "nat": a.get("str_natureza_ponto"), "sit": a.get("str_tipo_situacao"), "use": a.get("str_uso_agua"),
            "aq": None, "depth": a.get("num_profundidade"), "ne": a.get("num_ne"), "nd": a.get("num_nd"), "qs": a.get("num_vazao_especifica"),
            "qt": a.get("num_vazao_estabilizacao"), "drilled": ms_date(a.get("dat_data_instalacao")), "rimas": True,
            "extra": json.dumps({k: a.get(k) for k in ("str_bacia", "str_subbacia", "num_transmissividade", "num_permeabilidade",
                                                        "num_coeficiente_armazenamento", "str_instituicao_cadastradora") if a.get(k) is not None}),
            "src": "sgb-rimas", "lon": a["num_longitude_decimal"], "lat": a["num_latitude_decimal"],
        })
    # keep only wells inside the imported basins
    insert_wells(c, rows)
    removed = c.execute(text("""DELETE FROM gw_wells w WHERE origin = 'rimas' AND NOT EXISTS (
        SELECT 1 FROM water_basins b WHERE b.level <= 2 AND ST_Intersects(b.geom, w.geom))""")).rowcount
    return {"read": len(feats), "stored": len(rows) - removed}


# ---------------------------------------------------------------- API


@router.get("/units/tiles/{z}/{x}/{y}.pbf")
def unit_tiles(z: int, x: int, y: int, db: Db):
    return tile(db, f"""{ENV}
        SELECT ST_AsMVT(t, 'u', 4096, 'g') FROM (
          SELECT ST_AsMVTGeom(ST_Transform(geom, 3857), b.m, 4096, 64, true) g, id, name, domain, potential
          FROM gw_units, b WHERE geom && b.w) t""", {"z": z, "x": x, "y": y})


def units_at(db: Session, lon: float, lat: float) -> list[dict]:
    rows = db.execute(text("SELECT id, code, name, domain, subdomain, potential FROM gw_units WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:x, :y), 4326))"),
                      {"x": lon, "y": lat}).mappings().all()
    return [dict(r) for r in rows]


@router.get("/units/at")
def unit_at(db: Db, lon: float, lat: float):
    return {"units": units_at(db, lon, lat), "sources": sources(db, ["sgb-dominios"])}


@router.get("/units/{id}")
def unit_detail(id: int, db: Db):
    r = db.execute(text("""SELECT id, code, name, domain, subdomain, potential, ST_Area(geom::geography)/1e6 km2,
            ST_XMin(geom) x0, ST_YMin(geom) y0, ST_XMax(geom) x1, ST_YMax(geom) y1 FROM gw_units WHERE id = :id"""), {"id": id}).mappings().first()
    if not r:
        raise HTTPException(404, "Unidade hidrogeológica não encontrada.")
    basins = db.execute(text("""SELECT b.code, b.level, coalesce(b.main_river, 'Ottobacia ' || b.code) name,
            ST_Area(ST_Intersection(b.geom, u.geom)::geography)/1e6 km2 FROM gw_units u JOIN water_basins b
            ON b.level = 2 AND ST_Intersects(b.geom, u.geom) WHERE u.id = :id ORDER BY 4 DESC"""), {"id": id}).mappings().all()
    states = db.execute(text("""SELECT st.uf FROM gw_units u JOIN water_states st ON ST_Intersects(st.geom, u.geom)
            AND ST_Area(ST_Intersection(st.geom, u.geom)::geography) > 2e8 WHERE u.id = :id ORDER BY 1"""), {"id": id}).scalars().all()
    wells = db.execute(text("""SELECT count(*), count(*) FILTER (WHERE w.origin='rimas' OR w.rimas), avg(w.depth_m), avg(w.specific_flow)
            FROM gw_wells w JOIN gw_units u ON ST_Intersects(u.geom, w.geom) WHERE u.id = :id"""), {"id": id}).one()
    return {**{k: r[k] for k in ("id", "code", "name", "domain", "subdomain", "potential")}, "areaKm2": r["km2"],
            "bbox": [r["x0"], r["y0"], r["x1"], r["y1"]], "states": states,
            "basins": [{"code": b["code"], "name": b["name"], "km2": round(b["km2"])} for b in basins if b["km2"] > 1],
            "wells": {"count": wells[0], "monitored": wells[1], "meanDepthM": wells[2], "meanSpecificFlow": wells[3]},
            "sources": sources(db, ["sgb-dominios", "sgb-siagas"]),
            "note": "Domínio hidrogeológico em escala nacional: contexto regional; potencialidade conforme a classificação publicada pelo SGB."}


@router.get("/wells/tiles/{z}/{x}/{y}.pbf")
def well_tiles(z: int, x: int, y: int, db: Db):
    return tile(db, f"""{ENV}
        SELECT ST_AsMVT(t, 'w', 4096, 'g') FROM (
          SELECT ST_AsMVTGeom(ST_Transform(w.geom, 3857), b.m, 4096, 64, true) g, w.id, w.origin, (w.origin = 'rimas' OR w.rimas) AS mon,
                 w.synthetic AS syn, EXISTS (SELECT 1 FROM gw_levels l WHERE l.well_id = w.id) AS levels
          FROM gw_wells w, b WHERE w.geom && b.w) t""", {"z": z, "x": x, "y": y})


WELL_COLS = """id, origin, name, municipality, uf, nature, situation, use, aquifer, depth_m, static_level_m, dynamic_level_m,
    specific_flow, test_flow_m3h, granted_flow_m3h, drilled_at, rimas, synthetic, extra, source_id, ST_X(geom) lon, ST_Y(geom) lat"""


@router.get("/wells")
def list_wells(db: Db, municipality: str | None = None, bbox: str | None = None, origin: str | None = None, limit: int = Query(200, le=2000)):
    cond, p = ["true"], {"l": limit}
    if municipality:
        cond.append("lower(municipality) = lower(:m)")
        p["m"] = municipality
    if origin:
        cond.append("origin = :o")
        p["o"] = origin
    if bbox:
        w, s, e, n = (float(v) for v in bbox.split(","))
        cond.append("geom && ST_MakeEnvelope(:w, :s, :e, :n, 4326)")
        p |= {"w": w, "s": s, "e": e, "n": n}
    where = " AND ".join(cond)
    total = db.execute(text(f"SELECT count(*) FROM gw_wells WHERE {where}"), p).scalar()
    rows = db.execute(text(f"SELECT {WELL_COLS} FROM gw_wells WHERE {where} ORDER BY id LIMIT :l"), p).mappings().all()
    return {"total": total, "items": [well_out(r) for r in rows]}


@router.get("/summary")
def summary(db: Db):
    """Stored wells by origin and state. SIAGAS was loaded for Maranhão's bounding rectangle: MA is complete (17 391, the
    same count the SGB service returns for str_uf = 'MA' on 2026-11-27); neighbouring states appear only in part."""
    rows = db.execute(text("SELECT origin, uf, bool_or(synthetic) syn, count(*) n FROM gw_wells GROUP BY 1, 2 ORDER BY 1, 4 DESC")).mappings().all()
    return [{"origin": r["origin"], "uf": r["uf"], "count": r["n"], "synthetic": r["syn"],
             "coverage": "completo" if r["uf"] == "MA" or r["origin"] == "proprio" else "parcial"}
            for r in rows]


@router.get("/municipalities")
def municipalities(db: Db):
    return [{"name": m, "uf": u, "wells": n} for m, u, n in db.execute(text(
        "SELECT municipality, uf, count(*) FROM gw_wells WHERE municipality IS NOT NULL GROUP BY 1, 2 ORDER BY 1"))]


def well_out(r) -> dict:
    d = dict(r)
    d["drilled_at"] = d["drilled_at"].isoformat() if d["drilled_at"] else None
    return d


@router.get("/wells/{id}")
def well_detail(id: str, db: Db):
    r = db.execute(text(f"SELECT {WELL_COLS} FROM gw_wells WHERE id = :id"), {"id": id}).mappings().first()
    if not r:
        raise HTTPException(404, "Poço não encontrado.")
    levels = db.execute(text("SELECT obs_date, level_m FROM gw_levels WHERE well_id = :id ORDER BY obs_date"), {"id": id}).all()
    valid = [(d, v) for d, v in levels if v is not None]
    return {
        **well_out(r), "units": units_at(db, r["lon"], r["lat"]),
        "levels": {"count": len(levels), "valid": len(valid), "first": valid[0][0].isoformat() if valid else None,
                   "last": valid[-1][0].isoformat() if valid else None, "lastValue": valid[-1][1] if valid else None,
                   "points": [[d.isoformat(), v] for d, v in levels]},
        "sources": sources(db, [r["source_id"], "sgb-dominios"]),
        "note": "Situação conforme o cadastro (não indica operação atual). Vazão específica e de teste não são volume extraído.",
    }


class WellIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    municipality: str | None = None
    uf: str | None = Field(default=None, max_length=2)
    nature: str | None = None
    situation: str | None = None
    use: str | None = None
    aquifer: str | None = None
    depth_m: float | None = Field(default=None, ge=0, alias="depthM")
    static_level_m: float | None = Field(default=None, alias="staticLevelM")
    dynamic_level_m: float | None = Field(default=None, alias="dynamicLevelM")
    test_flow_m3h: float | None = Field(default=None, ge=0, alias="testFlowM3h")
    granted_flow_m3h: float | None = Field(default=None, ge=0, alias="grantedFlowM3h")
    synthetic: bool = False
    model_config = {"populate_by_name": True}


@router.post("/wells/import")
def import_wells(rows: list[dict[str, Any]], db: Db):
    """Own well registers (CSV/XLSX/GeoJSON read in the browser). Rows without valid coordinates are refused."""
    ok, bad = [], []
    for i, row in enumerate(rows[:20000]):
        try:
            w = WellIn.model_validate(row)
        except Exception as e:  # noqa: BLE001
            bad.append({"row": i + 1, "reason": str(e).splitlines()[1] if "\n" in str(e) else str(e)})
            continue
        ok.append({"id": f"own:{row.get('id') or uuid.uuid4()}", "origin": "proprio", "name": w.name, "mun": w.municipality, "uf": w.uf,
                   "nat": w.nature, "sit": w.situation, "use": w.use, "aq": w.aquifer, "depth": w.depth_m, "ne": w.static_level_m,
                   "nd": w.dynamic_level_m, "qs": None, "qt": w.test_flow_m3h, "qg": w.granted_flow_m3h, "drilled": None,
                   "rimas": False, "syn": w.synthetic, "extra": "{}", "src": "proprio", "lon": w.lon, "lat": w.lat})
    with engine.begin() as c:
        touch_source(c, "proprio")
        insert_wells(c, ok)
    return {"imported": len(ok), "rejected": bad}


def parse_levels(raw: bytes) -> list[tuple[date, float | None]]:
    """Level series: a CSV with a date column and a level column (RIMASWeb export or own monitoring).
    Accepts ';' or ',' separators, dd/mm/aaaa or aaaa-mm-dd dates, decimal comma; empty level = date without measurement."""
    lines = [l for l in decode(raw).splitlines() if l.strip()]
    sep = ";" if lines and lines[0].count(";") >= lines[0].count(",") else ","
    head = [h.strip().lower() for h in lines[0].split(sep)]
    di = next((i for i, h in enumerate(head) if "data" in h or h == "date"), None)
    vi = next((i for i, h in enumerate(head) if any(k in h for k in ("nivel", "nível", "ne", "level", "profundidade"))), None)
    if di is None or vi is None:
        raise HTTPException(422, "O arquivo precisa de uma coluna de data e uma de nível (ex.: 'data;nivel_m').")
    out = []
    for l in lines[1:]:
        c = l.split(sep)
        if len(c) <= max(di, vi):
            continue
        d = c[di].strip()[:10]
        try:
            day = datetime.strptime(d, "%d/%m/%Y").date() if "/" in d else date.fromisoformat(d)
        except ValueError:
            continue
        out.append((day, number(c[vi])))
    if not out:
        raise HTTPException(422, "Nenhuma linha com data válida.")
    return out


@router.post("/wells/{id}/levels")
async def import_levels(id: str, db: Db, file: UploadFile = File(...)):
    if not db.execute(text("SELECT 1 FROM gw_wells WHERE id = :id"), {"id": id}).first():
        raise HTTPException(404, "Poço não encontrado.")
    raw = await file.read(5 * 2**20 + 1)
    if len(raw) > 5 * 2**20:
        raise HTTPException(413, "Arquivo maior que 5 MB.")
    pts = parse_levels(raw)
    src = "sgb-rimas" if id.startswith("rimas:") else "proprio"
    with engine.begin() as c:
        c.execute(text("""INSERT INTO gw_levels (well_id, obs_date, level_m, source_id) VALUES (:w, :d, :v, :s)
            ON CONFLICT (well_id, obs_date) DO UPDATE SET level_m = excluded.level_m, source_id = excluded.source_id"""),
                  [{"w": id, "d": d, "v": v, "s": src} for d, v in pts])
    valid = [p for p in pts if p[1] is not None]
    return {"rows": len(pts), "valid": len(valid), "first": min(p[0] for p in pts), "last": max(p[0] for p in pts)}


class BalanceIn(BaseModel):
    scope: str = Field(max_length=64)
    component: Literal["recarga", "entrada", "descarga", "bombeamento", "armazenamento"]
    value: float
    unit: Literal["hm3/ano"] = "hm3/ano"
    reference: str = Field(min_length=3, max_length=500)
    hypothetical: bool = False


@router.post("/balance/components", status_code=201)
def add_component(body: BalanceIn, db: Db):
    db.execute(text("""INSERT INTO gw_balance (scope, component, value, unit, reference, hypothetical, created_at)
        VALUES (:scope, :component, :value, :unit, :reference, :hypothetical, :t)"""), {**body.model_dump(), "t": now()})
    db.commit()
    return balance(body.scope, db)


@router.delete("/balance/components/{cid}", status_code=204)
def delete_component(cid: int, db: Db):
    db.execute(text("DELETE FROM gw_balance WHERE id = :id"), {"id": cid})
    db.commit()


def compute_balance(items: list[dict]) -> dict:
    """ΔS = entradas − saídas, only with recharge, discharge and pumping all informed (lateral inflow optional = 0 only if informed)."""
    by = {}
    for it in items:
        by.setdefault(it["component"], []).append(it)
    val = {k: sum(i["value"] for i in v) for k, v in by.items()}
    missing = [COMPONENTS[k] for k in ("recarga", "descarga", "bombeamento") if k not in val]
    hypothetical = any(i["hypothetical"] for i in items)
    if missing:
        return {"status": "indisponivel", "label": "Balanço indisponível — dados insuficientes", "missing": missing, "values": val, "hypothetical": hypothetical}
    inflow = val["recarga"] + val.get("entrada", 0.0)
    outflow = val["descarga"] + val["bombeamento"]
    ds = inflow - outflow
    out = {"status": "calculado", "label": "Balanço simplificado (ΔS = entradas − saídas)", "inflow": inflow, "outflow": outflow,
           "deltaStorage": ds, "values": val, "hypothetical": hypothetical, "unit": "hm³/ano",
           "lateralInflowInformed": "entrada" in val,
           "pumpingShareOfRecharge": val["bombeamento"] / val["recarga"] if val["recarga"] else None}
    if "armazenamento" in val:
        out["observedStorageChange"] = val["armazenamento"]
        out["residual"] = ds - val["armazenamento"]
    return out


@router.get("/balance")
def balance(scope: str, db: Db):
    items = [dict(r) for r in db.execute(text("""SELECT id, component, value, unit, reference, hypothetical, created_at FROM gw_balance
        WHERE scope = :s ORDER BY component, id"""), {"s": scope}).mappings()]
    for i in items:
        i["created_at"] = i["created_at"].isoformat()
    return {"scope": scope, "components": items, "labels": COMPONENTS, "result": compute_balance(items),
            "note": "Os valores vêm de estudos identificados informados pelo usuário. O YbyGIS não estima recarga a partir da posição "
                    "dos poços, e vazão de teste ou outorgada não é volume extraído."}


@router.get("/near")
def near(db: Db, lon: float, lat: float, km: float = Query(20, le=100)):
    """Wells and units around a point (for intakes and the integrated analysis)."""
    rows = db.execute(text(f"""SELECT {WELL_COLS}, ST_Distance(geom::geography, ST_SetSRID(ST_MakePoint(:x,:y),4326)::geography)/1000 km
        FROM gw_wells WHERE ST_DWithin(geom::geography, ST_SetSRID(ST_MakePoint(:x,:y),4326)::geography, :m)
        ORDER BY 23 LIMIT 500"""), {"x": lon, "y": lat, "m": km * 1000}).mappings().all()
    depths = [r["depth_m"] for r in rows if r["depth_m"]]
    return {"units": units_at(db, lon, lat), "count": len(rows), "radiusKm": km,
            "monitored": sum(1 for r in rows if r["origin"] == "rimas" or r["rimas"]),
            "medianDepthM": sorted(depths)[len(depths) // 2] if depths else None,
            "nearest": [{**well_out(r), "km": round(r["km"], 2)} for r in rows[:10]]}


def main(args: list[str]) -> None:
    logging.basicConfig(level=logging.INFO)
    t = time.perf_counter()
    with engine.begin() as c:
        out = {"units": load_units, "siagas": load_siagas, "rimas": load_rimas}[args[0]](c)
    print(json.dumps({"step": args[0], "seconds": round(time.perf_counter() - t, 1), **out}))


if __name__ == "__main__":
    main(sys.argv[1:])
