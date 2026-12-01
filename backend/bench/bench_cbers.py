"""Where does a fresh CBERS-4A screen spend its time? Measures against the real INPE servers.

Run from backend/ (each run is a fresh process, so every GDAL cache starts empty):
  .venv\\Scripts\\python -m bench.bench_cbers parallel 6     # GDAL default: parallel ranges inside each read
  .venv\\Scripts\\python -m bench.bench_cbers serial 6       # GDAL_HTTP_MULTIRANGE=SERIAL: shared byte cache
Nothing is written to disk; bytes are what the whole machine received (an upper bound).
"""

import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor

mode = sys.argv[1] if len(sys.argv) > 1 else "serial"
workers = int(sys.argv[2]) if len(sys.argv) > 2 else 6
z = int(sys.argv[3]) if len(sys.argv) > 3 else 16
if mode == "serial":
    os.environ["GDAL_HTTP_MULTIRANGE"] = "SERIAL"
elif mode == "parallel":
    os.environ["GDAL_HTTP_MULTIRANGE"] = "YES"

import httpx  # noqa: E402
import morecantile  # noqa: E402
import psutil  # noqa: E402

from app.config import settings  # noqa: E402  (GDAL environment)
from rio_tiler.io import Reader  # noqa: E402

CENTER = (-44.252, -2.507)  # Cohama, São Luís
TMS = morecantile.tms.get("WebMercatorQuad")
SCENE = "CBERS4A_WPM_PCA_RGB321_20240915_205_116"


def screen_tiles(z: int, width=1024, height=768):
    """256 px tiles MapLibre requests for a width×height screen at map zoom z-1 (raster tileSize 256)."""
    cx, cy = TMS.xy(*CENTER)
    res = 2 * 6378137 * 3.141592653589793 / (256 * 2**z)
    west, south = TMS.lnglat(cx - width * res / 2, cy - height * res / 2)
    east, north = TMS.lnglat(cx + width * res / 2, cy + height * res / 2)
    return list(TMS.tiles(west, south, east, north, [z]))


def rx():
    return psutil.net_io_counters().bytes_recv


def main():
    t = time.perf_counter()
    item = httpx.get(f"{settings.stac_url}/collections/{settings.cbers_collection}/items/{SCENE}", timeout=30).json()
    stac_item_s = time.perf_counter() - t
    t = time.perf_counter()
    httpx.post(f"{settings.stac_url}/search", json={"collections": [settings.cbers_collection], "bbox": [-44.3, -2.56, -44.2, -2.46]}, timeout=30)
    stac_search_s = time.perf_counter() - t
    href = item["assets"]["tci"]["href"]
    tiles = screen_tiles(z)

    r0, t = rx(), time.perf_counter()
    with Reader(href) as src:
        open_s, open_mb = time.perf_counter() - t, (rx() - r0) / 2**20
        size = f"{src.dataset.width}x{src.dataset.height} px, blocks {src.dataset.block_shapes[0]}"

    def one(tile):
        t0 = time.perf_counter()
        with Reader(href) as src:
            t1 = time.perf_counter()
            img = src.tile(tile.x, tile.y, tile.z, tilesize=256)
        t2 = time.perf_counter()
        img.render(img_format="WEBP", quality=85)
        return t1 - t0, t2 - t1, time.perf_counter() - t2, time.perf_counter() - t_start

    r0 = rx()
    t_start = time.perf_counter()
    with ThreadPoolExecutor(workers) as ex:
        cold = list(ex.map(one, tiles))
    wall, mb = time.perf_counter() - t_start, (rx() - r0) / 2**20
    done = sorted(x[3] for x in cold)

    r0, t = rx(), time.perf_counter()
    warm = [one(tl) for tl in tiles]
    warm_s, warm_mb = time.perf_counter() - t, (rx() - r0) / 2**20

    print(f"mode={mode} workers={workers} screen=1024x768 at map zoom {z - 1} ({len(tiles)} tiles z{z}) scene={SCENE} ({size})")
    print(f"  STAC: item {stac_item_s:.2f} s, search {stac_search_s:.2f} s | open (header): {open_s:.2f} s, {open_mb:.2f} MB")
    print(f"  COLD screen: {wall:.1f} s, {mb:.1f} MB ({mb / wall:.2f} MB/s); half the tiles by {done[len(done) // 2]:.1f} s")
    print(f"    per tile (median): open {statistics.median(x[0] for x in cold):.2f} s, read {statistics.median(x[1] for x in cold):.2f} s, "
          f"encode {statistics.median(x[2] for x in cold) * 1000:.0f} ms")
    print(f"  WARM (same tiles again, sequential): {warm_s:.2f} s, {warm_mb:.2f} MB; per tile read "
          f"{statistics.median(x[1] for x in warm) * 1000:.0f} ms + encode {statistics.median(x[2] for x in warm) * 1000:.0f} ms")


if __name__ == "__main__":
    main()
