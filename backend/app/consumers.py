"""Matrículas of the Italuís study: the synthetic street-based base and manual registration.

Synthetic base (DEMONSTRATIVA): ~8 000 properties along the OpenStreetMap streets of the two demonstrative sectors
(study_city.py), deterministic. Target size: the estimated population of the sectors (21 000 + 19 000) at ~5 persons
per matrícula (a matrícula may hold more than one economia) gives ~8 000, which the vector tiles show without strain.
Each one gets: system, sector (the polygon it falls in), the hydraulic demand node of the SAME sector nearest along the
streets, and an assigned demand: the node's registered consumption split by the properties' consumption. The total
demand of the system is NOT multiplied: more properties share the same sector consumption.
The older random synthetic bases (source "exemplo") are kept but no longer counted in the study (system.superseded).
"""

import json
import math
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .data import RecordIn, write_records
from .db import get_db
from .models import Dataset

router = APIRouter(prefix="/api/consumers", tags=["Matrículas do estudo"])
Db = Annotated[Session, Depends(get_db)]

STUDY_DS = "italuis-ruas"
CONSUMERS_VERSION = 3
TARGET = {"C": 4200, "V": 3800, "MN": 3000, "BQ": 2600, "AN": 3200, "TU": 3200}  # = hydraulic_demo.MATRICULAS (20 000)
CATS = [("RESIDENCIAL", 0.726), ("COMERCIAL", 0.181), ("INDUSTRIAL", 0.035), ("PUBLICO", 0.021), ("SEM_DEFINICAO", 0.037)]
CONS = {"RESIDENCIAL": (6, 26), "COMERCIAL": (14, 95), "INDUSTRIAL": (60, 420), "PUBLICO": (30, 220), "SEM_DEFINICAO": (5, 30)}
SECONDS_MONTH = 30 * 86400


def pick(rng, pairs):
    x = rng.random()
    for v, w in pairs:
        x -= w
        if x <= 0:
            return v
    return pairs[-1][0]


def model_nodes(db: Session, mid: str | None = None):
    """Demand nodes of a demonstrative model (Italuís by default): sector, street node, coordinates and consumer demand (L/s)."""
    from .hydraulic_demo import LEAK_CATEGORY
    from .hydraulics import DEMO_ID, load_wn

    row = db.execute(text("SELECT inp, map FROM hyd_models WHERE id = :id"), {"id": mid or DEMO_ID}).first()
    if not row:
        return {}
    wn, emap = load_wn(row[0]), row[1] or {}
    out = {}
    for n in wn.junction_name_list:
        m = emap.get(n) or {}
        j = wn.get_node(n)
        dem = sum(d.base_value for d in j.demand_timeseries_list if d.category != LEAK_CATEGORY) * 1000
        if m.get("sector") and dem > 0:
            out[n] = {"sector": m["sector"], "street": m.get("street"), "xy": tuple(j.coordinates), "demandLs": dem}
    return out


def seed(s: str) -> int:
    """Per-sector seed: version-3 sectors (one letter) keep theirs, so their positions never change."""
    return ord(s) if len(s) == 1 else sum(ord(c) for c in s) * 13


def nearest_place(places: list[dict], lon: float, lat: float) -> str:
    """Approximate neighbourhood: the nearest OSM place node (suburb, neighbourhood, quarter)."""
    from .hydraulic_demo import dist_m
    return min(places, key=lambda p: dist_m((lon, lat), (p["lon"], p["lat"])))["name"] if places else ""


def generate_sector(s: str, nodes: dict) -> list[dict]:
    """Positions, attributes and node of the synthetic properties of one sector (before the demand split)."""
    import random

    from . import study_city as sc
    from .hydraulic_demo import SECTORS, dist_m

    asset, x0, y0, x1, y1, *_ = SECTORS[s]
    rng = random.Random(2026 + seed(s))
    box = (x0, y0, x1, y1)
    H = sc.sector_graph(box)
    mine = {k: v for k, v in nodes.items() if v["sector"] == asset}
    src = {k: v["street"] for k, v in mine.items() if v.get("street") in H}
    nn = sc.nearest_by_network(H, src) if src else {}
    pts, _ = sc.place_properties(box, TARGET[s], seed=7 + seed(s))
    rows = []
    for i, (lon, lat, street_node, street) in enumerate(pts):
        cat = pick(rng, CATS)
        lo, hi = CONS[cat]
        sit = pick(rng, [("ATIVA", 0.88), ("CORTADA", 0.07), ("SUSPENSA", 0.05)])
        if street_node in nn:
            node, d = nn[street_node]
            how = "rede viária do mesmo setor"
        else:  # no street path to a node inside the sector: straight line, flagged
            node = min(mine, key=lambda k: math.dist(mine[k]["xy"], (lon, lat)))
            d, how = dist_m((lon, lat), mine[node]["xy"]), "incerta — sem caminho pela rua no setor"
        rows.append({"matricula": f"IT{s}-{i + 1:05d}", "lon": lon, "lat": lat, "cat": cat, "sit": sit, "consumo": round(lo + (hi - lo) * rng.random(), 1),
                     "node": node, "d": d, "how": how, "street": street, "asset": asset,
                     "eco": pick(rng, [(1, 0.85), (2, 0.11), (3, 0.04)] if cat == "RESIDENCIAL" else [(1, 0.8), (2, 0.15), (4, 0.05)])})
    return rows


def existing_rows(db: Session) -> dict[str, list[dict]]:
    """Synthetic properties already stored (never regenerated: positions and ids are preserved), by sector asset."""
    out: dict[str, list[dict]] = {}
    for m, lon, lat, cat, sit, con, eco, ex in db.execute(text("""SELECT matricula, ST_X(geom), ST_Y(geom), cat, situacao, consumo, economias, extra
            FROM properties WHERE dataset_id = :d AND coalesce(extra->>'origem', '') <> 'cadastro manual'"""), {"d": STUDY_DS}):
        ex = ex or {}
        out.setdefault(ex.get("setor_id"), []).append({"matricula": m, "lon": lon, "lat": lat, "cat": cat, "sit": sit, "consumo": con, "eco": eco,
                                                       "node": ex.get("no_hidraulico"), "d": float(ex.get("distancia_rede_m") or 0), "how": ex.get("associacao"),
                                                       "street": ex.get("rua"), "asset": ex.get("setor_id")})
    return out


def generate(nodes: dict, keep: dict[str, list[dict]] | None = None) -> list[RecordIn]:
    """All synthetic records: sectors already stored keep their properties; missing sectors are generated. The demand of
    each demand node (the model's, cadastral reading) is split among its ACTIVE properties by consumption."""
    from . import study_city as sc
    from .hydraulic_demo import SECTORS

    keep = keep or {}
    places = sc.city().get("places") or []
    rows = []
    for s, (asset, *_r) in SECTORS.items():
        rows += keep.get(asset) or generate_sector(s, nodes)
    weight: dict[str, float] = {}
    for r in rows:
        if r["sit"] == "ATIVA" and r["node"] in nodes:
            weight[r["node"]] = weight.get(r["node"], 0) + (r["consumo"] or 0)
    names = {v[0]: k for k, v in SECTORS.items()}
    recs = []
    for r in rows:
        share = (r["consumo"] or 0) / weight[r["node"]] if r["sit"] == "ATIVA" and weight.get(r["node"]) else 0.0
        dem = nodes[r["node"]]["demandLs"] * share if r["node"] in nodes else 0.0
        recs.append(RecordIn(
            matricula=r["matricula"], lat=r["lat"], lon=r["lon"], cat=r["cat"], categoria=None if r["cat"] == "SEM_DEFINICAO" else r["cat"],
            economias=r["eco"], situacao=r["sit"], consumo=r["consumo"], competencia="202610",
            extra={"bairro": nearest_place(places, r["lon"], r["lat"]), "bairro_origem": "lugar OSM mais próximo (aproximado)", "sistema": "italuis",
                   "setor_id": r["asset"], "setor_codigo": names.get(r["asset"], ""), "no_hidraulico": r["node"] or "", "demanda_ls": f"{dem:.4f}",
                   "associacao": r["how"] or "", "distancia_rede_m": f"{r['d']:.0f}", "rua": r["street"] or "sem nome no OSM",
                   "cadastro": "demonstrativo YbyGIS (identificador sintético, não é matrícula real)",
                   "origem": "sintético — posição estimada a partir da malha viária (OSM), sem cadastro de lotes; não é localização oficial"}))
    return recs


def ensure_consumers(db: Session) -> None:
    """Create or complete (once per CONSUMERS_VERSION) the street-based synthetic base. Stored synthetic properties are
    preserved (same ids and positions); only sectors without properties are generated; the demand of every property is
    recomputed from the current model. Records registered by hand are never touched."""
    origin = f"Gerado pelo YbyGIS sobre a malha viária OpenStreetMap (ODbL) — dados fictícios · v{CONSUMERS_VERSION}"
    ds = db.get(Dataset, STUDY_DS)
    if ds and ds.origin == origin:
        return
    nodes = model_nodes(db)
    if not nodes:
        return
    keep = existing_rows(db) if ds else {}
    recs = generate(nodes, keep)
    if not ds:
        db.add(Dataset(id=STUDY_DS, name="Imóveis — estudo Italuís (sintético, junto às ruas)", source="exemplo", origin=origin, display="agrupar", rev=1))
        db.flush()
    else:
        ds.origin = origin
    for i in range(0, len(recs), 2000):
        write_records(db, STUDY_DS, recs[i:i + 2000], "merge")
    db.commit()


# ---------------------------------------------------------------- manual registration

def sector_at(db: Session, lon: float, lat: float, system: str):
    return db.execute(text("""SELECT id, name FROM ops_assets WHERE kind = 'setor' AND attrs->>'system' = :s
        AND ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:x, :y), 4326)) ORDER BY name LIMIT 1"""), {"s": system, "x": lon, "y": lat}).first()


def suggest_node(db: Session, sector_id: str, lon: float, lat: float):
    """Demand nodes of the sector, nearest along the streets first (straight line when there is no street path)."""
    from . import study_city as sc
    from .hydraulic_demo import SECTORS

    nodes = {k: v for k, v in model_nodes(db).items() if v["sector"] == sector_id}
    if not nodes:
        return [], "sem nós de demanda no setor"
    box = next(((x0, y0, x1, y1) for a, x0, y0, x1, y1, *_ in SECTORS.values() if a == sector_id), None)
    ranked, how = [], "linha reta (sem malha viária para este setor)"
    if box:
        H = sc.sector_graph(box)
        src = {k: v["street"] for k, v in nodes.items() if v.get("street") in H}
        if src:
            start = sc.snap(H, {"p": (lon, lat)}, junctions_only=False)["p"]
            off = math.dist(sc.to_m(lon, lat), H.nodes[start]["xy"])
            import networkx as nx
            dist = nx.single_source_dijkstra_path_length(H, start, weight="w")
            ranked = sorted(((k, dist[v] + off) for k, v in src.items() if v in dist), key=lambda x: x[1])
            how = "caminho pela rua dentro do setor"
    if not ranked:
        from .hydraulic_demo import dist_m
        ranked = sorted(((k, dist_m((lon, lat), v["xy"])) for k, v in nodes.items()), key=lambda x: x[1])
    return [{"id": k, "distanceM": round(d)} for k, d in ranked], how


@router.get("/{system}/suggest")
def suggest(system: str, lon: float, lat: float, db: Db):
    sec = sector_at(db, lon, lat, system)
    if not sec:
        return {"sector": None, "nodes": [], "certain": False, "note": "O ponto está fora dos setores cadastrados: escolha o setor manualmente ou cadastre o setor em Ativos."}
    nodes, how = suggest_node(db, sec[0], lon, lat)
    certain = bool(nodes) and nodes[0]["distanceM"] <= 400 and (len(nodes) < 2 or nodes[1]["distanceM"] - nodes[0]["distanceM"] > 50)
    return {"sector": {"id": sec[0], "name": sec[1]}, "nodes": nodes, "method": how, "certain": certain,
            "note": "Associação sugerida; confirme quando estiver marcada como incerta." if not certain else "Nó sugerido pelo caminho pela rua no mesmo setor."}


class ConsumerIn(BaseModel):
    matricula: str = Field(min_length=1, max_length=60)
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-90, le=90)
    cat: Literal["RESIDENCIAL", "COMERCIAL", "INDUSTRIAL", "PUBLICO", "SEM_DEFINICAO"] = "RESIDENCIAL"
    situacao: Literal["ATIVA", "CORTADA", "SUSPENSA", "FACTÍVEL", "POTENCIAL"] = "ATIVA"
    economias: float | None = Field(default=1, ge=0, le=1000)
    consumo: float | None = Field(default=None, ge=0, le=1e6)  # m³/mês informado
    consumo_origem: Literal["informado", "estimado"] = "informado"
    setor_id: str
    no_hidraulico: str | None = None
    confirmado: bool = False  # the user confirmed an uncertain association


@router.post("/{system}", status_code=201)
def create_consumer(system: str, body: ConsumerIn, db: Db):
    """Register one matrícula by hand in the study base. Its registration stays apart from simulated conditions; it
    does not change the EPANET model (the node demand stays as registered in the model)."""
    sec = db.execute(text("""SELECT id, name, ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:x, :y), 4326)) FROM ops_assets
        WHERE id = :id AND kind = 'setor' AND attrs->>'system' = :s"""), {"id": body.setor_id, "s": system, "x": body.lon, "y": body.lat}).first()
    if not sec:
        raise HTTPException(422, "Setor inexistente neste sistema.")
    if not sec[2] and not body.confirmado:
        raise HTTPException(422, "O ponto está fora do polígono do setor escolhido: confirme a associação para continuar.")
    if not db.get(Dataset, STUDY_DS):
        raise HTTPException(409, "Abra o estudo Italuís antes de cadastrar matrículas.")
    if db.execute(text("SELECT 1 FROM properties WHERE matricula = :m AND dataset_id = :d"), {"m": body.matricula, "d": STUDY_DS}).first():
        raise HTTPException(409, f"A matrícula {body.matricula} já existe na base do estudo.")
    nodes, how = suggest_node(db, body.setor_id, body.lon, body.lat)
    ids = [n["id"] for n in nodes]
    node = body.no_hidraulico or (ids[0] if ids else None)
    if node and node not in ids:
        raise HTTPException(422, f"O nó {node} não pertence ao setor {sec[1]}: escolha um nó de demanda do mesmo setor.")
    certain = bool(nodes) and node == ids[0] and nodes[0]["distanceM"] <= 400
    if not certain and not body.confirmado:
        raise HTTPException(422, "A associação ao nó hidráulico é incerta (distante ou escolhida manualmente): confirme para continuar.")
    dem = (body.consumo or 0) / SECONDS_MONTH * 1000 if body.situacao == "ATIVA" else 0.0
    rec = RecordIn(matricula=body.matricula, lon=body.lon, lat=body.lat, cat=body.cat, categoria=None if body.cat == "SEM_DEFINICAO" else body.cat,
                   economias=body.economias, situacao=body.situacao, consumo=body.consumo, competencia=None,
                   extra={"sistema": system, "setor_id": body.setor_id, "setor": sec[1], "no_hidraulico": node or "", "demanda_ls": f"{dem:.4f}",
                          "consumo_origem": body.consumo_origem, "associacao": ("confirmada pelo usuário" if body.confirmado else how),
                          "origem": "cadastro manual"})
    write_records(db, STUDY_DS, [rec], "merge")
    db.commit()
    return {"datasetId": STUDY_DS, "matricula": body.matricula, "node": node, "demandLs": round(dem, 4), "association": rec.extra["associacao"],
            "note": "Cadastro gravado. O modelo EPANET não foi alterado: a demanda do nó continua a cadastrada no modelo."}
