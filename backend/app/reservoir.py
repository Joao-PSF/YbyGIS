"""Daily water balance of a storage reservoir coupled to the EPANET run. The reservoir is a registered asset (kind "manancial"):
its capacity, level–volume curve, evaporation and other outflows come from the register, never from this file.

Conservation of volume, daily step:  V[d+1] = V[d] + I[d] − E[d] − S[d] − O[d] − R[d] − spill[d]
  I  inflow: informed, constant or by month (climate of the scenario); zero when nothing is informed;
  E  evaporation: area(V) × rate, constant or by month;  S  withdrawal for the supply system: from EPANET (raw water through
     the intake), divided by (1 − treatment/raw-main loss) when such a loss is assumed;  O  other withdrawals;  R  releases;
  spill = what would exceed the capacity. Below `min_operable_hm3` the intake draws nothing.
Nothing here quantifies ecological effects: the results are storage, withdrawals and margins under the stated inputs.
"""

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Annotated, Literal

import numpy as np
from fastapi import HTTPException
from pydantic import BaseModel, Field

Month12 = Annotated[list[Annotated[float, Field(ge=0, le=5000)]], Field(min_length=12, max_length=12)]


def parse_curve(text: str) -> list[tuple[float, float]]:
    """"cota:volume; cota:volume" (m, hm³), both increasing. Raises ValueError with what is wrong."""
    try:
        pts = [tuple(float(v.strip().replace(",", ".")) for v in p.split(":")) for p in str(text).split(";") if p.strip()]
        assert all(len(p) == 2 for p in pts)
    except (ValueError, AssertionError):
        raise ValueError("use cota:volume separados por ponto e vírgula, por exemplo 110:0; 112:8") from None
    if len(pts) < 2 or any(b[0] <= a[0] or b[1] <= a[1] for a, b in zip(pts, pts[1:])) or pts[0][1] < 0:
        raise ValueError("informe ao menos dois pontos, com cota e volume crescentes")
    return pts


@dataclass
class Lake:
    id: str
    name: str
    cap: float  # hm³
    levels: np.ndarray  # m
    volumes: np.ndarray  # hm³
    volume: float | None  # last registered volume
    volume_date: str | None
    evap_mm_day: float
    other_hm3_day: float

    def cota(self, v: float) -> float:
        return float(np.interp(v, self.volumes, self.levels))

    def area(self, v: float) -> float:
        """km² = dV/dh (hm³/m) of the stretch of the curve where the volume is; an empty reservoir evaporates nothing."""
        if v <= self.volumes[0]:
            return 0.0
        i = min(int(np.searchsorted(self.volumes, v)), len(self.volumes) - 1)
        return float((self.volumes[i] - self.volumes[i - 1]) / (self.levels[i] - self.levels[i - 1]))


def lake_of(asset: dict) -> Lake:
    """The reservoir as registered; 422 naming what is missing (nothing is assumed)."""
    at = asset.get("attrs") or {}
    missing = [label for key, label in (("capacidade_hm3", "capacidade máxima"), ("curva_cota_volume", "curva cota–volume")) if not at.get(key)]
    if missing:
        raise HTTPException(422, f"{asset['name']}: cadastre {' e '.join(missing)} para calcular o balanço do manancial.")
    try:
        pts = np.array(parse_curve(at["curva_cota_volume"]))
    except ValueError as e:
        raise HTTPException(422, f"{asset['name']}: curva cota–volume inválida ({e}).") from None
    num = lambda k: float(at[k]) if at.get(k) is not None else None  # noqa: E731
    return Lake(asset["id"], asset["name"], float(at["capacidade_hm3"]), pts[:, 0], pts[:, 1], num("volume_hm3"), at.get("data_volume"),
                num("evaporacao_mm_dia") or 0.0, num("outras_saidas_hm3_dia") or 0.0)


class ReservoirIn(BaseModel):
    start_date: str | None = None  # older scenarios took the observed volume of a day from a series that is no longer distributed
    initial_pct: float | None = Field(default=None, ge=0, le=100)  # None: last registered volume
    first_day: date | None = None  # calendar of the monthly series (default: 1 January)
    inflow_hm3_day: float = Field(0.0, ge=0, le=50)
    inflow_hm3_month: Month12 | None = None  # January to December; replaces inflow_hm3_day
    evaporation: Literal["derivada", "informada", "nenhuma"] = "derivada"  # derivada: the rate registered for the reservoir
    evap_mm_day: float | None = Field(default=None, ge=0, le=20)
    evap_mm_month: Month12 | None = None  # mm in each month, January to December; replaces the daily rate
    others: Literal["derivada", "explicita"] = "derivada"  # derivada: the other outflows registered (releases included)
    other_withdrawals_hm3_day: float = Field(0.0, ge=0, le=5)  # explicit mode only
    release_hm3_day: float = Field(0.0, ge=0, le=5)  # explicit mode only: releases downstream
    release_reference_hm3_day: float | None = Field(default=None, ge=0, le=5)  # reference to check
    treatment_loss_pct: float = Field(0.0, ge=0, le=30)  # raw water lost between intake and production
    ref_min_pct: float = Field(5.0, ge=0, le=100)  # operational reference
    restricted_fraction: float = Field(0.6, ge=0, le=1)  # intake limit below the reference
    min_operable_hm3: float = Field(0.0, ge=0, le=1e5)  # volume the intake cannot reach
    horizon_days: int = Field(365, ge=1, le=3650)  # conditional extension after the hydraulic run


def initial(lake: Lake, p: ReservoirIn) -> tuple[float, str]:
    if p.initial_pct is not None:
        return lake.cap * p.initial_pct / 100, f"hipótese do cenário: {p.initial_pct:g}% da capacidade"
    if p.start_date:
        raise HTTPException(422, "Este cenário usava a série observada de um dia, que não faz mais parte do sistema: informe o armazenamento inicial.")
    if lake.volume is None:
        raise HTTPException(422, f"{lake.name}: cadastre o volume armazenado ou informe o armazenamento inicial do cenário.")
    return lake.volume, f"cadastro{f' em {lake.volume_date}' if lake.volume_date else ''}"


def rates(lake: Lake, p: ReservoirIn) -> dict:
    e = {"derivada": lake.evap_mm_day, "informada": p.evap_mm_day or 0.0, "nenhuma": 0.0}[p.evaporation]
    other = lake.other_hm3_day if p.others == "derivada" else p.other_withdrawals_hm3_day
    rel = 0.0 if p.others == "derivada" else p.release_hm3_day  # registered mode: releases are inside 'other' (never twice)
    return {"evapMmDay": e, "otherHm3d": other, "releaseHm3d": rel}


def balance(lake: Lake, p: ReservoirIn, supply_hm3: list[float], run_days: int, limit_hm3_day: float | None = None) -> dict:
    """Daily balance: the first `run_days` use the EPANET withdrawal of each day; then (conditional extension, until `horizon_days`)
    the mean of the run. Once the reference is crossed the intake has the limit the run applies: its capacity (`limit_hm3_day`)
    times `restricted_fraction`. Days of the run that were already restricted are never restricted again."""
    v, origin = initial(lake, p)
    r = rates(lake, p)
    ref = lake.cap * p.ref_min_pct / 100
    mean_s = float(np.mean(supply_hm3)) if supply_hm3 else 0.0
    limited = min(mean_s, limit_hm3_day * p.restricted_fraction) if limit_hm3_day is not None else mean_s * p.restricted_fraction
    day0 = p.first_day or date(2001, 1, 1)
    days, below = [], None
    for d in range(max(p.horizon_days, run_days)):
        day = day0 + timedelta(days=d)
        in_month = (day.replace(day=28) + timedelta(days=4)).replace(day=1) - day.replace(day=1)
        inflow = p.inflow_hm3_month[day.month - 1] / in_month.days if p.inflow_hm3_month else p.inflow_hm3_day
        mm = p.evap_mm_month[day.month - 1] / in_month.days if p.evap_mm_month and p.evaporation != "nenhuma" else r["evapMmDay"]
        if d == len(supply_hm3) and below is not None:
            limited = float(np.mean(supply_hm3[below - 1:]))  # the run already has restricted days
        asked = supply_hm3[d] if d < len(supply_hm3) else mean_s if below is None else limited
        s = min(asked, max(v + inflow - p.min_operable_hm3, 0.0))
        a = lake.area(v)
        e = mm / 1000 * a
        nv = v + inflow - e - s - r["otherHm3d"] - r["releaseHm3d"]
        spill = max(nv - lake.cap, 0.0)
        short = 0.0
        if nv < 0:  # the reservoir cannot give what it does not have: the outflows are cut, never negative storage
            short, nv = -nv, 0.0
        nv -= spill
        if below is None and nv < ref:
            below = d + 1
        days.append({"day": d + 1, "volumeHm3": round(nv, 6), "pct": round(100 * nv / lake.cap, 3), "cota": round(lake.cota(nv), 2), "areaKm2": round(a, 2),
                     "inflow": round(inflow, 7), "evap": round(e, 7), "supply": round(s, 7), "other": r["otherHm3d"], "release": r["releaseHm3d"],
                     "spill": round(spill, 5), "unmet": round(short + asked - s, 7), "outflowCut": round(short, 7), "simulated": d < run_days})
        v = nv
    return {"initialHm3": None, "origin": origin, "rates": r, "days": days, "refHm3": ref, "firstBelowRefDay": below}


def indicators(lake: Lake, b: dict, p: ReservoirIn, v0: float, run_days: int, sources: dict | None) -> dict:
    run = b["days"][:run_days]
    allx = b["days"]
    tot = lambda k, xs: round(sum(x[k] for x in xs), 6)  # 1 m³ resolution  # noqa: E731
    vf = run[-1]["volumeHm3"] if run else v0
    margin = vf - b["refHm3"]
    alerts = []

    def alert(level, text, method):
        alerts.append({"level": level, "text": text, "method": method, "demonstrative": False})

    if margin < 0:
        alert("restricao", f"Volume final abaixo da referência operacional ({p.ref_min_pct:g}% = {b['refHm3']:.1f} hm³).", "volume final < referência")
    elif b["firstBelowRefDay"]:
        alert("atencao", f"O volume cruza a referência operacional no dia {b['firstBelowRefDay']}.", "balanço diário com as entradas do cenário")
    if any(x["unmet"] for x in run):
        alert("restricao", f"Retirada maior que o volume disponível em {sum(1 for x in run if x['unmet'])} dia(s).", "volume disponível < retiradas do dia")
    cap = next((s for s in (sources or {}).values() if s.get("kind") == "captacao"), None)
    if cap and cap.get("utilizationPct") and cap["utilizationPct"] >= 95:
        alert("atencao", f"Captação a {cap['utilizationPct']:.0f}% do limite.", "vazão média ÷ limite cadastrado")
    if p.release_reference_hm3_day is not None:
        if p.others != "explicita":
            alert("insuficiente", "Liberação não informada em separado: a referência de liberação não pode ser conferida.", "saídas cadastradas em conjunto")
        elif b["rates"]["releaseHm3d"] < p.release_reference_hm3_day:
            alert("restricao", f"Liberação de {b['rates']['releaseHm3d']:.3f} hm³/dia abaixo da referência de {p.release_reference_hm3_day:.3f} hm³/dia.", "comparação direta")
    if not p.inflow_hm3_day and not p.inflow_hm3_month:
        alert("insuficiente", "Afluência não informada: considerada zero.", "entrada do cenário")
    below = b["firstBelowRefDay"]
    out = tot("other", run) + tot("release", run)
    return {
        "storage": {"initialHm3": round(v0, 5), "finalHm3": round(vf, 6), "deltaHm3": round(vf - v0, 6), "finalPct": round(100 * vf / lake.cap, 2), "capacityHm3": lake.cap,
                    "inflowHm3": tot("inflow", run), "outflowHm3": round(tot("evap", run) + tot("supply", run) + out + tot("spill", run) - tot("outflowCut", run), 6),
                    "supplyHm3": tot("supply", run), "otherHm3": tot("other", run), "releaseHm3": tot("release", run), "evapHm3": tot("evap", run), "spillHm3": tot("spill", run),
                    "remainingAboveRefHm3": round(margin, 6)},
        "autonomy": {"daysAboveRef": below - 1 if below else None, "horizonDays": len(allx), "refPct": p.ref_min_pct},
        "otherUses": {"marginHm3": round(margin, 3), "marginDaysAtCurrentOutflow": round(margin / (out / max(run_days, 1))) if margin > 0 and out > 0 else None,
                      "mode": p.others, "releaseReference": p.release_reference_hm3_day},
        "alerts": alerts,
    }


def pre_limits(lake: Lake, p: ReservoirIn, run_days: int, cap_ls: float, asset: str, day: int | None = None) -> list[dict]:
    """Intake restriction from the day the volume crosses the reference (limited to `restricted_fraction`). Without `day`, the
    day is estimated with the intake at its limit (upper bound of the withdrawal: the real crossing can only come later);
    the run then repeats with the crossing day the balance gives with the EPANET withdrawals (hydraulics.run_for_scenario)."""
    if day is None:
        plan = [cap_ls * 86400 / 1e9] * run_days  # the intake limit is a raw-water limit (the treatment loss comes out of it)
        day = balance(lake, p.model_copy(update={"horizon_days": run_days}), plan, run_days)["firstBelowRefDay"]
    if day is None or day > run_days:
        return []
    return [{"t_h": 24 * (day - 1), "action": "capacity", "target": asset, "value": round(cap_ls * p.restricted_fraction, 1), "source": "armazenamento abaixo da referência"}]


def daily_withdrawal(res: dict, links: list[str], loss_pct: float) -> list[float]:
    """EPANET flow through the intake (L/s, computed step) -> raw-water volume per day (hm³), before thinning."""
    t = np.asarray(res["times"], float)
    q = sum(np.abs(np.asarray(res["links"][k]["q"], float)) for k in links) / 1000  # m³/s
    out = []
    for d in range(int(math.ceil((t[-1] - t[0]) / 86400))):
        m = (t >= d * 86400) & (t <= (d + 1) * 86400)
        out.append(float(np.trapezoid(q[m], t[m])) / 1e6 / (1 - loss_pct / 100))
    return out
