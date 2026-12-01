"""Water balance of a storage reservoir (Açude Pedras Brancas) coupled to the EPANET run, and the water-security indicators.

Conservation of volume, daily step (the ANA SAR series is daily):  V[d+1] = V[d] + I[d] − E[d] − S[d] − O[d] − R[d] − spill[d]
  I  inflow (hm³/day): NOT observed in the data available -> scenario hypothesis (0 in a dry spell by default);
  E  evaporation: area(V) × e;  S  withdrawal for the supply system: from EPANET (raw water through the intake pump),
     divided by (1 − treatment/raw-main loss) when such a loss is assumed;  O  other withdrawals;  R  releases downstream;
  spill = what would exceed the capacity (434.04 hm³, ANA SAR).
Data actually available: daily level and volume (observed, SAR). Area is DERIVED from the level-volume pairs (dV/dh).
Evaporation, other users and releases are not separately observed: in dry months (Jul–Dec) without inflow the observed
loss is their sum. A regression  loss = e·area + b  over dry months up to 2019 gives an equivalent evaporation rate e and a
constant outflow b (DERIVED, components not separable); it is tested on the dry seasons 2020–2025 (retrospective test,
observed volumes never used as inputs after the initial day). Default 'outras saídas' = b − the SINISA supply withdrawal.
Nothing here quantifies ecological effects: the indicators show storage, withdrawals and margins under the stated hypotheses.
"""

import json
import math
import os
from datetime import date, timedelta
from functools import lru_cache
from typing import Annotated, Literal

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .db import get_db

router = APIRouter(prefix="/api/reservoir", tags=["Balanço hídrico do manancial"])
Db = Annotated[Session, Depends(get_db)]
DATA = os.path.join(os.path.dirname(__file__), "..", "data", "pedras_brancas_sar.json")
CAP = 434.04
OUTLIER_MM = 15.0  # dry-month loss above this (mm/day of lake area) = large releases, not evaporation
SUPPLY_REF = 4354.25e3 / 365 / 1e6  # hm³/day: SINISA 2024 production of the CAGECE sede (declared; raw withdrawal >= this)


@lru_cache(maxsize=1)
def sar() -> dict:
    d = json.load(open(DATA, encoding="utf-8"))
    d["by"] = {r[0]: (r[1], r[2], r[3]) for r in d["series"] if r[2] is not None}
    return d


def latest() -> dict:
    s = sar()["series"]
    r = next(x for x in reversed(s) if x[2] is not None)
    return {"date": r[0], "cota": r[1], "volumeHm3": r[2], "pct": r[3]}


@lru_cache(maxsize=1)
def curve() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Level-volume relation from the observed pairs (median volume per 0.1 m, made monotonic) and area = dV/dh (km²)."""
    pairs = np.array([(c, v) for c, v, _ in sar()["by"].values() if c and v is not None])
    bins = np.round(pairs[:, 0] * 10) / 10
    hs = np.unique(bins)
    vs = np.maximum.accumulate(np.array([np.median(pairs[bins == h, 1]) for h in hs]))
    k = 5  # area over a 0.5 m window (dV/dh): smooths the 1 cm level resolution
    area = np.array([(vs[min(i + k, len(hs) - 1)] - vs[max(i - k, 0)]) / max(hs[min(i + k, len(hs) - 1)] - hs[max(i - k, 0)], 1e-6) for i in range(len(hs))])
    return hs, vs, area  # m, hm³, hm³/m = km²


def cota_of(v: float) -> float:
    hs, vs, _ = curve()
    return float(np.interp(v, vs, hs))


def area_of(v: float) -> float:
    hs, vs, a = curve()
    return float(np.interp(v, vs, a))


def dry_months(until: int | None = None, since: int | None = None) -> list[dict]:
    """Monthly net change in dry months (Jul–Dec) with a falling volume: the observed sum of evaporation + withdrawals + releases."""
    by = sar()["by"]
    out = []
    years = sorted({int(d[:4]) for d in by})
    for y in years:
        if (until and y > until) or (since and y < since):
            continue
        for m in range(7, 13):
            ds = sorted(d for d in by if d.startswith(f"{y:04d}-{m:02d}"))
            if len(ds) < 20:
                continue
            v0, v1 = by[ds[0]][1], by[ds[-1]][1]
            n = (date.fromisoformat(ds[-1]) - date.fromisoformat(ds[0])).days
            if n < 15 or v1 >= v0:
                continue
            out.append({"month": f"{y}-{m:02d}", "lossHm3d": (v0 - v1) / n, "areaKm2": area_of((v0 + v1) / 2), "volumeHm3": (v0 + v1) / 2})
    return out


@lru_cache(maxsize=1)
def fit() -> dict:
    """loss = e·area + b on dry months up to 2019; test on 2020–2025 dry seasons. DERIVED, not measured components."""
    alltr = dry_months(until=2019)
    # months whose loss exceeds 15 mm/day of lake area are dominated by large releases (2010, 2012): excluded, listed
    tr = [m for m in alltr if m["lossHm3d"] / m["areaKm2"] * 1000 <= OUTLIER_MM]
    excl = sorted({m["month"] for m in alltr} - {m["month"] for m in tr})
    X = np.array([[m["areaKm2"], 1.0] for m in tr])
    y = np.array([m["lossHm3d"] for m in tr])
    (e, b), *_ = np.linalg.lstsq(X, y, rcond=None)
    if b < SUPPLY_REF:  # the constant part can not be below the declared supply withdrawal: fix it and fit e only
        b = SUPPLY_REF
        e = float(np.sum((y - b) * X[:, 0]) / np.sum(X[:, 0] ** 2))
    pred = X @ np.array([e, b])
    r2 = 1 - float(np.sum((y - pred) ** 2) / np.sum((y - y.mean()) ** 2)) if len(y) > 2 else None
    e_mm = max(e * 1000, 0.0)  # hm³/day per km² = 1 000 mm/day
    return {"evapMmDay": round(float(e_mm), 2), "constHm3d": round(float(b), 5), "r2": round(r2, 3) if r2 is not None else None, "months": len(tr), "excludedMonths": excl,
            "otherHm3d": round(max(float(b) - SUPPLY_REF, 0.0), 5),
            "label": "DERIVADO por regressão das perdas observadas nos meses secos (jul–dez, até 2019; meses com liberações elevadas excluídos): a parte proporcional à área é uma EVAPORAÇÃO EQUIVALENTE (inclui retiradas proporcionais), a constante inclui o abastecimento; componentes não separáveis com certeza"}


def validation() -> dict:
    """Retrospective test: for each dry season 2020–2025, start from the observed 1 July volume, simulate with the fitted
    parameters and no inflow until 31 Dec (observed volumes are not inputs), compare with the observed volume."""
    f = fit()
    by = sar()["by"]
    out = []
    for y in range(2020, 2026):
        ds = sorted(d for d in by if f"{y}-07-01" <= d <= f"{y}-12-31")
        if len(ds) < 120:
            continue
        v = by[ds[0]][1]
        sim = {ds[0]: v}
        d0 = date.fromisoformat(ds[0])
        for k in range(1, (date.fromisoformat(ds[-1]) - d0).days + 1):
            v = max(v - f["evapMmDay"] / 1000 * area_of(v) - f["constHm3d"], 0)
            sim[(d0 + timedelta(days=k)).isoformat()] = v
        err = [sim[d] - by[d][1] for d in ds if d in sim]
        out.append({"year": y, "start": ds[0], "end": ds[-1], "observedEndHm3": by[ds[-1]][1], "simulatedEndHm3": round(sim[ds[-1]], 2),
                    "rmseHm3": round(float(np.sqrt(np.mean(np.square(err)))), 2), "biasEndPct": round(100 * (sim[ds[-1]] / by[ds[-1]][1] - 1), 1)})
    return {"seasons": out, "fit": f, "verdict": "teste retrospectivo do balanço PARCIAL (sem afluências observadas nem componentes separados): "
                                               "não é validação completa do balanço hídrico"}


class ReservoirIn(BaseModel):
    start_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")  # observed initial volume of this SAR day
    initial_pct: float | None = Field(default=None, ge=0, le=100)  # or a hypothetical initial storage
    inflow_hm3_day: float = Field(0.0, ge=0, le=50)  # hypothesis (inflow is not observed)
    evaporation: Literal["derivada", "informada", "nenhuma"] = "derivada"
    evap_mm_day: float | None = Field(default=None, ge=0, le=20)
    others: Literal["derivada", "explicita"] = "derivada"  # derivada: other users + releases from the dry-season fit
    other_withdrawals_hm3_day: float = Field(0.0, ge=0, le=5)  # explicit mode only
    release_hm3_day: float = Field(0.0, ge=0, le=5)  # explicit mode only: releases downstream
    release_reference_hm3_day: float | None = Field(default=None, ge=0, le=5)  # documented or HYPOTHETICAL reference to check
    treatment_loss_pct: float = Field(0.0, ge=0, le=30)  # raw water lost between intake and production (not declared in SINISA)
    ref_min_pct: float = Field(5.0, ge=0, le=100)  # operational reference (HYPOTHESIS unless the user documents it)
    restricted_fraction: float = Field(0.6, ge=0, le=1)  # intake limit below the reference (hypothesis)
    horizon_days: int = Field(365, ge=1, le=3650)  # conditional extension after the hydraulic run (autonomy)


def initial(p: ReservoirIn) -> tuple[float, str]:
    if p.initial_pct is not None:
        return CAP * p.initial_pct / 100, f"hipótese do cenário: {p.initial_pct:.1f}% da capacidade"
    if p.start_date:
        by = sar()["by"]
        d = max((x for x in by if x <= p.start_date), default=None)
        if not d:
            raise HTTPException(422, "Sem medição do SAR até essa data.")
        return by[d][1], f"observado (ANA SAR) em {d}"
    lt = latest()
    return lt["volumeHm3"], f"observado (ANA SAR) em {lt['date']} — última medição armazenada, não necessariamente a atual"


def rates(p: ReservoirIn) -> dict:
    f = fit()
    e = {"derivada": f["evapMmDay"], "informada": p.evap_mm_day or 0.0, "nenhuma": 0.0}[p.evaporation]
    other = f["otherHm3d"] if p.others == "derivada" else p.other_withdrawals_hm3_day
    rel = 0.0 if p.others == "derivada" else p.release_hm3_day  # derived mode: releases are inside 'other' (never twice)
    return {"evapMmDay": e, "otherHm3d": other, "releaseHm3d": rel}


def balance(p: ReservoirIn, supply_hm3: list[float], run_days: int) -> dict:
    """Daily balance: the first `run_days` use the EPANET withdrawal of each day, then the mean of the run is assumed
    (conditional extension) until `horizon_days`; the intake limit below the reference is applied from the day it is crossed."""
    v, origin = initial(p)
    r = rates(p)
    ref = CAP * p.ref_min_pct / 100
    mean_s = float(np.mean(supply_hm3)) if supply_hm3 else SUPPLY_REF
    days, below = [], None
    for d in range(max(p.horizon_days, run_days)):
        s = supply_hm3[d] if d < len(supply_hm3) else mean_s * (p.restricted_fraction if (below is not None and d >= len(supply_hm3)) else 1)
        a = area_of(v)
        e = r["evapMmDay"] / 1000 * a
        out = e + s + r["otherHm3d"] + r["releaseHm3d"]
        nv = v + p.inflow_hm3_day - out
        spill = max(nv - CAP, 0.0)
        short = 0.0
        if nv < 0:  # the reservoir cannot give what it does not have: the outflows are cut, never negative storage
            short, nv = -nv, 0.0
        nv -= spill
        if below is None and nv < ref:
            below = d + 1
        days.append({"day": d + 1, "volumeHm3": round(nv, 6), "pct": round(100 * nv / CAP, 3), "cota": round(cota_of(nv), 2), "areaKm2": round(a, 2),
                     "inflow": p.inflow_hm3_day, "evap": round(e, 7), "supply": round(s, 7), "other": r["otherHm3d"], "release": r["releaseHm3d"],
                     "spill": round(spill, 5), "unmet": round(short, 5), "simulated": d < run_days})
        v = nv
    return {"initialHm3": None, "origin": origin, "rates": r, "days": days, "refHm3": ref, "firstBelowRefDay": below}


def indicators(b: dict, p: ReservoirIn, v0: float, run_days: int, sources: dict | None) -> dict:
    run = b["days"][:run_days]
    allx = b["days"]
    tot = lambda k, xs: round(sum(x[k] for x in xs), 6)  # 1 m³ resolution  # noqa: E731
    vf = run[-1]["volumeHm3"] if run else v0
    f = fit()
    losses = [m["lossHm3d"] for m in dry_months()]
    fast = 1.5 * float(np.mean(losses)) if losses else None
    accel = [x["day"] for x in run if fast and (x["evap"] + x["supply"] + x["other"] + x["release"] - x["inflow"]) > fast]
    margin = vf - b["refHm3"]
    alerts = []

    def alert(level, text, method, demo=False):
        alerts.append({"level": level, "text": text, "method": method, "demonstrative": demo})

    if margin < 0:
        alert("restricao", f"Armazenamento abaixo da referência operacional ({p.ref_min_pct:.0f}% = {b['refHm3']:.1f} hm³) no fim da simulação.", "volume final < referência", True)
    elif b["firstBelowRefDay"]:
        alert("atencao", f"Pela extensão condicional, o volume cruza a referência no dia {b['firstBelowRefDay']}.", "balanço diário com as hipóteses do cenário", True)
    else:
        alert("ok", "Armazenamento acima da referência operacional no horizonte analisado.", "balanço diário com as hipóteses do cenário", True)
    if accel:
        alert("atencao", f"Redução acelerada do volume em {len(accel)} dia(s) (saída líquida > 1,5 × a média dos meses secos observados).", "comparação com as perdas observadas no SAR")
    cap = next((s for s in (sources or {}).values() if s.get("kind") == "captacao"), None)
    if cap and cap.get("utilizationPct") and cap["utilizationPct"] >= 95:
        alert("atencao", f"Retirada próxima do limite da captação ({cap['utilizationPct']:.0f}%).", "vazão média / limite cadastrado (estresse operacional)")
    if p.release_reference_hm3_day is not None:
        rel = b["rates"]["releaseHm3d"] if p.others == "explicita" else None
        if rel is None:
            alert("insuficiente", "Liberação simulada não separada das demais saídas (modo derivado): não é possível conferir a referência de liberação.", "modo 'derivada' agrega usos e liberações")
        elif rel < p.release_reference_hm3_day:
            alert("restricao", f"Liberação simulada {rel:.3f} hm³/dia abaixo da referência informada {p.release_reference_hm3_day:.3f} hm³/dia.", "comparação direta", True)
        else:
            alert("ok", "Liberação simulada atende a referência informada.", "comparação direta", True)
    else:
        alert("insuficiente", "Sem regra oficial de liberação ou vazão remanescente cadastrada: a pressão sobre outros usos é apresentada só como margem de volume.",
              "nenhuma referência documentada no YbyGIS")
    if p.inflow_hm3_day == 0:
        alert("insuficiente", "Afluências não observadas: o cenário supõe zero (estiagem). Estimativa de autonomia incompleta se houver afluência.", "hipótese do cenário")
    autonomy = next((x["day"] for x in allx if x["volumeHm3"] < b["refHm3"]), None)
    return {
        "storage": {"initialHm3": round(v0, 5), "finalHm3": round(vf, 6), "deltaHm3": round(vf - v0, 6), "finalPct": round(100 * vf / CAP, 2), "capacityHm3": CAP,
                    "inflowHm3": tot("inflow", run), "outflowHm3": round(tot("evap", run) + tot("supply", run) + tot("other", run) + tot("release", run) + tot("spill", run), 6),
                    "supplyHm3": tot("supply", run), "otherHm3": tot("other", run), "releaseHm3": tot("release", run), "evapHm3": tot("evap", run), "spillHm3": tot("spill", run),
                    "remainingAboveRefHm3": round(margin, 6), "acceleratedDays": accel},
        "autonomy": {"daysAboveRef": autonomy - 1 if autonomy else None, "horizonDays": len(allx), "refPct": p.ref_min_pct,
                     "text": (f"Com as hipóteses do cenário, o volume ficaria acima de {p.ref_min_pct:.0f}% por {autonomy - 1} dia(s)." if autonomy else
                              f"Acima de {p.ref_min_pct:.0f}% durante todo o horizonte de {len(allx)} dias."),
                     "nature": "CONDICIONAL às hipóteses (afluência, evaporação, outros usos, retirada mantida); não é previsão da data de esgotamento"},
        "otherUses": {"marginHm3": round(margin, 3), "marginDaysAtCurrentOutflow": round(margin / max(tot("other", run) / max(run_days, 1) + tot("release", run) / max(run_days, 1), 1e-9))
                      if margin > 0 and (tot("other", run) + tot("release", run)) > 0 else None,
                      "mode": p.others, "releaseReference": p.release_reference_hm3_day,
                      "note": "Margem = volume acima da referência operacional, compartilhado por abastecimento, outros usuários e liberações. Sem alocação oficial cadastrada."},
        "alerts": alerts, "fit": f,
        "classes": {"ok": "Condição dentro dos parâmetros analisados", "atencao": "Atenção", "restricao": "Restrição relevante", "insuficiente": "Dados insuficientes"},
    }


def pre_limits(p: ReservoirIn, run_days: int, cap_ls: float, asset: str, day: int | None = None) -> list[dict]:
    """Intake restriction from the day the volume crosses the reference (limited to `restricted_fraction`). Without `day`, the
    day is estimated with the intake at its limit (upper bound of the withdrawal: the real crossing can only come later);
    the run then repeats with the crossing day the balance gives with the EPANET withdrawals (hydraulics.run_for_scenario)."""
    if day is None:
        plan = [cap_ls * 86400 / 1e9] * run_days  # the intake limit is a raw-water limit (the treatment loss comes out of it)
        day = balance(p.model_copy(update={"horizon_days": run_days}), plan, run_days)["firstBelowRefDay"]
    d = day
    if d is None or d > run_days:
        return []
    return [{"t_h": 24 * (d - 1), "action": "capacity", "target": asset, "value": round(cap_ls * p.restricted_fraction, 1), "source": "armazenamento abaixo da referência"}]


def daily_withdrawal(res: dict, link: str, loss_pct: float) -> list[float]:
    """EPANET flow through the intake (L/s, computed step) -> raw-water volume per day (hm³), before thinning."""
    t = np.asarray(res["times"], float)
    q = np.abs(np.asarray(res["links"][link]["q"], float)) / 1000  # m³/s
    out = []
    for d in range(int(math.ceil((t[-1] - t[0]) / 86400))):
        m = (t >= d * 86400) & (t <= (d + 1) * 86400)
        out.append(float(np.trapezoid(q[m], t[m])) / 1e6 / (1 - loss_pct / 100))
    return out


@router.get("/pedras-brancas")
def profile(db: Db):
    s = sar()
    hs, vs, a = curve()
    step = max(1, len(s["series"]) // 400)
    return {"name": "Açude Pedras Brancas", "capacityHm3": CAP, "source": s["source"], "institution": s["institution"], "units": s["units"], "latest": latest(),
            "series": s["series"][::step], "days": len(s["series"]), "from": s["series"][0][0], "to": s["series"][-1][0],
            "curve": {"cota": hs[::10].round(2).tolist(), "volume": vs[::10].round(2).tolist(), "areaKm2": a[::10].round(2).tolist(),
                      "label": "DERIVADO dos pares cota–volume observados (área = dV/dh, janela de 0,5 m)"},
            "validation": validation(), "supplyRefHm3d": round(SUPPLY_REF, 5),
            "notes": ["Volume armazenado não é volume integralmente utilizável (há volume abaixo da tomada d'água, não cadastrado).",
                      "Afluências, precipitação, evaporação, retiradas de outros usuários e liberações não são observados separadamente nos dados disponíveis.",
                      "Alocações negociadas (COGERH/comitês) não foram cadastradas: não há regra de liberação oficial no YbyGIS."]}
