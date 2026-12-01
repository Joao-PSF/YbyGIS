"""A fresh CBERS-4A screen through the running YbyGIS API, as the browser loads it.

Chromium sends at most 6 requests at a time to one host (HTTP/1.1); MapLibre spreads tiles over the URLs it is
given by (x + y) % n. Start the API on a fresh process (empty caches), then, from backend/:
  .venv\\Scripts\\python -m bench.bench_api_tiles http://localhost:8001/api                       # one host
  .venv\\Scripts\\python -m bench.bench_api_tiles http://localhost:8001/api,http://127.0.0.1:8001/api  # two hosts
"""

import asyncio
import sys
import time

import httpx

from bench.bench_cbers import SCENE, screen_tiles

PER_HOST = 6


async def main():
    bases = sys.argv[1].split(",")
    scene = sys.argv[2] if len(sys.argv) > 2 else SCENE
    z = int(sys.argv[3]) if len(sys.argv) > 3 else 16
    tiles = screen_tiles(z)
    limits = [asyncio.Semaphore(PER_HOST) for _ in bases]
    done: list[float] = []
    sizes: list[int] = []
    async with httpx.AsyncClient(timeout=120) as c:
        t0 = time.perf_counter()

        async def get(t):
            i = (t.x + t.y) % len(bases)
            async with limits[i]:
                r = await c.get(f"{bases[i]}/cbers/tiles/{scene}/{t.z}/{t.x}/{t.y}.webp")
                r.raise_for_status()
                sizes.append(len(r.content))
                done.append(time.perf_counter() - t0)

        await asyncio.gather(*map(get, tiles))
        wall = time.perf_counter() - t0
        st = (await c.get(f"{bases[0]}/cbers/status")).json()
    done.sort()
    print(f"{len(bases)} host(s) x {PER_HOST}: {len(tiles)} tiles in {wall:.1f} s; first at {done[0]:.1f} s, "
          f"half at {done[len(done) // 2]:.1f} s; {sum(sizes) / 1024:.0f} KB of WEBP to the browser; "
          f"API: mean {st['meanRenderSeconds']} s/tile, slowest {st['slowestSeconds']} s, RSS {st['processRssMb']} MB, "
          f"multirange={st.get('gdalHttpMultirange', 'YES (antigo)')}, max {st['maxConcurrent']}")


if __name__ == "__main__":
    asyncio.run(main())
