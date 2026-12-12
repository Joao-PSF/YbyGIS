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
from wntr.network.controls import AndCondition, Control, ControlAction, Rule, SimTimeCondition, ValueCondition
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
HUMAN_LS, QX_LS, OTHER_LS = 165.0, 140.0, 250.0  # Table 2.6: human supply (Quixadá 140, Juatama 10, SISAR 10, vila 5), multiple uses
# Chosen scenario A (item 5.3.1, Table 5.2 "Racionamento 1" with the plenary adjustments): cut of the non-priority uses
# (Tipo I) and of the priority/human supply (Tipo II) in each state. Seca = 165 + 250 × 0.26 = 230 L/s, as in Figure 5.6.
# (An earlier reading of the Figure 5.5 image gave 290/220/137 L/s; the text and Table 5.2 are the reference.)
CUT_OTHER = {"normal": 0.0, "alerta": 0.47, "seca": 0.74, "seca_severa": 1.0}
CUT_HUMAN = {"normal": 0.0, "alerta": 0.0, "seca": 0.0, "seca_severa": 0.09}
RELEASE_LS = {k: round(HUMAN_LS * (1 - CUT_HUMAN[k]) + OTHER_LS * (1 - CUT_OTHER[k]), 2) for k in CUT_OTHER}  # 415, 297.5, 230, 150.15
PUMP_ALERT_HM3 = 11.0  # plan, sec. 2.3: operation of the floating intake compromised around 11 hm³ (2021–2022 experience)
OBS = {"date": "2026-12-11", "volumeHm3": 71.14, "pct": 15.60, "cota": 116.49,
       "source": "Portal Hidrológico do Ceará (COGERH), informado pela equipe em 11/12/2026 — a confirmar na fonte"}
LS_HM3D = 86400 / 1e9  # 1 L/s during one day in hm³
OUT = os.path.join(os.path.dirname(__file__), "..", "data", "elnino2027")
LOW, OUT_FRAC = PREQ, 0.05  # below 10 mca: reduced pressure; below 5% of the requirement: no supply (interruption)


# ---------------------------------------------------------------- hydrology

@lru_cache(maxsize=1)
def derived_inflows() -> dict[int, list[float | None]]:
    """Monthly inflow (hm³) DERIVED from the observed SAR volumes: I = ΔV + equivalent evaporation + outflow, with the
    outflow of the plan state at the start of that month (allocation of the state + non-allocated residual) — the same
    outflow the scenarios apply, so replaying a year with its own inflows reproduces its volumes and no recharge is created
    (the former constant outflow of the dry-season fit equals the Normal state and overstated the inflow of drought years:
    2016 went from 13.10 to 11.26 hm³). Only Jan–Jun is kept; months with gaps are None; no month needed clipping."""
    f = R.fit()
    e = f["evapMmDay"] / 1000
    resid = max(f["constHm3d"] - RELEASE_LS["normal"] * LS_HM3D, 0.0)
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
            b = RELEASE_LS[state_of(m, v0)] * LS_HM3D + resid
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
    """Maximum allocation of the state (Table 5.2): human supply cut only in Seca severa (−9%); Quixadá keeps its 140/165 share."""
    tot = RELEASE_LS[state]
    human = HUMAN_LS * (1 - CUT_HUMAN[state])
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
    {"id": "reservacao", "name": "Operação estratégica do reservatório da cidade (R-QXD)", "start": "2027-03-01", "rampDays": 0, "eeatStartLevelM": 4.8,
     "effect": "A elevatória de água tratada (EEAT) passa a religar com o reservatório abaixo de 4,8 m (antes 3,0 m), mantendo-o mais cheio antes dos picos de consumo; não acrescenta água ao sistema.",
     "limits": "Mais horas de bombeamento (energia); não compensa falta de água bruta. Nível de religamento é hipótese operacional.", "who": "CAGECE",
     "cost": "Ajuste de automação; custo de energia não quantificado."},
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
    """(consumption factor, physical-loss factor) of the day. The reference demand is never reduced (factor 1)."""
    by = {m["id"]: m for m in MEASURES}
    lk = 1 - (ramp(by["perdas"]["start"], by["perdas"]["rampDays"], by["perdas"]["lossCutPct"], d) / 100 if "perdas" in measures else 0)
    return 1.0, lk


def eeat_level(measures: list[str], d: date) -> float | None:
    by = {m["id"]: m for m in MEASURES}
    return by["reservacao"]["eeatStartLevelM"] if "reservacao" in measures and d >= date.fromisoformat(by["reservacao"]["start"]) else None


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


def run_month(days: list[date], allowed_ls: list[float], heads: list[float], fac: list[tuple[float, float]], tanks0: dict[str, float], off: tuple[str, ...] = (),
              eeat_start: list[float | None] | None = None) -> dict:
    """EPANET over the days of one month: FCV-CAP setting per day, lake head per day, consumption and loss factors per day.
    `off`: links kept closed for the whole run (stress tests, e.g. a pump out of service); their controls are removed."""
    inp, emap_s = base_model()
    emap = json.loads(emap_s)
    wn = load(inp)
    n = len(days)
    op = wn.options.time
    op.duration, op.hydraulic_timestep, op.report_timestep, op.pattern_timestep = n * 86400, 900, 60, 3600
    # demand patterns of the month: 24 h profile × factor of the day; real losses constant × factor of the day
    # SINISA losses split: the apparent share is consumed by the population (required demand), only the rest leaks
    cm, lm = consumer_multipliers()
    made = {}
    for jn in wn.junction_name_list:
        for dm in wn.get_node(jn).demand_timeseries_list:
            base = dm.pattern_name
            leak = dm.category == LEAK_CATEGORY
            kind = "L" if leak else "X" if jn == "EXPORTACAO" else "C"
            key = f"{base or 'none'}-{kind}"
            if key not in made:
                mult = list(wn.get_pattern(base).multipliers) if base else [1.0]
                made[key] = f"M{len(made)}"
                f = (lambda k: fac[k][1] * lm) if leak else (lambda k: 1.0) if kind == "X" else (lambda k: fac[k][0] * cm)
                wn.add_pattern(made[key], [mult[h % len(mult)] * f(k) for k in range(n) for h in range(24)])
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
    if eeat_start and any(eeat_start):  # strategic operation of R-QXD: the booster restarts at a higher level from that day on
        k0 = next(k for k, x in enumerate(eeat_start) if x)
        tank, well, eeat = wn.get_node("R-QXD"), wn.get_node("T-ETA-QX"), wn.get_link("EEAT")
        wn.add_control("EEAT-ESTRATEGICO", Rule(AndCondition(AndCondition(ValueCondition(tank, "level", "<", eeat_start[k0]), ValueCondition(well, "level", ">", 1.5)),
                                                             SimTimeCondition(wn, ">=", k0 * 86400)),
                                                [ControlAction(eeat, "status", LinkStatus.Open)], name="EEAT-ESTRATEGICO"))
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
                 "pmin": np.full(n, np.inf), "psum": np.zeros(n), "wsum": np.zeros(n), "hreq": np.zeros(len(tt)), "hdlv": np.zeros(len(tt))} for sid in sectors}
    tot_take = tot_req = 0.0
    take_day = np.zeros(n)
    for jn in wn.junction_name_list:
        j = wn.get_node(jn)
        rc = sum((series(dm) for dm in j.demand_timeseries_list if dm.category != LEAK_CATEGORY), np.zeros(len(tt)))
        rl = sum((series(dm) for dm in j.demand_timeseries_list if dm.category == LEAK_CATEGORY), np.zeros(len(tt)))
        out = np.clip(D[jn].values, 0, None)
        tot_take += float(np.sum(out * w))
        take_day += np.bincount(day_of, weights=out * w, minlength=n)[:n]
        tot_req += float(np.sum((rc + rl) * w))
        sid = (emap.get(jn) or {}).get("sector")
        if sid not in sec or not (rc > 0).any():
            continue
        share = np.divide(rc, rc + rl, out=np.zeros_like(rc), where=(rc + rl) > 0)
        p = P[jn].values
        dem = np.where(p > 0, out * share, 0.0)  # no water is counted as delivered at a node without pressure
        s = sec[sid]
        frac = np.divide(dem, rc, out=np.ones_like(rc), where=rc > 0)
        no = (p <= 0) | (frac < OUT_FRAC)
        low = (~no) & (p < LOW)
        wr = rc.mean()  # demand weight of the node (hours are demand-weighted per sector)
        s["hreq"] += rc * w
        s["hdlv"] += dem * w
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
    raw = [float(np.sum((q * w)[day_of == k])) for k in range(n)]  # m³ per day (useful flow after the ETA process water)
    per_day = lambda x: [float(np.sum((np.clip(x, 0, None) * w)[day_of == k])) for k in range(n)]  # noqa: E731
    treated, to_town, export = per_day(Qf["FCV-ETA"].values), per_day(Qf["ADU-AT"].values), per_day(D["EXPORTACAO"].values)
    hour_of = (tt // 3600).astype(int)
    for s in sec.values():  # hours (bitmask per day) in which the sector got < OUT_FRAC of its requirement
        s["hourMask"] = []
        for k in range(n):
            bits = 0
            for h in range(24):
                m = hour_of == k * 24 + h
                if m.any() and s["hreq"][m].sum() > 0 and s["hdlv"][m].sum() < OUT_FRAC * s["hreq"][m].sum():
                    bits |= 1 << h
            s["hourMask"].append(bits)
    src_w = np.clip(-D["RES-PB"].values, 0, None) * w
    src = float(np.sum(src_w))
    src_day = np.bincount(day_of, weights=src_w, minlength=n)[:n]
    edges = [int(np.searchsorted(tt, k * 86400)) for k in range(n)] + [len(tt) - 1]
    dtank = 0.0
    dtank_day = np.zeros(n)
    tanks1 = {}
    for t in wn.tank_name_list:
        tk = wn.get_node(t)
        lev = H[t].values - tk.elevation
        a = math.pi * tk.diameter ** 2 / 4
        dtank += (lev[-1] - lev[0]) * a
        dtank_day += np.array([(lev[edges[k + 1]] - lev[edges[k]]) * a for k in range(n)])
        tanks1[t] = float(lev[-1])
    # EPANET can report outflow from an empty tank under heavy deficit (more water delivered than entered). That water does
    # not exist: each day, the excess over (source + tank drawdown) is removed from the deliveries, pro rata to the sectors.
    artificial = np.clip(take_day - (src_day - dtank_day), 0, None)
    for k in range(n):
        if artificial[k] <= 0 or take_day[k] <= 0:
            continue
        tot_dlv = sum(s["dlv"][k] for s in sec.values())
        cut = artificial[k] * tot_dlv / take_day[k]  # the consumers' share of the reported outflow
        for s in sec.values():
            if tot_dlv > 0:
                s["dlv"][k] = max(s["dlv"][k] - cut * s["dlv"][k] / tot_dlv, 0.0)
    # numerical failures invalidate the run; "disconnected" is physical here: the topology is connected when every link is
    # open, so a disconnection only comes from closed links (intake closed, empty tank stopping a pump, a unit out of service)
    serious = [x for x in ("unbalanced", "cannot solve", "ill-conditioned") if x in rpt.lower()]
    disconnected = rpt.lower().count("disconnected")
    for s in sec.values():
        s["pmean"] = s["psum"] / np.maximum(s["wsum"] * 86400, 1e-9)
        s["intH"] = s["intH"] / np.maximum(s["wsum"], 1e-9)
        s["lowH"] = s["lowH"] / np.maximum(s["wsum"], 1e-9)
    # relative to the largest volume involved: with the source closed, the tanks are the only supply
    gap = 100 * (src - dtank - tot_take) / max(src, abs(dtank), tot_take, 0.01 * tot_req, 1.0)
    return {"artificialM3": [round(float(x), 1) for x in artificial], "rawM3": raw, "treatedM3": treated, "toTownM3": to_town, "exportM3": export, "sectors": sec, "tanks": tanks1, "massGapPct": round(float(gap), 3), "sourceM3": round(src, 1), "tankDeltaM3": round(dtank, 1),
            "takenM3": round(tot_take, 1), "elapsedS": round(time.perf_counter() - t0, 2), "warnings": serious, "disconnectedReports": disconnected, "names": {sid: k for sid, k in sectors.items()}}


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


def simulate(key: str, progress=None, climate_override: list[float] | None = None, op: dict | None = None) -> dict:
    """365 days: daily balance + EPANET per month. `climate_override` (monthly inflows) and `op` (operable-volume
    hypothesis) are only for the internal consistency tests and the sensitivity analysis."""
    sc = SCENARIOS[key]
    cl = climate(sc["climate"]) if climate_override is None else {"monthly": climate_override, "label": "teste", "basis": "teste interno", "nature": "hipotético"}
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
        allowed, heads = daily_allowed(v, inflow_d, fixed_d, al["quixadaLs"], nd, o, op)
        fac = [factors(sc["measures"], d) for d in ds]
        # the intake takes raw water; ETA_LOSS of it is process water, the rest reaches the treated side (FCV setting)
        hm = run_month(ds, [a * (1 - ETA_LOSS) for a in allowed], heads, fac, tanks, eeat_start=[eeat_level(sc["measures"], d) for d in ds])
        tanks = hm["tanks"]
        valid = bool(not hm["warnings"] and abs(hm["massGapPct"]) <= 3)  # strict: EPANET within the 3% mass tolerance
        usable = not hm["warnings"]  # no numerical failure; deliveries already corrected for artificial tank water
        months.append({"month": m, "state": st, "allocationState": alloc_state, "allocation": al, "massGapPct": hm["massGapPct"], "valid": valid, "usable": usable,
                       "artificialRemovedM3": round(sum(hm["artificialM3"])),
                       "warnings": hm["warnings"], "elapsedS": hm["elapsedS"], "startHm3": round(v, 3), "startPct": round(100 * v / CAP, 2),
                       "thresholdsPct": {"VM1": VM1[m - 1], "VM2": VM2[m - 1], "VM3": VM3[m - 1]}})
        for k, d in enumerate(ds):
            a = R.area_of(v)
            ev = o["evapMmDay"] / 1000 * a
            wq = hm["rawM3"][k] / (1 - ETA_LOSS) / 1e6  # raw withdrawn = useful flow + ETA process water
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
                                          "supplyH": round(24 - float(s["intH"][k]), 2), "cls": classify(sv, float(s["intH"][k]), float(s["lowH"][k]), usable),
                                          "connections": n_sec[sid], "population": round(n_sec[sid] * hab)}
            days_out.append({"date": d.isoformat(), "volumeHm3": round(nv, 4), "pct": round(100 * nv / CAP, 3), "cota": round(R.cota_of(nv), 2),
                             "inflowHm3": round(inflow_d, 5), "evapHm3": round(ev, 5), "withdrawQxHm3": round(wq, 6), "otherHm3": round(fixed_d - o["residualHm3d"], 6),
                             "residualHm3": round(o["residualHm3d"], 6), "unmetLakeHm3": round(short, 6), "allowedLs": allowed[k], "withdrawLs": round(hm["rawM3"][k] / (1 - ETA_LOSS) / 86.4, 2),
                             "capturedM3": round(hm["rawM3"][k] / (1 - ETA_LOSS), 1), "processM3": round(hm["rawM3"][k] * ETA_LOSS / (1 - ETA_LOSS), 1),
                             "treatedM3": round(hm["treatedM3"][k], 1), "toTownM3": round(hm["toTownM3"][k], 1), "exportM3": round(hm["exportM3"][k], 1),
                             "operableFactor": round(operable(v, op), 3), "noWaterHours": {hm["names"][sid]: s["hourMask"][k] for sid, s in hm["sectors"].items()},
                             "state": st, "allocationState": alloc_state, "reqM3": round(req, 1), "dlvM3": round(dlv, 1), "deficitM3": round(max(req - dlv, 0), 1),
                             "servedPct": round(100 * dlv / req, 3) if req else 100.0, "sectors": secs, "valid": usable, "epanetWithinTolerance": valid,
                             "artificialRemovedM3": hm["artificialM3"][k],
                             "consumptionFactor": fac[k][0], "lossFactor": fac[k][1]})
            v = nv
        if progress:
            progress(key, m)
    res = {"key": key, "name": sc["name"], "climate": cl, "initial": ini, "outflow": o, "days": days_out, "months": months, "tanksEnd": tanks,
           "measures": [m for m in MEASURES if m["id"] in sc["measures"]], "notIncluded": NOT_INCLUDED}
    res["indicators"] = indicators(res)
    res["monthly"] = monthly_table(res)
    res["extension"] = extension(res, cl)
    return res


Q_CAP_LS = 166.7  # intake/treatment nominal capacity of the model (FCV-CAP, FCV-ETA)
# HYPOTHESES (literature / no official split), all in the sensitivity table of PROGRESS.md:
ETA_LOSS = 0.03  # ETA process water (filter backwash, sludge) as a fraction of the raw water; usual range 2–5%
APPARENT_SHARE = 0.35  # part of the SINISA losses (GTA1218, no split declared) that is apparent: consumed, not billed
# operable volume of the floating intake: full above 11 hm³ (the system operated down to 11.8 hm³ in Jan/2022; the plan's
# pumping alert), linear to zero at 3 hm³ (hypothesis: no observation below 11.8 hm³)
OPERABLE = {"vFullHm3": 11.0, "vZeroHm3": 3.0}


@lru_cache(maxsize=1)
def consumer_multipliers() -> tuple[float, float]:
    """Model nodes carry consumption + authorized unbilled (consumer) and all SINISA losses (leak). The apparent share of
    the losses is moved to the consumer side: same total, but it counts as water the population needs."""
    d = Q.cagece()["derived"]
    cons = d["consumoLs"] + d["autorizadoNaoFaturadoLs"]
    app_ = APPARENT_SHARE * d["perdasReaisLs"]
    return (cons + app_) / cons, 1 - APPARENT_SHARE


def operable(v: float, op: dict | None = None) -> float:
    op = OPERABLE if op is None else op
    if not op:
        return 1.0
    a, b = op["vZeroHm3"], op["vFullHm3"]
    return 1.0 if v >= b else 0.0 if v <= a else (v - a) / (b - a)


def daily_allowed(v: float, inflow_d: float, fixed_d: float, quixada_ls: float, n: int, o: dict, op: dict | None = None) -> tuple[list[float], list[float]]:
    """Pre-pass with withdrawal = allocation: the lake level of each day (head of RES-PB) and the raw water the intake may
    take each day — the allocation, the installed capacity, and never more than the lake still holds (an empty lake gives 0)."""
    allowed, heads = [], []
    for _ in range(n):
        heads.append(R.cota_of(v))
        lake = max(v + inflow_d - o["evapMmDay"] / 1000 * R.area_of(v) - fixed_d, 0.0) / LS_HM3D
        allowed.append(round(max(min(quixada_ls * operable(v, op), Q_CAP_LS, lake), 0.0), 2))  # authorized ∧ operable ∧ installed ∧ available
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
    for k in sec:  # longest continuous run of hours in which the whole sector had (almost) no water, across days and months
        best = run = 0
        for d in ds:
            for h in range(24):
                run = run + 1 if (d["noWaterHours"][k] >> h) & 1 else 0
                best = max(best, run)
        sec[k]["longestNoWaterH"] = best
        sec[k]["noWaterHours"] = sum(bin(d["noWaterHours"][k]).count("1") for d in ds)
    worst_day = min(ds, key=lambda d: d["servedPct"])
    months_tab = monthly_table(res)
    worst_month = min(months_tab, key=lambda m: m["servedPct"])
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
                   "firstRestriction": first(ds, lambda d: d["servedPct"] < 99.0 or any(s["cls"] != "adequado" for s in d["sectors"].values())),
                   "worstDay": {"date": worst_day["date"], "servedPct": worst_day["servedPct"]},
                   "worstMonth": {"month": worst_month["month"], "servedPct": worst_month["servedPct"]},
                   "longestNoWaterH": max(x["longestNoWaterH"] for x in sec.values()),
                   "interruptionHours": round(sum(x["interruptionH"] for x in sec.values()) / len(sec), 1),
                   "lowPressureHours": round(sum(x["lowPressureH"] for x in sec.values()) / len(sec), 1),
                   "invalidMonths": [m["month"] for m in res["months"] if not m["usable"]],
                   "monthsOutsideTolerance": [m["month"] for m in res["months"] if not m["valid"]],
                   "artificialRemovedM3": sum(m["artificialRemovedM3"] for m in res["months"]),
                   "maxMassGapPct": max(abs(m["massGapPct"]) for m in res["months"])},
    }


def monthly_table(res: dict) -> list[dict]:
    """The audit table: lake balance, supply chain and service per month (m³ unless stated; hours = mean of the sectors)."""
    out = []
    v0 = res["initial"]["volumeHm3"]
    for m in range(1, 13):
        ds = [d for d in res["days"] if int(d["date"][5:7]) == m]
        tot = lambda key: sum(d[key] for d in ds)  # noqa: E731
        req, dlv = tot("reqM3"), tot("dlvM3")
        n_sec = len(ds[0]["sectors"])
        out.append({"month": m, "startHm3": round(v0, 3), "inflowHm3": round(tot("inflowHm3"), 3), "evapHm3": round(tot("evapHm3"), 3),
                    "competingHm3": round(tot("otherHm3") + tot("residualHm3"), 3), "capturedM3": round(tot("capturedM3")), "processM3": round(tot("processM3")),
                    "treatedM3": round(tot("treatedM3")), "distributedM3": round(tot("toTownM3")), "exportM3": round(tot("exportM3")),
                    "requiredM3": round(req), "deliveredM3": round(dlv), "deficitM3": round(req - dlv), "endHm3": ds[-1]["volumeHm3"], "endCota": ds[-1]["cota"],
                    "interruptionH": round(sum(s["intH"] for d in ds for s in d["sectors"].values()) / n_sec, 1),
                    "lowPressureH": round(sum(s["lowH"] for d in ds for s in d["sectors"].values()) / n_sec, 1),
                    "servedPct": round(100 * dlv / req, 2) if req else 100.0, "state": ds[0]["state"], "operableFactorMin": min(d["operableFactor"] for d in ds)})
        v0 = ds[-1]["volumeHm3"]
    return out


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
            "table": {k: {"firstRestriction": x["supply"]["firstRestriction"], "firstInterruption": x["supply"]["firstInterruption"],
                          "worstDay": x["supply"]["worstDay"], "worstMonth": x["supply"]["worstMonth"], "longestNoWaterH": x["supply"]["longestNoWaterH"],
                          "deficitM3": x["supply"]["deficitM3"], "servedPct": x["supply"]["servedPct"], "interruptionHours": x["supply"]["interruptionHours"],
                          "sectorsAffected": [s for s, v in x["supply"]["sectors"].items() if v["daysCompromised"] > 0],
                          "minHm3": x["water"]["minHm3"], "minDate": x["water"]["minDate"]} for k, x in (("B", ib), ("C", ic))},
            "note": "Economia = redução das perdas físicas e da alocação aos usos concorrentes; a demanda de referência da população não é reduzida, e consumo reprimido por falta de água não é contado como economia."}


SOURCES = [
    {"id": "sar", "name": "ANA — Sistema de Acompanhamento de Reservatórios (SAR), reservatório 12323 Pedras Brancas", "url": "https://www.ana.gov.br/sar0/Medicao",
     "period": "2002–2026-11-30 (diário)", "units": "cota (m), volume (hm³)", "nature": "medido", "use": "volume inicial de referência, curva cota–volume–área, afluências e saídas derivadas"},
    {"id": "cogerh-obs", "name": "Portal Hidrológico do Ceará (COGERH) — 11/12/2026: 71,14 hm³, 15,60%, cota 116,49 m", "url": "https://www.hidro.ce.gov.br/",
     "period": "2026-12-11", "units": "hm³, %, m", "nature": "medido (informado pela equipe; a confirmar)", "use": "ponto de partida; 01/01/2027 estimado"},
    {"id": "plano", "name": "COGERH — Plano de Gestão Proativa de Secas, Hidrossistema Pedras Brancas (2025)",
     "url": "https://www.cogerh.com.br/wp-content/uploads/planosgestaodesecas/PLANO%20DE%20GEST%C3%83O%20PROATIVA%20DE%20SECAS%20-%20HIDROSSISTEMA%20PEDRAS%20BRANCAS.pdf",
     "period": "2025", "units": "% de 456 hm³, L/s", "nature": "documento oficial",
     "use": "curvas guia VM1–VM3 (Fig. 5.5), racionamento do cenário A escolhido (item 5.3.1, Tab. 5.2: usos não prioritários −47/−74/−100%, humano −9% em seca severa) ⇒ 415/297,5/230/150,2 L/s, demandas (Tab. 2.6: humano 165, Quixadá 140, usos múltiplos 250 L/s), alerta de bombeamento ~11 hm³ (sec. 2.3), capacidade 456 hm³ (batimetria 2015), poços 2,4 L/s (Tab. 2.4)"},
    {"id": "sinisa", "name": "SINISA 2024 — CAGECE, sede de Quixadá", "url": "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa",
     "period": "2024", "units": "1 000 m³/ano → L/s médios", "nature": "declarado", "use": "consumo, perdas reais, exportação, ligações, habitantes por ligação"},
    {"id": "cagece", "name": "CAGECE — Relatório de prestação de contas de Quixadá 2025", "url": "https://www.cagece.com.br/relatorios/relatorio-de-prestacao-de-contas-quixada-2025/",
     "period": "2025", "units": "—", "nature": "não incorporado", "use": "continuidade/reclamações não extraídas nesta versão (pendência de validação)"},
    {"id": "funceme", "name": "FUNCEME — chuvas e prognósticos", "url": "https://www.funceme.br/", "period": "—", "units": "mm", "nature": "não incorporado",
     "use": "precipitação não usada diretamente: as afluências vêm do SAR (a relação chuva–afluência não é linear)"},
]


def stress(res: dict) -> dict | None:
    """Additional, explicitly parameterised test: the first month of Seca severa of the conditional extension run in EPANET
    with the plan's allocation for Quixadá in that state (140 L/s − 9% = 127.4 L/s of raw water), the scenario's measures at full effect and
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
    meas = SCENARIOS[res["key"]]["measures"]
    hm = run_month(ds, [q * (1 - ETA_LOSS)] * nd, [R.cota_of(v)] * nd, [fac] * nd, res["tanksEnd"], eeat_start=[eeat_level(meas, date(YEAR, 12, 31))] * nd)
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
           "hypotheses": {"etaLoss": ETA_LOSS, "apparentShare": APPARENT_SHARE, "operable": OPERABLE, "pumpCurveMarginNote":
                          "a curva da bomba de captação do modelo tem folga: a cota baixa não limita a vazão; o limite físico é representado pelo volume operável"},
           "sectors": {k: {"id": s[0], "name": s[1], "bbox": s[2]} for k, s in Q.SECTORS.items()},  # same box as the sector asset
           "scenarios": {}}
    for k in SCENARIOS:
        r = _load(k)
        out["scenarios"][k] = {"name": r["name"], "climate": r["climate"], "indicators": r["indicators"], "extension": r["extension"], "measures": r["measures"],
                               "monthly": r.get("monthly", []),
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
