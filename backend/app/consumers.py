"""Matrículas of a study: shared helpers of the synthetic street-based base (quixada.py generates it) and manual
registration of one matrícula, associated with the demand node of the same sector nearest along the streets."""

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


def study(system: str) -> tuple[str, str, str]:
    """(dataset of matrículas, hydraulic model, OSM street extract) of a study."""
    from . import quixada as qx
    if system != qx.SYSTEM:
        raise HTTPException(404, "Estudo não cadastrado.")
    return qx.DATASET, qx.MODEL_ID, qx.OSM


def model_nodes(db: Session, mid: str):
    """Demand nodes of a demonstrative model: sector, street node, coordinates and consumer demand (L/s)."""
    from .hyd_common import LEAK_CATEGORY
    from .hydraulics import load_wn

    row = db.execute(text("SELECT inp, map FROM hyd_models WHERE id = :id"), {"id": mid}).first()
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


def nearest_place(places: list[dict], lon: float, lat: float) -> str:
    """Approximate neighbourhood: the nearest OSM place node (suburb, neighbourhood, quarter)."""
    from .hyd_common import dist_m
    return min(places, key=lambda p: dist_m((lon, lat), (p["lon"], p["lat"])))["name"] if places else ""


# ---------------------------------------------------------------- manual registration

def sector_at(db: Session, lon: float, lat: float, system: str):
    return db.execute(text("""SELECT id, name FROM ops_assets WHERE kind = 'setor' AND attrs->>'system' = :s
        AND ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:x, :y), 4326)) ORDER BY name LIMIT 1"""), {"s": system, "x": lon, "y": lat}).first()


def suggest_node(db: Session, system: str, sector_id: str, lon: float, lat: float):
    """Demand nodes of the sector, nearest along the streets first (straight line when there is no street path)."""
    from . import study_city as sc

    _, mid, osm = study(system)
    nodes = {k: v for k, v in model_nodes(db, mid).items() if v["sector"] == sector_id}
    if not nodes:
        return [], "sem nós de demanda no setor"
    box = db.execute(text("SELECT ST_XMin(geom), ST_YMin(geom), ST_XMax(geom), ST_YMax(geom) FROM ops_assets WHERE id = :id"), {"id": sector_id}).first()
    ranked, how = [], "linha reta (sem malha viária para este setor)"
    if box:
        H = sc.sector_graph(tuple(box), data=osm)
        src = {k: v["street"] for k, v in nodes.items() if v.get("street") in H}
        if src:
            start = sc.snap(H, {"p": (lon, lat)}, junctions_only=False)["p"]
            off = math.dist(sc.to_m(lon, lat), H.nodes[start]["xy"])
            import networkx as nx
            dist = nx.single_source_dijkstra_path_length(H, start, weight="w")
            ranked = sorted(((k, dist[v] + off) for k, v in src.items() if v in dist), key=lambda x: x[1])
            how = "caminho pela rua dentro do setor"
    if not ranked:
        from .hyd_common import dist_m
        ranked = sorted(((k, dist_m((lon, lat), v["xy"])) for k, v in nodes.items()), key=lambda x: x[1])
    return [{"id": k, "distanceM": round(d)} for k, d in ranked], how


@router.get("/{system}/suggest")
def suggest(system: str, lon: float, lat: float, db: Db):
    sec = sector_at(db, lon, lat, system)
    if not sec:
        return {"sector": None, "nodes": [], "certain": False, "note": "O ponto está fora dos setores cadastrados: escolha o setor manualmente ou cadastre o setor em Ativos."}
    nodes, how = suggest_node(db, system, sec[0], lon, lat)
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
    ds = study(system)[0]
    if not db.get(Dataset, ds):
        raise HTTPException(409, "Abra o estudo antes de cadastrar matrículas.")
    if db.execute(text("SELECT 1 FROM properties WHERE matricula = :m AND dataset_id = :d"), {"m": body.matricula, "d": ds}).first():
        raise HTTPException(409, f"A matrícula {body.matricula} já existe na base do estudo.")
    nodes, how = suggest_node(db, system, body.setor_id, body.lon, body.lat)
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
    write_records(db, ds, [rec], "merge")
    db.commit()
    return {"datasetId": ds, "matricula": body.matricula, "node": node, "demandLs": round(dem, 4), "association": rec.extra["associacao"],
            "note": "Cadastro gravado. O modelo EPANET não foi alterado: a demanda do nó continua a cadastrada no modelo."}
