"""Monitor de Secas (ANA): monthly drought severity maps.

The catalogue (every published month) is small and fully stored. Polygons are imported per month, when used: the
official zip is downloaded to a temporary file, the national map is clipped to the extent of the imported basins
(not to Maranhão), simplified, stored, and the zip is deleted.
The shapefile layers are cumulative ("S1" covers S1 to S4); exclusive bands are stored. Classes: SI = sem seca relativa (condição normal para a climatologia local), S0 fraca, S1 moderada,
S2 grave, S3 extrema, S4 excepcional. The map describes observed conditions only.
"""

import logging
import os
import tempfile
import time
from datetime import datetime
from typing import Any

import httpx
from shapely import from_wkb
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .bho import as_multi
from .common import DROUGHT_API, DROUGHT_FILES, now, touch_source

log = logging.getLogger("ybygis.water")
CLASSES = {
    "SI": "Sem seca relativa",
    "S0": "Seca fraca",
    "S1": "Seca moderada",
    "S2": "Seca grave",
    "S3": "Seca extrema",
    "S4": "Seca excepcional",
}
SIMPLIFY = 0.002  # degrees (~220 m); the official map is drawn at state scale


def api(client: httpx.Client, params: dict) -> Any:
    for attempt in range(4):
        try:
            r = client.get(DROUGHT_API, params=params, timeout=60)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError):
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def sync_catalogue(c: Connection, client: httpx.Client | None = None) -> dict[str, Any]:
    """Every published month (final maps only), most recent first."""
    own = client is None
    client = client or httpx.Client(headers={"User-Agent": "YbyGIS/0.3"})
    try:
        touch_source(c, "ana-monitor-secas")
        page, items = 1, []
        while True:
            d = api(client, {"orderBy": "id", "limit": 100, "page": page})
            items += d["list"]
            if page >= d["paginator"]["page"]["total"]:
                break
            page += 1
        for m in items:
            if not m.get("final"):
                continue
            c.execute(
                text("""INSERT INTO water_drought_maps (id, year, month, name, published_at, source_id)
                        VALUES (:id, :y, :m, :name, :pub, 'ana-monitor-secas')
                        ON CONFLICT (year, month) DO UPDATE SET id = excluded.id, name = excluded.name, published_at = excluded.published_at"""),
                {"id": m["id"], "y": m["ano"], "m": m["mes"], "name": m["nome"], "pub": parse_dt(m.get("data_criacao"))},
            )
        latest = c.execute(text("SELECT year, month FROM water_drought_maps ORDER BY year DESC, month DESC")).all()
        return {"maps": len(latest), "latest": [tuple(r) for r in latest]}
    finally:
        if own:
            client.close()


def parse_dt(v: str | None) -> datetime | None:
    if not v or v == "None":
        return None
    return datetime.fromisoformat(v.replace(" ", "T"))


def import_month(c: Connection, year: int, month: int, client: httpx.Client | None = None) -> dict[str, Any]:
    import pyogrio

    own = client is None
    client = client or httpx.Client(headers={"User-Agent": "YbyGIS/0.3"}, follow_redirects=True)
    tmp = None
    try:
        d = api(client, {"mes": month, "ano": year, "final": "true", "response_format": "apil5", "use_fk": "true",
                         "include_all_obj_fk": "true", "limit": 5})
        found = d["data"]["list"]
        if not found:
            raise LookupError(f"Mapa {month:02d}/{year} não publicado no Monitor de Secas.")
        m = found[0]
        shape = (m.get("shape") or [{}])[0].get("path")
        if not shape:
            raise LookupError(f"O mapa {month:02d}/{year} não tem shapefile publicado.")
        report = (m.get("relatorio") or [{}])[0].get("path")
        t = time.perf_counter()
        fd, tmp = tempfile.mkstemp(suffix=".zip", prefix="ybygis-secas-")
        size = 0
        with os.fdopen(fd, "wb") as f, client.stream("GET", DROUGHT_FILES + shape, timeout=180) as r:
            r.raise_for_status()
            for chunk in r.iter_bytes(1 << 16):
                f.write(chunk)
                size += len(chunk)
        zp = tmp.replace("\\", "/")
        layer = main_layer(zp)
        _, _, geoms, fields = pyogrio.raw.read(f"/vsizip/{zp}/{layer}")
        cumulative = {str(v).upper(): g for v, g in zip(fields[0], from_wkb(geoms)) if g is not None}
        c.execute(text("DELETE FROM water_drought_areas WHERE map_id = :id"), {"id": m["id"]})
        stored = 0
        for cat, g in exclusive_bands(cumulative).items():
            geom = as_multi(g.simplify(SIMPLIFY, preserve_topology=True))
            stored += c.execute(
                text("""INSERT INTO water_drought_areas (map_id, category, geom)
                        SELECT :id, :cat, ST_Multi(ST_CollectionExtract(ST_Intersection(ST_GeomFromText(:g, 4326), r.region), 3))
                        FROM (SELECT ST_Buffer(ST_Envelope(ST_Collect(geom_low)), 0.2) region FROM water_basins WHERE level <= 2) r
                        WHERE ST_Intersects(ST_GeomFromText(:g, 4326), r.region)"""),
                {"id": m["id"], "cat": cat, "g": geom.wkt},
            ).rowcount
        c.execute(
            text("""UPDATE water_drought_maps SET shape_url = :shape, report_url = :report, area_stats = CAST(:stats AS jsonb),
                    imported_at = :now WHERE id = :id"""),
            {"id": m["id"], "shape": DROUGHT_FILES + shape, "report": DROUGHT_FILES + report if report else None,
             "stats": __import__("json").dumps(m.get("area") or []), "now": now()},
        )
        return {"year": year, "month": month, "layer": layer, "classes": stored, "downloadedBytes": size,
                "seconds": round(time.perf_counter() - t, 1)}
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)  # the zip is an intermediate: only the clipped polygons are kept
        if own:
            client.close()


ORDER = ["SI", "S0", "S1", "S2", "S3", "S4"]


def exclusive_bands(cumulative: dict) -> dict:
    """The official polygons are cumulative (SI = whole area, S0 = S0 to S4, S1 = S1 to S4, ...): each band is a class
    minus the next more severe one present, so every point gets exactly one class."""
    unknown = set(cumulative) - set(ORDER)
    if unknown:
        raise ValueError(f"Classes inesperadas no mapa do Monitor de Secas: {sorted(unknown)}")
    present = [k for k in ORDER if k in cumulative]
    out = {}
    for i, k in enumerate(present):
        g = cumulative[k]
        if i + 1 < len(present):
            g = g.difference(cumulative[present[i + 1]])
        if not g.is_empty:
            out[k] = g
    return out


def main_layer(zp: str) -> str:
    """The severity polygons: the shapefile with the class field, not the '_isolado' variant, impacts or UF limits."""
    import zipfile

    names = [n for n in zipfile.ZipFile(zp).namelist() if n.lower().endswith(".shp")]
    candidates = [n for n in names if "impacto" not in n.lower() and "isolado" not in n.lower() and "/" not in n]
    if len(candidates) != 1:
        raise ValueError(f"Shapefile principal não identificado no arquivo do Monitor de Secas: {names}")
    return candidates[0]
