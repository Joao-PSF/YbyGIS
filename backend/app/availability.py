"""Water availability of a surface intake and its conversion into operating limits for EPANET.

Concepts kept apart (never one used as another):
  - river discharge (vazão do rio): water flowing at a section; here only MEASURED at a gauge (HidroWeb series, daily);
  - reference discharge (vazão de referência): a statistic (Q95, Q90) of a series or of a national base — not today's flow;
  - availability for withdrawal (disponibilidade para retirada): depends on local uses and legal/environmental limits;
    no official value is known for this demonstrative intake, so it is a DOCUMENTED HYPOTHESIS (rule below);
  - operating capacity (capacidade operacional): pumps, structures, treatment — the asset card (cadastro);
  - authorized withdrawal (retirada autorizada): the grant (outorga), when registered;
  - effective production: what EPANET delivers under all limits (result, not input).

Hydrological reference of the Italuís intake: the HidroWeb gauge 33680000 Cantanhede (Rio Itapecuru) lies UPSTREAM of the
intake on the same course (BHO 2017 topology) and drains ~94% of the intake's drainage area (49 914 of 52 849 km²). It
is not a measurement at the intake: the flow at the intake is ESTIMATED by area ratio, and the index used by the rule is
relative to the gauge's own reference (Q/Q95 of the gauge), so the area scaling never inflates it. Withdrawals and
inflows between the gauge and the intake, tides in the lower Itapecuru and the gauge record ending in 2023-05 are not
represented. The national Q95 (ANA, 1:1 000 000) is shown as context only, never as authorized availability.

Availability rule (HYPOTHESIS, editable; not a grant criterion):
  index I = Q_gauge / Q95_gauge;  f(I) = 1 when I >= i_full;  f_min when I <= i_min;  linear in between;
  availability = min(operating capacity, authorized withdrawal) × f(I), and never above max_share × estimated river flow.
Daily data give one limit per day (applied at 00:00 of each day of the run): no hourly variation is invented.
"""

import math
from datetime import date, timedelta
from typing import Annotated, Any, Literal

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .water.series import best_by_day

router = APIRouter(prefix="/api/hydro", tags=["Disponibilidade hídrica das captações"])
Db = Annotated[Session, Depends(get_db)]
AREA_RATIO_OK = (0.8, 1.25)  # gauge/intake drainage areas: transfer by area ratio only inside this range, same course


class RuleIn(BaseModel):
    i_full: float = Field(1.0, ge=0.1, le=10)  # Q/Q95 from which the intake works at full limit
    i_min: float = Field(0.6, ge=0.0, le=10)  # Q/Q95 at and below which it is held at f_min
    f_min: float = Field(0.5, ge=0.0, le=1.0)
    max_share: float = Field(0.2, ge=0.01, le=1.0)  # withdrawal never above this share of the estimated river flow


class HydroIn(BaseModel):
    asset: str = "demo-captacao-0"
    mode: Literal["historico", "cenario", "projecao"] = "historico"
    station: int | None = None  # gauge; the related one when empty
    start: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")  # historico: first day
    days: int = Field(1, ge=1, le=31)
    # cenario: index path (multiples of the gauge Q95), explicit and editable
    start_index: float = Field(1.3, ge=0, le=10)
    min_index: float = Field(0.5, ge=0, le=10)
    decline_days: int = Field(3, ge=0, le=31)
    low_days: int = Field(2, ge=0, le=31)
    recovery_days: int = Field(2, ge=0, le=31)
    end_index: float = Field(1.0, ge=0, le=10)
    rule: RuleIn = Field(default_factory=RuleIn)


def daily(db: Session, code: int) -> dict[date, float | None]:
    rows = db.execute(text("SELECT obs_date, consistency, value FROM water_series WHERE station_code = :s AND variable = 'vazao'"), {"s": code}).all()
    return best_by_day(rows)


def q_percentile(values: list[float], exceed: float) -> float:
    """Discharge exceeded `exceed` of the time (Q95: exceed=0.95) from daily values."""
    return float(np.quantile(np.asarray(values), 1 - exceed))


def profile(db: Session, asset_id: str) -> dict:
    """Availability card of a surface intake: every limit with its origin and what is missing."""
    from .water.hydro import relation

    a = db.execute(text("SELECT id, kind, name, attrs, synthetic, ST_X(geom) x, ST_Y(geom) y FROM ops_assets WHERE id = :id"), {"id": asset_id}).mappings().first()
    if not a or a["kind"] != "captacao":
        raise HTTPException(404, "Captação superficial não encontrada.")
    at = a["attrs"] or {}
    it = db.execute(text("SELECT id, name, water_body, flow_granted_m3s, flow_captured_m3s, synthetic, bho, source FROM water_intakes WHERE id = :id"),
                    {"id": at.get("intake_id")}).mappings().first() if at.get("intake_id") else None
    ibho = (it or {}).get("bho") or {}
    i_area = (ibho.get("trecho") or {}).get("areaUpstreamKm2")
    gauges = []
    for s in db.execute(text("""SELECT s.code, s.name, s.river, s.drainage_km2, s.bho, ST_Distance(s.geom::geography, ST_SetSRID(ST_MakePoint(:x, :y), 4326)::geography) / 1000 km,
            (SELECT min(obs_date) FROM water_series w WHERE w.station_code = s.code AND w.variable = 'vazao') f,
            (SELECT max(obs_date) FROM water_series w WHERE w.station_code = s.code AND w.variable = 'vazao') t
            FROM water_stations s WHERE EXISTS (SELECT 1 FROM water_series w WHERE w.station_code = s.code AND w.variable = 'vazao')
            ORDER BY s.geom <-> ST_SetSRID(ST_MakePoint(:x, :y), 4326) LIMIT 6"""), {"x": a["x"], "y": a["y"]}).mappings():
        rel = relation(s["bho"], ibho) if s["bho"] and ibho else {"kind": "indeterminada", "label": "sem localização BHO"}
        s_area = ((s["bho"] or {}).get("trecho") or {}).get("areaUpstreamKm2") or s["drainage_km2"]
        ratio = (i_area / s_area) if i_area and s_area else None
        usable = rel["kind"] in ("montante", "jusante", "mesma-ottobacia") and rel.get("sameCourse", True) and ratio and AREA_RATIO_OK[0] <= ratio <= AREA_RATIO_OK[1]
        gauges.append({"code": s["code"], "name": s["name"], "river": s["river"], "distanceKm": round(s["km"], 1), "relation": rel, "areaRatio": round(ratio, 3) if ratio else None,
                       "from": s["f"].isoformat() if s["f"] else None, "to": s["t"].isoformat() if s["t"] else None, "usable": bool(usable),
                       "use": ("estimativa por razão de áreas (estação de montante no mesmo curso; não é medição na captação)" if usable and rel["kind"] == "montante" else
                               "estimativa por razão de áreas" if usable else "referência contextual apenas (relação hidrológica não justificada)")})
    best = next((g for g in gauges if g["usable"]), None)
    ref = None
    if best:
        vals = [v for v in daily(db, best["code"]).values() if v is not None and v > 0]
        if vals:
            ref = {"station": best["code"], "q95M3s": round(q_percentile(vals, 0.95), 2), "q90M3s": round(q_percentile(vals, 0.90), 2),
                   "medianM3s": round(float(np.median(vals)), 2), "days": len(vals), "label": "vazões de permanência da série diária da estação (referência estatística, não vazão atual)"}
    cap, grant = at.get("capacidade_nominal_ls"), at.get("vazao_outorgada_ls")
    limits = [
        {"key": "capacidade", "label": "Capacidade operacional (cadastro)", "ls": cap, "origin": "ficha do ativo" + (" — valor DEMONSTRATIVO" if a["synthetic"] else ""), "missing": cap is None},
        {"key": "outorga", "label": "Retirada autorizada (outorga)", "ls": grant, "origin": "ficha do ativo" + (" — valor DEMONSTRATIVO, não é outorga real" if a["synthetic"] else ""), "missing": grant is None},
        {"key": "hidrologia", "label": "Restrição hidrológica (regra-hipótese)", "ls": None, "origin": "regra demonstrativa sobre Q/Q95 da estação relacionada", "missing": not best},
        {"key": "ambiental", "label": "Restrições ambientais conhecidas", "ls": None, "origin": "nenhuma registrada", "missing": True},
    ]
    nat = (ibho.get("anaBalance") or {})
    return {"asset": {"id": a["id"], "name": a["name"], "synthetic": a["synthetic"], "lon": a["x"], "lat": a["y"]},
            "source": {"name": at.get("manancial") or (it or {}).get("water_body"), "intake": (it or {}).get("id"), "bho": {"cobacia": ibho.get("cobacia"), "trecho": ibho.get("trecho")}},
            "limits": limits, "gauges": gauges, "gauge": best, "reference": ref,
            "national": {"q95M3s": nat.get("q95M3s"), "note": "Q95 do balanço hídrico nacional da ANA (escala 1:1.000.000): CONTEXTO, não disponibilidade autorizada local.",
                         "detail": nat.get("note")} if nat else None,
            "quality": [
                "Estação a montante: a vazão na captação é ESTIMADA por razão de áreas; retiradas e afluências entre a estação e a captação não são representadas.",
                "Série diária termina em " + (best["to"] if best else "—") + ": não há medição recente; o modo histórico reconstrói períodos passados.",
                "Disponibilidade para retirada e outorga da captação demonstrativa são hipóteses (não há outorga real cadastrada).",
                "Influência de maré no baixo Itapecuru e qualidade da água não são consideradas."],
            "method": __doc__.strip()}


def rule_fraction(i: float | None, r: RuleIn) -> float | None:
    if i is None:
        return None
    if i >= r.i_full:
        return 1.0
    if i <= r.i_min:
        return r.f_min
    return r.f_min + (1 - r.f_min) * (i - r.i_min) / (r.i_full - r.i_min)


def index_path(p: HydroIn, days: int) -> list[float]:
    """Manual drought scenario: start -> decline -> low -> recovery -> end, one value per day (multiples of Q95)."""
    out = []
    for d in range(days):
        if d < p.decline_days:
            v = p.start_index + (p.min_index - p.start_index) * (d + 1) / p.decline_days
        elif d < p.decline_days + p.low_days:
            v = p.min_index
        elif d < p.decline_days + p.low_days + p.recovery_days:
            k = d - p.decline_days - p.low_days + 1
            v = p.min_index + (p.end_index - p.min_index) * k / p.recovery_days
        else:
            v = p.end_index
        out.append(round(v, 4))
    return out


def projection_index(db: Session, code: int, q95: float, days: int) -> tuple[list[float], dict]:
    """Monthly AR(1) on log anomalies (the model of forecast.py), from the LAST stored month; one value per day."""
    from .forecast import monthly_means

    q = monthly_means(daily(db, code))
    if len(q) < 60:
        raise HTTPException(422, "Série mensal curta demais para a projeção estatística.")
    by_m: dict[int, list[float]] = {}
    for (y, m), v in q.items():
        by_m.setdefault(m, []).append(math.log(v))
    mu = {m: float(np.mean(v)) for m, v in by_m.items()}
    sd = {m: float(np.std(v)) or 1e-6 for m, v in by_m.items()}
    keys = sorted(q)
    z = {k: (math.log(q[k]) - mu[k[1]]) / sd[k[1]] for k in keys}
    pairs = [(z[a], z[b]) for a, b in zip(keys, keys[1:]) if (b[0] * 12 + b[1]) - (a[0] * 12 + a[1]) == 1]
    phi = float(np.corrcoef(*zip(*pairs))[0, 1]) if len(pairs) > 10 else 0.0
    last = keys[-1]
    months = max(1, math.ceil(days / 30))
    vals, info = [], []
    for h in range(1, months + 1):
        y, m = divmod(last[0] * 12 + last[1] - 1 + h, 12)
        m += 1
        zz = phi ** h * z[last]
        qh = math.exp(mu[m] + sd[m] * zz)
        info.append({"month": f"{y:04d}-{m:02d}", "qM3s": round(qh, 2), "horizon": h})
        vals.append(qh / q95)
    idx = [vals[min(d // 30, len(vals) - 1)] for d in range(days)]
    return idx, {"lastObserved": f"{last[0]:04d}-{last[1]:02d}", "phi": round(phi, 3), "months": info,
                 "warning": f"Projeção a partir do último mês armazenado ({last[0]:04d}-{last[1]:02d}); o modelo foi validado só retrospectivamente "
                            "(horizonte de 1 a 3 meses, ver Previsibilidade) e não é previsão para a data atual. Médias mensais: o valor é constante em cada mês."}


def series(db: Session, p: HydroIn) -> dict:
    """Daily availability of the intake for the run (one value per day of the period) with origin and confidence."""
    prof = profile(db, p.asset)
    lim = {x["key"]: x["ls"] for x in prof["limits"]}
    base = min([v for v in (lim["capacidade"], lim["outorga"]) if v is not None], default=None)
    if base is None:
        raise HTTPException(422, "A captação não tem capacidade nem outorga cadastradas: sem limite de referência não há como converter a condição hidrológica.")
    g, ref = prof["gauge"], prof["reference"]
    code = p.station or (g or {}).get("code")
    ratio = (g or {}).get("areaRatio") if g and code == g["code"] else None
    if p.mode != "cenario" and (not code or not ref):
        raise HTTPException(422, "Sem estação com relação hidrológica justificável: use o cenário hidrológico manual.")
    q95 = (ref or {}).get("q95M3s")
    extra: dict[str, Any] = {}
    flows: list[float | None]
    gaps: list[str] = []
    if p.mode == "historico":
        if not p.start:
            raise HTTPException(422, "Escolha o primeiro dia do período histórico.")
        d0 = date.fromisoformat(p.start)
        dd = daily(db, code)
        flows = [dd.get(d0 + timedelta(days=k)) for k in range(p.days)]
        gaps = [(d0 + timedelta(days=k)).isoformat() for k, v in enumerate(flows) if v is None]
        if len(gaps) == p.days:
            raise HTTPException(422, "Nenhuma medição no período escolhido: escolha outro período (a série tem lacunas).")
        idx = [v / q95 if v is not None else None for v in flows]
        dates = [(d0 + timedelta(days=k)).isoformat() for k in range(p.days)]
        confidence = "moderada a baixa: vazão medida a montante, transferida por razão de áreas; regra de disponibilidade hipotética"
    elif p.mode == "cenario":
        idx = index_path(p, p.days)
        flows = [v * q95 if q95 else None for v in idx]
        dates = [f"dia {k + 1}" for k in range(p.days)]
        confidence = "cenário condicional definido pelo usuário (não é medição nem previsão)"
    else:
        idx, extra = projection_index(db, code, q95, p.days)
        flows = [v * q95 for v in idx]
        dates = [f"dia {k + 1}" for k in range(p.days)]
        confidence = "baixa: projeção estatística mensal validada apenas retrospectivamente, a partir de dados de 2023"
    out, last = [], None
    for k, (i, qf) in enumerate(zip(idx, flows)):
        f = rule_fraction(i, p.rule)
        gap = f is None
        if gap:  # missing day: the previous availability is KEPT and flagged (no flow is invented)
            av, why = (last or {}).get("availabilityLs", base), "lacuna na série: mantida a disponibilidade do dia anterior (hipótese)"
        else:
            av = base * f
            why = "capacidade/outorga" if f >= 1 else "restrição hidrológica (regra-hipótese)"
            q_int = qf * ratio if qf is not None and ratio else None
            if q_int is not None and p.rule.max_share * q_int * 1000 < av:
                av, why = p.rule.max_share * q_int * 1000, f"limite de {p.rule.max_share * 100:.0f}% da vazão estimada na captação"
        row = {"day": k + 1, "date": dates[k], "gaugeFlowM3s": round(qf, 2) if qf is not None else None, "index": round(i, 3) if i is not None else None,
               "intakeFlowEstM3s": round(qf * ratio, 2) if qf is not None and ratio else None, "fraction": round(f, 3) if f is not None else None,
               "availabilityLs": round(av, 1), "limitedBy": why, "gap": gap}
        out.append(row)
        last = row
    return {"asset": p.asset, "mode": p.mode, "station": code, "q95M3s": q95, "baseLs": base, "days": out, "gaps": gaps, "confidence": confidence,
            "rule": p.rule.model_dump(), "projection": extra or None,
            "notes": ["Um valor por dia (00:00 de cada dia simulado): a série é diária; não há variação horária inventada.",
                      "A regra que converte Q/Q95 em disponibilidade é uma HIPÓTESE demonstrativa, editável, e não critério de outorga.",
                      "A disponibilidade nunca supera a capacidade operacional nem a outorga cadastradas."]}


def events(s: dict) -> list[dict]:
    """Daily availability -> EPANET time controls on the intake's flow-limit valve (only when the value changes)."""
    ev, prev = [], None
    for r in s["days"]:
        if r["availabilityLs"] != prev:
            ev.append({"t_h": 24 * (r["day"] - 1), "action": "capacity", "target": s["asset"], "value": r["availabilityLs"], "source": "condição hidrológica"})
            prev = r["availabilityLs"]
    return ev


def droughts(db: Session, code: int, window: int = 30, n: int = 6) -> list[dict]:
    """Lowest `window`-day mean discharges of the record, one per year (candidates for a retrospective study)."""
    dd = {d: v for d, v in daily(db, code).items() if v is not None and v > 0}
    if not dd:
        return []
    days = sorted(dd)
    best: dict[int, tuple[float, date]] = {}
    vals = [dd[d] for d in days]
    for i in range(len(days) - window):
        if (days[i + window - 1] - days[i]).days != window - 1:
            continue  # only complete windows (no gaps)
        m = sum(vals[i:i + window]) / window
        y = days[i].year
        if y not in best or m < best[y][0]:
            best[y] = (m, days[i])
    top = sorted(best.items(), key=lambda kv: kv[1][0])[:n]
    return [{"year": y, "start": s.isoformat(), "meanM3s": round(m, 2), "window": window} for y, (m, s) in top]


@router.get("/{asset}/profile")
def profile_api(asset: str, db: Db):
    p = profile(db, asset)
    if p["gauge"]:
        p["droughts"] = droughts(db, p["gauge"]["code"])
    return p


@router.post("/series")
def series_api(body: HydroIn, db: Db):
    return series(db, body)
