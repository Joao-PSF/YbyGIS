"""YbyGIS Análises Integradas: supply security and efficiency for an intake / service area, scenarios with explicit
hypotheses, and a configurable priority map. Conclusions are conditional: they state which data they rest on.

Scenario model (all flows in L/s, averages):
  consumption C = authorized consumption (billed + apparent losses); demand grows by g: C' = C (1 + g)
  real (physical) losses Lr = P × IPD × fr          apparent losses La = P × IPD × (1 − fr)
  required production P' = C' / (1 − IPD' × fr')   — only physical losses need extra water at the source
  reducing apparent losses raises billed volume, not the water to be produced.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .ground import near as ground_near
from .remote import identify
from .water.api import assessment, drought_for_basin
from .water.common import now

router = APIRouter(prefix="/api/analysis", tags=["Análises Integradas"])
Db = Annotated[Session, Depends(get_db)]


class Scenario(BaseModel):
    demand_ls: float = Field(gt=0, alias="demandLs", description="consumo autorizado atual (L/s)")
    growth_pct: float = Field(0, ge=-50, le=300, alias="growthPct")
    loss_index_pct: float = Field(40, ge=0, lt=95, alias="lossIndexPct", description="índice de perdas na distribuição (% do produzido)")
    real_loss_fraction: float = Field(0.6, ge=0, le=1, alias="realLossFraction", description="parcela física (real) das perdas")
    loss_reduction_pct: float = Field(0, ge=0, le=100, alias="lossReductionPct")
    reduce: str = Field("ambas", pattern="^(reais|aparentes|ambas)$")
    capacity_ls: float | None = Field(default=None, gt=0, alias="capacityLs", description="capacidade de produção")
    captured_ls: float | None = Field(default=None, ge=0, alias="capturedLs", description="vazão captada")
    reference_ls: float | None = Field(default=None, gt=0, alias="referenceLs", description="disponibilidade de referência (informada)")
    reference_basis: str | None = Field(default=None, max_length=200, alias="referenceBasis")
    tariff_m3: float | None = Field(default=None, ge=0, alias="tariffM3")
    model_config = {"populate_by_name": True}


def ls(v: float) -> str:
    """Flow for a sentence: one decimal below 10 L/s so small sectors do not read as 0."""
    return f"{v:.1f}".replace(".", ",") if abs(v) < 10 else f"{v:.0f}"


def pct(v: float) -> str:
    """Percent for a sentence: two decimals below 1% so a small share does not read as 0%."""
    return (f"{v:.2f}" if abs(v) < 1 else f"{v:.1f}" if abs(v) < 10 else f"{v:.0f}").replace(".", ",")


def run_scenario(s: Scenario) -> dict:
    ipd, fr = s.loss_index_pct / 100, s.real_loss_fraction
    produced = s.demand_ls / (1 - ipd * fr)  # current production needed to deliver C with these physical losses
    losses = produced * ipd
    real, apparent = losses * fr, losses * (1 - fr)
    cut = s.loss_reduction_pct / 100
    real2 = real * (1 - cut) if s.reduce in ("reais", "ambas") else real
    apparent2 = apparent * (1 - cut) if s.reduce in ("aparentes", "ambas") else apparent
    c2 = s.demand_ls * (1 + s.growth_pct / 100)
    # with the new physical loss rate (relative to production) the required production is solved again
    real_rate2 = real2 / produced if produced else 0
    produced2 = c2 / (1 - real_rate2) if real_rate2 < 1 else float("inf")
    apparent_rate2 = apparent2 / produced if produced else 0
    billed2 = max(c2 - apparent_rate2 * produced2, 0)
    out = {
        "current": {"consumptionLs": s.demand_ls, "productionLs": produced, "realLossesLs": real, "apparentLossesLs": apparent,
                    "billedLs": s.demand_ls - apparent},
        "scenario": {"consumptionLs": c2, "productionLs": produced2, "realLossesLs": real_rate2 * produced2, "apparentLossesLs": apparent_rate2 * produced2,
                     "billedLs": billed2},
        "effects": {
            "waterSavedLs": produced * (1 + s.growth_pct / 100) - produced2 if s.reduce != "aparentes" else 0.0,
            "billedGainLs": billed2 - (c2 - apparent * (1 + s.growth_pct / 100)),
            "note": "Reduzir perdas reais diminui a água que precisa ser produzida. Reduzir perdas aparentes (submedição, ligações "
                    "irregulares, erros cadastrais) aumenta o volume faturado, mas não a água disponível.",
        },
    }
    for k in ("current", "scenario"):
        p = out[k]["productionLs"]
        if s.capacity_ls:
            out[k]["capacityUsePct"] = 100 * p / s.capacity_ls
        if s.reference_ls:
            out[k]["referenceUsePct"] = 100 * p / s.reference_ls
        if s.captured_ls is not None:
            out[k]["capturedMinusProductionLs"] = s.captured_ls - p
    if s.tariff_m3:
        out["effects"]["billedGainMonth"] = out["effects"]["billedGainLs"] * 86.4 * 30 * s.tariff_m3
    out["conclusions"] = conclusions(s, out)
    out["hypotheses"] = [
        f"Consumo autorizado atual {ls(s.demand_ls)} L/s, crescimento {s.growth_pct:.0f}%.",
        f"Índice de perdas {s.loss_index_pct:.0f}% do volume produzido, {100 * fr:.0f}% físicas (reais) e {100 * (1 - fr):.0f}% aparentes.",
        f"Redução de {s.loss_reduction_pct:.0f}% aplicada às perdas {'reais e aparentes' if s.reduce == 'ambas' else s.reduce}.",
        f"Disponibilidade de referência: {ls(s.reference_ls)} L/s ({s.reference_basis or 'valor informado pelo usuário'})." if s.reference_ls else
        "Disponibilidade de referência não informada: não há comparação com o manancial.",
        *(["A disponibilidade de referência é a do manancial inteiro, que também atende outros usuários e outras áreas; o cenário "
           "compara só a demanda informada (zona ou setor), não todo o sistema abastecido pela captação."] if s.reference_ls else []),
        "Médias anuais; não considera sazonalidade, reservação nem vazão remanescente exigida a jusante.",
    ]
    return out


def conclusions(s: Scenario, out: dict) -> list[str]:
    c, sc = out["current"], out["scenario"]
    msg = []
    if s.capacity_ls:
        use = sc["capacityUsePct"]
        msg.append(f"Se as hipóteses se confirmarem, a produção necessária ({ls(sc['productionLs'])} L/s) usaria {pct(use)}% da capacidade informada"
                   + (" — acima da capacidade." if use > 100 else "."))
    if s.reference_ls:
        ru = sc["referenceUsePct"]
        msg.append(f"A produção do cenário corresponderia a {pct(ru)}% da disponibilidade de referência informada"
                   + (", o que exigiria avaliar novas fontes ou outorga." if ru > 100 else "; a margem depende da validade dessa referência."))
    else:
        msg.append("Sem disponibilidade de referência validada não é possível dizer se o manancial suporta o cenário.")
    if s.loss_reduction_pct and s.reduce != "aparentes":
        saved = out["effects"]["waterSavedLs"]
        msg.append(f"A redução das perdas reais evitaria produzir cerca de {ls(saved)} L/s em relação ao mesmo crescimento sem redução.")
    if s.loss_reduction_pct and s.reduce != "reais":
        msg.append(f"A redução das perdas aparentes aumentaria o volume faturado em cerca de {ls(out['effects']['billedGainLs'])} L/s, sem mudar a água produzida.")
    return msg


@router.post("/scenario")
def scenario(body: Scenario):
    return {"params": body.model_dump(by_alias=True), **run_scenario(body), "label": "CENÁRIO DEMONSTRATIVO — parâmetros informados"}


@router.post("/scenarios", status_code=201)
def save_scenario(name: str, body: Scenario, db: Db):
    import json
    import uuid

    res = run_scenario(body)
    id = str(uuid.uuid4())
    db.execute(text("INSERT INTO scenarios (id, name, params, result, created_at) VALUES (:id, :n, CAST(:p AS jsonb), CAST(:r AS jsonb), :t)"),
               {"id": id, "n": name[:200], "p": json.dumps(body.model_dump(by_alias=True)), "r": json.dumps(res), "t": now()})
    db.commit()
    return {"id": id, "name": name, **res}


@router.get("/scenarios")
def list_scenarios(db: Db):
    return [{"id": r.id, "name": r.name, "params": r.params, "result": r.result, "createdAt": r.created_at.isoformat()}
            for r in db.execute(text("SELECT * FROM scenarios ORDER BY created_at DESC LIMIT 50"))]


def zone_demand(db: Session, zone_id: str, table: str = "zones") -> dict:
    """Metered consumption of the properties inside a zone (or a supply sector, table ops_assets)."""
    r = db.execute(text(f"""SELECT count(*) n, sum(coalesce(economias,1)) eco, sum(consumo) con, max(comp_key) comp,
            count(*) FILTER (WHERE d.source = 'exemplo') syn
        FROM properties p JOIN datasets d ON d.id = p.dataset_id WHERE ST_Intersects(p.geom, (SELECT geom FROM {table} WHERE id = :z))"""),
        {"z": zone_id}).mappings().one()
    con = r["con"]
    return {"properties": r["n"], "economies": r["eco"], "consumptionM3Month": con, "competencia": r["comp"],
            "consumptionLs": round(con * 1000 / (30 * 86400), 2) if con else None,
            "synthetic": bool(r["syn"]), "syntheticProperties": r["syn"], "scope": "setor" if table == "ops_assets" else "zona",
            "note": "Consumo micromedido do cadastro (última competência importada), convertido em L/s médios (mês de 30 dias)."
                    + (f" {r['syn']} dos {r['n']} imóveis são do exemplo sintético (demonstrativo)." if r["syn"] else "")}


@router.get("/supply")
def supply(db: Db, intake: str | None = None, zone: str | None = None, sector: str | None = None):
    """Everything known about the source and the served area, with what is missing."""
    if not intake and not zone and not sector:
        raise HTTPException(400, "Informe uma captação, uma zona ou um setor.")
    out: dict[str, Any] = {"generatedAt": now().isoformat(), "gaps": []}
    lon = lat = None
    if intake:
        a = assessment(intake, db, stations=8)
        out["intake"] = a["intake"]
        out["water"] = {"basins": a.get("location", {}).get("basins"), "upstream": a.get("location", {}).get("upstream"),
                        "stations": a.get("stations"), "drought": a.get("drought"), "diagnosis": a["diagnosis"],
                        "availability": a.get("availability")}
        lon, lat = a["intake"]["lon"], a["intake"]["lat"]
        out["operational"] = a.get("operational")
    if sector:
        s = db.execute(text("SELECT id, name, attrs, synthetic, ST_X(ST_Centroid(geom)) x, ST_Y(ST_Centroid(geom)) y FROM ops_assets WHERE id = :id AND kind = 'setor'"),
                       {"id": sector}).mappings().first()
        if not s:
            raise HTTPException(404, "Setor não encontrado.")
        out["sector"] = {"id": s["id"], "name": s["name"], "attrs": s["attrs"], "synthetic": s["synthetic"]}
        lon, lat = (lon, lat) if lon is not None else (s["x"], s["y"])
    if zone:
        out["demand"] = zone_demand(db, zone)
    elif sector:
        out["demand"] = zone_demand(db, sector, "ops_assets")
        if lon is None:
            c = db.execute(text("SELECT ST_X(ST_Centroid(geom)), ST_Y(ST_Centroid(geom)) FROM zones WHERE id = :z"), {"z": zone}).first()
            if c:
                lon, lat = c
    if lon is not None:
        out["groundwater"] = ground_near(db, lon, lat, 20)
        out["officialLayers"] = {k: identify(k, lon, lat) for k in ("ana-demanda", "sgb-hidrogeologia")}
    ops = db.execute(text("""SELECT count(*) FILTER (WHERE kind IN ('vazamento','rompimento')) leaks,
            count(*) FILTER (WHERE kind IN ('vazamento','rompimento') AND occurred_at >= now() - interval '365 days') leaks_year,
            bool_or(synthetic) syn FROM ops_events"""), {}).mappings().one()
    out["losses"] = {"leakEvents": ops["leaks"], "leakEventsLastYear": ops["leaks_year"], "synthetic": bool(ops["syn"]),
                     "lossIndexPct": (out.get("sector") or {}).get("attrs", {}).get("perdas_ipd_pct"),
                     "realLossFraction": (out.get("sector") or {}).get("attrs", {}).get("perdas_reais_fracao")}
    if not out.get("water"):
        out["gaps"].append("Nenhuma captação selecionada: a fonte de água não é avaliada.")
    if not out.get("demand"):
        out["gaps"].append("Nenhuma zona selecionada: a demanda vem só de parâmetros informados.")
    if out["losses"]["lossIndexPct"] is None:
        out["gaps"].append("Índice de perdas do setor não cadastrado: informe-o no cenário.")
    bal = (out.get("water") or {}).get("availability") or {}
    ref = ref_basis = None
    if bal.get("available") and bal.get("matched") and bal.get("q95M3s"):
        ref = bal["q95M3s"] * 1000
        ref_basis = (f"Q95 do Balanço Hídrico Quantitativo da ANA (cenário atual), microbacia de {bal['river']} — escala 1:1.000.000, "
                     "não substitui estudo local nem outorga")
        out["gaps"].append("Disponibilidade de referência: Q95 nacional da ANA em escala 1:1.000.000; para decisão, use estudo local "
                           "ou a vazão outorgável do órgão gestor. Demandas a montante já outorgadas estão só no total acumulado da ANA.")
    elif bal.get("available"):
        out["gaps"].append(f"Disponibilidade de referência: {bal['validation']}. Informe um valor de estudo identificado.")
    elif intake:
        out["gaps"].append(f"Disponibilidade de referência: {bal.get('note', 'balanço da ANA não consultado')}. Informe um valor de estudo identificado.")
    # suggested scenario inputs, each with its origin
    att = (out.get("sector") or {}).get("attrs", {})
    op = out.get("operational") or {}
    out["suggested"] = {
        "demandLs": (out.get("demand") or {}).get("consumptionLs"),
        "lossIndexPct": att.get("perdas_ipd_pct"), "realLossFraction": att.get("perdas_reais_fracao"),
        "capturedLs": op.get("flowCapturedM3s") * 1000 if op.get("flowCapturedM3s") is not None else None,
        "capacityLs": None, "referenceLs": ref, "referenceBasis": ref_basis,
        "origin": "Demanda: cadastro comercial da zona ou do setor. Perdas e vazão captada: cadastro do setor e da captação (demonstrativos quando "
                  "marcados). Disponibilidade: Q95 da ANA quando o trecho confere; capacidade: informe.",
    }
    return out


class PriorityRules(BaseModel):
    drought: float = 0.3
    data_gap: float = Field(0.2, alias="dataGap")
    leaks: float = 0.3
    demand: float = 0.2
    model_config = {"populate_by_name": True}


@router.post("/priorities")
def priorities(db: Db, rules: PriorityRules | None = None):
    """Areas to follow up (user zones and supply sectors), from transparent, configurable indicators (0-1 each)."""
    w = (rules or PriorityRules()).model_dump()
    areas = db.execute(text("""SELECT 'zona' t, id, name, ST_AsGeoJSON(geom, 5) g FROM zones
        UNION ALL SELECT 'setor', id, name, ST_AsGeoJSON(geom, 5) FROM ops_assets WHERE kind = 'setor'""")).mappings().all()
    latest = db.execute(text("SELECT id, year, month FROM water_drought_maps WHERE imported_at IS NOT NULL ORDER BY year DESC, month DESC LIMIT 1")).first()
    rows = []
    for a in areas:
        geom = f"(SELECT geom FROM {'zones' if a['t'] == 'zona' else 'ops_assets'} WHERE id = :id)"
        p = {"id": a["id"]}
        severe = None
        if latest:
            severe = db.execute(text(f"""SELECT coalesce(sum(ST_Area(ST_Intersection(d.geom, {geom})::geography)) / nullif(ST_Area({geom}::geography), 0), 0)
                FROM water_drought_areas d WHERE d.map_id = :m AND d.category IN ('S1','S2','S3','S4') AND ST_Intersects(d.geom, {geom})"""),
                                {**p, "m": latest.id}).scalar()
        series = db.execute(text(f"""SELECT count(DISTINCT s.code) FROM water_stations s JOIN water_series ws ON ws.station_code = s.code
            WHERE ST_DWithin(s.geom::geography, ST_Centroid({geom})::geography, 50000)"""), p).scalar()
        leaks = db.execute(text(f"SELECT count(*) FROM ops_events e WHERE e.kind IN ('vazamento','rompimento') AND ST_Intersects(e.geom, {geom})"), p).scalar()
        dem = db.execute(text(f"SELECT coalesce(sum(consumo), 0) FROM properties p WHERE ST_Intersects(p.geom, {geom})"), p).scalar()
        rows.append({"type": a["t"], "id": a["id"], "name": a["name"], "geometry": a["g"], "droughtS1plus": severe, "stationsWithSeries50km": series,
                     "leakEvents": leaks, "consumptionM3": dem})
    mx_leaks = max([r["leakEvents"] for r in rows] or [1]) or 1
    mx_dem = max([r["consumptionM3"] for r in rows] or [1]) or 1
    for r in rows:
        ind = {"drought": r["droughtS1plus"] or 0.0, "dataGap": 1.0 if not r["stationsWithSeries50km"] else 0.0,
               "leaks": r["leakEvents"] / mx_leaks, "demand": float(r["consumptionM3"]) / float(mx_dem)}
        r["indicators"] = ind
        r["score"] = round(100 * (w["drought"] * ind["drought"] + w["data_gap"] * ind["dataGap"] + w["leaks"] * ind["leaks"]
                                  + w["demand"] * ind["demand"]) / (sum(w.values()) or 1))
    rows.sort(key=lambda r: -r["score"])
    return {"areas": rows, "weights": w, "droughtMap": dict(latest._mapping) if latest else None,
            "method": "Indicadores 0-1: área em seca S1+ (mapa mais recente), ausência de estação com série a 50 km, ocorrências de "
                      "vazamento relativas ao máximo, consumo relativo ao máximo. Escore = média ponderada (pesos configuráveis).",
            "warning": "Ordenação para acompanhamento, não um índice de risco validado cientificamente."}


@router.get("/basin-summary/{code}")
def basin_summary(code: str, db: Db):
    return drought_for_basin(db, code)
