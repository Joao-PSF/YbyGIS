"""YbyGIS supply systems: individual asset attributes, the operational graph (which source feeds which asset and sector)
and the operational simulation.

Simulation model (deterministic, documented in every response):
  - sources (surface intakes, wells) offer their own available capacity: nominal, or maximum when the scenario runs a well
    in intensive regime; a surface intake is also limited by its granted flow and reduced by the drought intensity;
  - treatment plants and reservoirs limit what passes through them (node capacity); links limit what they transfer;
  - each sector needs inflow = consumption x (1 + demand change) / (1 - real-loss rate x (1 - reduction));
  - water only moves along registered links (a source never supplies a sector it is not connected to);
  - allocation = maximum flow with equitable rationing: every sector gets the same served fraction first, then any
    remaining capacity tops sectors up along the links that still have room.
Scenario values never write to the asset register.
"""

import json
from collections import deque
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import engine, get_db

router = APIRouter(prefix="/api/system", tags=["Sistemas de abastecimento"])
Db = Annotated[Session, Depends(get_db)]

SITUACOES = ["em operação", "desligado", "manutenção", "operação restrita"]
# fields of each asset kind: (key, label, type, unit, tab). Shared by the asset card, its editing and the import templates.
F = lambda key, label, typ="number", unit=None, tab="caracteristicas", options=None: {  # noqa: E731
    "key": key, "label": label, "type": typ, "unit": unit, "tab": tab, **({"options": options} if options else {})}
COMMON_OP = [F("situacao", "Situação operacional", "select", tab="operacao", options=SITUACOES), F("restricoes", "Restrições conhecidas", "text", tab="operacao")]
ASSET_FIELDS: dict[str, list[dict]] = {
    "captacao": [F("manancial", "Manancial", "text"), F("tipo_captacao", "Tipo de captação", "text"), F("ano_instalacao", "Ano de instalação", "int"),
                 F("capacidade_nominal_ls", "Capacidade nominal", unit="L/s"), F("vazao_outorgada_ls", "Vazão outorgada", unit="L/s"),
                 F("producao_atual_ls", "Produção atual informada", unit="L/s", tab="operacao"), *COMMON_OP],
    "poco": [F("profundidade_m", "Profundidade", unit="m"), F("ano_instalacao", "Ano de instalação", "int"), F("aquifero", "Aquífero", "text"),
             F("equipamento", "Equipamento de bombeamento", "text"), F("capacidade_nominal_ls", "Capacidade nominal (regime normal)", unit="L/s"),
             F("capacidade_maxima_ls", "Capacidade máxima (regime intensivo)", unit="L/s"), F("nivel_estatico_m", "Nível estático", unit="m"),
             F("nivel_dinamico_m", "Nível dinâmico", unit="m"), F("producao_atual_ls", "Produção atual informada", unit="L/s", tab="operacao"), *COMMON_OP],
    "eta": [F("tipo_tratamento", "Tipo de tratamento", "text"), F("ano_instalacao", "Ano de instalação", "int"),
            F("capacidade_nominal_ls", "Capacidade nominal de tratamento", unit="L/s"), F("producao_atual_ls", "Produção atual informada", unit="L/s", tab="operacao"), *COMMON_OP],
    "reservatorio": [F("volume_m3", "Volume", unit="m³"), F("ano_instalacao", "Ano de instalação", "int"),
                     F("capacidade_transferencia_ls", "Capacidade de transferência", unit="L/s"), *COMMON_OP],
    "setor": [F("consumo_ls", "Consumo médio (faturado + aparente)", unit="L/s", tab="operacao"), F("perdas_reais_pct", "Perdas reais", unit="% da água fornecida", tab="operacao"),
              F("perdas_aparentes_pct", "Perdas aparentes", unit="% da água fornecida", tab="operacao"), F("populacao_estimada", "População estimada", "int"),
              F("ligacoes", "Ligações", "int"), *COMMON_OP],
    "adutora": [F("material", "Material", "text"), F("diametro_mm", "Diâmetro", unit="mm"), F("ano_instalacao", "Ano de instalação", "int"),
                F("capacidade_ls", "Capacidade de transporte", unit="L/s"), F("pressao_nominal_mca", "Pressão nominal", unit="mca"), *COMMON_OP],
    "rede": [F("material", "Material", "text"), F("diametro_mm", "Diâmetro", unit="mm"), F("ano_instalacao", "Ano de instalação", "int"),
             F("capacidade_ls", "Capacidade de transporte", unit="L/s"), F("pressao_mca", "Pressão típica", unit="mca"), *COMMON_OP],
}
FLOOD = [F("cota_terreno_m", "Cota do terreno", unit="m", tab="inundacao"), F("cota_equipamento_m", "Cota do equipamento crítico", unit="m", tab="inundacao"),
         F("altura_protecao_m", "Altura de proteção", unit="m", tab="inundacao"),
         F("sensibilidade_inundacao", "Sensibilidade à inundação", "select", tab="inundacao", options=["baixa", "média", "alta"]),
         F("regra_indisponibilidade", "Regra de indisponibilidade", "select", tab="inundacao", options=["lâmina acima do equipamento", "qualquer exposição", "nunca"]),
         F("tempo_recuperacao_h", "Tempo hipotético de recuperação", unit="h", tab="inundacao")]
for _k in ("captacao", "poco", "eta", "reservatorio"):
    ASSET_FIELDS[_k] += FLOOD
# demonstrative vulnerability of the study assets (merged under the user's values, never over them)
FLOOD_DEMO = {
    "demo-captacao-0": {"cota_terreno_m": 6.0, "cota_equipamento_m": 7.5, "altura_protecao_m": 0.5, "sensibilidade_inundacao": "alta",
                        "regra_indisponibilidade": "lâmina acima do equipamento", "tempo_recuperacao_h": 72},
    "demo-eta-1": {"cota_terreno_m": 70.0, "cota_equipamento_m": 70.5, "altura_protecao_m": 0.0, "sensibilidade_inundacao": "média",
                   "regra_indisponibilidade": "lâmina acima do equipamento", "tempo_recuperacao_h": 48},
    "demo-reservatorio-3": {"cota_terreno_m": 50.0, "cota_equipamento_m": 51.0, "altura_protecao_m": 0.0, "sensibilidade_inundacao": "baixa",
                            "regra_indisponibilidade": "lâmina acima do equipamento", "tempo_recuperacao_h": 24},
    "ita-poco-cohama": {"cota_terreno_m": 32.0, "cota_equipamento_m": 32.6, "altura_protecao_m": 0.3, "sensibilidade_inundacao": "alta",
                        "regra_indisponibilidade": "lâmina acima do equipamento", "tempo_recuperacao_h": 36},
    "ita-poco-vinhais": {"cota_terreno_m": 18.0, "cota_equipamento_m": 18.5, "altura_protecao_m": 0.2, "sensibilidade_inundacao": "alta",
                         "regra_indisponibilidade": "lâmina acima do equipamento", "tempo_recuperacao_h": 36},
}
ASSET_FIELDS["manancial"] = [F("capacidade_hm3", "Capacidade máxima", unit="hm³"), F("bacia", "Bacia", "text"), F("codigo_sar", "Código ANA SAR", "int"),
                              F("volume_hm3", "Volume armazenado (última medição)", unit="hm³", tab="operacao"), F("volume_pct", "Percentual da capacidade", unit="%", tab="operacao"),
                              F("data_volume", "Data da medição", "text", tab="operacao"), F("fonte", "Fonte", "text"), *COMMON_OP]
SOURCES_KINDS = ("captacao", "poco")
LINE_KINDS = ("adutora", "rede")
NODE_CAP = {"eta": "capacidade_nominal_ls", "reservatorio": "capacidade_transferencia_ls"}
STUDY_VERSION = 4  # bump when the study geometry changes; attributes edited by the user are never overwritten
STUDY_NOTE = ("Estudo DEMONSTRATIVO — modelo operacional simplificado inspirado no Sistema Italuís (São Luís/MA). Localização, "
              "capacidades, demandas, perdas e conexões são valores de demonstração, não a configuração real da concessionária. "
              "Bacia, estações, séries, seca, balanço hídrico, aquíferos e poços SIAGAS mostrados junto são dados oficiais.")


def coerce(kind: str, attrs: dict) -> tuple[dict, list[str]]:
    """Validate edited attributes against the fields of the asset kind; unknown keys are kept as free attributes."""
    out, errors = {}, []
    fields = {f["key"]: f for f in ASSET_FIELDS.get(kind, [])}
    for k, v in attrs.items():
        f = fields.get(k)
        if v in ("", None):
            out[k] = None
            continue
        if not f or f["type"] == "text":
            out[k] = str(v)[:300] if f else v
        elif f["type"] == "select":
            if v not in f["options"]:
                errors.append(f"{f['label']}: use {', '.join(f['options'])}")
            else:
                out[k] = v
        else:
            try:
                n = float(str(v).replace(",", "."))
            except ValueError:
                errors.append(f"{f['label']}: número esperado")
                continue
            if n < 0:
                errors.append(f"{f['label']}: não pode ser negativo")
            elif f["type"] == "int" and k == "ano_instalacao" and not 1850 <= n <= 2100:
                errors.append(f"{f['label']}: ano fora do intervalo")
            else:
                out[k] = int(n) if f["type"] == "int" else n
    return out, errors


# ---------------------------------------------------------------- Italuís demonstration study

def _cad(k: str) -> float:
    from .hydraulic_demo import CONSUMO
    return round(CONSUMO[k], 2)


def _new_sectors():
    from .hydraulic_demo import CONSUMO, CONSUMO_EFETIVO, MATRICULAS, SECTORS
    names = {"MN": "Maranhão Novo", "BQ": "Bequimão", "AN": "Angelim", "TU": "Turu"}
    return [(SECTORS[k][0], nm, SECTORS[k][1:5], CONSUMO[k], CONSUMO_EFETIVO[k], MATRICULAS[k]) for k, nm in names.items()]


def italuis_assets() -> list[dict]:
    pt = lambda x, y: {"type": "Point", "coordinates": [x, y]}  # noqa: E731
    box = lambda x0, y0, x1, y1: {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}  # noqa: E731
    return [
        {"id": "demo-captacao-0", "kind": "captacao", "name": "Captação Italuís — Rio Itapecuru (demonstrativa)", "geom": pt(-44.247, -2.94),
         "attrs": {"manancial": "Rio Itapecuru", "tipo_captacao": "superficial, tomada direta", "ano_instalacao": 1982, "capacidade_nominal_ls": 420,
                   "vazao_outorgada_ls": 450, "producao_atual_ls": 360, "situacao": "em operação", "intake_id": "demo-captacao-itapecuru"}},
        {"id": "demo-eta-1", "kind": "eta", "name": "ETA demonstrativa do sistema", "geom": pt(-44.21, -2.80),
         "attrs": {"tipo_tratamento": "convencional", "ano_instalacao": 1982, "capacidade_nominal_ls": 400, "producao_atual_ls": 360, "situacao": "em operação"}},
        {"id": "demo-reservatorio-3", "kind": "reservatorio", "name": "Reservatório demonstrativo Cohama", "geom": pt(-44.247, -2.512),
         "attrs": {"volume_m3": 10000, "ano_instalacao": 1990, "capacidade_transferencia_ls": 400, "situacao": "em operação"}},
        {"id": "demo-setor-4", "kind": "setor", "name": "Setor demonstrativo Cohama", "geom": box(-44.269, -2.510, -44.235, -2.493),
         "attrs": {"consumo_ls": _cad("C"), "consumo_efetivo_ls": 150, "perdas_reais_pct": 25, "perdas_aparentes_pct": 15, "populacao_estimada": 21000, "ligacoes": 4200, "situacao": "em operação"}},
        {"id": "ita-setor-vinhais", "kind": "setor", "name": "Setor demonstrativo Vinhais", "geom": box(-44.269, -2.522, -44.235, -2.510),
         "attrs": {"consumo_ls": _cad("V"), "consumo_efetivo_ls": 135, "perdas_reais_pct": 25, "perdas_aparentes_pct": 12, "populacao_estimada": 19000, "ligacoes": 3800, "situacao": "em operação"}},
        {"id": "ita-poco-cohama", "kind": "poco", "name": "Poço P1 — Cohama (demonstrativo)", "geom": pt(-44.2445, -2.4995),
         "attrs": {"profundidade_m": 150, "ano_instalacao": 2004, "aquifero": "Itapecuru", "equipamento": "bomba submersa 75 cv", "capacidade_nominal_ls": 40,
                   "capacidade_maxima_ls": 55, "nivel_estatico_m": 32, "nivel_dinamico_m": 61, "producao_atual_ls": 38, "situacao": "em operação"}},
        # version 4: territorial expansion (sector polygons are demonstrative boxes named after the OSM place nearest to them)
        *[{"id": sid, "kind": "setor", "name": f"Setor demonstrativo {nm}", "geom": box(*bb),
           "attrs": {"consumo_ls": round(cad, 2), "consumo_efetivo_ls": round(ef, 2), "perdas_reais_pct": 25, "perdas_aparentes_pct": 12,
                     "ligacoes": n, "situacao": "em operação", "expansao": "versão 4 (ampliação territorial demonstrativa)"}}
          for sid, nm, bb, cad, ef, n in _new_sectors()],
        {"id": "ita-poco-turu", "kind": "poco", "name": "Bateria de poços P3 — Turu (projeto demonstrativo)", "geom": pt(-44.2225, -2.5065),
         "attrs": {"profundidade_m": 160, "ano_instalacao": 2027, "aquifero": "Itapecuru", "equipamento": "2 bombas submersas (projeto)", "capacidade_nominal_ls": 80,
                   "capacidade_maxima_ls": 90, "nivel_estatico_m": 30, "nivel_dinamico_m": 55, "situacao": "desligado", "planejado": True,
                   "restricoes": "reforço planejado (hipótese do cenário de expansão com reforço); não existe"}},
        {"id": "ita-poco-vinhais", "kind": "poco", "name": "Poço P2 — Vinhais (demonstrativo)", "geom": pt(-44.2585, -2.5165),
         "attrs": {"profundidade_m": 120, "ano_instalacao": 1998, "aquifero": "Barreiras/Itapecuru", "equipamento": "bomba submersa 50 cv", "capacidade_nominal_ls": 30,
                   "capacidade_maxima_ls": 38, "nivel_estatico_m": 28, "nivel_dinamico_m": 54, "producao_atual_ls": 27, "situacao": "em operação"}},
    ]


LINKS = [  # (id, source, target, kind, capacity L/s) — demonstrative hydraulic connections
    ("ita-l1", "demo-captacao-0", "demo-eta-1", "aducao_bruta", 430),
    ("ita-l2", "demo-eta-1", "demo-reservatorio-3", "aducao_tratada", 410),
    ("ita-l3", "demo-reservatorio-3", "demo-setor-4", "distribuicao", 260),
    ("ita-l4", "demo-reservatorio-3", "ita-setor-vinhais", "distribuicao", 240),
    ("ita-l5", "ita-poco-cohama", "demo-setor-4", "distribuicao", 60),
    ("ita-l6", "ita-poco-vinhais", "ita-setor-vinhais", "distribuicao", 45),
    # version 4
    ("ita-l7", "demo-reservatorio-3", "ita-setor-bequimao", "distribuicao", 200),
    ("ita-l7m", "ita-setor-bequimao", "ita-setor-maranhao-novo", "distribuicao", 80),
    ("ita-l7a", "ita-setor-bequimao", "ita-setor-angelim", "distribuicao", 80),
    ("ita-l8", "demo-reservatorio-3", "ita-setor-turu", "distribuicao", 150),
    ("ita-l9", "ita-poco-turu", "ita-setor-turu", "distribuicao", 90),
]


@router.post("/quixada")
def create_quixada(db: Db):
    """Create (once) or complete the Quixadá/CE study: SINISA 2024, Açude Pedras Brancas (ANA SAR), EPANET model, matrículas."""
    from .quixada import ensure
    ensure(db)
    return system_out(db, "quixada")


@router.post("/italuis")
def create_italuis(db: Db):
    """Create (once) or complete the demonstration study over the existing synthetic operations scenario."""
    from .ops import demo

    demo(db)  # synthetic network, events and intake (no-op when they exist)
    from .hydraulics import ensure_demo
    src = "Estudo demonstrativo YbyGIS — Sistema Italuís (simulado)"
    with engine.begin() as c:
        for a in italuis_assets():
            attrs = {**a["attrs"], "system": "italuis", "aviso": STUDY_NOTE, "study_version": STUDY_VERSION}
            exists = c.execute(text("SELECT attrs FROM ops_assets WHERE id = :id"), {"id": a["id"]}).first()
            g = json.dumps(a["geom"]) if a["geom"] else None
            if exists:
                old = exists[0] or {}
                if old.get("system") == "italuis":
                    if old.get("study_version", 1) < 4 and a["kind"] == "setor" and old.get("consumo_ls") in (150, 135):
                        from .hydraulic_demo import CONSUMO
                        k = "C" if old.get("consumo_ls") == 150 else "V"
                        c.execute(text("""UPDATE ops_assets SET attrs = attrs || jsonb_build_object('consumo_ls', CAST(:v AS float8),
                            'consumo_efetivo_ls', CAST(:e AS float8), 'consumo_nota', 'versão 4: 285 L/s repartidos por matrícula entre 6 setores (leitura cadastral)') WHERE id = :id"""),
                                  {"id": a["id"], "v": round(CONSUMO[k], 2), "e": old.get("consumo_ls")})
                    if old.get("study_version", 1) < STUDY_VERSION and g:  # geometry fix only: the user's edited values stay
                        c.execute(text("""UPDATE ops_assets SET geom = ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326),
                            attrs = attrs || jsonb_build_object('study_version', :v) WHERE id = :id"""), {"id": a["id"], "g": g, "v": STUDY_VERSION})
                    continue
                c.execute(text("""UPDATE ops_assets SET kind = :k, name = :n, attrs = COALESCE(attrs, '{}'::jsonb) || CAST(:a AS jsonb),
                    geom = COALESCE(ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326), geom) WHERE id = :id"""),
                          {"id": a["id"], "k": a["kind"], "n": a["name"], "a": json.dumps(attrs), "g": g})
            else:
                c.execute(text("""INSERT INTO ops_assets (id, kind, name, attrs, synthetic, source, geom)
                    VALUES (:id, :k, :n, CAST(:a AS jsonb), true, :s, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))"""),
                          {"id": a["id"], "k": a["kind"], "n": a["name"], "a": json.dumps(attrs), "s": src, "g": g})
        # the old demo trunk main becomes the drawn link captação -> ETA -> reservoir; links carry the graph
        c.execute(text("""UPDATE ops_assets SET attrs = COALESCE(attrs, '{}'::jsonb) || jsonb_build_object('system', 'italuis', 'link_ids', CAST(:l AS jsonb))
            || CASE WHEN attrs ? 'capacidade_ls' THEN '{}'::jsonb ELSE jsonb_build_object('capacidade_ls', 430, 'situacao', 'em operação') END
            WHERE id = 'demo-adutora-2'"""), {"l": json.dumps(["ita-l1", "ita-l2"])})
        for lid, s_, t, k, cap in LINKS:
            c.execute(text("""INSERT INTO ops_links (id, source_id, target_id, kind, capacity_ls, system, attrs, synthetic, source)
                VALUES (:id, :s, :t, :k, :cap, 'italuis', CAST(:a AS jsonb), true, :src) ON CONFLICT (id) DO NOTHING"""),
                      {"id": lid, "s": s_, "t": t, "k": k, "cap": cap, "a": json.dumps({"aviso": STUDY_NOTE}), "src": src})
        for aid, d in FLOOD_DEMO.items():  # missing keys only: values edited by the user win
            c.execute(text("UPDATE ops_assets SET attrs = CAST(:d AS jsonb) || attrs WHERE id = :id"), {"id": aid, "d": json.dumps({**d, "vulnerabilidade": "demonstrativa"})})
    ensure_demo(db)  # the demonstrative EPANET network over the same assets
    from .consumers import ensure_consumers
    ensure_consumers(db)  # street-based synthetic matrículas linked to sector and demand node
    return system_out(db, "italuis")


def load_system(db: Session, system: str) -> tuple[list[dict], list[dict]]:
    assets = [dict(r) for r in db.execute(text("""SELECT id, kind, name, attrs, synthetic, ST_AsGeoJSON(geom, 6) g,
            ST_X(ST_PointOnSurface(geom)) x, ST_Y(ST_PointOnSurface(geom)) y FROM ops_assets WHERE attrs->>'system' = :s ORDER BY kind, name"""),
            {"s": system}).mappings()]
    links = [dict(r) for r in db.execute(text("""SELECT l.id, l.source_id, l.target_id, l.kind, l.capacity_ls, l.synthetic,
            ST_AsGeoJSON(ST_MakeLine(ST_PointOnSurface(a.geom), ST_PointOnSurface(b.geom)), 6) g
            FROM ops_links l JOIN ops_assets a ON a.id = l.source_id JOIN ops_assets b ON b.id = l.target_id WHERE l.system = :s ORDER BY l.id"""),
            {"s": system}).mappings()]
    return assets, links


def superseded(db: Session) -> list[str]:
    """Synthetic bases left out of the study once the street-based base exists (they are kept, not deleted)."""
    from .consumers import STUDY_DS
    if not db.execute(text("SELECT 1 FROM datasets WHERE id = :d"), {"d": STUDY_DS}).first():
        return []
    return list(db.execute(text("SELECT id FROM datasets WHERE source = 'exemplo' AND id <> ALL(:d)"), {"d": [STUDY_DS, "quixada-ruas"]}).scalars())


def sector_consumers(db: Session, ids: list[str]) -> dict[str, dict]:
    """Registered consumers (matrículas) inside each sector polygon, by category."""
    out: dict[str, dict] = {i: {"total": 0, "byCategory": {}, "synthetic": 0} for i in ids}
    for sid, cat, n, syn in db.execute(text("""SELECT a.id, p.cat, count(*), count(*) FILTER (WHERE d.source = 'exemplo')
            FROM ops_assets a JOIN properties p ON ST_Intersects(a.geom, p.geom) JOIN datasets d ON d.id = p.dataset_id
            WHERE a.id = ANY(:ids) AND d.id <> ALL(:sup) GROUP BY 1, 2"""), {"ids": ids, "sup": superseded(db)}):
        o = out[sid]
        o["total"] += n
        o["synthetic"] += syn
        o["byCategory"][cat or "sem"] = n
    return out


def system_out(db: Session, system: str) -> dict:
    assets, links = load_system(db, system)
    if not assets:
        raise HTTPException(404, "Sistema não cadastrado.")
    cons = sector_consumers(db, [a["id"] for a in assets if a["kind"] == "setor"])
    feats = [{"type": "Feature", "geometry": json.loads(a["g"]), "properties": {"id": a["id"], "kind": a["kind"], "name": a["name"], "synthetic": a["synthetic"],
              **(a["attrs"] or {}), **({"consumers": cons[a["id"]]["total"]} if a["id"] in cons else {})}} for a in assets]
    lfeats = [{"type": "Feature", "geometry": json.loads(l["g"]), "properties": {k: l[k] for k in ("id", "source_id", "target_id", "kind", "capacity_ls", "synthetic")}}
              for l in links if l["g"]]
    xs = [a["x"] for a in assets if a["x"] is not None]
    ys = [a["y"] for a in assets if a["y"] is not None]
    from .quixada import ASSETS_NOTE
    names = {"italuis": "Sistema Italuís — estudo demonstrativo", "quixada": "Quixadá/CE — sede (CAGECE) e Açude Pedras Brancas"}
    return {"system": system, "name": names.get(system, system), "note": ASSETS_NOTE if system == "quixada" else STUDY_NOTE,
            "assets": {"type": "FeatureCollection", "features": feats}, "links": {"type": "FeatureCollection", "features": lfeats},
            "consumers": cons, "bbox": [min(xs), min(ys), max(xs), max(ys)] if xs else None, "fields": ASSET_FIELDS, "presets": PRESETS}


@router.get("/{system}")
def get_system(system: str, db: Db):
    return system_out(db, system)


# ---------------------------------------------------------------- simulation

class AssetOverride(BaseModel):
    on: bool | None = None  # switch the asset off (False) or on (True) in the scenario
    capacity_ls: float | None = Field(default=None, ge=0)  # availability in the scenario, capped by the registered limits
    expansion_ls: float | None = Field(default=None, ge=0)  # hypothetical capacity after works (reinforcement): the only way above the register
    intensive: bool = False  # wells: use the maximum capacity (additional pressure on the aquifer, not a validated drawdown)


class LinkOverride(BaseModel):
    on: bool | None = None  # connection unavailable in the scenario (False)
    capacity_ls: float | None = Field(default=None, ge=0)


class PumpOverride(BaseModel):
    speed: float | None = Field(default=None, ge=0.5, le=1.3)  # relative speed of a pump (hydraulic method)


class EventIn(BaseModel):
    t_h: float = Field(ge=0, le=720)
    action: Literal["off", "on", "capacity", "close", "open"]
    target: str = Field(min_length=1, max_length=80)
    value: float | None = Field(default=None, ge=0)
    source: str | None = Field(default=None, max_length=60)


class RampIn(BaseModel):
    asset: str
    end_ls: float = Field(ge=0)
    start_ls: float | None = Field(default=None, ge=0)


class ProjectionIn(BaseModel):
    horizon_months: Literal[1, 6, 12, 24, 36, 48, 60] = 12
    origin: Literal["consumo", "matriculas", "desmembramento", "combinado"] = "consumo"
    rate_pct: float = Field(2.0, ge=-10, le=30)
    rate_units_pct: float = Field(1.0, ge=-10, le=30)
    rate_per_unit_pct: float = Field(1.0, ge=-10, le=30)
    split_ratio: float = Field(0.6, ge=0.1, le=1.5)
    sector_rates: dict[str, float] = Field(default_factory=dict)
    area: Literal["setores", "zona", "expansao"] = "setores"
    zone_geometry: dict[str, Any] | None = None


class SimIn(BaseModel):
    label: str = Field("Cenário", max_length=80)
    # "operacional": simplified balance (max flow, averages); "hidraulica": EPANET 2.2 network, 24 h, pressures
    method: Literal["operacional", "hidraulica"] = "operacional"
    model_id: str | None = None  # hydraulic model (hyd_models); the demonstrative Italuís network when empty
    pattern: Literal["residencial", "plano", "pico_acentuado"] = "residencial"
    pumps: dict[str, PumpOverride] = Field(default_factory=dict)
    drought_pct: float = Field(0, ge=0, le=100, description="redução da vazão disponível nas captações superficiais (%)")
    demand_change_pct: float = Field(0, ge=-50, le=100)
    real_loss_reduction_pct: float = Field(0, ge=0, le=100, description="redução relativa da taxa de perdas reais dos setores (%)")
    assets: dict[str, AssetOverride] = Field(default_factory=dict)
    links: dict[str, LinkOverride] = Field(default_factory=dict)
    # hydraulic method only: period and its conditions (see hyd_scenario.py)
    duration_h: Literal[24, 72, 168, 720] = 24
    ref_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    weekend_factor: float = Field(1.0, ge=0.3, le=2.0)
    day_factors: list[float] = Field(default_factory=list, max_length=30)
    tank_init: dict[str, float] = Field(default_factory=dict)
    events: list[EventIn] = Field(default_factory=list, max_length=200)
    source_ramps: list[RampIn] = Field(default_factory=list, max_length=10)
    condition: Literal["tipico", "elevado"] = "tipico"
    peak_day_factor: float = Field(1.2, ge=1.0, le=2.0)
    projection: ProjectionIn | None = None
    demand_basis: Literal["cadastral", "efetiva"] = "cadastral"  # expansion as more detail of the same demand, or as new population
    hydro: dict[str, Any] | None = None  # availability.HydroIn: hydrological condition of a surface intake
    reservoir: dict[str, Any] | None = None  # reservoir.ReservoirIn: storage reservoir balance coupled to the run (Quixadá)
    flood: dict[str, Any] | None = None  # flood.FloodIn: areas, start, extra protection


OFF_STATES = ("desligado", "manutenção")  # registered states that take an asset out of operation
NEAR_LIMIT_PCT = 95  # utilization from which an asset or connection is shown as near its registered limit


PRESETS = [
    {"key": "A", "label": "Cenário A — Operação normal", "body": {"label": "Cenário A — Operação normal"}},
    {"key": "B", "label": "Cenário B — Estiagem e falha", "body": {"label": "Cenário B — Estiagem e falha", "drought_pct": 40,
                                                                  "assets": {"ita-poco-vinhais": {"on": False}}}},
    {"key": "C", "label": "Cenário C — Mitigação", "body": {"label": "Cenário C — Mitigação", "drought_pct": 40, "real_loss_reduction_pct": 30,
                                                           "assets": {"ita-poco-vinhais": {"on": False}, "ita-poco-cohama": {"intensive": True}}}},
]


def max_flow(cap: dict[str, dict[str, float]], s: str, t: str, flow: dict[str, dict[str, float]] | None = None) -> dict[str, dict[str, float]]:
    """Edmonds-Karp on a small graph; continues from `flow` when given (used to top up after rationing)."""
    flow = flow or {u: {v: 0.0 for v in cap[u]} for u in cap}
    for u in list(cap):
        for v in list(cap[u]):
            cap.setdefault(v, {}).setdefault(u, 0.0)
            flow.setdefault(u, {}).setdefault(v, 0.0)
            flow.setdefault(v, {}).setdefault(u, 0.0)
    while True:
        prev = {s: None}
        q = deque([s])
        while q and t not in prev:
            u = q.popleft()
            for v, c in cap[u].items():
                if v not in prev and c - flow[u][v] > 1e-9:
                    prev[v] = u
                    q.append(v)
        if t not in prev:
            return flow
        path, v = [], t
        while prev[v] is not None:
            path.append((prev[v], v))
            v = prev[v]
        push = min(cap[u][v] - flow[u][v] for u, v in path)
        for u, v in path:
            flow[u][v] += push
            flow[v][u] -= push


def simulate(assets: list[dict], links: list[dict], body: SimIn) -> dict:
    INF = 1e12
    A = {a["id"]: a for a in assets}
    ov = body.assets
    state: dict[str, dict] = {}
    for a in assets:
        at = a["attrs"] or {}
        o = ov.get(a["id"], AssetOverride())
        on = (at.get("situacao") or "em operação") not in OFF_STATES if o.on is None else o.on
        st = {"id": a["id"], "name": a["name"], "kind": a["kind"], "on": on, "notes": [], "overridden": a["id"] in ov}
        if a["kind"] in SOURCES_KINDS:
            nominal = at.get("capacidade_nominal_ls") or 0
            cap = o.capacity_ls if o.capacity_ls is not None else (at.get("capacidade_maxima_ls") or nominal) if o.intensive else nominal
            if o.intensive and a["kind"] == "poco":
                st["notes"].append("regime intensivo: usa a capacidade máxima cadastrada — pressão operacional adicional sobre o aquífero, sem previsão validada de rebaixamento")
            if a["kind"] == "captacao":
                granted = at.get("vazao_outorgada_ls")
                if granted is not None and cap > granted:
                    cap = granted
                    st["notes"].append("limitada à vazão outorgada")
                if body.drought_pct:
                    cap *= 1 - body.drought_pct / 100
                    st["notes"].append(f"estiagem: vazão disponível reduzida em {body.drought_pct:.0f}% (parâmetro hipotético do cenário)")
            st.update({"nominalLs": nominal, "availableLs": cap if on else 0.0, "currentLs": at.get("producao_atual_ls"), "intensive": bool(o.intensive)})
        elif a["kind"] in NODE_CAP:
            st["capacityLs"] = (at.get(NODE_CAP[a["kind"]]) or INF) if on else 0.0
        elif a["kind"] == "setor":
            cons = (at.get("consumo_ls") or 0) * (1 + body.demand_change_pct / 100)
            real = (at.get("perdas_reais_pct") or 0) / 100 * (1 - body.real_loss_reduction_pct / 100)
            st.update({"consumptionLs": cons, "realLossRate": real, "requiredLs": cons / (1 - real) if real < 1 else cons})
        state[a["id"]] = st

    # graph: S -> sources -> ... -> sectors -> T; plants and reservoirs are split (in/out) to carry their capacity
    node_in = lambda i: f"{i}#in" if A[i]["kind"] in NODE_CAP else i  # noqa: E731
    node_out = lambda i: f"{i}#out" if A[i]["kind"] in NODE_CAP else i  # noqa: E731
    cap: dict[str, dict[str, float]] = {"S": {}, "T": {}}
    add = lambda u, v, c: cap.setdefault(u, {}).__setitem__(v, cap.get(u, {}).get(v, 0) + c)  # noqa: E731
    for i, st in state.items():
        if A[i]["kind"] in SOURCES_KINDS:
            add("S", i, st["availableLs"])
        elif A[i]["kind"] in NODE_CAP:
            add(node_in(i), node_out(i), st["capacityLs"])
    # a registered pipeline (adutora/rede) carries the links listed in its attrs.link_ids: off in the scenario, they stop
    carrier = {lid: a for a in assets if a["kind"] in LINE_KINDS for lid in ((a["attrs"] or {}).get("link_ids") or [])}
    link_state: dict[str, dict] = {}
    for l in links:
        lo_ = body.links.get(l["id"], LinkOverride())
        lcap = lo_.capacity_ls if lo_.capacity_ls is not None else l["capacity_ls"]
        ok = (lo_.on is not False) and l["source_id"] in A and l["target_id"] in A
        why = None
        if lo_.on is False:
            why = "conexão desativada no cenário"
        elif ok and (not state[l["source_id"]]["on"] or not state[l["target_id"]]["on"]):
            ok, why = False, "ativo de origem ou destino desligado"
        elif ok and l["id"] in carrier and not state[carrier[l["id"]]["id"]]["on"]:
            ok, why = False, f"{carrier[l['id']]['name']} indisponível"
        elif ok and lcap == 0:
            ok, why = False, "capacidade de transferência nula"
        link_state[l["id"]] = {"available": ok, "reason": why, "capacityLs": lcap, "unknownCapacity": lcap is None}
        if ok:
            add(node_out(l["source_id"]), node_in(l["target_id"]), lcap if lcap is not None else INF)
    sectors = [i for i in state if A[i]["kind"] == "setor"]
    req = {i: state[i]["requiredLs"] if state[i]["on"] else 0.0 for i in sectors}
    total_req = sum(req.values())

    def run(frac: float, base=None):
        c = {u: dict(v) for u, v in cap.items()}
        for i in sectors:
            c.setdefault(i, {})["T"] = req[i] * frac
        return c, max_flow(c, "S", "T", base)

    lo, hi = 0.0, 1.0
    for _ in range(40):  # largest fraction every sector can receive at once
        mid = (lo + hi) / 2
        c, f = run(mid)
        if sum(f[i]["T"] for i in sectors) >= mid * total_req - 1e-6:
            lo = mid
        else:
            hi = mid
    c, f = run(lo)
    c2, f = run(1.0, {u: dict(v) for u, v in f.items()})  # top up with the capacity left

    for i in sectors:
        st = state[i]
        got = f.get(i, {}).get("T", 0.0)
        got = round(got, 6)  # flows from the binary search carry float noise of ~1e-10
        st.update({"suppliedLs": got, "deficitLs": max(0.0, round(req[i] - got, 6)), "servedPct": min(100.0, 100 * got / req[i]) if req[i] else 100.0})
    for i, st in state.items():
        k = A[i]["kind"]
        if k in SOURCES_KINDS:
            used = f["S"].get(i, 0.0)
            st.update({"usedLs": used, "utilizationPct": 100 * used / st["availableLs"] if st["availableLs"] else None})
            nominal = st.get("nominalLs") or 0
            if k == "poco" and nominal and used > nominal + 1e-6:
                st["notes"].append(f"bombeamento acima do nominal ({used:.0f} contra {nominal:.0f} L/s): pressão operacional adicional")
        elif k in NODE_CAP:
            used = f.get(node_in(i), {}).get(node_out(i), 0.0)
            st.update({"usedLs": used, "utilizationPct": 100 * used / st["capacityLs"] if st["capacityLs"] and st["capacityLs"] < INF else None})
            if st["capacityLs"] >= INF:
                st["capacityLs"] = None
    lflows = []
    for l in links:
        u, v = node_out(l["source_id"]), node_in(l["target_id"])
        ls_ = link_state[l["id"]]
        q = round(max(0.0, f.get(u, {}).get(v, 0.0)), 6) if ls_["available"] else 0.0
        util = 100 * q / ls_["capacityLs"] if ls_["capacityLs"] else None
        alerts = []
        if not ls_["available"]:
            alerts.append({"code": "conexao_indisponivel", "label": f"Conexão indisponível ({ls_['reason']})"})
        elif util is not None and util >= NEAR_LIMIT_PCT:
            alerts.append({"code": "conexao_no_limite", "label": f"Conexão no limite cadastrado ({util:.0f}% de {ls_['capacityLs']:.0f} L/s)"})
        if ls_["unknownCapacity"] and ls_["available"]:
            alerts.append({"code": "dados_insuficientes", "label": "Capacidade de transferência não cadastrada (tratada como sem limite)"})
        lflows.append({"id": l["id"], "source": l["source_id"], "target": l["target_id"], "flowLs": q, "capacityLs": ls_["capacityLs"],
                       "utilizationPct": util, "available": ls_["available"], "alerts": alerts})
    flow_by_link = {x["id"]: x for x in lflows}
    for a in assets:  # pipelines: the largest flow among the links they carry, against their registered capacity
        if a["kind"] in LINE_KINDS:
            mine = [flow_by_link[lid] for lid in ((a["attrs"] or {}).get("link_ids") or []) if lid in flow_by_link]
            cap = (a["attrs"] or {}).get("capacidade_ls")
            used = max((x["flowLs"] for x in mine), default=None)
            state[a["id"]].update({"usedLs": used, "capacityLs": cap, "links": [x["id"] for x in mine],
                                   "utilizationPct": 100 * used / cap if cap and used is not None else None})
    for i, st in state.items():
        st["alerts"] = asset_alerts(A[i], st, body)
    supplied = round(sum(state[i]["suppliedLs"] for i in sectors), 6)
    offered = sum(state[i]["availableLs"] for i in state if A[i]["kind"] in SOURCES_KINDS)
    return {"label": body.label, "params": body.model_dump(), "assets": state, "links": lflows,
            "totals": {"requiredLs": total_req, "suppliedLs": supplied, "deficitLs": max(0.0, round(total_req - supplied, 6)), "sourcesAvailableLs": offered,
                       "servedPct": 100 * supplied / total_req if total_req else 100.0, "equitableFraction": lo}}


def asset_alerts(a: dict, st: dict, body: SimIn) -> list[dict]:
    """Per-asset alerts from the computed state. Operational pressure is never presented as a proven environmental impact."""
    out = []
    k = a["kind"]
    if not st["on"]:
        out.append({"code": "desligado", "label": "Ativo indisponível no cenário"})
        return out
    if k in SOURCES_KINDS:
        nominal = st.get("nominalLs") or 0
        if st["availableLs"] + 1e-6 < nominal and not st.get("intensive"):
            out.append({"code": "capacidade_reduzida", "label": f"Capacidade reduzida ({st['availableLs']:.0f} de {nominal:.0f} L/s nominais)"})
        if st.get("utilizationPct") is not None and st["utilizationPct"] >= NEAR_LIMIT_PCT:
            out.append({"code": "proximo_limite", "label": f"Operando a {st['utilizationPct']:.0f}% da capacidade disponível no cenário"})
        cur = st.get("currentLs")
        if cur is not None and st.get("usedLs", 0) > cur + 0.5:
            out.append({"code": "maior_solicitacao", "label": f"Maior solicitação que a produção atual informada ({st['usedLs']:.0f} contra {cur:.0f} L/s)"})
        if k == "poco" and (st.get("intensive") or st.get("usedLs", 0) > nominal + 1e-6):
            out.append({"code": "pressao_operacional", "label": "Pressão operacional adicional sobre o aquífero — dados insuficientes para quantificar o impacto (sem modelo hidrogeológico)"})
        if k == "captacao" and body.drought_pct:
            out.append({"code": "pressao_hidrica", "label": "Possível pressão hídrica no manancial em estiagem — exige investigação (vazão remanescente e outorga)"})
    elif (k in NODE_CAP or k in LINE_KINDS) and st.get("utilizationPct") is not None and st["utilizationPct"] >= NEAR_LIMIT_PCT:
        out.append({"code": "proximo_limite", "label": f"Operando a {st['utilizationPct']:.0f}% da capacidade cadastrada"})
    elif k == "setor":
        if st.get("requiredLs", 0) > 0 and st.get("suppliedLs", 0) < 0.5:
            out.append({"code": "sem_oferta", "label": "Setor sem oferta no cenário — possível interrupção"})
        elif st.get("deficitLs", 0) > 0.5:
            out.append({"code": "deficit", "label": f"Déficit de {st['deficitLs']:.0f} L/s ({st['servedPct']:.0f}% da necessidade atendida)"})
    return out


def sector_state(st: dict) -> str:
    """atendido | deficit | sem_oferta — the map and the consumer tiles use the same rule."""
    if st.get("requiredLs", 0) > 0 and st.get("suppliedLs", 0) < 0.5:
        return "sem_oferta"
    return "deficit" if st.get("deficitLs", 0) > 0.5 else "atendido"


def explain(res: dict, consumers: dict[str, dict]) -> dict:
    st = res["assets"]
    lines, affected = [], []
    off = [a["name"] for a in st.values() if not a["on"]]
    if off:
        lines.append("Ativos desligados no cenário: " + "; ".join(off) + ".")
    if res["params"]["drought_pct"]:
        lines.append(f"Estiagem hipotética: a vazão disponível nas captações superficiais caiu {res['params']['drought_pct']:.0f}%.")
    for a in st.values():
        if a["kind"] in SOURCES_KINDS and a["on"]:
            lines.append(f"{a['name']}: {a['usedLs']:.0f} de {a['availableLs']:.0f} L/s disponíveis em uso" + (f" ({'; '.join(a['notes'])})" if a["notes"] else "") + ".")
        if a["kind"] in NODE_CAP and a["on"] and a.get("utilizationPct") and a["utilizationPct"] > 95:
            lines.append(f"{a['name']} opera no limite ({a['utilizationPct']:.0f}% da capacidade).")
    for i, a in st.items():
        if a["kind"] != "setor":
            continue
        c = consumers.get(i, {"total": 0})
        a["state"] = sector_state(a)
        if a["state"] != "atendido":
            affected.append({"id": i, "name": a["name"], "deficitLs": a["deficitLs"], "servedPct": a["servedPct"], "consumers": c["total"], "state": a["state"]})
            lines.append(f"{a['name']}: déficit de {a['deficitLs']:.0f} L/s ({a['servedPct']:.0f}% da necessidade atendida); "
                         f"{c['total']} matrículas cadastradas no setor ficam potencialmente afetadas.")
        else:
            lines.append(f"{a['name']}: necessidade de {a['requiredLs']:.0f} L/s atendida.")
    if res["params"]["real_loss_reduction_pct"]:
        lines.append(f"Redução hipotética de {res['params']['real_loss_reduction_pct']:.0f}% nas perdas reais diminui a água que os setores precisam receber; "
                     "perdas aparentes não mudam a água necessária.")
    return {"summary": lines, "affectedSectors": affected,
            "assumptions": ["Necessidade do setor = consumo × (1 + variação da demanda) ÷ (1 − taxa de perdas reais).",
                            "A água só percorre as conexões cadastradas no grafo operacional, respeitando a capacidade de cada ativo e conexão.",
                            "Racionamento equitativo: todos os setores recebem a mesma fração da necessidade antes de qualquer complemento.",
                            "Médias de vazão (L/s); sem reservação, variação horária, pressões ou qualidade da água.",
                            "Capacidades, demandas, perdas e conexões do estudo Italuís são DEMONSTRATIVAS."],
            "environmental": ["O uso intensivo de poços aparece como pressão operacional adicional; o efeito sobre o aquífero (rebaixamento, interferência) exige estudo hidrogeológico.",
                              "A redução da vazão superficial é um parâmetro do cenário, não uma previsão; a disponibilidade oficial de referência é o Q95 da ANA (balanço hídrico nacional, escala 1:1.000.000).",
                              "Maior captação em estiagem pode comprometer a vazão remanescente exigida a jusante: verificar com a outorga e o órgão gestor."]}


@router.post("/{system}/simulate")
def simulate_system(system: str, body: SimIn, db: Db):
    assets, links = load_system(db, system)
    if not assets:
        raise HTTPException(404, "Sistema não cadastrado.")
    unknown = [k for k in body.assets if k not in {a["id"] for a in assets}]
    if unknown:
        raise HTTPException(422, f"Ativos fora do sistema: {', '.join(unknown)}")
    res = simulate(assets, links, body)
    cons = sector_consumers(db, [a["id"] for a in assets if a["kind"] == "setor"])
    return {**res, "explanation": explain(res, cons), "consumers": cons, "note": STUDY_NOTE,
            "labels": {"cadastro": "atributos dos ativos (demonstrativos neste estudo)", "cenario": "parâmetros hipotéticos do cenário (não alteram o cadastro)"}}


# ---------------------------------------------------------------- asset card and editing

@router.get("/assets/{id}")
def asset_card(id: str, db: Db):
    r = db.execute(text("""SELECT id, kind, name, attrs, synthetic, source, ST_AsGeoJSON(geom, 6) g, ST_X(ST_PointOnSurface(geom)) x,
            ST_Y(ST_PointOnSurface(geom)) y, CASE WHEN GeometryType(geom) LIKE '%LINESTRING' THEN ST_Length(geom::geography) END length_m,
            (SELECT array_agg(s.name ORDER BY s.name) FROM ops_assets s WHERE s.kind = 'setor' AND s.id <> ops_assets.id
               AND GeometryType(ops_assets.geom) NOT LIKE '%POLYGON' AND ST_Intersects(s.geom, ops_assets.geom)) in_sectors
            FROM ops_assets WHERE id = :id"""), {"id": id}).mappings().first()
    if not r:
        raise HTTPException(404, "Ativo não encontrado.")
    attrs = r["attrs"] or {}
    links = [dict(x) for x in db.execute(text("""SELECT l.id, l.kind, l.capacity_ls, l.source_id, a.name source_name, a.kind source_kind,
            l.target_id, b.name target_name, b.kind target_kind FROM ops_links l JOIN ops_assets a ON a.id = l.source_id
            JOIN ops_assets b ON b.id = l.target_id WHERE l.source_id = :id OR l.target_id = :id"""), {"id": id}).mappings()]
    # sectors reached downstream along the graph
    system = attrs.get("system")
    served = []
    if system:
        assets, all_links = load_system(db, system)
        kinds = {a["id"]: a for a in assets}
        seen, q = {id}, deque([id])
        while q:
            u = q.popleft()
            for l in all_links:
                if l["source_id"] == u and l["target_id"] not in seen:
                    seen.add(l["target_id"])
                    q.append(l["target_id"])
        served = [{"id": i, "name": kinds[i]["name"]} for i in seen if i in kinds and kinds[i]["kind"] == "setor" and i != id]
    cons = sector_consumers(db, [s["id"] for s in served] + ([id] if r["kind"] == "setor" else []))
    events = db.execute(text("""SELECT kind, count(*) FROM ops_events WHERE ST_DWithin(geom::geography, (SELECT geom FROM ops_assets WHERE id = :id)::geography, 300)
            GROUP BY 1"""), {"id": id}).all()
    age = None
    if attrs.get("ano_instalacao"):
        from datetime import date
        age = date.today().year - int(attrs["ano_instalacao"])
    return {"id": r["id"], "kind": r["kind"], "name": r["name"], "attrs": attrs, "synthetic": r["synthetic"], "source": r["source"],
            "lon": r["x"], "lat": r["y"], "ageYears": age, "fields": ASSET_FIELDS.get(r["kind"], []), "links": links, "servedSectors": served,
            "consumers": cons, "eventsNear": {k: n for k, n in events}, "intakeId": attrs.get("intake_id"),
            "lengthM": round(r["length_m"]) if r["length_m"] else None, "inSectors": r["in_sectors"] or [], "linkIds": attrs.get("link_ids") or []}


class AssetPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    attrs: dict[str, Any] = Field(default_factory=dict)
    geometry: dict[str, Any] | None = None  # new location or geometry (GeoJSON, WGS84)


GEOM_OF = {"setor": "Polygon", "adutora": "LineString", "rede": "LineString"}  # every other kind is a point


def check_geom(kind: str, g: dict | None):
    want = GEOM_OF.get(kind, "Point")
    if not g or g.get("type") != want:
        raise HTTPException(422, f"Geometria esperada para {kind}: {want}.")
    pts = g["coordinates"] if want == "LineString" else g["coordinates"][0] if want == "Polygon" else [g["coordinates"]]
    if any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in pts) or (want == "LineString" and len(pts) < 2) or (want == "Polygon" and len(pts) < 4):
        raise HTTPException(422, "Coordenadas inválidas (WGS84).")


class AssetIn(BaseModel):
    kind: Literal["captacao", "poco", "eta", "reservatorio", "setor", "adutora", "rede"]
    name: str = Field(min_length=1, max_length=200)
    system: str = Field("italuis", max_length=40)
    geometry: dict[str, Any]
    attrs: dict[str, Any] = Field(default_factory=dict)


@router.post("/assets", status_code=201)
def create_asset(body: AssetIn, db: Db):
    """Manual registration of one asset (Ativos). Bulk import stays in Dados."""
    import uuid
    check_geom(body.kind, body.geometry)
    clean, errors = coerce(body.kind, {k: v for k, v in body.attrs.items() if k not in ("system", "aviso")})
    if errors:
        raise HTTPException(422, "; ".join(errors))
    aid = f"{body.kind}-{uuid.uuid4().hex[:8]}"
    db.execute(text("""INSERT INTO ops_assets (id, kind, name, attrs, synthetic, source, geom)
        VALUES (:id, :k, :n, CAST(:a AS jsonb), false, 'cadastro manual (Ativos)', ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))"""),
               {"id": aid, "k": body.kind, "n": body.name, "a": json.dumps({**clean, "system": body.system}), "g": json.dumps(body.geometry)})
    db.commit()
    return asset_card(aid, db)


@router.get("/assets/{id}/dependencies")
def asset_dependencies(id: str, db: Db):
    links = db.execute(text("SELECT id FROM ops_links WHERE source_id = :id OR target_id = :id"), {"id": id}).scalars().all()
    els = [k for r in db.execute(text("SELECT id, map FROM hyd_models")).all() for k, m in (r[1] or {}).items() if id in ((m or {}).get("asset"), (m or {}).get("sector"))]
    scen = db.execute(text("SELECT name FROM sim_scenarios WHERE params::text LIKE :q"), {"q": f'%"{id}"%'}).scalars().all()
    return {"links": list(links), "hydraulicElements": els, "scenarios": list(scen)}


@router.delete("/assets/{id}")
def delete_asset(id: str, db: Db):
    """Delete only when nothing depends on it (connections, hydraulic elements); otherwise use 'desligado' (desativar)."""
    if not db.execute(text("SELECT 1 FROM ops_assets WHERE id = :id"), {"id": id}).first():
        raise HTTPException(404, "Ativo não encontrado.")
    dep = asset_dependencies(id, db)
    if dep["links"] or dep["hydraulicElements"]:
        raise HTTPException(409, {"message": "O ativo tem dependências: desative-o (situação 'desligado') ou remova antes as conexões e os elementos hidráulicos vinculados.", **dep})
    db.execute(text("DELETE FROM ops_assets WHERE id = :id"), {"id": id})
    db.commit()
    return {"deleted": id, "scenariosMentioning": dep["scenarios"]}


@router.patch("/assets/{id}")
def edit_asset(id: str, body: AssetPatch, db: Db):
    r = db.execute(text("SELECT kind FROM ops_assets WHERE id = :id"), {"id": id}).first()
    if not r:
        raise HTTPException(404, "Ativo não encontrado.")
    clean, errors = coerce(r[0], {k: v for k, v in body.attrs.items() if k not in ("system", "aviso")})
    if errors:
        raise HTTPException(422, "; ".join(errors))
    if body.geometry:
        check_geom(r[0], body.geometry)
        db.execute(text("UPDATE ops_assets SET geom = ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326) WHERE id = :id"), {"id": id, "g": json.dumps(body.geometry)})
    db.execute(text("UPDATE ops_assets SET name = COALESCE(:n, name), attrs = COALESCE(attrs, '{}'::jsonb) || CAST(:a AS jsonb) WHERE id = :id"),
               {"id": id, "n": body.name, "a": json.dumps(clean)})
    db.commit()
    return asset_card(id, db)
