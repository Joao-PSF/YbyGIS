"""Saved simulation scenarios of a supply system. Each scenario is one map layer: it stores its parameters and its
results by reference to the registered assets, links and sectors (ids), never a copy of them or of the consumers.

Lifecycle: create (status "aguardando", no result) -> run (status "calculado") -> edit parameters (status
"desatualizado", the old result kept and flagged until it runs again) -> run again (same id, same layer). Renaming
never touches the result. Duplicating is an explicit action that creates a new id. Writes carry `baseRev`: a stale
client gets 409 instead of overwriting a newer change.
"""

import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .hydraulics import DEMO_ID, MODEL_OF, load_wn, node_state, node_state_at, run_for_scenario, state_from_indicators
from .system import STUDY_NOTE, SimIn, explain, load_system, sector_consumers, sector_state, simulate

router = APIRouter(prefix="/api/scenarios", tags=["Cenários de simulação"])
Db = Annotated[Session, Depends(get_db)]
EVENTS = {"normal": "Operação normal", "estiagem": "Estiagem", "falha": "Falha de ativo", "estiagem_falha": "Estiagem e falha",
          "demanda": "Mudança de demanda", "mitigacao": "Mitigação", "projecao": "Projeção de demanda futura", "inundacao": "Inundação (exposição de ativos)"}
COLS = "id, system, name, event, reference_id, params, status, result, data_version, rev, created_at, updated_at, run_at"


def now():
    return datetime.now(timezone.utc)


def data_version(assets: list[dict], links: list[dict]) -> str:
    """Fingerprint of the registered values a result depends on: editing an asset makes old results 'desatualizado'."""
    payload = json.dumps([[a["id"], a["kind"], a["attrs"]] for a in assets] + [[l["id"], l["source_id"], l["target_id"], l["capacity_ls"]] for l in links],
                         sort_keys=True, default=str)
    return hashlib.sha1(payload.encode()).hexdigest()[:16]


def model_revs(db: Session) -> dict[str, int]:
    return {i: v for i, v in db.execute(text("SELECT id, rev FROM hyd_models"))}


# version of the hydraulic CALCULATION (not of the data): a result computed with an older method is out of date too.
# c2 (30/11/2026): 1-min computed step for every duration, iterative coupling with the lake, exact hours in the sector figures.
CALC_VERSION = "c2"


def expected_version(r, ver: str | None, revs: dict[str, int]) -> str | None:
    """Hydraulic results also depend on the EPANET model they ran on and on the calculation method."""
    if ver and (r["params"] or {}).get("method") == "hidraulica":
        return f"{ver}/m{revs.get(r['params'].get('model_id') or MODEL_OF.get(r['system'], DEMO_ID))}/{CALC_VERSION}"
    return ver


def out(r, current_version: str | None = None, full: bool = True) -> dict:
    d = {k: r[k] for k in ("id", "system", "name", "event", "reference_id", "params", "status", "data_version", "rev")}
    d.update({"method": (r["params"] or {}).get("method", "operacional"), "eventLabel": EVENTS.get(r["event"], r["event"]), "createdAt": r["created_at"].isoformat(), "updatedAt": r["updated_at"].isoformat(),
              "runAt": r["run_at"].isoformat() if r["run_at"] else None})
    if current_version and r["status"] == "calculado" and r["data_version"] != current_version:
        d["status"] = "desatualizado"
        old, new = str(r["data_version"] or "").split("/"), current_version.split("/")
        d["staleReason"] = ("o método de cálculo mudou depois da execução (passo de 1 min, acoplamento iterativo com o açude)" if len(new) > 2 and old[2:3] != new[2:3]
                            else "o modelo hidráulico mudou depois do cálculo" if len(new) > 1 and old[1:2] != new[1:2] else "o cadastro dos ativos mudou depois do cálculo")
    res = r["result"]
    if res:
        d["totals"] = res["totals"]
        if full:
            d["result"] = res
    return d


def get_row(db: Session, id: str):
    r = db.execute(text(f"SELECT {COLS} FROM sim_scenarios WHERE id = :id"), {"id": id}).mappings().first()
    if not r:
        raise HTTPException(404, "Cenário não encontrado.")
    return r


def current_version(db: Session, system: str) -> str | None:
    assets, links = load_system(db, system)
    return data_version(assets, links) if assets else None


class ScenarioIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    event: str = Field("estiagem", pattern="^(" + "|".join(EVENTS) + ")$")
    reference_id: str | None = None
    params: SimIn = Field(default_factory=SimIn)


class ScenarioPatch(BaseModel):
    base_rev: int
    name: str | None = Field(default=None, min_length=1, max_length=120)
    event: str | None = Field(default=None, pattern="^(" + "|".join(EVENTS) + ")$")
    reference_id: str | None = None
    params: SimIn | None = None


@router.get("")
def list_scenarios(db: Db, system: str = "italuis"):
    ver, revs = current_version(db, system), model_revs(db)
    rows = db.execute(text(f"SELECT {COLS} FROM sim_scenarios WHERE system = :s ORDER BY created_at"), {"s": system}).mappings().all()
    return {"system": system, "events": EVENTS, "scenarios": [out(r, expected_version(r, ver, revs), full=False) for r in rows]}


@router.post("", status_code=201)
def create_scenario(body: ScenarioIn, db: Db, system: str = "italuis"):
    assets, _ = load_system(db, system)
    if not assets:
        raise HTTPException(404, "Sistema não cadastrado: abra o estudo antes de criar cenários.")
    validate_params(body.params, assets, db)
    if body.reference_id:
        get_row(db, body.reference_id)
    sid = str(uuid.uuid4())
    t = now()
    db.execute(text("""INSERT INTO sim_scenarios (id, system, name, event, reference_id, params, status, rev, created_at, updated_at)
        VALUES (:id, :s, :n, :e, :ref, CAST(:p AS jsonb), 'aguardando', 1, :t, :t)"""),
               {"id": sid, "s": system, "n": body.name.strip(), "e": body.event, "ref": body.reference_id, "p": body.params.model_dump_json(), "t": t})
    db.commit()
    return out(get_row(db, sid))


def validate_params(p: SimIn, assets: list[dict], db: Session):
    ids = {a["id"] for a in assets}
    unknown = [k for k in p.assets if k not in ids]
    if unknown:
        raise HTTPException(422, f"Ativos fora do sistema: {', '.join(unknown)}")
    if p.reservoir is not None:  # the lake block is free JSON in SimIn: validate it when saving, not only when running
        from pydantic import ValidationError
        from .reservoir import ReservoirIn
        try:
            ReservoirIn(**p.reservoir)
        except ValidationError as e:
            lbl = {"treatment_loss_pct": "Perda entre captação e produção", "initial_pct": "Armazenamento inicial", "ref_min_pct": "Referência operacional",
                   "restricted_fraction": "Captação abaixo da referência", "horizon_days": "Horizonte do balanço"}
            msgs = []
            for x in e.errors():
                k = str(x["loc"][0]) if x["loc"] else ""
                lim = x.get("ctx", {}).get("le", x.get("ctx", {}).get("ge"))
                msgs.append(f"{lbl.get(k, k)}: valor fora do intervalo aceito" + (f" (limite {lim})" if lim is not None else ""))
            raise HTTPException(422, "Condições do açude inválidas: " + "; ".join(msgs) + ".")
    if p.method == "hidraulica":
        sysm = next(((a["attrs"] or {}).get("system") for a in assets), "italuis")
        row = db.execute(text("SELECT inp FROM hyd_models WHERE id = :id"), {"id": p.model_id or MODEL_OF.get(sysm, DEMO_ID)}).first()
        if not row:
            raise HTTPException(422, "Modelo hidráulico não encontrado.")
        wn_ = load_wn(row[0])
        names = set(wn_.link_name_list)
        bad = [k for k in [*p.links, *p.pumps] if k not in names] + [e.target for e in p.events if e.target not in names and e.target not in ids]
        bad += [k for k in p.tank_init if k not in wn_.tank_name_list] + [r.asset for r in p.source_ramps if r.asset not in ids]
        if bad:
            raise HTTPException(422, f"Elementos fora do modelo hidráulico: {', '.join(bad)}")


@router.get("/compare")
def compare(a: str, b: str, db: Db):
    """Side by side and differences (b − a). Both must be computed; each scenario keeps its own values."""
    ra, rb = get_row(db, a), get_row(db, b)
    if not ra["result"] or not rb["result"]:
        raise HTTPException(422, "Execute os dois cenários antes de comparar.")
    A, B = ra["result"], rb["result"]
    sectors = []
    for sid, sa in A["assets"].items():
        if sa["kind"] != "setor" or sid not in B["assets"]:
            continue
        sb = B["assets"][sid]
        d = sb["servedPct"] - sa["servedPct"]
        sectors.append({"id": sid, "name": sa["name"], "servedA": sa["servedPct"], "servedB": sb["servedPct"], "deltaPts": d,
                        "deficitA": sa["deficitLs"], "deficitB": sb["deficitLs"], "stateA": sector_state(sa), "stateB": sector_state(sb),
                        "consumers": A["consumers"].get(sid, {}).get("total", 0),
                        "change": "melhorou" if d > 0.5 else "piorou" if d < -0.5 else "igual"})
    assets = []
    for aid, x in A["assets"].items():
        y = B["assets"].get(aid)
        if not y or x["kind"] == "setor":
            continue
        assets.append({"id": aid, "name": x["name"], "kind": x["kind"], "onA": x["on"], "onB": y["on"], "usedA": x.get("usedLs"), "usedB": y.get("usedLs"),
                       "utilA": x.get("utilizationPct"), "utilB": y.get("utilizationPct")})
    affected = lambda R: sum(s["consumers"] for s in R["explanation"]["affectedSectors"])  # noqa: E731
    ta, tb = A["totals"], B["totals"]
    return {"a": {"id": a, "name": ra["name"], "totals": ta, "affectedConsumers": affected(A)},
            "b": {"id": b, "name": rb["name"], "totals": tb, "affectedConsumers": affected(B)},
            "delta": {"sourcesAvailableLs": tb["sourcesAvailableLs"] - ta["sourcesAvailableLs"], "requiredLs": tb["requiredLs"] - ta["requiredLs"],
                      "suppliedLs": tb["suppliedLs"] - ta["suppliedLs"], "deficitLs": tb["deficitLs"] - ta["deficitLs"],
                      "servedPts": tb["servedPct"] - ta["servedPct"], "affectedConsumers": affected(B) - affected(A)},
            "sectors": sectors, "assets": assets, "warnings": compare_warnings(A, B) + param_differences(ra["params"] or {}, rb["params"] or {}),
            "indicators": compare_indicators(A, B), "environment": compare_environment(A, B)}


PARAM_LABEL = {"real_loss_reduction_pct": "redução de perdas", "duration_h": "período", "demand_change_pct": "demanda", "projection": "projeção de demanda",
               "pumps": "bombas", "assets": "ativos", "links": "tubulações", "events": "eventos", "hydro": "condição hidrológica", "pattern": "padrão horário",
               "tank_init": "níveis iniciais dos tanques", "condition": "condição de demanda", "demand_basis": "base de demanda", "flood": "inundação"}
RES_LABEL = {"initial_pct": "volume inicial", "start_date": "data do volume inicial", "inflow_hm3_day": "afluência", "evaporation": "evaporação", "evap_mm_day": "evaporação informada",
             "others": "modo de outros usos", "other_withdrawals_hm3_day": "outros usos", "release_hm3_day": "liberações", "release_reference_hm3_day": "referência de liberação",
             "treatment_loss_pct": "perda no tratamento", "ref_min_pct": "referência operacional", "restricted_fraction": "captação restrita", "horizon_days": "horizonte do balanço"}


def param_differences(pa: dict, pb: dict) -> list[str]:
    """What the two scenarios change besides the name: the intended intervention and anything else (a comparison is only
    attributable to the intervention when it is the only difference). Conditions of the lake that differ are said apart."""
    skip = {"label", "method", "model_id", "reservoir"}
    keys = sorted(k for k in set(pa) | set(pb) if k not in skip and (pa.get(k) or None) != (pb.get(k) or None))
    ra, rb = pa.get("reservoir"), pb.get("reservoir")
    out = []
    if keys:
        out.append("Parâmetros diferentes entre os cenários: " + ", ".join(PARAM_LABEL.get(k, k) for k in keys) + ".")
    if (ra is None) != (rb is None):
        out.append("Só um dos cenários inclui o balanço do açude: a comparação ambiental não é válida.")
    elif ra is not None:
        from .reservoir import ReservoirIn
        da, db_ = ReservoirIn(**ra).model_dump(), ReservoirIn(**rb).model_dump()
        rk = [k for k in da if da[k] != db_[k]]
        if rk:
            out.append("CONDIÇÕES DO AÇUDE DIFERENTES (" + "; ".join(f"{RES_LABEL.get(k, k)}: {da[k] if da[k] is not None else 'padrão'} × {db_[k] if db_[k] is not None else 'padrão'}" for k in rk)
                       + "): a diferença entre os resultados não pode ser atribuída só à intervenção.")
    return out



def compare_warnings(A: dict, B: dict) -> list[str]:
    """Comparisons only make sense with the same definitions: say so when method or period differ."""
    w = []
    ma, mb = A.get("method", "operacional"), B.get("method", "operacional")
    if ma != mb:
        w.append("Métodos diferentes (operacional × EPANET): o atendimento operacional é um balanço de médias; o hidráulico é volume entregue/requerido com pressões. Compare com cautela.")
    da, db_ = (A.get("run") or {}).get("durationH"), (B.get("run") or {}).get("durationH")
    if ma == mb == "hidraulica" and da != db_:
        w.append(f"Períodos diferentes ({da:.0f} h × {db_:.0f} h): percentuais e volumes integram intervalos distintos; horas e volumes absolutos não são comparáveis diretamente.")
    pa, pb = (A.get("projection") or {}).get("params", {}).get("horizon_months"), (B.get("projection") or {}).get("params", {}).get("horizon_months")
    if pa != pb:
        w.append(f"Demandas diferentes: {'hoje' if not pa else f'projeção de {pa} meses'} × {'hoje' if not pb else f'projeção de {pb} meses'} (cenário condicional de crescimento).")
    return w


def compare_environment(A: dict, B: dict) -> dict | None:
    """Supply and water security side by side; loss-reduction benefit split into potential, effective and environmental.
    Rule: water is only counted as preserved in the source when the WITHDRAWAL (or the storage) actually changes."""
    ra, rb = A.get("reservoir"), B.get("reservoir")
    ia, ib = A.get("indicators"), B.get("indicators")
    if not ra or not rb or not ia or not ib:
        return None
    sa, sb = ra["indicators"]["storage"], rb["indicators"]["storage"]
    la, lb = ia["balance"]["leakM3"], ib["balance"]["leakM3"]
    da, db_ = ia["balance"]["deliveredM3"], ib["balance"]["deliveredM3"]
    wa, wb = sa["supplyHm3"] * 1e6, sb["supplyHm3"] * 1e6
    comparable = []
    if (A.get("run") or {}).get("durationH") != (B.get("run") or {}).get("durationH"):
        comparable.append("períodos diferentes")
    if abs(sa["initialHm3"] - sb["initialHm3"]) > 0.01:
        comparable.append("volumes iniciais diferentes no açude")
    if (ra.get("params") or {}).get("treatment_loss_pct") != (rb.get("params") or {}).get("treatment_loss_pct"):
        comparable.append("perdas no tratamento diferentes (a água bruta retirada não é comparável)")
    if (ra.get("params") or {}).get("ref_min_pct") != (rb.get("params") or {}).get("ref_min_pct") or (ra.get("params") or {}).get("restricted_fraction") != (rb.get("params") or {}).get("restricted_fraction"):
        comparable.append("regras de restrição da captação diferentes")
    if abs(ia["balance"]["requiredM3"] - ib["balance"]["requiredM3"]) > 0.01 * ia["balance"]["requiredM3"]:
        comparable.append("demandas de referência diferentes (normalize antes de comparar economias)")
    saved = wa - wb
    material = 0.01 * wa  # below 1% of the withdrawal the difference is within the operating noise of pumps and controls
    if saved > material and db_ >= da * 0.999:
        verdict = "economia efetiva de captação com atendimento igual ou melhor"
    elif saved > material:
        verdict = "retirada menor, MAS com menos água entregue: parte da 'economia' é desabastecimento, não eficiência"
    elif la - lb > material * 0.1:
        verdict = "melhoria de eficiência (menos perdas) sem redução da retirada do manancial: não há água preservada no açude"
    else:
        verdict = "sem economia de captação"
    return {"withdrawalA_m3": round(wa), "withdrawalB_m3": round(wb), "leakA_m3": round(la), "leakB_m3": round(lb), "deliveredA_m3": round(da), "deliveredB_m3": round(db_),
            "potentialSavingM3": round(max(la - lb, 0)), "effectiveSavingM3": round(saved), "storageFinalA_hm3": sa["finalHm3"], "storageFinalB_hm3": sb["finalHm3"],
            "storageBenefitHm3": round(sb["finalHm3"] - sa["finalHm3"], 6), "marginA_hm3": sa["remainingAboveRefHm3"], "marginB_hm3": sb["remainingAboveRefHm3"],
            "withdrawnPerDeliveredA": round(wa / da, 3) if da else None, "withdrawnPerDeliveredB": round(wb / db_, 3) if db_ else None,
            "unmetAvoidedM3": round(ia["balance"]["unmetM3"] - ib["balance"]["unmetM3"]), "verdict": verdict, "notComparable": comparable,
            "definitions": {"potential": "redução das perdas físicas simulada (poderia permitir produzir menos)",
                            "effective": "redução da retirada de água bruta do manancial calculada pelo EPANET",
                            "environmental": "diferença de armazenamento do açude no fim do período, no balanço com as hipóteses do cenário (não é benefício ecológico medido)"}}


def compare_indicators(A: dict, B: dict) -> dict | None:
    ia, ib = A.get("indicators"), B.get("indicators")
    if not ia or not ib:
        return None
    pick = lambda i: {"servedVolPct": i["balance"]["servedVolPct"], "unmetM3": i["balance"]["unmetM3"], "requiredM3": i["balance"]["requiredM3"],  # noqa: E731
                      "firstDeficitH": i["first"]["deficitH"], "nodeInsufficientMeanH": i["duration"]["nodeInsufficientMeanH"],
                      "longestContinuousH": i["duration"]["longestContinuousH"], "minPressure": i["critical"]["minPressure"], "maxUnmetLs": i["critical"]["maxUnmetLs"]}
    return {"a": pick(ia), "b": pick(ib)}


@router.get("/{id}")
def get_scenario(id: str, db: Db):
    r = get_row(db, id)
    return out(r, expected_version(r, current_version(db, r["system"]), model_revs(db)))


@router.patch("/{id}")
def patch_scenario(id: str, body: ScenarioPatch, db: Db):
    r = get_row(db, id)
    if body.base_rev != r["rev"]:
        raise HTTPException(409, {"reason": "changed", "message": "O cenário foi alterado em outra janela.", "scenario": out(r)})
    sets, p = ["rev = rev + 1", "updated_at = :t"], {"id": id, "t": now()}
    if body.name is not None:
        sets.append("name = :n")
        p["n"] = body.name.strip()
    if body.event is not None:
        sets.append("event = :e")
        p["e"] = body.event
    if "reference_id" in body.model_fields_set:
        if body.reference_id == id:
            raise HTTPException(422, "Um cenário não pode ser referência de si mesmo.")
        sets.append("reference_id = :ref")
        p["ref"] = body.reference_id
    if body.params is not None:
        assets, _ = load_system(db, r["system"])
        validate_params(body.params, assets, db)
        sets.append("params = CAST(:pp AS jsonb)")
        p["pp"] = body.params.model_dump_json()
        if body.params.model_dump() != r["params"]:  # new parameters: the stored result no longer matches them
            sets.append("status = CASE WHEN result IS NULL THEN 'aguardando' ELSE 'desatualizado' END")
    db.execute(text(f"UPDATE sim_scenarios SET {', '.join(sets)} WHERE id = :id"), p)
    db.commit()
    return get_scenario(id, db)


@router.post("/{id}/run")
def run_scenario(id: str, db: Db):
    r = get_row(db, id)
    assets, links = load_system(db, r["system"])
    params = SimIn(**{**r["params"], "label": r["name"]})
    validate_params(params, assets, db)
    ver = data_version(assets, links)
    if params.method == "hidraulica":
        res = run_for_scenario(db, r["system"], params.model_dump())
        res.update({"params": params.model_dump(), "note": STUDY_NOTE})
        ver = expected_version(r, ver, model_revs(db))
    else:
        res = simulate(assets, links, params)
        cons = sector_consumers(db, [a["id"] for a in assets if a["kind"] == "setor"])
        res.update({"method": "operacional", "explanation": explain(res, cons), "consumers": cons, "note": STUDY_NOTE})
        for st in res["assets"].values():
            if st["kind"] == "setor":
                st["state"] = sector_state(st)
    db.execute(text("""UPDATE sim_scenarios SET result = CAST(:res AS jsonb), status = 'calculado', data_version = :v, run_at = :t, updated_at = :t,
        rev = rev + 1 WHERE id = :id"""), {"id": id, "res": json.dumps(res, default=str), "v": ver, "t": now()})
    db.commit()
    return get_scenario(id, db)


class DuplicateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


@router.post("/{id}/duplicate", status_code=201)
def duplicate(id: str, body: DuplicateIn, db: Db):
    r = get_row(db, id)
    sid = str(uuid.uuid4())
    t = now()
    db.execute(text("""INSERT INTO sim_scenarios (id, system, name, event, reference_id, params, status, rev, created_at, updated_at)
        VALUES (:id, :s, :n, :e, :ref, CAST(:p AS jsonb), 'aguardando', 1, :t, :t)"""),
               {"id": sid, "s": r["system"], "n": body.name.strip(), "e": r["event"], "ref": id, "p": json.dumps(r["params"]), "t": t})
    db.commit()
    return out(get_row(db, sid))


@router.delete("/{id}", status_code=204)
def delete_scenario(id: str, db: Db):
    get_row(db, id)
    db.execute(text("DELETE FROM sim_scenarios WHERE id = :id"), {"id": id})
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- consumers affected, as vector tiles

TILE_SQL = """
WITH b AS (SELECT ST_TileEnvelope(:z, :x, :y) m),
{source},
c AS ({group})
SELECT ST_AsMVT(c, 'c', 4096, 'g') FROM (SELECT ST_AsMVTGeom(c.g, b.m, 4096, 64, true) g, total, affected, interrupted, attention, critical, state FROM c, b) c
"""
GROUPED = """SELECT ST_Centroid(ST_Collect(g)) g, count(*) total,
  count(*) FILTER (WHERE state <> 'atendido') affected, count(*) FILTER (WHERE state = 'sem_oferta') interrupted,
  count(*) FILTER (WHERE state = 'atencao') attention, count(*) FILTER (WHERE state = 'deficit') critical,
  CASE WHEN bool_or(state = 'sem_oferta') THEN 'sem_oferta' WHEN bool_or(state = 'deficit') THEN 'deficit'
       WHEN bool_or(state = 'atencao') THEN 'atencao' ELSE 'atendido' END state
  FROM p GROUP BY ST_SnapToGrid(g, :cell)"""
POINTS = """SELECT g, 1 total, (state <> 'atendido')::int affected, (state = 'sem_oferta')::int interrupted, (state = 'atencao')::int attention,
  (state = 'deficit')::int critical, state FROM p"""


SECTOR_SOURCE = """st(id, state) AS (SELECT * FROM jsonb_to_recordset(CAST(:states AS jsonb)) AS x(id text, state text)),
p AS (
  SELECT ST_Transform(p.geom, 3857) g, st.state
  FROM properties p JOIN ops_assets a ON a.id = ANY(:ids) AND ST_Intersects(a.geom, p.geom) JOIN st ON st.id = a.id, b
  WHERE p.geom && ST_Transform(b.m, 4326) AND p.dataset_id <> ALL(:sup)
)"""
# hydraulic: each consumer takes the state of the nearest demand node of its OWN sector (never a node of another sector)
NODE_SOURCE = """n AS (SELECT id, sector, state, ST_SetSRID(ST_MakePoint(x, y), 4326) g
  FROM jsonb_to_recordset(CAST(:nodes AS jsonb)) AS x(id text, sector text, state text, x float8, y float8)),
p AS (
  SELECT ST_Transform(p.geom, 3857) g, nn.state
  FROM properties p JOIN ops_assets a ON a.id = ANY(:ids) AND ST_Intersects(a.geom, p.geom), b,
  LATERAL (SELECT n.state FROM n WHERE n.sector = a.id ORDER BY (n.id = p.extra->>'no_hidraulico') DESC, n.g <-> p.geom LIMIT 1) nn
  WHERE p.geom && ST_Transform(b.m, 4326) AND p.dataset_id <> ALL(:sup)
)"""


def hyd_nodes(res: dict, t: int | None) -> list[dict]:
    """Demand nodes with their sector, position and state (worst over the period, or at hour index t)."""
    out, xy = [], res.get("nodeXY") or {}
    for sid, a in res["assets"].items():
        if a["kind"] == "setor":
            for n in a["nodes"]:
                if n in xy:
                    ind = (res.get("indicators") or {}).get("nodes", {}).get(n)
                    st = (state_from_indicators(ind) if ind else node_state(res["nodes"][n])) if t is None else node_state_at(res["nodes"][n], t)
                    out.append({"id": n, "sector": sid, "state": st, "x": xy[n][0], "y": xy[n][1]})
    return out


@router.get("/{id}/consumers/tiles/{z}/{x}/{y}.pbf")
def consumer_tiles(id: str, z: int, x: int, y: int, db: Db, t: int | None = None):
    """Consumers inside the study sectors with the state of their sector in this scenario ("potencialmente afetada"
    means the sector receives less than it needs, not that each consumer gets that share). Grouped below zoom 15."""
    r = get_row(db, id)
    res = r["result"]
    if not res:
        return Response(b"", media_type="application/x-protobuf")
    states = [{"id": i, "state": sector_state(s)} for i, s in res["assets"].items() if s["kind"] == "setor"]
    cell = 40075016.686 / (2 ** z) / 5  # ~5 groups across a tile: readable clusters, not a carpet of icons
    hyd = res.get("method") == "hidraulica"
    sql = TILE_SQL.format(source=NODE_SOURCE if hyd else SECTOR_SOURCE, group=GROUPED if z < 15 else POINTS)
    from .system import superseded
    args = {"z": z, "x": x, "y": y, "states": json.dumps(states), "ids": [s["id"] for s in states], "cell": cell, "sup": superseded(db)}
    if hyd:
        args["nodes"] = json.dumps(hyd_nodes(res, t))
    tile = db.execute(text(sql), args).scalar()
    return Response(bytes(tile or b""), media_type="application/x-protobuf", headers={"Cache-Control": "no-store"})


@router.get("/{id}/consumer")
def consumer_condition(id: str, lon: float, lat: float, db: Db):
    """Estimated condition of one consumer point: its sector (polygon) and, in a hydraulic scenario, the nearest demand
    node of that same sector with its pressure and delivery over the period. An estimate for the point, not a measurement."""
    r = get_row(db, id)
    res = r["result"]
    if not res:
        raise HTTPException(422, "Execute o cenário antes.")
    sec = db.execute(text("SELECT id, name FROM ops_assets WHERE id = ANY(:ids) AND ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:x, :y), 4326)) LIMIT 1"),
                     {"ids": [i for i, a in res["assets"].items() if a["kind"] == "setor"], "x": lon, "y": lat}).first()
    if not sec:
        return {"scenario": r["name"], "sector": None, "note": "Fora dos setores do estudo: sem associação hidráulica."}
    a = res["assets"][sec[0]]
    d = {"scenario": r["name"], "method": res.get("method", "operacional"),
         "sector": {"id": sec[0], "name": sec[1], "state": a.get("state") or sector_state(a), "servedPct": a["servedPct"]}}
    if res.get("method") != "hidraulica":
        d["note"] = "Potencialmente afetada — condição estimada para o setor (simulação operacional, sem pressões)."
        return d
    xy = res.get("nodeXY") or {}
    reg = db.execute(text("""SELECT matricula, extra->>'no_hidraulico', extra->>'associacao', extra->>'demanda_ls' FROM properties
        WHERE ST_DWithin(geom::geography, ST_SetSRID(ST_MakePoint(:x, :y), 4326)::geography, 3) ORDER BY geom <-> ST_SetSRID(ST_MakePoint(:x, :y), 4326) LIMIT 1"""),
                     {"x": lon, "y": lat}).first()
    best = reg[1] if reg and reg[1] in a["nodes"] else None  # the node registered for this matrícula (same sector only)
    if not best:
        best = min((n for n in a["nodes"] if n in xy), key=lambda n: (xy[n][0] - lon) ** 2 + (xy[n][1] - lat) ** 2, default=None)
    if best:
        n = res["nodes"][best]
        ind = (res.get("indicators") or {}).get("nodes", {}).get(best)
        d["node"] = {"id": best, "state": state_from_indicators(ind) if ind else node_state(n), "pressure": n["p"], "required": n["req"], "delivered": n["dem"], "hours": res["hours"],
                     "minPressure": min(n["p"]), "association": reg[2] if reg and reg[1] == best else "nó mais próximo no mesmo setor (linha reta)",
                     "assignedDemandLs": float(reg[3]) if reg and reg[3] and reg[1] == best else None,
                     **((res.get("indicators") or {}).get("nodes", {}).get(best) or {})}
        d["note"] = ("Condição estimada no nó de demanda mais próximo dentro do mesmo setor (rede DEMONSTRATIVA, EPANET 2.2). "
                     "Não afirma que o imóvel está sem água.")
    return d
