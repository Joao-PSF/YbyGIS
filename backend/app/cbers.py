"""CBERS-4A/WPM imagery from the INPE STAC catalogue, rendered on demand from the remote COGs.

Nothing is downloaded whole: GDAL reads only the byte ranges (512x512 blocks, or overview blocks) that
cover each requested web tile. Every cache below is in memory and bounded.
"""

import asyncio
import re
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from rasterio.errors import RasterioError
from rio_tiler.errors import TileOutsideBounds
from rio_tiler.io import Reader
from starlette.concurrency import run_in_threadpool

from .config import settings

router = APIRouter(prefix="/api/cbers")

SCENE_ID = re.compile(r"^CBERS4A_WPM_[A-Z0-9_]{1,80}$")
# collection summaries (verified 2026-11 at /collections/CB4A-WPM-PCA-FUSED-1); items do not repeat them
PRODUCT = {"platform": "CBERS-4A", "instrument": "WPM", "gsd": 2, "product": "RGB fusionado (PCA)", "source": "INPE"}
STAC_TTL = 30 * 60
MAX_BBOX_DEG = 4.0


class TTLCache:
    def __init__(self, maxsize: int, ttl: float):
        self.maxsize, self.ttl, self.data = maxsize, ttl, OrderedDict[Any, tuple[float, Any]]()

    def get(self, key):
        hit = self.data.get(key)
        if not hit or time.monotonic() - hit[0] > self.ttl:
            self.data.pop(key, None)
            return None
        self.data.move_to_end(key)
        return hit[1]

    def put(self, key, value):
        self.data[key] = (time.monotonic(), value)
        self.data.move_to_end(key)
        while len(self.data) > self.maxsize:
            self.data.popitem(last=False)


class BytesLRU:
    """Rendered tiles, capped by total size."""

    def __init__(self, max_bytes: int):
        self.max_bytes, self.size, self.data = max_bytes, 0, OrderedDict[Any, bytes]()

    def get(self, key):
        if key in self.data:
            self.data.move_to_end(key)
            return self.data[key]

    def put(self, key, value: bytes):
        if key in self.data:
            self.size -= len(self.data.pop(key))
        self.data[key] = value
        self.size += len(value)
        while self.size > self.max_bytes:
            self.size -= len(self.data.popitem(last=False)[1])


searches = TTLCache(maxsize=200, ttl=STAC_TTL)
# valid-data outline per scene: a scene file never changes, so it is computed once (a few hundred bytes each)
footprints: OrderedDict[str, dict[str, Any]] = OrderedDict()
footprint_slots = asyncio.Semaphore(6)  # all scenes of a typical area at once (~1.6 s, ~340 KB each)
scenes = TTLCache(maxsize=2000, ttl=6 * 3600)
tiles = BytesLRU(settings.cbers_tile_cache_mb * 1024 * 1024)
render_slots = asyncio.Semaphore(settings.cbers_max_concurrent)
stats = {"rendered": 0, "cacheHits": 0, "skippedObsolete": 0, "errors": 0, "inFlight": 0, "renderSeconds": 0.0, "slowestSeconds": 0.0}
client = httpx.AsyncClient(timeout=httpx.Timeout(20, connect=8), headers={"User-Agent": "YbyGIS/0.2"})


def scene_out(f: dict[str, Any]) -> dict[str, Any] | None:
    assets = f.get("assets") or {}
    # the collection advertises "rgb" but items publish "tci"; take any COG data asset as a fallback
    cog = assets.get("tci") or assets.get("rgb") or next(
        (a for a in assets.values() if "data" in a.get("roles", []) and "cloud-optimized" in a.get("type", "")), None
    )
    if not cog or not str(cog.get("href", "")).startswith(settings.cbers_data_prefix):
        return None
    p = f.get("properties") or {}
    return {
        "id": f["id"],
        "datetime": p.get("datetime"),
        "bbox": f.get("bbox"),
        "geometry": f.get("geometry"),
        "cloudCover": p.get("eo:cloud_cover"),  # INPE publishes null for this collection
        "thumbnail": (assets.get("thumbnail") or {}).get("href"),
        "cog": cog["href"],
        "sizeBytes": cog.get("bdc:size"),
        "collection": f.get("collection", settings.cbers_collection),
        **PRODUCT,
    }


def valid_footprint(href: str) -> dict[str, Any] | None:
    """Outline of the pixels that hold data, from the smallest overview (~1/128 of the scene, one small read).

    STAC publishes the raster's bounding rectangle, but the WPM swath is rotated inside it with empty corners;
    coverage checks and the choice of scenes that fill a view need the real outline.
    """
    import rasterio
    import rasterio.features
    import rasterio.warp
    from affine import Affine
    from shapely.geometry import mapping, shape
    from shapely.ops import unary_union

    with rasterio.open(href) as ds:
        f = (ds.overviews(1) or [1])[-1]
        h, w = max(ds.height // f, 1), max(ds.width // f, 1)
        mask = ds.dataset_mask(out_shape=(h, w))
        tr = ds.transform @ Affine.scale(ds.width / w, ds.height / h)
        parts = unary_union([shape(g) for g, _ in rasterio.features.shapes(mask, mask=mask > 0, transform=tr)])
        if parts.is_empty:
            return None
        poly = max(getattr(parts, "geoms", [parts]), key=lambda g: g.area)
        # one overview pixel inwards: never claim coverage where the edge may be empty
        poly = poly.buffer(-abs(tr.a)).simplify(abs(tr.a))
        if poly.is_empty or poly.geom_type != "Polygon":
            return None
        return rasterio.warp.transform_geom(ds.crs, "EPSG:4326", mapping(poly))


async def with_footprint(sc: dict[str, Any]) -> dict[str, Any]:
    """The scene with its valid-data outline when it can be read; otherwise STAC's rectangle, marked as such."""
    if sc["id"] not in footprints:
        async with footprint_slots:
            try:
                fp = await asyncio.wait_for(run_in_threadpool(valid_footprint, sc["cog"]), timeout=20)
            except Exception:  # noqa: BLE001 - INPE slow or file unreadable: keep the catalogue rectangle
                return {**sc, "footprint": "catalogo"}
        if fp:
            footprints[sc["id"]] = fp
            while len(footprints) > 5000:
                footprints.popitem(last=False)
    fp = footprints.get(sc["id"])
    return {**sc, "geometry": fp, "footprint": "dados"} if fp else {**sc, "footprint": "catalogo"}


def parse_bbox(bbox: str) -> tuple[float, float, float, float]:
    try:
        w, s, e, n = (float(v) for v in bbox.split(","))
    except ValueError:
        raise HTTPException(400, "bbox deve ser oeste,sul,leste,norte.")
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise HTTPException(400, "bbox fora de WGS84.")
    if e - w > MAX_BBOX_DEG or n - s > MAX_BBOX_DEG:
        raise HTTPException(400, "Área grande demais: aproxime o mapa para consultar as cenas.")
    return w, s, e, n


def unavailable(e: Exception) -> HTTPException:
    return HTTPException(503, f"Catálogo STAC do INPE indisponível no momento ({type(e).__name__}).")


@router.get("/scenes")
async def search_scenes(bbox: str, limit: int = 100):
    """CBERS-4A/WPM scenes intersecting the area, most recent first."""
    w, s, e, n = parse_bbox(bbox)
    key = (round(w, 3), round(s, 3), round(e, 3), round(n, 3), min(limit, 200))
    if (hit := searches.get(key)) is not None:
        return hit
    body = {"collections": [settings.cbers_collection], "bbox": [w, s, e, n], "limit": key[-1]}
    try:
        r = await client.post(f"{settings.stac_url}/search", json=body)
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as err:
        raise unavailable(err)
    found = sorted(filter(None, map(scene_out, data.get("features", []))), key=lambda x: x["datetime"] or "", reverse=True)
    found = list(await asyncio.gather(*map(with_footprint, found)))
    for sc in found:
        scenes.put(sc["id"], sc)
    out = {
        "scenes": found,
        "matched": (data.get("context") or {}).get("matched", data.get("numberMatched", len(found))),
        "queriedAt": datetime.now(timezone.utc).isoformat(),
    }
    searches.put(key, out)
    return out


async def get_scene(scene_id: str) -> dict[str, Any]:
    if not SCENE_ID.match(scene_id):
        raise HTTPException(400, "Identificador de cena inválido.")
    if sc := scenes.get(scene_id):
        return sc
    try:
        r = await client.get(f"{settings.stac_url}/collections/{settings.cbers_collection}/items/{scene_id}")
        if r.status_code == 404:
            raise HTTPException(404, "Cena não encontrada no catálogo do INPE.")
        r.raise_for_status()
        sc = scene_out(r.json())
    except (httpx.HTTPError, ValueError) as err:
        raise unavailable(err)
    if not sc:
        raise HTTPException(404, "A cena não tem um COG acessível.")
    sc = await with_footprint(sc)
    scenes.put(scene_id, sc)
    return sc


@router.get("/scenes/{scene_id}")
async def scene(scene_id: str):
    return await get_scene(scene_id)


_empty: bytes | None = None


def empty_tile() -> bytes:
    global _empty
    if _empty is None:
        import numpy as np
        from rio_tiler.models import ImageData

        _empty = ImageData(np.zeros((3, 256, 256), "uint8"), np.zeros((256, 256), "uint8")).render(img_format="WEBP")
    return _empty


def render(href: str, x: int, y: int, z: int) -> bytes:
    with Reader(href) as src:  # closed (and its handle released) right after the tile is read
        if not src.tile_exists(x, y, z):
            return empty_tile()
        img = src.tile(x, y, z, tilesize=256)  # nodata=0 in the COG becomes the alpha mask
    return img.render(img_format="WEBP", quality=85)


TILE_HEADERS = {"Cache-Control": "public, max-age=86400"}


@router.get("/tiles/{scene_id}/{z}/{x}/{y}.webp")
async def tile(scene_id: str, z: int, x: int, y: int, request: Request):
    if not (settings.cbers_min_zoom <= z <= 18 and 0 <= x < 2**z and 0 <= y < 2**z):
        raise HTTPException(400, f"Zoom fora do intervalo suportado ({settings.cbers_min_zoom}–18).")
    key = (scene_id, z, x, y)
    if (hit := tiles.get(key)) is not None:
        stats["cacheHits"] += 1
        return Response(hit, media_type="image/webp", headers=TILE_HEADERS)
    sc = await get_scene(scene_id)
    async with render_slots:
        # the map cancels requests for tiles that left the view; skip them instead of reading INPE
        if await request.is_disconnected():
            stats["skippedObsolete"] += 1
            return Response(status_code=204)
        stats["inFlight"] += 1
        t0 = time.perf_counter()
        try:
            data = await run_in_threadpool(render, sc["cog"], x, y, z)
        except TileOutsideBounds:
            data = empty_tile()
        except RasterioError as err:
            stats["errors"] += 1
            raise HTTPException(502, f"Falha ao ler a imagem no servidor do INPE ({type(err).__name__}).")
        finally:
            stats["inFlight"] -= 1
            spent = time.perf_counter() - t0  # almost all of it is waiting for INPE (local work is ~45 ms)
            stats["renderSeconds"] += spent
            stats["slowestSeconds"] = max(stats["slowestSeconds"], spent)
    stats["rendered"] += 1
    tiles.put(key, data)
    return Response(data, media_type="image/webp", headers=TILE_HEADERS)


@router.get("/status")
def status():
    import psutil

    return {
        **stats,
        "renderSeconds": round(stats["renderSeconds"], 1),
        "slowestSeconds": round(stats["slowestSeconds"], 2),
        "meanRenderSeconds": round(stats["renderSeconds"] / stats["rendered"], 2) if stats["rendered"] else None,
        "cacheHitRate": round(stats["cacheHits"] / (stats["cacheHits"] + stats["rendered"]), 3) if stats["rendered"] else None,
        "tileCache": {"items": len(tiles.data), "bytes": tiles.size, "maxBytes": tiles.max_bytes},
        "cachedSearches": len(searches.data),
        "cachedScenes": len(scenes.data),
        "cachedFootprints": len(footprints),
        "maxConcurrent": settings.cbers_max_concurrent,
        "gdalBlockCacheMb": settings.gdal_block_cache_mb,
        "gdalHttpCacheMb": settings.gdal_http_cache_mb,
        "gdalHttpMultirange": settings.gdal_http_multirange,
        "processRssMb": round(psutil.Process().memory_info().rss / 2**20, 1),
        "disk": "nenhum arquivo de imagem é gravado; caches apenas em memória",
    }


# ---------------------------------------------------------------- NDVI (CBERS-4A MUX, surface reflectance)
# NDVI needs red and near-infrared: the WPM PCA fused product above is RGB only, so it never feeds this. The MUX L4 SR
# collection publishes BAND7 (red) and BAND8 (nir) at 16 m plus a cloud mask, read here by window (no scene download).
NDVI_COLLECTION = "CB4A-MUX-L4-SR-1"
NDVI_MAX_DEG = 0.3  # ~33 km per side at native 16 m is ~4 M pixels per band: keeps a request within a few seconds
# CMASK classes per the Brazil Data Cube documentation of the CBERS-4/4A cloud mask: 0 = no data, 127 = clear, 255 = cloud
CMASK_NODATA, CMASK_CLEAR, CMASK_CLOUD = 0, 127, 255
NDVI_SCENE = re.compile(r"^CBERS_4A_MUX_\d{8}_\d{3}_\d{3}_L4$")
ndvi_items: dict[str, dict] = {}  # STAC items seen in listings; the item endpoint is often far slower than search


def ndvi_bbox(bbox: str) -> tuple[float, float, float, float]:
    w, s, e, n = parse_bbox(bbox)
    if e - w > NDVI_MAX_DEG or n - s > NDVI_MAX_DEG:
        raise HTTPException(400, f"Área grande demais para o NDVI (máximo {NDVI_MAX_DEG}° por lado): use uma zona menor.")
    return w, s, e, n


@router.get("/ndvi/scenes")
async def ndvi_scenes(bbox: str, limit: int = 12):
    """MUX surface-reflectance scenes over the area, most recent first."""
    w, s, e, n = ndvi_bbox(bbox)
    try:
        r = await client.post(f"{settings.stac_url}/search", json={"collections": [NDVI_COLLECTION], "bbox": [w, s, e, n], "limit": min(limit, 50)})
        r.raise_for_status()
        feats = r.json().get("features", [])
    except (httpx.HTTPError, ValueError) as err:
        raise unavailable(err)
    feats = [f for f in feats if {"BAND7", "BAND8", "CMASK"} <= set(f.get("assets", {}))]
    if len(ndvi_items) > 500:
        ndvi_items.clear()
    ndvi_items.update((f["id"], f) for f in feats)
    out = [{"id": f["id"], "date": (f["properties"].get("datetime") or "")[:10]} for f in feats]
    return {"collection": NDVI_COLLECTION, "scenes": sorted(out, key=lambda x: x["date"], reverse=True)}


def ndvi_classes(v):
    import numpy as np

    edges = [(-1, 0, "água / sem vegetação (< 0)"), (0, 0.2, "solo exposto / urbano (0–0,2)"), (0.2, 0.4, "vegetação esparsa (0,2–0,4)"),
             (0.4, 0.6, "vegetação moderada (0,4–0,6)"), (0.6, 1.01, "vegetação densa (≥ 0,6)")]
    return [{"label": lab, "share": float(np.mean((v >= a) & (v < b))) if v.size else 0.0} for a, b, lab in edges]


def ndvi_compute(hrefs: dict[str, str], bounds: tuple[float, float, float, float], geom: dict | None = None) -> dict[str, Any]:
    """Indicators count only pixels whose centre falls inside `geom` (the zone polygon); the read itself is the window."""
    import base64

    import numpy as np
    from rasterio.features import geometry_mask
    from rasterio.transform import from_bounds
    from rio_tiler.models import ImageData

    parts = {}
    for k, href in hrefs.items():
        with Reader(href) as src:
            # native resolution (max_size=None): the overviews of CMASK are averaged and would blur its classes
            parts[k] = src.part(bounds, dst_crs="EPSG:4326", bounds_crs="EPSG:4326", max_size=None, resampling_method="nearest")
    red = parts["BAND7"].data[0].astype("float32")
    nir = parts["BAND8"].data[0].astype("float32")
    cm = parts["CMASK"].data[0]
    inside = np.ones(red.shape, bool)
    if geom:
        tr = from_bounds(*bounds, red.shape[1], red.shape[0])
        inside = geometry_mask([geom], red.shape, tr, invert=True)
        if not inside.any():  # polygon thinner than one 16 m pixel: take the pixels it touches
            inside = geometry_mask([geom], red.shape, tr, invert=True, all_touched=True)
    data = inside & (parts["BAND7"].mask > 0) & (parts["BAND8"].mask > 0) & (red > 0) & (nir > 0) & (cm != CMASK_NODATA)
    clear = data & (cm == CMASK_CLEAR)
    cloud = data & (cm == CMASK_CLOUD)
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = np.where(clear, (nir - red) / (nir + red), np.nan)
    v = ndvi[clear]
    total = max(int(inside.sum()), 1)
    # colour ramp brown -> yellow -> green over NDVI -0.1..0.8; cloud and no-data stay transparent
    t = np.clip((np.nan_to_num(ndvi, nan=0) + 0.1) / 0.9, 0, 1)
    rgb = np.stack([np.interp(t, [0, 0.45, 1], c) for c in ([140, 235, 26], [90, 210, 120], [40, 70, 40])]).astype("uint8")
    png = ImageData(np.ma.MaskedArray(rgb, mask=np.broadcast_to(~clear, rgb.shape))).render(img_format="PNG")
    stats = None
    if v.size:
        p10, p50, p90 = (float(x) for x in np.percentile(v, [10, 50, 90]))
        stats = {"mean": float(v.mean()), "p10": p10, "median": p50, "p90": p90}
    w, s, e, n = bounds
    return {
        "coverage": {"clear": float(clear.sum() / total), "cloud": float(cloud.sum() / total), "noData": float(1 - data.sum() / total)},
        "stats": stats, "classes": ndvi_classes(v),
        "image": "data:image/png;base64," + base64.b64encode(png).decode(),
        "coordinates": [[w, n], [e, n], [e, s], [w, s]],
        "pixels": int(total),
    }


class NdviRequest(BaseModel):
    geometry: dict[str, Any]  # GeoJSON Polygon/MultiPolygon in WGS84 (the zone)
    scene: str | None = None


def zone_geometry(g: dict[str, Any]) -> tuple[dict[str, Any], tuple[float, float, float, float]]:
    from shapely.geometry import mapping, shape

    try:
        geom = shape(g)
    except Exception:
        raise HTTPException(400, "Geometria GeoJSON inválida.")
    if geom.geom_type not in ("Polygon", "MultiPolygon") or geom.is_empty:
        raise HTTPException(400, "O NDVI precisa de um polígono (a zona).")
    w, s, e, n = geom.bounds
    return mapping(geom.buffer(0) if not geom.is_valid else geom), ndvi_bbox(f"{w},{s},{e},{n}")


@router.post("/ndvi")
async def ndvi(req: NdviRequest):
    """NDVI = (NIR − red) / (NIR + red) over clear pixels inside the zone, from one MUX L4 SR scene (latest when not given)."""
    geom, (w, s, e, n) = zone_geometry(req.geometry)
    scene = req.scene
    if scene and not NDVI_SCENE.match(scene):
        raise HTTPException(400, "Identificador de cena MUX inválido.")
    try:
        item = ndvi_items.get(scene) if scene else None
        if not item:
            query = {"ids": [scene]} if scene else {"bbox": [w, s, e, n]}
            r = await client.post(f"{settings.stac_url}/search", json={"collections": [NDVI_COLLECTION], "limit": 1, **query})
            r.raise_for_status()
            feats = r.json().get("features", [])
            if not feats:
                raise HTTPException(404, "Cena MUX não encontrada no catálogo do INPE." if scene else
                                    "Nenhuma cena CBERS-4A MUX com reflectância de superfície cobre esta área.")
            item = feats[0]
    except (httpx.HTTPError, ValueError) as err:
        raise unavailable(err)
    assets = item.get("assets", {})
    if not {"BAND7", "BAND8", "CMASK"} <= set(assets):
        raise HTTPException(422, "A cena não publica as bandas vermelha (BAND7), infravermelho próximo (BAND8) e a máscara de nuvens.")
    try:
        out = await run_in_threadpool(ndvi_compute, {k: assets[k]["href"] for k in ("BAND7", "BAND8", "CMASK")}, (w, s, e, n), geom)
    except RasterioError as err:
        raise HTTPException(503, f"Leitura das bandas no servidor do INPE falhou ({type(err).__name__}).")
    return {
        "scene": item["id"], "date": (item["properties"].get("datetime") or "")[:10], "collection": NDVI_COLLECTION,
        **out,
        "method": "NDVI = (NIR − vermelho) / (NIR + vermelho) com BAND8 (NIR) e BAND7 (vermelho) da CBERS-4A/MUX, reflectância de "
                  "superfície (L4 SR), 16 m, só nos pixels com centro dentro do polígono da zona. Máscara CMASK do INPE (Brazil Data "
                  "Cube): 127 = limpo, 255 = nuvem, 0 = sem dado; só pixels limpos entram. Sombras de nuvem não são removidas.",
        "source": "INPE — Brazil Data Cube, coleção CB4A-MUX-L4-SR-1 (leitura por janela, nenhum arquivo gravado)",
    }
