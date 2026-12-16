"""Manual registration of one matrícula of a system, associated with the nearest demand node of the same sector."""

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

SECONDS_MONTH = 30 * 86400


def study(db: Session, system: str) -> tuple[str, str]:
    """(dataset where the system keeps its matrículas, its hydraulic model)."""
    from .hydraulics import model_of
    mid = model_of(db, system)
    if not mid:
        raise HTTPException(404, "Sistema sem modelo hidráulico cadastrado.")
    ds = db.execute(text("SELECT dataset_id FROM properties WHERE extra->>'sistema' = :s LIMIT 1"), {"s": system}).scalar()
    return ds or f"{system}-imoveis", mid


def model_nodes(db: Session, mid: str):
    """Demand nodes of a demonstrative model: sector, coordinates and consumer demand (L/s)."""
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
            out[n] = {"sector": m["sector"], "xy": tuple(j.coordinates), "demandLs": dem}
    return out


# ---------------------------------------------------------------- manual registration

def sector_at(db: Session, lon: float, lat: float, system: str):
    return db.execute(text("""SELECT id, name FROM ops_assets WHERE kind = 'setor' AND attrs->>'system' = :s
        AND ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:x, :y), 4326)) ORDER BY name LIMIT 1"""), {"s": system, "x": lon, "y": lat}).first()


def suggest_node(db: Session, system: str, sector_id: str, lon: float, lat: float):
    """Demand nodes of the sector, nearest first (straight line)."""
    from .hyd_common import dist_m
    nodes = {k: v for k, v in model_nodes(db, study(db, system)[1]).items() if v["sector"] == sector_id}
    if not nodes:
        return [], "sem nós de demanda no setor"
    return sorted(({"id": k, "distanceM": round(dist_m((lon, lat), v["xy"]))} for k, v in nodes.items()), key=lambda x: x["distanceM"]), "linha reta dentro do setor"


@router.get("/{system}/suggest")
def suggest(system: str, lon: float, lat: float, db: Db):
    sec = sector_at(db, lon, lat, system)
    if not sec:
        return {"sector": None, "nodes": [], "certain": False, "note": "O ponto está fora dos setores cadastrados: escolha o setor manualmente ou cadastre o setor em Ativos."}
    nodes, how = suggest_node(db, system, sec[0], lon, lat)
    certain = bool(nodes) and nodes[0]["distanceM"] <= 400 and (len(nodes) < 2 or nodes[1]["distanceM"] - nodes[0]["distanceM"] > 50)
    return {"sector": {"id": sec[0], "name": sec[1]}, "nodes": nodes, "method": how, "certain": certain,
            "note": "Associação sugerida; confirme quando estiver marcada como incerta." if not certain else "Nó mais próximo no mesmo setor."}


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
    ds = study(db, system)[0]
    if not db.get(Dataset, ds):
        db.add(Dataset(id=ds, name=f"Matrículas — {system}", source="manual", origin="cadastro manual", display="agrupar", rev=1))
        db.flush()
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
