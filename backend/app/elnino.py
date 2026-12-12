"""El Niño 2027 — Segurança Hídrica em Quixadá: 365 days (01/01–31/12/2027) of the Pedras Brancas balance coupled to
the EPANET network of the Quixadá sede.

Engines and what each one does (nothing here is Ribasim: the allocation is a documented daily balance in Python that
applies the drought-plan rules; a Ribasim model is NOT integrated in this version):
  - balance (Python, daily): V[d+1] = V[d] + I[d] − E(area(V[d])) − W_qx[d] − W_other[d] − R; never below zero;
  - allocation (Python, monthly): drought state of the month from the plan's guide curves (VM1–VM3, % of 456 hm³) and the
    maximum allocation of that state (415 / 290 / 220 / 137 L/s), human supply first;
  - EPANET 2.2 via WNTR (1-min report instants): the network receives at most the raw water allocated to Quixadá (flow
    control valve FCV-CAP, one setting per day) and delivers what the pressures allow (PDD). Runs month by month; the
    levels of the clear well and of the town reservoir at the end of a month are the initial levels of the next one
    (never reset). The lake level (head of RES-PB) follows the balance, day by day;
  - coupling: the raw water EPANET actually takes each day (integrated flow through FCV-CAP) is what leaves the lake.

Data and nature (see SOURCES): ANA SAR daily volume/level (observed), COGERH Plano de Gestão Proativa de Secas 2025
(guide curves, allocations, demands, 11 hm³ pumping alert), SINISA 2024 (demand, losses), equivalent evaporation and the
non-allocated outflow DERIVED from dry seasons, inflows DERIVED from the SAR volumes, climate scenarios as analogues.
"""

import calendar
import json
import math
import os
import tempfile
import time
from datetime import date, timedelta
from functools import lru_cache

import numpy as np
import wntr
from wntr.network.controls import Control, ControlAction, SimTimeCondition
from wntr.network.base import LinkStatus

from . import quixada as Q
from . import reservoir as R
from .hyd_common import LEAK_CATEGORY, PREQ

YEAR = 2027
DAYS = 365
CAP = 456.0  # hm³, COGERH batimetry 2015 (Plano de Secas, sec. 2.1); the % of the guide curves refer to it
# Plano de Gestão Proativa de Secas — Pedras Brancas (2025), Figure 5.5 (chosen scenario A): % of 456 hm³ per month
VM1 = [15, 14, 14, 13, 14, 14, 22, 21, 20, 19, 18, 17]
VM2 = [9, 8, 8, 7, 8, 8, 14, 14, 13, 12, 11, 10]
VM3 = [6, 6, 5, 5, 6, 6, 11, 10, 9, 8, 8, 7]
STATES = ["normal", "alerta", "seca", "seca_severa"]
STATE_LABEL = {"normal": "Normal", "alerta": "Alerta", "seca": "Seca", "seca_severa": "Seca severa"}
RELEASE_LS = {"normal": 415.0, "alerta": 290.0, "seca": 220.0, "seca_severa": 137.0}  # Figure 5.5 (Figure 5.6 shows 230 for Seca)
HUMAN_LS, QX_LS, OTHER_LS = 165.0, 140.0, 250.0  # Table 2.6: human supply (Quixadá 140, Juatama 10, SISAR 10, vila 5), multiple uses
PUMP_ALERT_HM3 = 11.0  # plan, sec. 2.3: operation of the floating intake compromised around 11 hm³ (2021–2022 experience)
OBS = {"date": "2026-12-11", "volumeHm3": 71.14, "pct": 15.60, "cota": 116.49,
       "source": "Portal Hidrológico do Ceará (COGERH), informado pela equipe em 11/12/2026 — a confirmar na fonte"}
LS_HM3D = 86400 / 1e9  # 1 L/s during one day in hm³
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "elnino2027")
LOW, OUT_FRAC = PREQ, 0.05  # below 10 mca: reduced pressure; below 5% of the requirement: no supply (interruption)


# ---------------------------------------------------------------- hydrology

@lru_cache(maxsize=1)
def derived_inflows() -> dict[int, list[float | None]]:
    """Monthly inflow (hm³) DERIVED from the observed SAR volumes: I = ΔV + equivalent evaporation + constant outflow of
    the dry-season fit (reservoir.fit). Only Jan–Jun is kept (the fit assumes no inflow in Jul–Dec, its residual there is
    noise); months with gaps are None."""
    f = R.fit()
    e, b = f["evapMmDay"] / 1000, f["constHm3d"]
    by = R.sar()["by"]
    keys = sorted(by)
    out = {}
    for y in range(2013, YEAR):
        row: list[float | None] = []
        for m in range(1, 7):
            ds = [d for d in keys if d.startswith(f"{y}-{m:02d}")]
            prev = [d for d in keys if d < f"{y}-{m:02d}-01"]
            if len(ds) < 20 or not prev or (date.fromisoformat(ds[0]) - date.fromisoformat(prev[-1])).days > 5:
                row.append(None)
                continue
            d0, d1 = prev[-1], ds[-1]
            v0, v1 = by[d0][1], by[d1][1]
            n = (date.fromisoformat(d1) - date.fromisoformat(d0)).days
            loss = sum(e * R.area_of(v0 + (v1 - v0) * k / n) + b for k in range(n))
            row.append(round(max(v1 - v0 + loss, 0.0), 3))
        out[y] = row
    return out


def climate(kind: str) -> dict:
    """Monthly inflow (hm³, Jan–Jun; Jul–Dec 0) of a climate scenario and where it comes from."""
    inf = derived_inflows()
    if kind == "referencia":
        med = [float(np.median([r[m] for r in inf.values() if r[m] is not None])) for m in range(6)]
        return {"monthly": [round(x, 3) for x in med] + [0.0] * 6, "label": "Referência climática 2027",
                "basis": f"mediana mensal das afluências DERIVADAS do SAR em {min(inf)}–{max(inf)} (jan–jun)",
                "nature": "derivado (série observada recente; inclui o ciclo de seca 2012–2017, portanto não é um ano úmido)"}
    if kind == "elnino":
        return {"monthly": [round(x or 0.0, 3) for x in inf[2016]] + [0.0] * 6, "label": "El Niño forte 2027 (análogo 2016)",
                "basis": "afluências DERIVADAS do SAR na quadra chuvosa de 2016 (após o El Niño forte 2015–2016, dentro da seca 2012–2017)",
                "nature": "hipotético (análogo histórico; não é previsão)"}
    raise ValueError(kind)


def outflow_fit() -> dict:
    f = R.fit()
    residual = max(f["constHm3d"] - RELEASE_LS["normal"] * LS_HM3D, 0.0)
    return {"evapMmDay": f["evapMmDay"], "constHm3d": f["constHm3d"], "residualHm3d": residual, "residualLs": residual / LS_HM3D}


def initial_volume() -> dict:
    """01/01/2027 ESTIMATED from the 11/12/2026 observation with the dry-season model (no inflow in December)."""
    o = outflow_fit()
    v = OBS["volumeHm3"]
    d0 = date.fromisoformat(OBS["date"])
    n = (date(YEAR, 1, 1) - d0).days
    for _ in range(n):
        v -= o["evapMmDay"] / 1000 * R.area_of(v) + o["constHm3d"]
    sar = R.latest()
    return {"volumeHm3": round(v, 3), "pct": round(100 * v / CAP, 2), "cota": round(R.cota_of(v), 2), "days": n, "nature": "estimado",
            "method": f"balanço de estação seca ({n} dias, evaporação equivalente {o['evapMmDay']} mm/dia e saída constante {o['constHm3d']} hm³/dia)",
            "from": OBS, "sarLatest": sar,
            "check": f"ANA SAR {sar['date']}: {sar['volumeHm3']} hm³ (capacidade de referência do SAR: {R.CAP} hm³; o plano usa {CAP:.0f} hm³)"}


def state_of(month: int, v: float) -> str:
    p = 100 * v / CAP
    i = month - 1
    return "normal" if p >= VM1[i] else "alerta" if p >= VM2[i] else "seca" if p >= VM3[i] else "seca_severa"


def allocation(state: str) -> dict:
    """Maximum allocation of the state with human supply first (Quixadá keeps its 140/165 share of the human part)."""
    tot = RELEASE_LS[state]
    human = min(HUMAN_LS, tot)
    return {"totalLs": tot, "humanLs": human, "quixadaLs": round(human * QX_LS / HUMAN_LS, 2), "otherHumanLs": round(human * (HUMAN_LS - QX_LS) / HUMAN_LS, 2),
            "multipleUsesLs": max(tot - human, 0.0), "multipleUsesCutPct": round(100 * (1 - max(tot - human, 0.0) / OTHER_LS), 1),
            "humanCutPct": round(100 * (1 - human / HUMAN_LS), 1)}


def combined(state: str, alloc_state: str) -> dict:
    """Human supply follows the reservoir's state (plan priority); multiple uses follow the (possibly anticipated) state."""
    h, m = allocation(state), allocation(alloc_state)
    return {**h, "multipleUsesLs": m["multipleUsesLs"], "multipleUsesCutPct": m["multipleUsesCutPct"], "totalLs": h["humanLs"] + m["multipleUsesLs"]}


def anticipated(st: str, month: int, v: float, o: dict) -> str:
    """State expected 90 days ahead with no inflow (anticipated allocation of scenario C), never milder than today's."""
    proj = v - 90 * (o["evapMmDay"] / 1000 * R.area_of(v) + RELEASE_LS[st] * LS_HM3D + o["residualHm3d"])
    return max(st, state_of(((month + 2) % 12) + 1, max(proj, 0)), key=STATES.index)


# ---------------------------------------------------------------- scenarios

MEASURES = [  # scenario C: each measure with its time to implement, progressive effect, limits and who would act
    {"id": "antecipacao", "name": "Gestão antecipada da alocação", "start": "2027-02-01", "rampDays": 0,
     "effect": "A Comissão Gestora adota, para os usos múltiplos, a alocação do estado previsto para 90 dias à frente (sem afluência), em vez de esperar o gatilho mensal; o abastecimento humano mantém a prioridade do plano.",
     "limits": "Reduz a oferta para irrigação e perenização antes do necessário se chover acima do previsto.", "who": "COGERH / Comissão Gestora / CSBH Banabuiú",
     "cost": "Sem custo de obra; custo social da restrição antecipada aos usos múltiplos (não quantificado)."},
    {"id": "perdas", "name": "Redução gradual de perdas físicas (pesquisa de vazamentos, reparo e gestão de pressão)", "start": "2027-02-01", "rampDays": 180, "lossCutPct": 15.0,
     "effect": "Perdas reais da rede reduzidas linearmente até 15% em 6 meses (fev–jul) e mantidas; atua sobre a demanda de perdas dos nós no EPANET.",
     "limits": "Meta de 15% em 6 meses é hipótese de planejamento (perdas SINISA 2024: 39% da produção); não é redução instantânea.", "who": "CAGECE",
     "cost": "Sem premissa de custo documentada no YbyGIS."},
    {"id": "demanda", "name": "Redução controlada de demanda (campanha de uso consciente e tarifa de contingência)", "start": "2027-03-01", "rampDays": 90, "demandCutPct": 5.0,
     "effect": "Consumo faturado reduzido gradualmente até 5% (mar–mai), por medida voluntária/tarifária; não confundir com consumo reprimido por falta de água.",
     "limits": "Adesão incerta; efeito hipotético.", "who": "CAGECE / Prefeitura / ARCE", "cost": "Campanha; sem premissa de custo documentada."},
]
NOT_INCLUDED = [
    {"name": "Poços na sede de Quixadá", "why": "Plano de Secas (Tab. 2.4): disponibilidade efetiva estimada de 2,4 L/s (≈ 1,5% da demanda), sem ligação à rede cadastrada no modelo."},
    {"name": "Açude Cedro", "why": "Situação atual e ligação ao sistema da sede não verificadas: fonte não considerada operacional."},
    {"name": "Falhas elétricas/mecânicas", "why": "Não introduzidas: o cenário B mantém a operação de referência (teste adicional parametrizável no editor de cenários)."},
]
SCENARIOS = {
    "B": {"name": "El Niño 2027 sem mitigação", "climate": "elnino", "measures": []},
    "C": {"name": "El Niño 2027 com mitigação", "climate": "elnino", "measures": [m["id"] for m in MEASURES]},
}


def ramp(start: str, days: int, pct: float, d: date) -> float:
    s = date.fromisoformat(start)
    if d < s:
        return 0.0
    return pct if days <= 0 else pct * min((d - s).days / days, 1.0)


def factors(measures: list[str], d: date) -> tuple[float, float]:
    """(consumption factor, real-loss factor) of the day."""
    by = {m["id"]: m for m in MEASURES}
    c = 1 - (ramp(by["demanda"]["start"], by["demanda"]["rampDays"], by["demanda"]["demandCutPct"], d) / 100 if "demanda" in measures else 0)
    lk = 1 - (ramp(by["perdas"]["start"], by["perdas"]["rampDays"], by["perdas"]["lossCutPct"], d) / 100 if "perdas" in measures else 0)
    return c, lk


# ---------------------------------------------------------------- EPANET month

@lru_cache(maxsize=1)
def base_model() -> tuple[str, str]:
    wn, emap = Q.build()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.inp")
        wntr.network.write_inpfile(wn, p, units="LPS", version=2.2)
        return open(p, encoding="utf-8").read(), json.dumps(emap)


def load(inp: str):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.inp")
        open(p, "w", encoding="utf-8").write(inp)
        return wntr.network.WaterNetworkModel(p)


def run_month(days: list[date], allowed_ls: list[float], heads: list[float], fac: list[tuple[float, float]], tanks0: dict[str, float], off: tuple[str, ...] = ()) -> dict:
    """EPANET over the days of one month: FCV-CAP setting per day, lake head per day, consumption and loss factors per day.
    `off`: links kept closed for the whole run (stress tests, e.g. a pump out of service); their controls are removed."""
    inp, emap_s = base_model()
    emap = json.loads(emap_s)
    wn = load(inp)
    n = len(days)
    op = wn.options.time
    op.duration, op.hydraulic_timestep, op.report_timestep, op.pattern_timestep = n * 86400, 900, 60, 3600
    # demand patterns of the month: 24 h profile × factor of the day; real losses constant × factor of the day
    made = {}
    for jn in wn.junction_name_list:
        for dm in wn.get_node(jn).demand_timeseries_list:
            base = dm.pattern_name
            leak = dm.category == LEAK_CATEGORY
            key = f"{base or 'none'}-{'L' if leak else 'C'}"
            if key not in made:
                mult = list(wn.get_pattern(base).multipliers) if base else [1.0]
                made[key] = f"M{len(made)}"
                wn.add_pattern(made[key], [mult[h % len(mult)] * (fac[k][1] if leak else fac[k][0]) for k in range(n) for h in range(24)])
            dm.pattern_name = made[key]
    res = wn.get_node("RES-PB")
    h0 = max(heads)
    res.base_head = h0
    wn.add_pattern("HEAD-PB", [heads[k] / h0 for k in range(n) for _ in range(24)])
    res.head_pattern_name = "HEAD-PB"
    for t, lv in tanks0.items():
        tk = wn.get_node(t)
        tk.init_level = min(max(lv, tk.min_level + 0.01), tk.max_level - 0.01)
    fcv = wn.get_link("FCV-CAP")
    for k, q in enumerate(allowed_ls):
        act = ControlAction(fcv, "status", LinkStatus.Closed) if q <= 0.01 else ControlAction(fcv, "setting", q / 1000)
        wn.add_control(f"CAP-D{k}", Control(SimTimeCondition(wn, "=", k * 86400), act))
        if q > 0.01 and k and allowed_ls[k - 1] <= 0.01:
            wn.add_control(f"CAP-O{k}", Control(SimTimeCondition(wn, "=", k * 86400), ControlAction(fcv, "status", LinkStatus.Active)))
    for lk in off:
        for cn in [c for c, ctl in wn.controls() if any(a.target()[0] is wn.get_link(lk) for a in ctl.actions())]:
            wn.remove_control(cn)
        wn.get_link(lk).initial_status = LinkStatus.Closed
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as d:
        r = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=os.path.join(d, "run"), version=2.2)
        rpt = open(os.path.join(d, "run.rpt"), encoding="utf-8", errors="replace").read() if os.path.exists(os.path.join(d, "run.rpt")) else ""
    P, D, H = r.node["pressure"], r.node["demand"], r.node["head"]
    Qf = r.link["flowrate"]
    tt = np.asarray(P.index, float)
    # trapezoid weights per instant (seconds), so that Σ w = duration
    w = np.zeros(len(tt))
    w[1:] += np.diff(tt) / 2
    w[:-1] += np.diff(tt) / 2
    day_of = np.minimum((tt // 86400).astype(int), n - 1)
    pstep = 3600

    def series(dm):
        m = np.asarray(wn.get_pattern(dm.pattern_name).multipliers, float)
        return dm.base_value * m[(tt // pstep).astype(int) % len(m)]

    sectors = {s[0]: k for k, s in Q.SECTORS.items()}
    sec = {sid: {"req": np.zeros(n), "dlv": np.zeros(n), "leakReq": np.zeros(n), "leak": np.zeros(n), "intH": np.zeros(n), "lowH": np.zeros(n),
                 "pmin": np.full(n, np.inf), "psum": np.zeros(n), "wsum": np.zeros(n)} for sid in sectors}
    tot_take = 0.0
    for jn in wn.junction_name_list:
        j = wn.get_node(jn)
        rc = sum((series(dm) for dm in j.demand_timeseries_list if dm.category != LEAK_CATEGORY), np.zeros(len(tt)))
        rl = sum((series(dm) for dm in j.demand_timeseries_list if dm.category == LEAK_CATEGORY), np.zeros(len(tt)))
        out = np.clip(D[jn].values, 0, None)
        tot_take += float(np.sum(out * w))
        sid = (emap.get(jn) or {}).get("sector")
        if sid not in sec or not (rc > 0).any():
            continue
        share = np.divide(rc, rc + rl, out=np.zeros_like(rc), where=(rc + rl) > 0)
        dem = out * share
        p = P[jn].values
        s = sec[sid]
        frac = np.divide(dem, rc, out=np.ones_like(rc), where=rc > 0)
        no = (p <= 0) | (frac < OUT_FRAC)
        low = (~no) & (p < LOW)
        wr = rc.mean()  # demand weight of the node (hours are demand-weighted per sector)
        for k in range(n):
            m = day_of == k
            s["req"][k] += float(np.sum(rc[m] * w[m]))
            s["dlv"][k] += float(np.sum(dem[m] * w[m]))
            s["leakReq"][k] += float(np.sum(rl[m] * w[m]))
            s["leak"][k] += float(np.sum((out - dem)[m] * w[m]))
            s["intH"][k] += wr * float(np.sum(w[m] * no[m])) / 3600
            s["lowH"][k] += wr * float(np.sum(w[m] * low[m])) / 3600
            s["pmin"][k] = min(s["pmin"][k], float(p[m].min()))
            s["psum"][k] += wr * float(np.sum(p[m] * w[m]))
            s["wsum"][k] += wr
    q = np.abs(Qf["FCV-CAP"].values)
    raw = [float(np.sum((q * w)[day_of == k])) for k in range(n)]  # m³ per day
    src = float(np.sum(np.clip(-D["RES-PB"].values, 0, None) * w))
    dtank = 0.0
    tanks1 = {}
    for t in wn.tank_name_list:
        tk = wn.get_node(t)
        lev = H[t].values - tk.elevation
        dtank += (lev[-1] - lev[0]) * math.pi * tk.diameter ** 2 / 4
        tanks1[t] = float(lev[-1])
    serious = [x for x in ("unbalanced", "disconnected", "cannot solve", "ill-conditioned") if x in rpt.lower()]
    for s in sec.values():
        s["pmean"] = s["psum"] / np.maximum(s["wsum"] * 86400, 1e-9)
        s["intH"] = s["intH"] / np.maximum(s["wsum"], 1e-9)
        s["lowH"] = s["lowH"] / np.maximum(s["wsum"], 1e-9)
    gap = 100 * (src - dtank - tot_take) / max(src, 1e-9)
    return {"rawM3": raw, "sectors": sec, "tanks": tanks1, "massGapPct": round(float(gap), 3), "sourceM3": round(src, 1), "tankDeltaM3": round(dtank, 1),
            "takenM3": round(tot_take, 1), "elapsedS": round(time.perf_counter() - t0, 2), "warnings": serious, "names": {sid: k for sid, k in sectors.items()}}


# ---------------------------------------------------------------- the year

def classify(served: float, int_h: float, low_h: float, valid: bool = True) -> str:
    """Daily class of a sector (documented thresholds): interruption >= 6 h or < 50% served -> 'interrupcao';
    < 95% served or any interruption -> 'comprometido'; < 99% or >= 2 h of low pressure -> 'restricao'; else 'adequado'."""
    if not valid:
        return "sem_dados"
    if int_h >= 6 or served < 50:
        return "interrupcao"
    if served < 95 or int_h > 0.25:
        return "comprometido"
    if served < 99 or low_h >= 2:
        return "restricao"
    return "adequado"


def simulate(key: str, progress=None) -> dict:
    sc = SCENARIOS[key]
    cl = climate(sc["climate"])
    o = outflow_fit()
    ini = initial_volume()
    v = ini["volumeHm3"]
    tanks = {"T-ETA-QX": 2.5, "R-QXD": 3.0}
    days_out, months = [], []
    n_sec = {s[0]: Q.counts()[k] for k, s in Q.SECTORS.items()}
    hab = Q.cagece()["derived"]["habPorLigacao"]
    for m in range(1, 13):
        nd = calendar.monthrange(YEAR, m)[1]
        ds = [date(YEAR, m, k) for k in range(1, nd + 1)]
        st = state_of(m, v)
        alloc_state = st
        if "antecipacao" in sc["measures"] and ds[0] >= date.fromisoformat(MEASURES[0]["start"]):
            alloc_state = anticipated(st, m, v, o)
        al = combined(st, alloc_state)
        inflow_d = cl["monthly"][m - 1] / nd
        fixed_d = (al["otherHumanLs"] + al["multipleUsesLs"]) * LS_HM3D + o["residualHm3d"]
        allowed, heads = daily_allowed(v, inflow_d, fixed_d, al["quixadaLs"], nd, o)
        fac = [factors(sc["measures"], d) for d in ds]
        hm = run_month(ds, allowed, heads, fac, tanks)
        tanks = hm["tanks"]
        valid = bool(not hm["warnings"] and abs(hm["massGapPct"]) <= 3)
        months.append({"month": m, "state": st, "allocationState": alloc_state, "allocation": al, "massGapPct": hm["massGapPct"], "valid": valid,
                       "warnings": hm["warnings"], "elapsedS": hm["elapsedS"], "startHm3": round(v, 3), "startPct": round(100 * v / CAP, 2),
                       "thresholdsPct": {"VM1": VM1[m - 1], "VM2": VM2[m - 1], "VM3": VM3[m - 1]}})
        for k, d in enumerate(ds):
            a = R.area_of(v)
            ev = o["evapMmDay"] / 1000 * a
            wq = hm["rawM3"][k] / 1e6
            nv = v + inflow_d - ev - wq - fixed_d
            short = 0.0
            if nv < 0:
                short, nv = -nv, 0.0
            secs = {}
            req = dlv = 0.0
            for sid, s in hm["sectors"].items():
                r_, d_ = s["req"][k], s["dlv"][k]
                req, dlv = req + r_, dlv + d_
                sv = 100 * d_ / r_ if r_ > 0 else 100.0
                secs[hm["names"][sid]] = {"reqM3": round(r_, 1), "dlvM3": round(d_, 1), "servedPct": round(sv, 2), "intH": round(float(s["intH"][k]), 2),
                                          "lowH": round(float(s["lowH"][k]), 2), "pMin": round(float(s["pmin"][k]), 2), "pMean": round(float(s["pmean"][k]), 2),
                                          "supplyH": round(24 - float(s["intH"][k]), 2), "cls": classify(sv, float(s["intH"][k]), float(s["lowH"][k]), valid),
                                          "connections": n_sec[sid], "population": round(n_sec[sid] * hab)}
            days_out.append({"date": d.isoformat(), "volumeHm3": round(nv, 4), "pct": round(100 * nv / CAP, 3), "cota": round(R.cota_of(nv), 2),
                             "inflowHm3": round(inflow_d, 5), "evapHm3": round(ev, 5), "withdrawQxHm3": round(wq, 6), "otherHm3": round(fixed_d - o["residualHm3d"], 6),
                             "residualHm3": round(o["residualHm3d"], 6), "unmetLakeHm3": round(short, 6), "allowedLs": allowed[k], "withdrawLs": round(hm["rawM3"][k] / 86.4, 2),
                             "state": st, "allocationState": alloc_state, "reqM3": round(req, 1), "dlvM3": round(dlv, 1), "deficitM3": round(max(req - dlv, 0), 1),
                             "servedPct": round(100 * dlv / req, 3) if req else 100.0, "sectors": secs, "valid": valid,
                             "consumptionFactor": fac[k][0], "lossFactor": fac[k][1]})
            v = nv
        if progress:
            progress(key, m)
    res = {"key": key, "name": sc["name"], "climate": cl, "initial": ini, "outflow": o, "days": days_out, "months": months, "tanksEnd": tanks,
           "measures": [m for m in MEASURES if m["id"] in sc["measures"]], "notIncluded": NOT_INCLUDED}
    res["indicators"] = indicators(res)
    res["extension"] = extension(res, cl)
    return res


Q_CAP_LS = 166.7  # intake/treatment nominal capacity of the model (FCV-CAP, FCV-ETA)


def daily_allowed(v: float, inflow_d: float, fixed_d: float, quixada_ls: float, n: int, o: dict) -> tuple[list[float], list[float]]:
    """Pre-pass with withdrawal = allocation: the lake level of each day (head of RES-PB) and the raw water the intake may
    take each day — the allocation, the installed capacity, and never more than the lake still holds (an empty lake gives 0)."""
    allowed, heads = [], []
    for _ in range(n):
        heads.append(R.cota_of(v))
        lake = max(v + inflow_d - o["evapMmDay"] / 1000 * R.area_of(v) - fixed_d, 0.0) / LS_HM3D
        allowed.append(round(max(min(quixada_ls, Q_CAP_LS, lake), 0.0), 2))
        v = max(v + inflow_d - o["evapMmDay"] / 1000 * R.area_of(v) - fixed_d - allowed[-1] * LS_HM3D, 0.0)
    return allowed, heads


def first(days: list[dict], cond) -> str | None:
    return next((d["date"] for d in days if cond(d)), None)


def indicators(res: dict) -> dict:
    ds = res["days"]
    req = sum(d["reqM3"] for d in ds)
    dlv = sum(d["dlvM3"] for d in ds)
    cum, worst, wk = 0.0, None, []
    for i in range(0, len(ds) - 6):
        w = ds[i:i + 7]
        r_ = sum(x["reqM3"] for x in w)
        sv = 100 * sum(x["dlvM3"] for x in w) / r_ if r_ else 100
        if worst is None or sv < worst[1]:
            worst = (w[0]["date"], sv)
    sec = {}
    for k in ds[0]["sectors"]:
        xs = [d["sectors"][k] for d in ds]
        r_ = sum(x["reqM3"] for x in xs)
        sec[k] = {"servedPct": round(100 * sum(x["dlvM3"] for x in xs) / r_, 2) if r_ else 100, "interruptionH": round(sum(x["intH"] for x in xs), 1),
                  "lowPressureH": round(sum(x["lowH"] for x in xs), 1), "daysInterrupted": sum(1 for x in xs if x["cls"] == "interrupcao"),
                  "daysCompromised": sum(1 for x in xs if x["cls"] in ("interrupcao", "comprometido")), "pMin": round(min(x["pMin"] for x in xs), 2),
                  "population": xs[0]["population"], "connections": xs[0]["connections"],
                  "firstInterruption": first(ds, lambda d, k=k: d["sectors"][k]["cls"] == "interrupcao")}
    # recovery: after the last day with a compromised sector, how many days until every sector is adequate again
    bad = [i for i, d in enumerate(ds) if any(s["cls"] in ("interrupcao", "comprometido") for s in d["sectors"].values())]
    rec = None
    if bad:
        i0 = bad[0]
        j = next((j for j in range(i0, len(ds)) if all(s["cls"] in ("adequado", "restricao") for s in ds[j]["sectors"].values()) and j > bad[-1]), None)
        rec = {"firstBadDay": ds[i0]["date"], "lastBadDay": ds[bad[-1]]["date"], "recoveredOn": ds[j]["date"] if j is not None else None}
    pop_aff = sum(s["population"] for s in sec.values() if s["daysCompromised"] > 0)
    st_change = [(d["date"], d["state"]) for i, d in enumerate(ds) if i == 0 or d["state"] != ds[i - 1]["state"]]
    vmin = min(ds, key=lambda d: d["volumeHm3"])
    return {
        "water": {"initialHm3": res["initial"]["volumeHm3"], "finalHm3": ds[-1]["volumeHm3"], "finalPct": ds[-1]["pct"], "minHm3": vmin["volumeHm3"], "minDate": vmin["date"],
                  "inflowHm3": round(sum(d["inflowHm3"] for d in ds), 3), "evapHm3": round(sum(d["evapHm3"] for d in ds), 3),
                  "withdrawQxHm3": round(sum(d["withdrawQxHm3"] for d in ds), 4), "otherHm3": round(sum(d["otherHm3"] for d in ds), 3),
                  "residualHm3": round(sum(d["residualHm3"] for d in ds), 3), "states": st_change,
                  "firstAlert": first(ds, lambda d: d["state"] != "normal"), "firstSeca": first(ds, lambda d: d["state"] in ("seca", "seca_severa")),
                  "firstSecaSevera": first(ds, lambda d: d["state"] == "seca_severa"), "firstPumpAlert": first(ds, lambda d: d["volumeHm3"] < PUMP_ALERT_HM3),
                  "operationalHm3": round(max(ds[-1]["volumeHm3"] - PUMP_ALERT_HM3, 0), 3)},
        "supply": {"requiredM3": round(req), "deliveredM3": round(dlv), "deficitM3": round(req - dlv), "servedPct": round(100 * dlv / req, 3) if req else 100,
                   "firstDeficit": first(ds, lambda d: d["servedPct"] < 99.5), "firstInterruption": first(ds, lambda d: any(s["cls"] == "interrupcao" for s in d["sectors"].values())),
                   "worstWeekStart": worst[0] if worst else None, "worstWeekServedPct": round(worst[1], 2) if worst else None,
                   "sectors": sec, "populationAffected": pop_aff, "recovery": rec,
                   "invalidMonths": [m["month"] for m in res["months"] if not m["valid"]],
                   "maxMassGapPct": max(abs(m["massGapPct"]) for m in res["months"])},
    }


def extension(res: dict, cl: dict, years: int = 3) -> dict:
    """CONDITIONAL extension after 31/12/2027 (balance only, no EPANET): the same climate repeated each year, plan allocation
    with Quixadá taking min(allocation, mean 2027 withdrawal). Dates are conditional to these hypotheses, not forecasts."""
    o = outflow_fit()
    ds = res["days"]
    v = ds[-1]["volumeHm3"]
    mean_qx = float(np.mean([d["withdrawLs"] for d in ds]))
    d = date(YEAR + 1, 1, 1)
    events = {"seca_severa": None, "pumpAlert": None, "empty": None, "quixadaCut": None}
    meas = SCENARIOS[res["key"]]["measures"]
    series = []
    while d < date(YEAR + 1 + years, 1, 1):
        m = d.month
        st = state_of(m, v)
        al = combined(st, anticipated(st, m, v, o) if "antecipacao" in meas else st)
        qx = min(al["quixadaLs"], mean_qx)
        nd = calendar.monthrange(d.year, m)[1]
        v = max(v + cl["monthly"][m - 1] / nd - o["evapMmDay"] / 1000 * R.area_of(v) - (qx + al["otherHumanLs"] + al["multipleUsesLs"]) * LS_HM3D - o["residualHm3d"], 0.0)
        if st == "seca_severa" and not events["seca_severa"]:
            events["seca_severa"] = d.isoformat()
        if al["quixadaLs"] < QX_LS - 0.5 and not events["quixadaCut"]:
            events["quixadaCut"] = d.isoformat()
        if v < PUMP_ALERT_HM3 and not events["pumpAlert"]:
            events["pumpAlert"] = d.isoformat()
        if v <= 0 and not events["empty"]:
            events["empty"] = d.isoformat()
        if d.day == 1:
            series.append({"date": d.isoformat(), "volumeHm3": round(v, 3), "state": st})
        d += timedelta(days=1)
    return {"until": (date(YEAR + 1 + years, 1, 1) - timedelta(days=1)).isoformat(), "events": events, "monthly": series, "meanQuixadaLs": round(mean_qx, 2),
            "nature": "extensão CONDICIONAL: mesmo clima repetido a cada ano, balanço sem EPANET; não é previsão"}


def compare(b: dict, c: dict) -> dict:
    """Benefits of C over B (same climate and initial state). Savings come from lower REQUIRED water (losses, conservation)
    and from the allocation, never from water that simply was not delivered."""
    ib, ic = b["indicators"], c["indicators"]
    days = lambda x: None if not x else (date.fromisoformat(x) - date(YEAR, 1, 1)).days  # noqa: E731
    eb, ec = b["extension"]["events"], c["extension"]["events"]
    gain = {k: (days(ec[k]) - days(eb[k])) if eb[k] and ec[k] else None for k in eb}
    return {"volumePreservedHm3": round(ic["water"]["finalHm3"] - ib["water"]["finalHm3"], 3),
            "requiredReductionM3": round(ib["supply"]["requiredM3"] - ic["supply"]["requiredM3"]),
            "withdrawalReductionHm3": round(ib["water"]["withdrawQxHm3"] - ic["water"]["withdrawQxHm3"], 4),
            "otherUsesReductionHm3": round(ib["water"]["otherHm3"] - ic["water"]["otherHm3"], 3),
            "interruptionHoursAvoided": round(sum(s["interruptionH"] for s in ib["supply"]["sectors"].values()) - sum(s["interruptionH"] for s in ic["supply"]["sectors"].values()), 1),
            "deficitAvoidedM3": round(ib["supply"]["deficitM3"] - ic["supply"]["deficitM3"]),
            "autonomyGainDays": gain, "eventsB": eb, "eventsC": ec,
            "note": "Economia = redução da água requerida (perdas e consumo) e da alocação; consumo reprimido por falta de água não é contado como economia."}


SOURCES = [
    {"id": "sar", "name": "ANA — Sistema de Acompanhamento de Reservatórios (SAR), reservatório 12323 Pedras Brancas", "url": "https://www.ana.gov.br/sar0/Medicao",
     "period": "2002–2026-11-30 (diário)", "units": "cota (m), volume (hm³)", "nature": "medido", "use": "volume inicial de referência, curva cota–volume–área, afluências e saídas derivadas"},
    {"id": "cogerh-obs", "name": "Portal Hidrológico do Ceará (COGERH) — 11/12/2026: 71,14 hm³, 15,60%, cota 116,49 m", "url": "https://www.hidro.ce.gov.br/",
     "period": "2026-12-11", "units": "hm³, %, m", "nature": "medido (informado pela equipe; a confirmar)", "use": "ponto de partida; 01/01/2027 estimado"},
    {"id": "plano", "name": "COGERH — Plano de Gestão Proativa de Secas, Hidrossistema Pedras Brancas (2025)",
     "url": "https://www.cogerh.com.br/wp-content/uploads/planosgestaodesecas/PLANO%20DE%20GEST%C3%83O%20PROATIVA%20DE%20SECAS%20-%20HIDROSSISTEMA%20PEDRAS%20BRANCAS.pdf",
     "period": "2025", "units": "% de 456 hm³, L/s", "nature": "documento oficial",
     "use": "curvas guia VM1–VM3 (Fig. 5.5), vazões por estado 415/290/220/137 L/s, demandas (Tab. 2.6: humano 165, Quixadá 140, usos múltiplos 250 L/s), alerta de bombeamento ~11 hm³ (sec. 2.3), capacidade 456 hm³ (batimetria 2015), poços 2,4 L/s (Tab. 2.4)"},
    {"id": "sinisa", "name": "SINISA 2024 — CAGECE, sede de Quixadá", "url": "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa",
     "period": "2024", "units": "1 000 m³/ano → L/s médios", "nature": "declarado", "use": "consumo, perdas reais, exportação, ligações, habitantes por ligação"},
    {"id": "cagece", "name": "CAGECE — Relatório de prestação de contas de Quixadá 2025", "url": "https://www.cagece.com.br/relatorios/relatorio-de-prestacao-de-contas-quixada-2025/",
     "period": "2025", "units": "—", "nature": "não incorporado", "use": "continuidade/reclamações não extraídas nesta versão (pendência de validação)"},
    {"id": "funceme", "name": "FUNCEME — chuvas e prognósticos", "url": "https://www.funceme.br/", "period": "—", "units": "mm", "nature": "não incorporado",
     "use": "precipitação não usada diretamente: as afluências vêm do SAR (a relação chuva–afluência não é linear)"},
]


def stress(res: dict) -> dict | None:
    """Additional, explicitly parameterised test: the first month of Seca severa of the conditional extension run in EPANET
    with the plan's allocation for Quixadá in that state (137 L/s × 140/165), the scenario's measures at full effect and
    the town tanks as they ended 2027. It shows what the 2028 cut would mean for the network; not part of the 2027 run."""
    ev = res["extension"]["events"]["seca_severa"]
    if not ev:
        return None
    d0 = date.fromisoformat(ev)
    nd = calendar.monthrange(d0.year, d0.month)[1]
    ds = [date(d0.year, d0.month, k) for k in range(1, nd + 1)]
    v = next((x["volumeHm3"] for x in res["extension"]["monthly"] if x["date"] == ev), None) or res["days"][-1]["volumeHm3"]
    q = allocation("seca_severa")["quixadaLs"]
    fac = factors(SCENARIOS[res["key"]]["measures"], date(YEAR, 12, 31))
    hm = run_month(ds, [q] * nd, [R.cota_of(v)] * nd, [fac] * nd, res["tanksEnd"])
    secs = {}
    req = dlv = 0.0
    for sid, s_ in hm["sectors"].items():
        r_, d_ = float(s_["req"].sum()), float(s_["dlv"].sum())
        req, dlv = req + r_, dlv + d_
        secs[hm["names"][sid]] = {"servedPct": round(100 * d_ / r_, 2) if r_ else 100, "intHPerDay": round(float(s_["intH"].mean()), 2), "lowHPerDay": round(float(s_["lowH"].mean()), 2)}
    return {"month": ev[:7], "quixadaLs": q, "volumeHm3": round(v, 2), "servedPct": round(100 * dlv / req, 2) if req else 100, "deficitM3": round(req - dlv),
            "sectors": secs, "massGapPct": hm["massGapPct"], "valid": bool(not hm["warnings"] and abs(hm["massGapPct"]) <= 3), "factors": fac,
            "nature": "teste adicional parametrizado (extensão condicional), não faz parte da série de 2027"}


def _plain(o):
    return o.item() if hasattr(o, "item") else str(o)  # numpy scalars -> Python


def path(key: str) -> str:
    return os.path.join(OUT, f"{key}.json")


def run_all(progress=None) -> dict:
    os.makedirs(OUT, exist_ok=True)
    out = {}
    for k in SCENARIOS:
        out[k] = simulate(k, progress)
    meta = {"generatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"), "comparisonBC": compare(out["B"], out["C"]), "sources": SOURCES,
            "stressSecaSevera": {k: stress(out[k]) for k in ("B", "C")},
            "plan": {"VM1": VM1, "VM2": VM2, "VM3": VM3, "releaseLs": RELEASE_LS, "humanLs": HUMAN_LS, "quixadaLs": QX_LS, "multipleUsesLs": OTHER_LS,
                     "capacityHm3": CAP, "pumpAlertHm3": PUMP_ALERT_HM3},
            "method": __doc__}
    for k, r in out.items():
        json.dump(r, open(path(k), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"), default=_plain)
    json.dump(meta, open(path("meta"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"), default=_plain)
    return {"meta": meta, **out}


# ---------------------------------------------------------------- API (precomputed results; a new run can be started)

import threading  # noqa: E402

from fastapi import APIRouter, HTTPException  # noqa: E402

router = APIRouter(prefix="/api/elnino", tags=["El Niño 2027 — segurança hídrica"])
_job = {"running": False, "progress": None, "error": None}


def _load(key: str) -> dict:
    p = path(key)
    if not os.path.exists(p):
        raise HTTPException(404, "Resultados ainda não calculados: execute a simulação (POST /api/elnino/run).")
    return json.load(open(p, encoding="utf-8"))


@router.get("")
def overview():
    meta = _load("meta")
    out = {"meta": meta, "precomputed": True, "job": _job,
           "sectors": {k: {"id": s[0], "name": s[1], "bbox": s[2]} for k, s in Q.SECTORS.items()},  # same box as the sector asset
           "scenarios": {}}
    for k in SCENARIOS:
        r = _load(k)
        out["scenarios"][k] = {"name": r["name"], "climate": r["climate"], "indicators": r["indicators"], "extension": r["extension"], "measures": r["measures"],
                               "initial": r["initial"], "months": r["months"]}
    return out


@router.get("/monitor")
def monitor():
    """Monitoring of the source: last ANA SAR measurement, the COGERH value informed by the team, the drought-plan state
    of the current month and the monthly mean volume of the last 36 months next to the guide curves (% of 456 hm³)."""
    sar = R.sar()
    last = R.latest()
    by_month: dict[str, list[float]] = {}
    for d_, _, vol, _ in sar["series"]:
        if vol is not None:
            by_month.setdefault(d_[:7], []).append(vol)
    months = sorted(by_month)[-36:]
    today = date.today()
    ref = OBS if OBS["date"] >= last["date"] else {**last, "source": sar["source"]}
    rel = lambda v: round(100 * v / CAP, 2)  # noqa: E731
    return {
        "last": {**last, "pctPlan": rel(last["volumeHm3"]), "source": sar["source"], "nature": "medido"},
        "informed": {**OBS, "nature": "medido (a confirmar)"},
        "state": {"month": today.month, "state": state_of(today.month, ref["volumeHm3"]), "basis": ref["date"],
                  "curves": {"VM1": VM1[today.month - 1], "VM2": VM2[today.month - 1], "VM3": VM3[today.month - 1]},
                  "releaseLs": RELEASE_LS[state_of(today.month, ref["volumeHm3"])]},
        "monthly": [{"month": m, "volumeHm3": round(sum(by_month[m]) / len(by_month[m]), 3), "pct": rel(sum(by_month[m]) / len(by_month[m])),
                     "VM1": VM1[int(m[5:]) - 1], "VM2": VM2[int(m[5:]) - 1], "VM3": VM3[int(m[5:]) - 1]} for m in months],
        "capacityHm3": CAP, "pumpAlertHm3": PUMP_ALERT_HM3,
        "note": "Percentuais sobre 456 hm³ (batimetria de 2015, usada pelo Plano de Gestão Proativa de Secas); a ANA SAR usa 434,04 hm³.",
    }


@router.get("/{key}")
def scenario(key: str):
    if key not in SCENARIOS:
        raise HTTPException(404, "Cenário inexistente (A, B ou C).")
    return _load(key)


@router.post("/run", status_code=202)
def start_run():
    if _job["running"]:
        return _job

    def work():
        _job.update(running=True, error=None, progress=None)
        try:
            run_all(lambda k, m: _job.update(progress=f"{k}: mês {m}/12"))
        except Exception as e:  # reported, never hidden
            _job["error"] = str(e)[:500]
        finally:
            _job["running"] = False

    threading.Thread(target=work, daemon=True).start()
    return {**_job, "running": True}
