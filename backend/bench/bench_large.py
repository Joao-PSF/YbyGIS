"""10 000 / 100 000 / 500 000 synthetic properties through the API, on an isolated database.

Setup (from backend/), nothing touches the main database:
  1. docker exec ybygis-db createdb -U ybygis ybygis_bench
  2. $env:YBY_DATABASE_URL="postgresql+psycopg://ybygis:ybygis@127.0.0.1:5433/ybygis_bench"; .venv\\Scripts\\alembic upgrade head
  3. start an API on :8002 with the same YBY_DATABASE_URL
  4. .venv\\Scripts\\python -m bench.bench_large http://localhost:8002/api 10000 100000 500000
Each size is imported, measured and (except the last, kept for the browser test) deleted again.
"""

import json
import random
import statistics
import sys
import time

import httpx
import morecantile
from sqlalchemy import create_engine, text

DB = "postgresql+psycopg://ybygis:ybygis@127.0.0.1:5433/ybygis_bench"
TMS = morecantile.tms.get("WebMercatorQuad")
CATS = [("RESIDENCIAL", 0.72), ("COMERCIAL", 0.18), ("INDUSTRIAL", 0.035), ("PUBLICO", 0.025), ("SEM_DEFINICAO", 0.04)]
# São Luís island, where the synthetic bairros are spread
ISLAND = (-44.36, -2.66, -44.06, -2.46)
CHUNK = 5000


def records(n: int, seed=7):
    rnd = random.Random(seed)
    bairros = [(rnd.uniform(ISLAND[0] + 0.02, ISLAND[2] - 0.02), rnd.uniform(ISLAND[1] + 0.02, ISLAND[3] - 0.02), rnd.uniform(0.003, 0.009), rnd.random()) for _ in range(40)]
    weights = [b[3] for b in bairros]
    cats, cw = zip(*CATS)
    out = []
    for i in range(n):
        if rnd.random() < 0.05:
            lon, lat = rnd.uniform(ISLAND[0], ISLAND[2]), rnd.uniform(ISLAND[1], ISLAND[3])
        else:
            cx, cy, sd, _ = rnd.choices(bairros, weights)[0]
            lon, lat = rnd.gauss(cx, sd), rnd.gauss(cy, sd)
        cat = rnd.choices(cats, cw)[0]
        consumo = round(rnd.lognormvariate(2.6 if cat == "RESIDENCIAL" else 3.6, 0.6), 1)
        out.append({
            "matricula": f"{i + 1:08d}",
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "cat": cat,
            "categoria": cat,
            "economias": rnd.choice([1, 1, 1, 1, 2, 3]),
            "situacao": rnd.choices(["ATIVA", "CORTADA", "SUSPENSA"], [0.88, 0.07, 0.05])[0],
            "consumo": consumo,
            "faturamento": round(consumo * rnd.uniform(5.5, 9.5), 2),
            "competencia": "202610",
            "extra": {"bairro": f"Bairro {bairros.index(rnd.choices(bairros, weights)[0]) + 1}"},
        })
    return out


def timed(fn, repeat=5):
    """Median of `repeat` runs (after one warm-up), in ms, and the last result."""
    fn()
    ts, res = [], None
    for _ in range(repeat):
        t = time.perf_counter()
        res = fn()
        ts.append((time.perf_counter() - t) * 1000)
    return round(statistics.median(ts), 1), res


def square(lon, lat, half):
    return {"type": "Polygon", "coordinates": [[[lon - half, lat - half], [lon + half, lat - half], [lon + half, lat + half], [lon - half, lat + half], [lon - half, lat - half]]]}


def main():
    base = sys.argv[1]
    sizes = [int(x) for x in sys.argv[2:] if x.isdigit()] or [10_000, 100_000, 500_000]
    eng = create_engine(DB, isolation_level="AUTOCOMMIT")
    c = httpx.Client(base_url=base, timeout=600)
    results = []
    for k, n in enumerate(sizes):
        ds = f"bench-{n}"
        recs = records(n)
        size_before = eng.connect().execute(text("SELECT pg_total_relation_size('properties')")).scalar()

        existing = {d["id"] for d in c.get("/datasets").json()}
        t = time.perf_counter()
        if ds in existing:  # measure-only rerun over a base kept from an earlier run
            recs = []
        if recs:
            r = c.post("/datasets", json={"id": ds, "name": f"Benchmark {n:,}".replace(",", "."), "source": "arquivo", "records": recs[:CHUNK]})
            r.raise_for_status()
        for i in range(CHUNK, len(recs), CHUNK):
            c.post(f"/datasets/{ds}/records", json={"mode": "merge", "records": recs[i : i + CHUNK]}).raise_for_status()
        import_s = time.perf_counter() - t
        with eng.connect() as db:
            db.execute(text("ANALYZE properties"))
            rel = db.execute(text("SELECT pg_total_relation_size('properties')")).scalar() - size_before
            dbsize = db.execute(text("SELECT pg_database_size(current_database())")).scalar()

        center = (-44.25, -2.53)
        zones = {
            "bairro (~1 km²)": square(-44.25, -2.53, 0.0045),
            "região (~25 km²)": square(-44.25, -2.53, 0.0225),
            "cidade inteira (~1 000 km²)": square(-44.21, -2.56, 0.15),
        }
        for zid, (name, geom) in enumerate(zones.items()):
            c.put(f"/zones/bench-z{zid}", json={"name": name, "color": "#3b82f6", "geometry": geom}).raise_for_status()

        m = {"n": n, "import_s": round(import_s, 1), "records_per_s": round(n / import_s), "properties_mb": round(rel / 2**20, 1), "db_mb": round(dbsize / 2**20, 1)}
        m["card_ms"], _ = timed(lambda: c.get(f"/properties/{ds}/{n // 2:08d}").raise_for_status())
        m["search_prefix_ms"], hits = timed(lambda: c.get("/properties", params={"q": f"{n // 3:08d}"[:5], "limit": 6}).json())
        m["search_exact_ms"], _ = timed(lambda: c.get("/properties", params={"q": f"{n // 3:08d}", "limit": 6}).json())
        w, s, e, nn = center[0] - 0.005, center[1] - 0.005, center[0] + 0.005, center[1] + 0.005
        m["bbox_1km_ms"], rows = timed(lambda: c.get("/properties", params={"bbox": f"{w},{s},{e},{nn}", "limit": 1000}).json())
        m["bbox_1km_rows"] = rows["total"]
        for zid, name in enumerate(zones):
            m[f"zone{zid}_stats_ms"], st = timed(lambda: c.get(f"/zones/bench-z{zid}/stats").json(), repeat=3)
            m[f"zone{zid}_total"] = st["total"]
            m[f"zone{zid}_open_ms"], _ = timed(lambda: c.get(f"/zones/bench-z{zid}/properties", params={"limit": 300}).json(), repeat=3)
        m["all_zone_stats_ms"], _ = timed(lambda: c.get("/zones/stats").json(), repeat=3)
        m["workspace_ms"], _ = timed(lambda: c.get("/workspace").json(), repeat=3)
        for z in (10, 12, 14, 15, 16):
            t_ = TMS.tile(*center, z)
            for mode in ("agrupar", "pontos"):
                if z >= 15 and mode == "pontos":
                    continue  # same tile as agrupar from z15
                url = f"/datasets/{ds}/tiles/{z}/{t_.x}/{t_.y}.pbf"
                m[f"tile_z{z}_{mode}_ms"], body = timed(lambda: c.get(url, params={"display": mode}).content, repeat=3)
                m[f"tile_z{z}_{mode}_kb"] = round(len(body) / 1024, 1)
        m["api_rss_mb"] = c.get("/cbers/status").json()["processRssMb"]
        results.append(m)
        print(json.dumps(m, ensure_ascii=False), flush=True)

        for zid in range(len(zones)):
            c.delete(f"/zones/bench-z{zid}")
        if k < len(sizes) - 1:
            c.delete(f"/datasets/{ds}").raise_for_status()
            with eng.connect() as db:
                db.execute(text("VACUUM FULL properties"))
    out = sys.argv[-1] if sys.argv[-1].endswith(".json") else "bench/large_results.json"
    json.dump(results, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
