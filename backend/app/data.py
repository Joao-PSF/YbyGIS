"""REST endpoints for properties, datasets, zones, geographic layers and the workspace layer settings."""

import json
import re
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel
from shapely.geometry import shape
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DataError, IntegrityError, InternalError
from sqlalchemy.orm import Session

from .db import get_db
from .models import Dataset, Layer, LayerFeature, Property, WorkspaceSettings, Zone, ZoneTombstone

router = APIRouter(prefix="/api")
Db = Annotated[Session, Depends(get_db)]

CATEGORIES = ("RESIDENCIAL", "COMERCIAL", "INDUSTRIAL", "PUBLICO", "SEM_DEFINICAO")
CHUNK = 5000
MAX_RECORDS_PER_REQUEST = 200_000
MAX_LAYER_FEATURES = 200_000
MAX_ZONE_VERTICES = 20_000


class Camel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


def first_line(e: Exception) -> str:
    """Database error text without the SQL statement and parameters that follow it."""
    return str(getattr(e, "orig", e)).splitlines()[0][:200]


def now() -> datetime:
    return datetime.now(timezone.utc)


def comp_key(s: str | None) -> str | None:
    """Same rule as the frontend's compKey: 03/2025 and 2025-03 become 202503."""
    if not s:
        return None
    s = s.strip()
    if re.fullmatch(r"\d{6}", s):
        return s
    if m := re.fullmatch(r"(\d{2})/(\d{4})", s):
        return m[2] + m[1]
    if m := re.match(r"(\d{4})-(\d{2})", s):
        return m[1] + m[2]
    return s


# ---------------------------------------------------------------- records


class RecordIn(Camel):
    matricula: str = Field(min_length=1, max_length=120)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)
    cat: str = "SEM_DEFINICAO"
    categoria: str | None = None
    economias: float | None = None
    situacao: str | None = None
    consumo: float | None = None
    faturamento: float | None = None
    competencia: str | None = None
    extra: dict[str, str] | None = None

    @field_validator("cat")
    @classmethod
    def known_cat(cls, v: str) -> str:
        return v if v in CATEGORIES else "SEM_DEFINICAO"


def record_row(dataset_id: str, r: RecordIn) -> dict[str, Any]:
    has_geo = r.lat is not None and r.lon is not None
    return {
        "dataset_id": dataset_id,
        "matricula": r.matricula,
        "cat": r.cat,
        "categoria": r.categoria,
        "economias": r.economias,
        "situacao": r.situacao,
        "consumo": r.consumo,
        "faturamento": r.faturamento,
        "competencia": r.competencia,
        "comp_key": comp_key(r.competencia),
        "extra": r.extra or None,
        "geom": f"SRID=4326;POINT({r.lon} {r.lat})" if has_geo else None,
    }


def write_records(db: Session, dataset_id: str, records: list[RecordIn], mode: Literal["replace", "merge"]) -> None:
    if len(records) > MAX_RECORDS_PER_REQUEST:
        raise HTTPException(413, f"Envie no máximo {MAX_RECORDS_PER_REQUEST} registros por requisição.")
    if mode == "replace":
        db.execute(delete(Property).where(Property.dataset_id == dataset_id))
    # the last occurrence of a matrícula wins, like mergeRecords in the frontend
    rows = list({r.matricula: record_row(dataset_id, r) for r in records}.values())
    for i in range(0, len(rows), CHUNK):
        stmt = insert(Property).values(rows[i : i + CHUNK])
        cols = {c: stmt.excluded[c] for c in rows[0] if c not in ("dataset_id", "matricula")}
        db.execute(stmt.on_conflict_do_update(constraint="uq_properties_dataset_matricula", set_=cols))
    db.execute(update(Dataset).where(Dataset.id == dataset_id).values(rev=Dataset.rev + 1, updated_at=now()))


RECORD_COLS = "p.dataset_id, p.matricula, p.cat, p.categoria, p.economias, p.situacao, p.consumo, p.faturamento, p.competencia, p.extra, ST_Y(p.geom) AS lat, ST_X(p.geom) AS lon"


def record_out(row: Any) -> dict[str, Any]:
    d = dict(row._mapping)
    out = {"datasetId": d.pop("dataset_id"), "lat": d.pop("lat"), "lon": d.pop("lon")}
    if isinstance(out["lat"], float):
        out["lat"], out["lon"] = round(out["lat"], 8), round(out["lon"], 8)
    if d.get("economias") is not None and float(d["economias"]).is_integer():
        d["economias"] = int(d["economias"])
    # missing fields stay missing: the card never shows invented zeros
    return out | {k: v for k, v in d.items() if v is not None}


# ---------------------------------------------------------------- datasets


class DatasetIn(Camel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=300)
    source: Literal["arquivo", "api", "exemplo", "postgresql"] = "arquivo"
    origin: str | None = None
    visible: bool = True
    opacity: float = Field(default=1, ge=0, le=1)
    color_mode: Literal["categoria", "unica"] = "categoria"
    color: str = "#2f7cf6"
    scope: Literal["mapa", "zonas"] = "mapa"
    display: Literal["agrupar", "pontos"] = "agrupar"
    imported_at: datetime | None = None
    fingerprint: str | None = Field(default=None, max_length=32)
    records: list[RecordIn] = []


class DatasetPatch(Camel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    origin: str | None = None
    visible: bool | None = None
    opacity: float | None = Field(default=None, ge=0, le=1)
    color_mode: Literal["categoria", "unica"] | None = None
    color: str | None = None
    scope: Literal["mapa", "zonas"] | None = None
    display: Literal["agrupar", "pontos"] | None = None


class RecordsIn(Camel):
    mode: Literal["replace", "merge"]
    records: list[RecordIn]
    origin: str | None = None
    base_rev: int | None = None  # when given, refuse the write if the base changed since (409)


def dataset_out(db: Session, ds: Dataset) -> dict[str, Any]:
    total, no_geo = db.execute(
        select(func.count(), func.count().filter(Property.geom.is_(None))).where(Property.dataset_id == ds.id)
    ).one()
    return {
        "id": ds.id,
        "name": ds.name,
        "source": ds.source,
        "origin": ds.origin,
        "importedAt": ds.imported_at.isoformat(),
        "updatedAt": ds.updated_at.isoformat(),
        "visible": ds.visible,
        "opacity": ds.opacity,
        "colorMode": ds.color_mode,
        "color": ds.color,
        "scope": ds.scope,
        "display": ds.display,
        "fingerprint": ds.fingerprint,
        "remote": {"count": total, "noGeo": no_geo, "rev": ds.rev},
    }


def get_dataset(db: Session, id: str) -> Dataset:
    ds = db.get(Dataset, id)
    if not ds:
        raise HTTPException(404, "Base não encontrada.")
    return ds


@router.get("/datasets")
def list_datasets(db: Db):
    return [dataset_out(db, d) for d in db.scalars(select(Dataset).order_by(Dataset.imported_at))]


@router.post("/datasets", status_code=201)
def create_dataset(body: DatasetIn, db: Db):
    if db.get(Dataset, body.id):
        raise HTTPException(409, "Já existe uma base com este id.")
    t = now()
    ds = Dataset(
        **body.model_dump(exclude={"records", "imported_at"}), imported_at=body.imported_at or t, updated_at=t, rev=1
    )
    db.add(ds)
    db.flush()
    if body.records:
        write_records(db, ds.id, body.records, "merge")
    db.commit()
    db.refresh(ds)
    return dataset_out(db, ds)


@router.patch("/datasets/{id}")
def patch_dataset(id: str, body: DatasetPatch, db: Db):
    ds = get_dataset(db, id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(ds, k, v)
    ds.updated_at = now()
    db.commit()
    return dataset_out(db, ds)


@router.delete("/datasets/{id}", status_code=204)
def delete_dataset(id: str, db: Db):
    db.delete(get_dataset(db, id))
    db.commit()


@router.post("/datasets/{id}/records")
def put_records(id: str, body: RecordsIn, db: Db):
    """replace: the base becomes exactly these records. merge: upsert by matrícula (atualizar)."""
    ds = get_dataset(db, id)
    if body.base_rev is not None and body.base_rev != ds.rev:
        raise HTTPException(409, {"reason": "changed", "message": "A base foi alterada no servidor desde a sua última leitura.", "dataset": dataset_out(db, ds)})
    write_records(db, id, body.records, body.mode)
    if body.origin:
        ds.origin = body.origin
    db.commit()
    db.refresh(ds)
    return dataset_out(db, ds)


@router.get("/datasets/{id}/records")
def dataset_records(id: str, db: Db, limit: int = Query(5000, ge=1, le=20000), offset: int = Query(0, ge=0)):
    get_dataset(db, id)
    rows = db.execute(
        text(f"SELECT {RECORD_COLS} FROM properties p WHERE p.dataset_id = :id ORDER BY p.id LIMIT :l OFFSET :o"),
        {"id": id, "l": limit, "o": offset},
    )
    return [record_out(r) for r in rows]


# A 4096-unit tile is drawn 512 px wide (8 units = 1 px). Grouping happens on a global Web Mercator grid computed
# from lon/lat with the projection formula, so only the output points are transformed: at 500 000 properties a z10
# tile went from 1.7 s to ~0.2 s (bench/bench_large.py) and groups no longer depend on tile edges.
TILE_SQL = """
WITH b AS (SELECT ST_TileEnvelope(:z, :x, :y) AS m),
c AS (
  SELECT p.id, p.matricula, p.cat, p.geom FROM properties p, b
  WHERE p.dataset_id = :ds AND p.geom && ST_Transform(b.m, 4326) {zone_filter}
),
cell AS (
  SELECT c.*, floor((ST_X(geom) + 180) / 360 * :cells) AS cx,
         floor((1 - ln(tan(radians(45 + greatest(least(ST_Y(geom), 85.05), -85.05) / 2))) / pi()) / 2 * :cells) AS cy
  FROM c
),
out AS ({body})
SELECT ST_AsMVT(t, 'p', 4096, 'g', 'fid') FROM (
  SELECT ST_AsMVTGeom(ST_Transform(out.geom, 3857), b.m, 4096, 64, true) AS g, {cols} FROM out, b
) t WHERE g IS NOT NULL
"""
# Grouped (below z15): one feature per 64 px cell (8 per tile side); the client sizes it by the square root of the count.
CLUSTERED = """
  SELECT ST_SetSRID(ST_MakePoint(avg(ST_X(geom)), avg(ST_Y(geom))), 4326) AS geom, min(id) AS fid,
         CASE WHEN count(*) > 1 THEN count(*) END AS point_count,
         CASE WHEN count(*) >= 1000 THEN round(count(*) / 1000.0, 1) || 'k' ELSE count(*)::text END AS point_count_abbreviated,
         min(matricula) AS m, min(cat) AS c
  FROM cell GROUP BY cx, cy
"""
CLUSTER_CELLS = 8
# Individual points while zoomed out: at most one point per 2 px cell (256 per tile side), so a tile stays bounded.
DOTS = "SELECT DISTINCT ON (cx, cy) geom, id AS fid, matricula AS m, cat AS c FROM cell ORDER BY cx, cy, id"
DOT_CELLS = 256
SINGLE = "SELECT geom, id AS fid, matricula AS m, cat AS c FROM c"


@router.get("/datasets/{id}/tiles/{z}/{x}/{y}.pbf")
def dataset_tile(
    id: str, z: int, x: int, y: int, db: Db, zones: str | None = Query(None, max_length=4000),
    display: Literal["agrupar", "pontos"] = "agrupar",
):
    """Vector tile with only the points of this tile. `zones` (comma list) limits to points inside those zones.
    `display=agrupar` groups points below zoom 15; `pontos` keeps them separate (thinned to one per 2 px below 13)."""
    if not (0 <= z <= 22 and 0 <= x < 2**z and 0 <= y < 2**z):
        raise HTTPException(400, "Tile inválido.")
    params: dict[str, Any] = {"z": z, "x": x, "y": y, "ds": id}
    zone_filter = ""
    if zones is not None:
        params["zones"] = [s.split(":")[0] for s in zones.split(",") if s][:200]  # "id:version", version only busts caches
        zone_filter = "AND EXISTS (SELECT 1 FROM zones zz WHERE zz.id = ANY(:zones) AND zz.visible AND ST_Intersects(zz.geom, p.geom))"
    body, per_tile = (SINGLE, 1) if z >= 15 else (CLUSTERED, CLUSTER_CELLS) if display == "agrupar" else (DOTS, DOT_CELLS) if z < 13 else (SINGLE, 1)
    params["cells"] = 2**z * per_tile
    cols = "out.fid, out.m, out.c" + (", out.point_count, out.point_count_abbreviated" if body is CLUSTERED else "")  # never the raw geom
    tile = db.execute(text(TILE_SQL.format(zone_filter=zone_filter, body=body, cols=cols)), params).scalar() or b""
    # the URL carries the dataset rev, so a cached tile is never stale
    return Response(bytes(tile), media_type="application/vnd.mapbox-vector-tile", headers={"Cache-Control": "max-age=3600"})


# ---------------------------------------------------------------- properties


@router.get("/properties")
def search_properties(
    db: Db,
    q: str | None = Query(None, description="prefixo da matrícula"),
    dataset: str | None = None,
    cat: str | None = None,
    bbox: str | None = Query(None, description="oeste,sul,leste,norte"),
    zone: str | None = None,
    limit: int = Query(50, ge=1, le=1000),
    offset: int = Query(0, ge=0),
):
    where, params = ["true"], {"l": limit, "o": offset}
    if q:
        where.append(r"lower(p.matricula) LIKE :q ESCAPE '\'")
        params["q"] = re.sub(r"([\\%_])", r"\\\1", q.strip().lower()) + "%"
    if dataset:
        where.append("p.dataset_id = :ds")
        params["ds"] = dataset
    if cat:
        where.append("p.cat = :cat")
        params["cat"] = cat
    if bbox:
        try:
            w, s, e, n = (float(v) for v in bbox.split(","))
        except ValueError:
            raise HTTPException(400, "bbox deve ser oeste,sul,leste,norte.")
        where.append("p.geom && ST_MakeEnvelope(:w, :s, :e, :n, 4326)")
        params |= {"w": w, "s": s, "e": e, "n": n}
    if zone:
        where.append("ST_Intersects(p.geom, (SELECT geom FROM zones WHERE id = :zone))")
        params["zone"] = zone
    cond = " AND ".join(where)
    total = db.execute(text(f"SELECT count(*) FROM properties p WHERE {cond}"), params).scalar()
    rows = db.execute(text(f"SELECT {RECORD_COLS} FROM properties p WHERE {cond} ORDER BY p.matricula LIMIT :l OFFSET :o"), params)
    return {"total": total, "items": [record_out(r) for r in rows]}


@router.get("/properties/{dataset_id}/{matricula}")
def get_property(dataset_id: str, matricula: str, db: Db):
    row = db.execute(
        text(f"SELECT {RECORD_COLS} FROM properties p WHERE p.dataset_id = :ds AND p.matricula = :m"),
        {"ds": dataset_id, "m": matricula},
    ).first()
    if not row:
        raise HTTPException(404, "Imóvel não encontrado.")
    return record_out(row)


@router.put("/properties/{dataset_id}/{matricula}")
def upsert_property(dataset_id: str, matricula: str, body: RecordIn, db: Db):
    get_dataset(db, dataset_id)
    if body.matricula != matricula:
        raise HTTPException(400, "A matrícula do corpo difere da URL.")
    write_records(db, dataset_id, [body], "merge")
    db.commit()
    return get_property(dataset_id, matricula, db)


# ---------------------------------------------------------------- zones


class PolygonIn(BaseModel):
    type: Literal["Polygon"]
    coordinates: list[list[tuple[float, float]]]

    @field_validator("coordinates")
    @classmethod
    def closed_rings(cls, rings: list[list[tuple[float, float]]]):
        if sum(map(len, rings)) > MAX_ZONE_VERTICES:
            raise ValueError(f"no máximo {MAX_ZONE_VERTICES} vértices por zona")
        if not rings or any(len(r) < 4 or r[0] != r[-1] for r in rings):
            raise ValueError("cada anel precisa de ao menos 4 posições e ser fechado")
        if any(not (-180 <= x <= 180 and -90 <= y <= 90) for r in rings for x, y in r):
            raise ValueError("coordenadas fora de WGS84")
        return rings


class ZoneIn(Camel):
    name: str = Field(min_length=1, max_length=200)
    color: str = Field(max_length=16)
    visible: bool = True
    version: int = 1
    created_at: datetime | None = None
    updated_at: datetime | None = None
    geometry: PolygonIn
    # revision the client last saw (null = creating). Omitted entirely = unconditional write (API users).
    base_rev: int | None = None


ZONE_COLS = "id, name, color, visible, version, rev, created_at, updated_at, ST_AsGeoJSON(geom, 9)::json AS geometry"


def zone_out(row: Any) -> dict[str, Any]:
    d = row._mapping
    return {
        "id": d["id"],
        "name": d["name"],
        "color": d["color"],
        "visible": d["visible"],
        "version": d["version"],
        "rev": d["rev"],
        "createdAt": d["created_at"].isoformat(),
        "updatedAt": d["updated_at"].isoformat(),
        "geometry": d["geometry"],
    }


@router.get("/zones")
def list_zones(db: Db):
    return [zone_out(r) for r in db.execute(text(f"SELECT {ZONE_COLS} FROM zones ORDER BY created_at"))]


@router.get("/zones/stats")
def all_zone_stats(db: Db, zone: list[str] | None = Query(None)):
    """Indicators per zone over every property base (same rules as the panel: latest competência only)."""
    params: dict[str, Any] = {}
    cond = ""
    if zone:
        cond, params["ids"] = "WHERE z.id = ANY(:ids)", zone
    rows = db.execute(
        text(
            f"""SELECT z.id, p.cat, p.comp_key, count(*) n,
                       count(p.economias) n_eco, sum(p.economias) eco,
                       count(p.consumo) n_con, sum(p.consumo) con,
                       count(p.faturamento) n_fat, sum(p.faturamento) fat
                FROM zones z JOIN properties p ON ST_Intersects(z.geom, p.geom)
                {cond} GROUP BY z.id, p.cat, p.comp_key"""
        ),
        params,
    ).all()
    ids = zone or db.scalars(select(Zone.id)).all()
    return {zid: summarize([r for r in rows if r.id == zid]) for zid in ids}


def summarize(rows: list[Any]) -> dict[str, Any]:
    by_cat = dict.fromkeys(CATEGORIES, 0)
    for r in rows:
        by_cat[r.cat] = by_cat.get(r.cat, 0) + r.n
    total = sum(r.n for r in rows)
    n_eco = sum(r.n_eco for r in rows)

    def latest(n: str, v: str):
        with_value = [r for r in rows if getattr(r, n)]
        if not with_value:
            return None
        last = max((r.comp_key or "" for r in with_value), default="")
        picked = [r for r in with_value if (r.comp_key or "") == last] if last else with_value
        count = sum(getattr(r, n) for r in picked)
        return {"value": sum(getattr(r, v) or 0 for r in picked), "competencia": last or None, "mixed": count < total}

    return {
        "total": total,
        "byCat": by_cat,
        "economias": sum(r.eco or 0 for r in rows) if n_eco else None,
        "consumo": latest("n_con", "con"),
        "faturamento": latest("n_fat", "fat"),
    }


@router.get("/zones/{id}")
def get_zone(id: str, db: Db):
    row = db.execute(text(f"SELECT {ZONE_COLS} FROM zones WHERE id = :id"), {"id": id}).first()
    if not row:
        raise HTTPException(404, "Zona não encontrada.")
    return zone_out(row)


def zone_conflict(reason: Literal["changed", "deleted"], db: Session, id: str):
    msg = "A zona foi alterada no servidor." if reason == "changed" else "A zona foi excluída no servidor."
    detail: dict[str, Any] = {"reason": reason, "message": msg}
    if reason == "changed":
        detail["zone"] = get_zone(id, db)
    return HTTPException(409, detail)


@router.put("/zones/{id}")
def put_zone(id: str, body: ZoneIn, db: Db):
    """Create or replace a zone (the client owns ids). With `baseRev`, the write only applies over that revision:
    otherwise 409 `changed` (with the server copy) or `deleted`. Repeating an identical write is not a conflict."""
    geom = func.ST_SetSRID(func.ST_GeomFromGeoJSON(body.geometry.model_dump_json()), 4326)
    try:
        cur = db.execute(
            select(Zone.rev, Zone.name, Zone.color, Zone.visible, func.ST_OrderingEquals(Zone.geom, geom).label("same_geom"))
            .where(Zone.id == id)
            .with_for_update()
        ).first()
        conditional = "base_rev" in body.model_fields_set
        tomb = db.get(ZoneTombstone, id) if cur is None else None
        if tomb and conditional:
            raise zone_conflict("deleted", db, id)
        if cur is not None and conditional and body.base_rev != cur.rev:
            if cur.same_geom and (cur.name, cur.color, cur.visible) == (body.name, body.color, body.visible):
                db.rollback()
                return get_zone(id, db)  # a retried write that already landed
            raise zone_conflict("changed", db, id)
        t = now()
        values = {
            "id": id,
            "name": body.name,
            "color": body.color,
            "visible": body.visible,
            "version": body.version,
            "rev": (cur.rev if cur else tomb.rev if tomb else 0) + 1,  # never reuse a revision
            "created_at": body.created_at or t,
            "updated_at": body.updated_at or t,
            "geom": geom,
        }
        stmt = insert(Zone).values(values)
        db.execute(stmt.on_conflict_do_update(index_elements=["id"], set_={k: stmt.excluded[k] for k in values if k not in ("id", "created_at")}))
        db.execute(delete(ZoneTombstone).where(ZoneTombstone.id == id))  # an unconditional write revives it
        db.commit()
    except (DataError, InternalError) as e:
        db.rollback()
        raise HTTPException(422, f"Geometria inválida: {first_line(e)}")
    return get_zone(id, db)


@router.delete("/zones/{id}", status_code=204)
def delete_zone(id: str, db: Db, base_rev: int | None = Query(None, alias="baseRev")):
    """Idempotent. With `baseRev`, a zone changed on the server since that revision is kept (409 `changed`)."""
    rev = db.scalar(select(Zone.rev).where(Zone.id == id).with_for_update())
    if rev is None:
        return
    if base_rev is not None and base_rev != rev:
        raise zone_conflict("changed", db, id)
    db.execute(delete(Zone).where(Zone.id == id))
    db.merge(ZoneTombstone(id=id, rev=rev + 1, deleted_at=now()))
    db.commit()


@router.get("/zones/{id}/stats")
def zone_stats(id: str, db: Db):
    get_zone(id, db)
    return all_zone_stats(db, [id])[id]


@router.get("/zones/{id}/properties")
def zone_properties(id: str, db: Db, limit: int = Query(300, ge=1, le=5000), offset: int = Query(0, ge=0)):
    get_zone(id, db)
    return search_properties(db, q=None, dataset=None, cat=None, bbox=None, zone=id, limit=limit, offset=offset)


# ---------------------------------------------------------------- geographic layers


class LayerIn(Camel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=300)
    visible: bool = True
    opacity: float = Field(default=1, ge=0, le=1)
    color: str = "#e8ad42"
    data: dict[str, Any]


class LayerPatch(Camel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    visible: bool | None = None
    opacity: float | None = Field(default=None, ge=0, le=1)
    color: str | None = None


def layer_out(db: Session, l: Layer) -> dict[str, Any]:
    n = db.scalar(select(func.count()).where(LayerFeature.layer_id == l.id))
    return {"id": l.id, "name": l.name, "visible": l.visible, "opacity": l.opacity, "color": l.color, "features": n}


@router.get("/layers")
def list_layers(db: Db):
    return [layer_out(db, l) for l in db.scalars(select(Layer).order_by(Layer.created_at))]


@router.post("/layers", status_code=201)
def create_layer(body: LayerIn, db: Db):
    fc = body.data
    features = fc.get("features") if fc.get("type") == "FeatureCollection" else [fc] if fc.get("type") == "Feature" else None
    if not isinstance(features, list):
        raise HTTPException(422, "Envie um GeoJSON FeatureCollection ou Feature.")
    features = [f for f in features if isinstance(f, dict) and isinstance(f.get("geometry"), dict)]
    if not features or len(features) > MAX_LAYER_FEATURES:
        raise HTTPException(422, f"A camada precisa ter entre 1 e {MAX_LAYER_FEATURES} feições com geometria.")
    for i, f in enumerate(features):
        try:
            shape(f["geometry"])  # structural check (ring sizes, nesting); PostGIS accepts degenerate rings
        except Exception as e:
            raise HTTPException(422, f"Feição {i + 1}: geometria malformada ({e}).")
    if db.get(Layer, body.id):
        raise HTTPException(409, "Já existe uma camada com este id.")
    db.add(Layer(**body.model_dump(exclude={"data"}), created_at=now()))
    db.flush()
    rows = [
        {
            "layer_id": body.id,
            "properties": f.get("properties") or None,
            "geom": func.ST_SetSRID(func.ST_GeomFromGeoJSON(json.dumps(f["geometry"])), 4326),
        }
        for f in features
    ]
    try:
        for i in range(0, len(rows), CHUNK):
            db.execute(insert(LayerFeature).values(rows[i : i + CHUNK]))
        db.commit()
    except (DataError, InternalError, IntegrityError) as e:
        db.rollback()
        raise HTTPException(422, f"GeoJSON com geometria inválida: {first_line(e)}")
    return layer_out(db, db.get(Layer, body.id))


@router.patch("/layers/{id}")
def patch_layer(id: str, body: LayerPatch, db: Db):
    l = db.get(Layer, id)
    if not l:
        raise HTTPException(404, "Camada não encontrada.")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(l, k, v)
    db.commit()
    return layer_out(db, l)


@router.delete("/layers/{id}", status_code=204)
def delete_layer(id: str, db: Db):
    db.execute(delete(Layer).where(Layer.id == id))
    db.commit()


@router.get("/layers/{id}/geojson")
def layer_geojson(id: str, db: Db):
    if not db.get(Layer, id):
        raise HTTPException(404, "Camada não encontrada.")
    rows = db.execute(
        text("SELECT ST_AsGeoJSON(geom, 9)::json AS g, properties FROM layer_features WHERE layer_id = :id ORDER BY id"),
        {"id": id},
    )
    return {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "geometry": r.g, "properties": r.properties or {}} for r in rows],
    }


# ---------------------------------------------------------------- workspace


class SettingsIn(Camel):
    layer_order: list[str] | None = None
    zones_layer: dict[str, Any] | None = None
    home_view: dict[str, Any] | None = None


@router.get("/workspace")
def get_workspace(db: Db):
    ws = db.get(WorkspaceSettings, "default")
    return {
        "settings": ws.settings if ws else {},
        "zones": list_zones(db),
        "datasets": list_datasets(db),
        "layers": list_layers(db),
    }


@router.put("/workspace/settings")
def put_settings(body: SettingsIn, db: Db):
    ws = db.get(WorkspaceSettings, "default") or WorkspaceSettings(key="default", settings={})
    ws.settings = {**ws.settings, **body.model_dump(by_alias=True, exclude_none=True)}
    db.merge(ws)
    db.commit()
    return ws.settings
