"""CBERS-4A endpoints with the INPE catalogue mocked and a small synthetic COG standing in for a scene."""

import json

import httpx
import morecantile
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform as warp

ITEM_ID = "CBERS4A_WPM_PCA_RGB321_20250521_205_116"
TMS = morecantile.tms.get("WebMercatorQuad")
ROTATED = {"type": "Polygon", "coordinates": [[[-44.28, -1.91], [-43.45, -2.08], [-43.61, -2.88], [-44.44, -2.71], [-44.28, -1.91]]]}


def stac_item(id=ITEM_ID, dt="2025-05-21T00:00:00Z", href=None):
    href = href or f"https://data.inpe.br/bdc/data/CB4A-WPM-PCA-FUSED/v001/205/116/2025/5/{id}.tif"
    return {
        "type": "Feature",
        "id": id,
        "collection": "CB4A-WPM-PCA-FUSED-1",
        "bbox": [-44.45, -2.89, -43.45, -1.91],
        "geometry": {"type": "Polygon", "coordinates": [[[-44.45, -2.89], [-43.45, -2.89], [-43.45, -1.91], [-44.45, -1.91], [-44.45, -2.89]]]},
        "properties": {"datetime": dt, "eo:cloud_cover": None},
        "assets": {
            "tci": {"href": href, "type": "image/tiff; application=geotiff; profile=cloud-optimized", "roles": ["data"], "bdc:size": 4367512169},
            "thumbnail": {"href": href.replace(".tif", ".png"), "type": "image/png", "roles": ["thumbnail"]},
        },
    }


@pytest.fixture()
def cbers(client, monkeypatch):
    from app import cbers as mod

    calls = []

    def handler(req: httpx.Request):
        calls.append(req)
        if req.url.path.endswith("/search"):
            items = [
                stac_item("CBERS4A_WPM_PCA_RGB321_20240514_205_116", "2024-05-14T00:00:00Z"),
                stac_item(),
                stac_item("CBERS4A_WPM_PCA_RGB321_20230307_205_116", "2023-03-07T00:00:00Z", href="https://evil.example/x.tif"),
            ]
            return httpx.Response(200, json={"features": items, "context": {"matched": 3, "returned": 3}})
        if "/items/" in req.url.path:
            id = req.url.path.rsplit("/", 1)[1]
            return httpx.Response(404) if id.endswith("999") else httpx.Response(200, json=stac_item(id))
        return httpx.Response(404)

    monkeypatch.setattr(mod, "client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    for cache in (mod.searches, mod.scenes, mod.tiles):
        cache.data.clear()
    mod.footprints.clear()
    # outlines are read from the COGs; the mocked scenes point at INPE, so stand in for that read
    monkeypatch.setattr(mod, "valid_footprint", lambda href: None if "20240514" in href else ROTATED)
    mod.tiles.size = 0
    mod.calls = calls
    return mod


def test_search_sorted_filtered_and_cached(client, cbers):
    r = client.get("/api/cbers/scenes", params={"bbox": "-44.27,-2.53,-44.23,-2.49"})
    assert r.status_code == 200
    scenes = r.json()["scenes"]
    # newest first; the item whose COG is outside data.inpe.br is dropped
    assert [s["id"] for s in scenes] == [ITEM_ID, "CBERS4A_WPM_PCA_RGB321_20240514_205_116"]
    s = scenes[0]
    assert (s["platform"], s["instrument"], s["gsd"], s["source"], s["cloudCover"]) == ("CBERS-4A", "WPM", 2, "INPE", None)
    body = json.loads(cbers.calls[0].content)
    assert body == {"collections": ["CB4A-WPM-PCA-FUSED-1"], "bbox": [-44.27, -2.53, -44.23, -2.49], "limit": 100}
    client.get("/api/cbers/scenes", params={"bbox": "-44.27,-2.53,-44.23,-2.49"})
    assert len(cbers.calls) == 1  # second identical query served from memory


def test_search_rejects_bad_or_huge_bbox(client, cbers):
    assert client.get("/api/cbers/scenes", params={"bbox": "a,b,c,d"}).status_code == 400
    assert client.get("/api/cbers/scenes", params={"bbox": "-60,-20,-40,0"}).status_code == 400
    assert not cbers.calls


def test_inpe_unavailable(client, cbers, monkeypatch):
    def down(req):
        raise httpx.ConnectError("no route to host")

    monkeypatch.setattr(cbers, "client", httpx.AsyncClient(transport=httpx.MockTransport(down)))
    r = client.get("/api/cbers/scenes", params={"bbox": "-44.3,-2.6,-44.2,-2.5"})
    assert r.status_code == 503 and "INPE indisponível" in r.json()["detail"]
    assert client.get(f"/api/cbers/scenes/{ITEM_ID}").status_code == 503


def test_scene_lookup_and_id_validation(client, cbers):
    assert client.get(f"/api/cbers/scenes/{ITEM_ID}").json()["cog"].startswith("https://data.inpe.br/bdc/data/")
    assert client.get("/api/cbers/scenes/CBERS4A_WPM_PCA_RGB321_20250521_205_999").status_code == 404
    assert client.get("/api/cbers/scenes/..%2F..%2Fetc").status_code in (400, 404)
    assert client.get("/api/cbers/tiles/http:evil/12/1/1.webp").status_code in (400, 404)


@pytest.fixture()
def local_cog(tmp_path):
    """200x200 px RGB COG in UTM 23S over São Luís; the left 50 columns are nodata (0)."""
    path = tmp_path / "scene.tif"
    data = np.full((3, 200, 200), 120, "uint8")
    data[:, :, :50] = 0
    profile = dict(driver="GTiff", width=200, height=200, count=3, dtype="uint8", nodata=0, crs="EPSG:32723",
                   transform=from_origin(583000, 9723000, 2, 2), tiled=True, blockxsize=128, blockysize=128)
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data)
    return str(path)


def test_tile_render_cache_and_limits(client, cbers, local_cog):
    from app.config import settings

    # register the scene with a local file instead of the 4 GB remote COG
    cbers.scenes.put(ITEM_ID, {**cbers.scene_out(stac_item()), "cog": local_cog})
    with rasterio.open(local_cog) as src:
        lon, lat = warp(src.crs, "EPSG:4326", [583300], [9722800])
    t = TMS.tile(lon[0], lat[0], 16)
    url = f"/api/cbers/tiles/{ITEM_ID}/16/{t.x}/{t.y}.webp"
    r = client.get(url)
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp" and r.content[:4] == b"RIFF"
    assert "max-age" in r.headers["cache-control"]
    before = cbers.stats["cacheHits"]
    assert client.get(url).content == r.content
    assert cbers.stats["cacheHits"] == before + 1
    # a tile far from the scene comes back as a transparent tile, not an error
    far = client.get(f"/api/cbers/tiles/{ITEM_ID}/16/0/0.webp")
    assert far.status_code == 200 and far.content == cbers.empty_tile()
    assert client.get(f"/api/cbers/tiles/{ITEM_ID}/{settings.cbers_min_zoom - 1}/0/0.webp").status_code == 400
    st = client.get("/api/cbers/status").json()
    assert st["tileCache"]["items"] >= 1 and st["tileCache"]["bytes"] <= st["tileCache"]["maxBytes"]


def test_tile_cache_is_bounded():
    from app.cbers import BytesLRU

    lru = BytesLRU(100)
    for i in range(10):
        lru.put(i, b"x" * 30)
    assert lru.size <= 100 and list(lru.data) == [7, 8, 9]


def test_tile_read_failure_is_502(client, cbers, tmp_path):
    cbers.scenes.put(ITEM_ID, {**cbers.scene_out(stac_item()), "cog": str(tmp_path / "missing.tif")})
    t = TMS.tile(-44.25, -2.51, 14)
    r = client.get(f"/api/cbers/tiles/{ITEM_ID}/14/{t.x}/{t.y}.webp")
    assert r.status_code == 502 and "INPE" in r.json()["detail"]


def test_search_returns_valid_data_outline(client, cbers):
    scenes = {s["id"]: s for s in client.get("/api/cbers/scenes", params={"bbox": "-44.3,-2.6,-44.2,-2.5"}).json()["scenes"]}
    assert scenes[ITEM_ID]["geometry"] == ROTATED and scenes[ITEM_ID]["footprint"] == "dados"
    # when the outline cannot be read, the catalogue rectangle stays and says so
    old = scenes["CBERS4A_WPM_PCA_RGB321_20240514_205_116"]
    assert old["footprint"] == "catalogo" and old["geometry"]["coordinates"][0][0] == [-44.45, -2.89]


def test_valid_footprint_excludes_nodata(local_cog):
    from shapely.geometry import shape

    from app.cbers import valid_footprint

    with rasterio.open(local_cog) as src:
        xs, ys = warp(src.crs, "EPSG:4326", [583000, 583100, 583400], [9722800] * 3)
    fp = shape(valid_footprint(local_cog))
    lon_nodata, lon_edge, lon_data = xs  # columns 0, 50 (first with data) and 200 (right edge)
    assert fp.bounds[0] > lon_nodata  # the empty left quarter is outside the outline
    assert fp.bounds[0] >= lon_edge - 1e-6
    assert fp.bounds[2] <= lon_data + 1e-6
