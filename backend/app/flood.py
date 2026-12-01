"""Flood exposure of supply assets (DEMONSTRATIVE analysis) and its operational consequences.

Two separate things:
  1. external flooding: where water is over the ground. YbyGIS does NOT compute it. It comes from a polygon given by the
     user (drawn zone, imported layer or official map) with a water level (cota da lâmina, m) or a depth (m). The
     demonstrative areas below are hypothetical, never an official risk map;
  2. network response: assets made unavailable by the flood become events of an EPANET scenario (pressures, flows).
An asset inside the area is unavailable only when its own rule says so (water above the critical equipment plus its
protection); with no elevation data it is "exposed — insufficient data", never switched off automatically.
Overlap does not mean contamination: it is an exposure alert that calls for water-quality investigation.
Prepared for a 2D flood engine (SFINCS, ANUGA): such an engine would supply `areas` (extent + depth); none is installed.
"""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db

router = APIRouter(prefix="/api/flood", tags=["Inundação (exposição de ativos)"])
Db = Annotated[Session, Depends(get_db)]

FLOOD_FIELDS_KINDS = ("captacao", "poco", "eta", "reservatorio")
DEMO_AREAS = [
    {"name": "Cheia DEMONSTRATIVA — margem do Rio Itapecuru na captação", "water_level_m": 9.0, "source": "demonstrativa",
     "geometry": {"type": "Polygon", "coordinates": [[[-44.2525, -2.9445], [-44.2415, -2.9445], [-44.2415, -2.9355], [-44.2525, -2.9355], [-44.2525, -2.9445]]]}},
    {"name": "Alagamento DEMONSTRATIVO — baixada do Vinhais (igarapé)", "water_level_m": 19.0, "source": "demonstrativa",
     "geometry": {"type": "Polygon", "coordinates": [[[-44.2635, -2.5195], [-44.2555, -2.5195], [-44.2555, -2.5145], [-44.2635, -2.5145], [-44.2635, -2.5195]]]}},
]
NOTE = ("Exposição a inundação DEMONSTRATIVA: a extensão e a cota da lâmina são hipóteses (ou a camada informada), não um mapa oficial de risco. "
        "O EPANET não calcula a inundação; ele recebe as indisponibilidades resultantes.")


class Area(BaseModel):
    name: str = Field("Área inundada", max_length=120)
    geometry: dict[str, Any]
    water_level_m: float | None = Field(default=None, ge=-20, le=200)  # cota da lâmina d'água (m)
    depth_m: float | None = Field(default=None, ge=0, le=30)  # profundidade sobre o terreno (m), when the level is unknown
    source: str = "usuário"


class FloodIn(BaseModel):
    areas: list[Area] = Field(min_length=1, max_length=20)
    start_h: float = Field(0, ge=0, le=720)
    protection_extra_m: float = Field(0, ge=0, le=10)  # mitigation: extra protection on every exposed asset (barrier, raised panel)


def exposure(db: Session, system: str, body: dict) -> dict:
    fl = FloodIn(**body)
    assets = []
    lines = []
    for ar in fl.areas:
        g = json.dumps(ar.geometry)
        rows = db.execute(text("""SELECT id, kind, name, attrs, GeometryType(geom) gt,
                CASE WHEN GeometryType(geom) LIKE '%LINESTRING' THEN ST_Length(ST_Intersection(geom, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))::geography) END inside_m
                FROM ops_assets WHERE attrs->>'system' = :s AND kind <> 'setor' AND ST_Intersects(geom, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))"""),
                          {"g": g, "s": system}).mappings().all()
        for r in rows:
            at = r["attrs"] or {}
            if "LINESTRING" in r["gt"]:
                lines.append({"id": r["id"], "kind": r["kind"], "name": r["name"], "area": ar.name, "insideM": round(r["inside_m"] or 0),
                              "alert": "Adutora/acesso exposto: verificar travessias, acesso de manutenção e qualidade da água (investigação, não inferência)."})
                continue
            terr, equip, prot = at.get("cota_terreno_m"), at.get("cota_equipamento_m"), at.get("altura_protecao_m") or 0
            depth = (ar.water_level_m - terr) if ar.water_level_m is not None and terr is not None else ar.depth_m
            clearance = ((equip - terr) if equip is not None and terr is not None else 0) + prot + fl.protection_extra_m
            rule = at.get("regra_indisponibilidade") or "lâmina acima do equipamento"
            if rule == "nunca":
                state, why = "exposto", "regra do ativo: permanece disponível"
            elif rule == "qualquer exposição":
                state, why = "indisponivel", "regra do ativo: qualquer exposição o desliga"
            elif depth is None:
                state, why = "dados_insuficientes", "sem cota do terreno ou profundidade: exposição sem conclusão sobre a operação"
            elif depth > clearance:
                state, why = "indisponivel", f"lâmina {depth:.2f} m acima do terreno > {clearance:.2f} m de proteção do equipamento crítico"
            else:
                state, why = "exposto", f"lâmina {max(depth, 0):.2f} m ≤ {clearance:.2f} m de proteção: operação mantida"
            assets.append({"id": r["id"], "kind": r["kind"], "name": r["name"], "area": ar.name, "depthM": round(depth, 2) if depth is not None else None,
                           "clearanceM": round(clearance, 2), "state": state, "reason": why, "sensitivity": at.get("sensibilidade_inundacao"),
                           "recoveryH": at.get("tempo_recuperacao_h"),
                           "quality": "Exposição a água de inundação: necessidade de investigação da qualidade (não é inferência de contaminação)."})
    return {"assets": assets, "lines": lines, "areas": [a.model_dump() for a in fl.areas], "startH": fl.start_h,
            "protectionExtraM": fl.protection_extra_m, "note": NOTE}


def flood_events(exp: dict, dur: int) -> list[dict]:
    ev = []
    for a in exp["assets"]:
        if a["state"] != "indisponivel":
            continue
        ev.append({"t_h": exp["startH"], "action": "off", "target": a["id"], "source": "inundação"})
        if a["recoveryH"] and exp["startH"] + a["recoveryH"] < dur:
            ev.append({"t_h": exp["startH"] + a["recoveryH"], "action": "on", "target": a["id"], "source": "recuperação após inundação"})
    return ev


@router.get("/demo-areas")
def demo_areas():
    return {"areas": DEMO_AREAS, "note": NOTE}


@router.post("/{system}/exposure")
def exposure_api(system: str, body: FloodIn, db: Db):
    return exposure(db, system, body.model_dump())
