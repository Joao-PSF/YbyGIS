"""BHO 6 (ANA) into PostGIS: ottobasins by level and the main drainage segments, with full basin extents.

Basins come from the official per-level GeoPackages, read remotely by byte ranges (only the polygons of the
area, never the national file on disk). Selection, decided from the data (see README):
  level 1  6              Tocantins-Araguaia (938 386 km², PA/TO/MA/BA/MT/GO)
  level 2  6x, 71-74      sub-basins of the Tocantins and the coastal basins associated with Maranhão
  level 3  71x-74x        every sub-basin of 71-74, plus the Tocantins ones that reach Maranhão
  level 4  71xx-73xx      and every level-4 basin that reaches Maranhão
Nothing is clipped at state borders: each polygon is the complete official ottobasin.
"""

import json
import logging
import time
from typing import Any, Iterable

import httpx
from shapely import from_wkb, make_valid
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.geometry.base import BaseGeometry
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .common import BHO6_FILES, BHO6_RIVERS_SERVICE, IBGE_STATES, remote_gdal, touch_source

log = logging.getLogger("ybygis.water")
UF = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO", "21": "MA", "22": "PI",
      "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL", "28": "SE", "29": "BA", "31": "MG", "32": "ES",
      "33": "RJ", "35": "SP", "41": "PR", "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF"}
COASTAL = ("71", "72", "73", "74")
STORE_TOLERANCE = 0.001  # degrees (~110 m): storage/analysis geometry
LOW_TOLERANCE = 0.01  # degrees (~1.1 km): maps zoomed out
MIN_STATE_KM2 = 200  # a state is listed from 200 km² of overlap (geodesic); smaller contacts may be IBGE x BHO divide offsets


def as_multi(g: BaseGeometry) -> MultiPolygon:
    g = make_valid(g)
    if isinstance(g, Polygon):
        return MultiPolygon([g])
    if isinstance(g, MultiPolygon):
        return g
    polys = [p for p in getattr(g, "geoms", []) if isinstance(p, (Polygon, MultiPolygon))]
    flat = [q for p in polys for q in (p.geoms if isinstance(p, MultiPolygon) else [p])]
    return MultiPolygon(flat)


def load_states(c: Connection) -> dict[str, BaseGeometry]:
    r = httpx.get(IBGE_STATES, timeout=120)
    r.raise_for_status()
    touch_source(c, "ibge-ufs")
    states = {}
    for f in r.json()["features"]:
        code = f["properties"]["codarea"]
        geom = as_multi(shape(f["geometry"]))
        states[code] = geom
        c.execute(
            text("""INSERT INTO water_states (code, uf, source_id, geom) VALUES (:c, :uf, 'ibge-ufs', ST_GeomFromText(:g, 4326))
                    ON CONFLICT (code) DO UPDATE SET geom = excluded.geom"""),
            {"c": code, "uf": UF[code], "g": geom.wkt},
        )
    return states


def read_level(level: int, bbox: tuple[float, float, float, float]) -> Iterable[tuple[str, float, BaseGeometry]]:
    import pyogrio

    remote_gdal()
    t = time.perf_counter()
    _, _, geoms, fields = pyogrio.raw.read(f"/vsicurl/{BHO6_FILES}geoft_bho_ach_otto_nivel_{level:02d}.gpkg", bbox=bbox)
    log.info("BHO6 level %s: %s polygons in bbox, %.1f s", level, len(geoms), time.perf_counter() - t)
    for code, area, g in zip(fields[1], fields[3], from_wkb(geoms)):
        yield str(code), float(area), g


def import_basins(c: Connection) -> dict[str, Any]:
    states = load_states(c)
    ma = states["21"]
    touch_source(c, "ana-bho6")
    chosen: dict[str, tuple[int, float, BaseGeometry]] = {}

    def keep(level: int, bbox, rule) -> None:
        for code, area, g in read_level(level, bbox):
            if rule(code, g):
                chosen[code] = (level, area, g)

    reaches_ma = lambda g: g.intersects(ma) and g.intersection(ma).area > 1e-5  # noqa: E731
    keep(1, ma.bounds, lambda code, g: code == "6")
    toc = chosen["6"][2]
    keep(2, union_bounds(toc.bounds, ma.bounds), lambda code, g: code.startswith("6") or code in COASTAL)
    coastal = [chosen[k][2] for k in COASTAL]
    keep(3, union_bounds(*(g.bounds for g in coastal)), lambda code, g: code[:2] in COASTAL or (code.startswith("6") and reaches_ma(g)))
    keep(4, union_bounds(*(chosen[k][2].bounds for k in ("71", "72", "73")), ma.bounds),
         lambda code, g: code[:2] in ("71", "72", "73") or reaches_ma(g))

    for code, (level, area, g) in chosen.items():
        g = as_multi(g)
        covered = sorted(UF[k] for k, s in states.items() if g.intersects(s))  # refined geodesically in set_states
        share = g.intersection(ma).area / g.area
        store = as_multi(g.simplify(STORE_TOLERANCE, preserve_topology=True))
        low = as_multi(g.simplify(LOW_TOLERANCE, preserve_topology=True))
        c.execute(
            text("""INSERT INTO water_basins (code, level, area_km2, states, ma_share, source_id, geom, geom_low)
                    VALUES (:code, :level, :area, :states, :share, 'ana-bho6', ST_GeomFromText(:g, 4326), ST_GeomFromText(:low, 4326))
                    ON CONFLICT (code) DO UPDATE SET level = excluded.level, area_km2 = excluded.area_km2, states = excluded.states,
                      ma_share = excluded.ma_share, geom = excluded.geom, geom_low = excluded.geom_low"""),
            {"code": code, "level": level, "area": area, "states": covered, "share": share, "g": store.wkt, "low": low.wkt},
        )
    set_states(c)
    counts: dict[int, int] = {}
    for level, _, _ in chosen.values():
        counts[level] = counts.get(level, 0) + 1
    return {"basins": len(chosen), "byLevel": counts}


def set_states(c: Connection) -> None:
    """States a basin covers, from the geodesic area of the overlap (km²), at the stored precision."""
    c.execute(text("""UPDATE water_basins b SET states = coalesce((
        SELECT array_agg(st.uf ORDER BY st.uf) FROM water_states st
        WHERE ST_Intersects(st.geom, b.geom)
          AND ST_Area(ST_Intersection(st.geom, b.geom)::geography) > :min * 1e6), '{}')"""), {"min": MIN_STATE_KM2})


def union_bounds(*boxes: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


# ---------------------------------------------------------------- drainage (BHO6 trechos)

RIVER_FIELDS = "cotrecho,cobacia,cocursodag,noriocomp,nuareamont,nustrahler,nutrjus,dedominial"


def river_threshold(code: str, level: int) -> float:
    """Upstream area (km²) above which segments are stored: detailed inside Maranhão, main rivers elsewhere."""
    if code in ("71", "72", "73"):
        return 100.0
    return 1000.0


def fetch_rivers(client: httpx.Client, basin: BaseGeometry, min_area: float) -> Iterable[dict[str, Any]]:
    """Segments of one basin above min_area, filtered on the server (BHO6 hosted feature service)."""
    w, s, e, n = basin.bounds
    offset = 0
    while True:
        params = {
            "where": f"nuareamont >= {min_area}",
            "geometry": f"{w},{s},{e},{n}",
            "geometryType": "esriGeometryEnvelope",
            "inSR": 4674,
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": RIVER_FIELDS,
            "outSR": 4326,
            "resultOffset": offset,
            "resultRecordCount": 2000,
            "orderByFields": "cotrecho",
            "f": "geojson",
        }
        for attempt in range(4):
            try:
                r = client.get(BHO6_RIVERS_SERVICE + "/query", params=params, timeout=120)
                r.raise_for_status()
                data = r.json()
                break
            except (httpx.HTTPError, json.JSONDecodeError):
                if attempt == 3:
                    raise
                time.sleep(5 * (attempt + 1))
        feats = data.get("features", [])
        yield from feats
        if len(feats) < 2000 and not data.get("exceededTransferLimit"):
            return
        offset += len(feats)


def import_rivers(c: Connection, codes: list[str] | None = None) -> dict[str, Any]:
    """Main drainage of the stored level-1/2 basins. Needs the BHO6 hosted service to be online."""
    rows = c.execute(
        text("SELECT code, level, ST_AsBinary(geom) g FROM water_basins WHERE level <= 2 AND (:all OR code = ANY(:codes)) ORDER BY code"),
        {"all": codes is None, "codes": codes or []},
    ).all()
    touch_source(c, "ana-bho6-trechos")
    total = 0
    with httpx.Client(headers={"User-Agent": "YbyGIS/0.3"}) as client:
        for code, level, g in rows:
            basin = from_wkb(bytes(g))
            if level == 1:
                continue  # its level-2 sub-basins (6x) are imported one by one
            n = 0
            for f in fetch_rivers(client, basin, river_threshold(code, level)):
                p, geom = f["properties"], f.get("geometry")
                if not geom or not str(p.get("cobacia") or "").startswith(code):
                    continue  # the envelope also catches neighbours: keep only this basin's own segments
                c.execute(
                    text("""INSERT INTO water_rivers (cotrecho, cobacia, cocursodag, name, area_upstream_km2, strahler, downstream,
                              dominial, source_id, geom)
                            VALUES (:cotrecho, :cobacia, :cocursodag, :name, :area, :strahler, :down, :dom, 'ana-bho6-trechos',
                              ST_Multi(ST_GeomFromGeoJSON(:g)))
                            ON CONFLICT (cotrecho) DO NOTHING"""),
                    {"cotrecho": int(p["cotrecho"]), "cobacia": str(p["cobacia"]), "cocursodag": p.get("cocursodag"),
                     "name": p.get("noriocomp"), "area": float(p["nuareamont"]), "strahler": p.get("nustrahler"),
                     "down": p.get("nutrjus"), "dom": p.get("dedominial"), "g": json.dumps(geom)},
                )
                n += 1
            log.info("rivers %s: %s segments", code, n)
            total += n
    name_main_rivers(c)
    return {"segments": total}


def name_main_rivers(c: Connection) -> None:
    """A basin's main river is its stored segment with the largest upstream area (BHO criterion of main course)."""
    c.execute(
        text("""UPDATE water_basins b SET main_river = m.name FROM (
                  SELECT DISTINCT ON (b2.code) b2.code, r.name FROM water_basins b2
                  JOIN water_rivers r ON r.cobacia LIKE b2.code || '%' AND r.name IS NOT NULL
                  ORDER BY b2.code, r.area_upstream_km2 DESC) m
                WHERE b.code = m.code""")
    )


def name_from_stations(c: Connection) -> dict[str, Any]:
    """Without the BHO6 drainage service: name a basin after the BHO6 segment (noriocomp) at its river station with the
    largest drainage area, only when that segment's ottobasin code belongs to the basin (official names, BHO6 only)."""
    from .hydro import locate

    rows = c.execute(text("""SELECT DISTINCT ON (b.code) b.code, s.code, ST_X(s.geom), ST_Y(s.geom)
        FROM water_basins b JOIN water_stations s ON s.kind = 'fluviometrica' AND s.drainage_km2 IS NOT NULL AND ST_Intersects(b.geom, s.geom)
        WHERE b.level <= 3 AND b.main_river IS NULL AND (b.level = 1 OR right(b.code, 1) IN ('0','2','4','6','8')) ORDER BY b.code, s.drainage_km2 DESC""")).all()
    named = 0
    for code, st, lon, lat in rows:
        try:
            loc = locate(lon, lat)
        except Exception:  # noqa: BLE001 - remote failure: the basin keeps its code as name
            continue
        tr = loc.get("trecho") or {}
        if tr.get("name") and str(loc.get("cobacia") or "").startswith(code):
            c.execute(text("UPDATE water_basins SET main_river = :n WHERE code = :c"), {"n": tr["name"], "c": code})
            c.execute(text("UPDATE water_stations SET bho = CAST(:b AS jsonb) WHERE code = :s"), {"b": json.dumps(loc), "s": st})
            c.commit() if hasattr(c, "commit") and False else None
            named += 1
            log.info("basin %s named %s (station %s)", code, tr["name"], st)
    return {"candidates": len(rows), "named": named}
