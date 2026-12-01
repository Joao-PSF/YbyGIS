"""Check the BHO6 location of river gauges against their official HidroWeb drainage area, and the upstream/downstream
relation between checked gauges on the same watercourse against the order of their official areas.

  .venv\\Scripts\\python -m app.water.load validate [UF ...]   # default MA PI TO
"""

from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from typing import Any

from sqlalchemy import text

from . import hydro

SQL = """SELECT code, name, river, uf, drainage_km2, bho, ST_X(geom) lon, ST_Y(geom) lat FROM water_stations
         WHERE kind = 'fluviometrica' AND measures ? 'vazao' AND drainage_km2 > 0 AND uf = ANY(:uf) ORDER BY code"""


def validate_stations(c, ufs: list[str]) -> dict[str, Any]:
    from .api import located  # stores each location in water_stations.bho

    rows = [dict(r) for r in c.execute(text(SQL), {"uf": ufs}).mappings()]
    todo = [r for r in rows if not r["bho"]]
    with ThreadPoolExecutor(8) as ex:
        for r, loc in zip(todo, ex.map(lambda r: located("water_stations", "code", r["code"], r["lon"], r["lat"], None), todo)):
            r["bho"] = loc
    checks = [{**r, "check": hydro.area_check(r["drainage_km2"], r["bho"])} for r in rows]
    ok = [x for x in checks if x["check"]["status"] == "confere"]
    # relation test: two checked gauges on the same watercourse; the one with the smaller official area must be upstream
    pairs = {"concorda": 0, "discorda": 0, "mesma-ottobacia": 0}
    wrong = []
    for a, b in combinations(ok, 2):
        ca, cb = (a["bho"].get("trecho") or {}).get("cocursodag"), (b["bho"].get("trecho") or {}).get("cocursodag")
        if not ca or ca != cb:
            continue  # same watercourse only: a tributary joining below a gauge is rightly "outro ramo", whatever the areas
        small, big = (a, b) if a["drainage_km2"] < b["drainage_km2"] else (b, a)
        kind = hydro.relation(small["bho"], big["bho"])["kind"]
        if kind == "mesma-ottobacia":
            pairs["mesma-ottobacia"] += 1
        elif kind == "montante":
            pairs["concorda"] += 1
        else:
            pairs["discorda"] += 1
            wrong.append(f"{small['code']} ({small['drainage_km2']:.0f} km²) × {big['code']} ({big['drainage_km2']:.0f} km²): {kind}")
    errs = sorted(abs(x["check"]["errorPct"]) for x in checks if "errorPct" in x["check"])
    return {
        "stations": len(rows), "located": sum(1 for r in rows if (r["bho"] or {}).get("trecho")),
        "areaConfere": len(ok), "areaDiverge": sum(1 for x in checks if x["check"]["status"] == "diverge"),
        "medianAbsErrorPct": errs[len(errs) // 2] if errs else None,
        "diverge": [f"{x['code']} {x['name']} ({x['river']}): HidroWeb {x['drainage_km2']:.0f} km², BHO6 {x['check']['bhoKm2']} km²"
                    for x in checks if x["check"]["status"] == "diverge"],
        "pairs": pairs, "pairsWrong": wrong,
    }
