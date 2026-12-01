"""Hydrological relations from BHO6 topology, never from distance alone.

Each point (station, intake) is located in its finest BHO6 ottobasin (geoft_bho_area_drenagem) and nearest drainage
segment (geoft_bho_trecho_drenagem) by a small remote query on the official GeoPackages; results are cached.
Upstream/downstream follows the Otto Pfafstetter rule (Verdin & Verdin, 1999), the same coding BHO uses:
basin A drains through basin B when, after their common prefix, A's next digit is greater than B's and every
remaining digit of B is odd (B lies on the main stem below A).
"""

import logging
import math
import time
from typing import Any

from shapely import from_wkb
from shapely.geometry import Point

from .common import BHO6_FILES, now, remote_gdal

log = logging.getLogger("ybygis.water")


def drains_through(a: str, b: str) -> bool | None:
    """True if water from ottobasin a passes through b; False if not; None if one contains the other."""
    if not a or not b or a == b:
        return None
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    if n == len(a) or n == len(b):
        return None  # nested codes: one basin contains the other, the direction is not defined at this resolution
    if int(a[n]) <= int(b[n]):
        return False
    return all(int(ch) % 2 == 1 for ch in b[n:])


AREA_TOLERANCE = 0.15  # BHO6 upstream area within 15% of the official HidroWeb drainage area


def area_check(official_km2: float | None, station_bho: dict | None) -> dict[str, Any]:
    """Does the BHO6 reach the station was snapped to match the drainage area published for that gauge in HidroWeb?"""
    bho = ((station_bho or {}).get("trecho") or {}).get("areaUpstreamKm2")
    if not official_km2 or not bho:
        return {"status": "sem-referencia", "officialKm2": official_km2, "bhoKm2": bho}
    err = bho / official_km2 - 1
    return {"status": "confere" if abs(err) <= AREA_TOLERANCE else "diverge", "officialKm2": official_km2, "bhoKm2": round(bho, 1),
            "errorPct": round(100 * err, 1)}


def relation(station: dict | None, intake: dict | None) -> dict[str, Any]:
    """How a station relates to an intake along the BHO6 network (both from locate())."""
    if not station or not intake or not station.get("cobacia") or not intake.get("cobacia"):
        return {"kind": "indeterminada", "label": "Relação hidrográfica não determinada (localização na BHO6 indisponível)"}
    s, i = station["cobacia"], intake["cobacia"]
    st, it = station.get("trecho") or {}, intake.get("trecho") or {}
    same_course = bool(st.get("cocursodag")) and st.get("cocursodag") == it.get("cocursodag")
    if s == i:
        return {"kind": "mesma-ottobacia", "sameCourse": same_course,
                "label": "Mesma ottobacia elementar da BHO6 (a ordem montante/jusante não é definida nesse nível)"}
    if drains_through(s, i):
        return {"kind": "montante", "sameCourse": same_course,
                "label": "A montante da captação (a água que passa pela estação chega à captação) — topologia BHO6"}
    if drains_through(i, s):
        return {"kind": "jusante", "sameCourse": same_course,
                "label": "A jusante da captação (a estação mede água que já passou pela captação) — topologia BHO6"}
    return {"kind": "outro-ramo", "sameCourse": False,
            "label": "Sem ligação de montante ou jusante: está em outro ramo da drenagem — topologia BHO6"}


def locate(lon: float, lat: float) -> dict[str, Any]:
    """Finest ottobasin containing the point and the nearest drainage segment of that ottobasin (BHO6, remote)."""
    import pyogrio

    remote_gdal()
    t = time.perf_counter()
    p = Point(lon, lat)
    d = 0.002
    meta, _, g, f = pyogrio.raw.read(f"{'/vsicurl/' + BHO6_FILES}geoft_bho_area_drenagem.gpkg", bbox=(lon - d, lat - d, lon + d, lat + d),
                                     columns=["cobacia", "nunivotto"])
    col = dict(zip(meta["fields"], f))
    basins = [(str(c), int(n)) for c, n, geom in zip(col["cobacia"], col["nunivotto"], from_wkb(g)) if geom is not None and geom.contains(p)]
    if not basins:
        return {"cobacia": None, "checkedAt": now().isoformat(), "note": "ponto fora das ottobacias da BHO6 (mar ou fora do Brasil)"}
    cobacia, level = basins[0]
    d = 0.02
    meta, _, g, f = pyogrio.raw.read(f"/vsicurl/{BHO6_FILES}geoft_bho_trecho_drenagem.gpkg", bbox=(lon - d, lat - d, lon + d, lat + d),
                                     columns=["cotrecho", "cobacia", "cocursodag", "noriocomp", "nuareamont"])
    col = dict(zip(meta["fields"], f))  # pyogrio returns columns in the file's order, not the requested one
    trecho = None
    for cot, cob, cur, name, area, geom in zip(col["cotrecho"], col["cobacia"], col["cocursodag"], col["noriocomp"], col["nuareamont"], from_wkb(g)):
        if str(cob) != cobacia or geom is None:
            continue
        dist = geom.distance(p) * 111_320 * math.cos(math.radians(lat))  # metres, enough for "how far is the river"
        if trecho is None or dist < trecho["distanceM"]:
            trecho = {"cotrecho": int(cot), "cocursodag": str(cur) if cur else None, "name": name or None,
                      "areaUpstreamKm2": float(area), "distanceM": round(dist)}
    log.info("BHO6 locate %.4f,%.4f -> %s in %.1fs", lon, lat, cobacia, time.perf_counter() - t)
    return {"cobacia": cobacia, "level": level, "trecho": trecho, "checkedAt": now().isoformat()}


def _norm(name: str | None) -> str:
    import unicodedata

    s = unicodedata.normalize("NFD", (name or "").strip().lower())
    return "".join(ch for ch in s if unicodedata.category(ch) != "Mn")


_balance_cache: dict[tuple[float, float], dict[str, Any]] = {}


def balance_at(lon: float, lat: float, river: str | None = None) -> dict[str, Any]:
    """ANA quantitative water balance (current scenario) of the micro-basin containing the point, read remotely.

    `river` is the BHO6 river name at the point: the reach is only called matched when the balance reach has that name."""
    import pyogrio

    from .common import BALANCE_GPKG

    key = (round(lon, 5), round(lat, 5))
    if key not in _balance_cache:
        remote_gdal()
        d = 0.01
        meta, _, g, f = pyogrio.raw.read(f"/vsicurl/{BALANCE_GPKG}", layer="balanco_hidrico_quantitativo_microbacia_2020",
                                         bbox=(lon - d, lat - d, lon + d, lat + d))
        col = dict(zip(meta["fields"], f))
        p = Point(lon, lat)
        hit = None
        for i, geom in enumerate(from_wkb(g)):
            if geom is not None and geom.contains(p):
                hit = {k: (v[i].item() if hasattr(v[i], "item") else v[i]) for k, v in col.items()}
                break
        _balance_cache[key] = hit or {}
    b = _balance_cache[key]
    if not b:
        return {"available": False, "note": "Ponto fora das microbacias do balanço hídrico da ANA."}
    name = (b.get("noriocomp") or "").strip() or None
    matched = bool(name and river and _norm(name) == _norm(river))
    return {
        "available": True, "scenario": "atual (demandas de 2020)", "cotrecho2017": b.get("cotrecho"), "cobacia": b.get("cobacia"),
        "river": name, "ugrh": b.get("ugrh"), "dominialidade": b.get("dedominial"),
        "q95M3s": b.get("disp_q95"), "demandAccM3s": b.get("dem_acm"), "demandLocalM3s": b.get("dem_ret20"),
        "balancePct": b.get("bal_perc"), "classe": b.get("classe"),
        "matched": matched,
        "validation": ("trecho do balanço no mesmo rio da captação (nome confere com a BHO6)" if matched else
                       f"relação não validada: a microbacia do balanço é de {name or 'curso sem nome'}, e o trecho BHO6 da captação é "
                       f"{river or 'não identificado'} — o ponto pode estar numa microbacia vizinha (afluente)"),
        "note": "Escala do milionésimo: a ANA não recomenda o uso para análises locais. Q95 inclui regularização de reservatórios.",
    }
