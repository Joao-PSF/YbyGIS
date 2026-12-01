"""Hydraulic scenarios beyond one day: period, day patterns, initial levels, scheduled events (failures, source
availability, pump schedules, drought evolution), demand projection, flood exposure, and the period indicators.

Definitions used by every indicator (units in brackets):
  - required volume  = ∫ consumer demand requested by the nodes dt                       [m³]  (real losses excluded)
  - delivered volume = ∫ consumer demand EPANET delivered (PDD) dt                         [m³]
  - unmet volume     = required − delivered                                                [m³]
  - served (period)  = delivered / required × 100                                          [%]   volumetric, integrated at
                       the computed step (1 min up to 72 h, 5 min for 7 and 30 days) with the trapezoid rule — not a mean of hourly percentages
  - real losses      = ∫ leakage demand delivered dt, reported apart                       [m³]
  - insufficient     = an instant where a demand node has p < 10 mca or receives < 99% of its demand
  - interruption     = an instant where a demand node receives < 5% of its demand
  - durations        = number of computed steps × step length                              [h]
Multi-day runs repeat the 24 h hourly pattern ("repetição assumida", not a forecast) unless day factors are given.
"""

import math
from datetime import date

import numpy as np
from wntr.network.base import LinkStatus
from wntr.network.controls import Control, ControlAction, SimTimeCondition

DURATIONS = {24: "24 horas", 72: "72 horas", 168: "7 dias", 720: "30 dias"}
WEEKDAY = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
LOW, OUT, SHORT = 10.0, 0.05, 0.99
HORIZONS = (1, 6, 12, 24, 36, 48, 60)  # months
EXPANSION_AREA = {"type": "Polygon", "coordinates": [[[-44.268, -2.4975], [-44.2595, -2.4975], [-44.2595, -2.4935], [-44.268, -2.4935], [-44.268, -2.4975]]]}


def fmt_h(h: float | None) -> str | None:
    if h is None:
        return None
    d, r = divmod(round(h * 60), 1440)
    return f"dia {d + 1}, {r // 60:02d}:{r % 60:02d}"


# ---------------------------------------------------------------- period and day patterns

def apply_period(wn, p: dict, changes: list[str], consumer_patterns: set[str]) -> int:
    dur = int(p.get("duration_h") or 24)
    if dur not in DURATIONS:
        raise ValueError(f"Duração não suportada: use {', '.join(DURATIONS.values())}.")
    o = wn.options.time
    o.duration = dur * 3600
    o.hydraulic_timestep = 15 * 60  # EPANET adds intermediate steps at control and tank events on its own
    o.pattern_timestep = 3600
    days = dur // 24
    wf = float(p.get("weekend_factor") or 1.0)
    df = [float(x) for x in (p.get("day_factors") or [])]
    start = date.fromisoformat(p["ref_date"]).weekday() if p.get("ref_date") else 0
    if days > 1 and (wf != 1.0 or df):
        f = []
        for d in range(days):
            k = df[d % len(df)] if df else 1.0
            if (start + d) % 7 >= 5:
                k *= wf
            f.append(k)
        for name in consumer_patterns:
            if not name or name not in wn.pattern_name_list:
                continue
            base = list(wn.get_pattern(name).multipliers)
            base = (base * (24 // len(base) + 1))[:24] if len(base) < 24 else base[:24]
            new = f"{name}-{days}d"
            if new not in wn.pattern_name_list:
                wn.add_pattern(new, [base[h] * f[d] for d in range(days) for h in range(24)])
            for _, j in wn.junctions():
                for dm in j.demand_timeseries_list:
                    if dm.pattern_name == name:
                        dm.pattern_name = new
        changes.append(f"Período de {DURATIONS[dur]} começando numa {WEEKDAY[start]}; fatores diários de consumo "
                       f"{', '.join(f'{x:.2f}' for x in f[:7])}{'…' if days > 7 else ''} (hipótese do cenário).")
    elif days > 1:
        changes.append(f"Período de {DURATIONS[dur]}: o padrão horário de 24 h se repete a cada dia (repetição assumida, não previsão).")
    for tid, lv in (p.get("tank_init") or {}).items():
        if tid in wn.tank_name_list:
            t = wn.get_node(tid)
            if not t.min_level <= float(lv) <= t.max_level:
                raise ValueError(f"Nível inicial de {tid} fora do intervalo {t.min_level}–{t.max_level} m.")
            t.init_level = float(lv)
            changes.append(f"Tanque {tid}: nível inicial {float(lv):.2f} m.")
    return dur


# ---------------------------------------------------------------- scheduled events

def initial_unavailable(p: dict, assets: dict, by_asset: dict) -> list[dict]:
    """Assets out of operation from the start (scenario switch or registered state), for the indicators."""
    out = []
    for aid, a in assets.items():
        on = ((p.get("assets") or {}).get(aid) or {}).get("on")
        if (a["attrs"] or {}).get("planejado") and on is not True:
            continue  # a planned asset that does not exist yet is not an "unavailable" asset
        if aid in by_asset and (on is False or (on is None and (a["attrs"] or {}).get("situacao") in ("desligado", "manutenção"))):
            out.append({"target": aid, "name": a["name"], "t_h": 0.0, "cause": "fora de operação desde o início"})
    return out


def asset_links(wn, by_asset: dict, aid: str):
    links = set(wn.link_name_list)
    els = [e for e in by_asset.get(aid, []) if e in links]
    fcvs = [e for e in els if wn.get_link(e).link_type == "Valve" and wn.get_link(e).valve_type == "FCV"]
    pumps = [e for e in els if wn.get_link(e).link_type == "Pump"]
    return fcvs, pumps, els


def expand_ramps(p: dict, dur: int, assets: dict, lims: dict) -> list[dict]:
    """Drought evolution: a source's availability goes linearly from its current limit to `end_ls`, one step a day."""
    out = []
    for r in p.get("source_ramps") or []:
        aid, end = r.get("asset"), r.get("end_ls")
        if aid not in assets or end is None:
            continue
        start = r.get("start_ls", lims.get(aid))
        if start is None:
            continue
        days = max(dur // 24, 1)
        for d in range(1, days + 1):
            out.append({"t_h": d * 24 - 24 if d > 1 else 0, "action": "capacity", "target": aid,
                        "value": round(start + (end - start) * d / days, 2), "source": "evolução da estiagem"})
    return out


def apply_events(wn, by_asset: dict, assets: dict, events: list[dict], dur: int, changes: list[str]) -> list[dict]:
    """Time controls (EPANET 'AT TIME'). Asset targets act on their flow-limit valve (or pumps when there is none);
    link targets on that link. Returns the scheduled unavailability, for the indicators."""
    links = set(wn.link_name_list)
    unavailable = []
    for k, e in enumerate(sorted(events, key=lambda x: float(x.get("t_h", 0)))):
        t = float(e.get("t_h", 0))
        if not 0 <= t <= dur:
            raise ValueError(f"Evento em {t} h fora do período simulado (0–{dur} h).")
        act, tgt, val = e.get("action"), e.get("target"), e.get("value")
        sec = int(round(t * 3600))
        if tgt in assets:
            fcvs, pumps, els = asset_links(wn, by_asset, tgt)
            name = assets[tgt]["name"]
        elif tgt in links:
            fcvs, pumps, els, name = [], [], [tgt], tgt
        else:
            raise ValueError(f"Evento com alvo desconhecido: {tgt}.")
        acts = []
        if act == "off":
            acts = [(lk, "status", LinkStatus.Closed) for lk in (fcvs or pumps or els)]
            unavailable.append({"target": tgt, "name": name, "t_h": t, "cause": e.get("source") or "evento programado"})
        elif act == "on":
            acts = [(lk, "status", LinkStatus.Open) for lk in pumps]
            acts += [(lk, "setting", wn.get_link(lk).initial_setting) for lk in fcvs] or [(lk, "status", LinkStatus.Open) for lk in els if not pumps]
        elif act == "capacity":
            if not fcvs or val is None:
                raise ValueError(f"{name}: a disponibilidade só pode ser programada em fontes com limite de produção (FCV).")
            acts = [(lk, "setting", max(float(val), 0) / 1000) for lk in fcvs]
        elif act in ("close", "open"):
            acts = [(lk, "status", LinkStatus.Closed if act == "close" else LinkStatus.Open) for lk in els]
        else:
            raise ValueError(f"Ação desconhecida: {act}.")
        for i, (lk, attr, v) in enumerate(acts):
            wn.add_control(f"EV{k:03d}-{i}", Control(SimTimeCondition(wn, "=", sec), ControlAction(wn.get_link(lk), attr, v)))
        label = {"off": "fora de operação", "on": "volta a operar", "capacity": f"disponibilidade {val} L/s", "close": "fechada", "open": "aberta"}[act]
        if e.get("source") != "evolução da estiagem" or t == 0:
            changes.append(f"{fmt_h(t)}: {name} {label}{' (' + e['source'] + ')' if e.get('source') else ''}.")
    return unavailable


# ---------------------------------------------------------------- demand projection

def projection_factors(proj: dict, sectors: dict[str, dict]) -> dict[str, dict]:
    """Conditional growth scenario (not a statistical forecast). sectors: {id: {name, demandLs, consumers}}.
    Returns per sector: multiplier on the existing consumption (k_unit), added demand placed by area (addLs) and counts."""
    months = int(proj.get("horizon_months") or 12)
    if months not in HORIZONS:
        raise ValueError("Horizonte não suportado: 1 mês, 6 meses ou 1 a 5 anos.")
    y = months / 12
    origin = proj.get("origin") or "consumo"
    out = {}
    for sid, s in sectors.items():
        r = float((proj.get("sector_rates") or {}).get(sid, proj.get("rate_pct", 2.0))) / 100
        base, n0 = s["demandLs"], s.get("consumers") or 0
        if origin == "consumo":
            k_unit, k_units = (1 + r) ** y, 1.0
            add = 0.0
        elif origin == "matriculas":
            k_unit, k_units = 1.0, (1 + r) ** y
            add = base * (k_units - 1)
        elif origin == "desmembramento":
            ratio = float(proj.get("split_ratio", 0.6))
            k_unit, k_units = 1.0, (1 + r) ** y
            add = base * (k_units - 1) * ratio  # new units from splitting consume `ratio` of an average unit
        elif origin == "combinado":
            ru = float((proj.get("sector_rates_units") or {}).get(sid, proj.get("rate_units_pct", 1.0))) / 100
            rc = float(proj.get("rate_per_unit_pct", 1.0)) / 100
            k_unit, k_units = (1 + rc) ** y, (1 + ru) ** y
            add = base * (k_units - 1) * k_unit
        else:
            raise ValueError(f"Origem de crescimento desconhecida: {origin}.")
        total = base * k_unit + add
        out[sid] = {"name": s["name"], "baseLs": round(base, 3), "projectedLs": round(total, 3), "addedLs": round(total - base, 3),
                    "growthPct": round((total / base - 1) * 100, 2) if base else 0.0, "kUnit": k_unit, "addLs": add,
                    "consumersBase": n0, "consumersProjected": round(n0 * k_units), "annualRatePct": round(r * 100, 3)}
    return out


def apply_projection(wn, emap: dict, proj: dict, fac: dict, area_nodes: dict[str, list[str]], changes: list[str], leak_cat: str):
    """Consumer demand of each sector x k_unit; the added demand (new units) goes to the area's nodes of the same sector,
    in proportion to their current demand. Real losses unchanged (no works on the network)."""
    for sid, f in fac.items():
        nodes = [n for n, m in emap.items() if m.get("sector") == sid and n in wn.junction_name_list]
        dem = {n: sum(d.base_value for d in wn.get_node(n).demand_timeseries_list if d.category != leak_cat) for n in nodes}
        tot = sum(dem.values())
        place = [n for n in area_nodes.get(sid, nodes) if n in dem] or nodes
        ptot = sum(dem[n] for n in place) or 1
        for n in nodes:
            j = wn.get_node(n)
            extra = f["addLs"] / 1000 * dem[n] / ptot if n in place else 0.0
            for d in j.demand_timeseries_list:
                if d.category != leak_cat and dem[n] > 0:
                    d.base_value = d.base_value * f["kUnit"] + extra * d.base_value / dem[n]
    months = int(proj.get("horizon_months") or 12)
    hz = f"{months} mês(es)" if months < 12 else f"{months // 12} ano(s)"
    changes.append(f"Projeção condicional de {hz}: " + "; ".join(f"{f['name']} {f['baseLs']:.1f} → {f['projectedLs']:.1f} L/s ({f['growthPct']:+.1f}%)" for f in fac.values())
                   + ". Cenário de crescimento definido pelo usuário, não previsão estatística.")


def statistical_projection(series: list[tuple[str, float]], months_ahead: int) -> dict:
    """Trend + monthly seasonality (least squares) on a monthly consumption series; tested on the last 12 months hidden.
    Needs >= 36 months (24 to fit, 12 to test); otherwise says the data are not enough."""
    n = len(series)
    if n < 36:
        return {"available": False, "months": n, "note": f"Série com {n} competência(s): são necessárias pelo menos 36 mensais e consistentes "
                                                         "(24 para ajustar e 12 ocultas para testar). Use o cenário condicional de crescimento."}
    y = np.array([v for _, v in series], float)
    mon = np.array([int(k[-2:]) - 1 for k, _ in series])

    def X(idx, m):
        Z = np.zeros((len(idx), 13))
        Z[:, 0] = idx
        Z[np.arange(len(idx)), 1 + m] = 1
        return Z

    idx = np.arange(n, dtype=float)
    tr, te = slice(0, n - 12), slice(n - 12, n)
    b, *_ = np.linalg.lstsq(X(idx[tr], mon[tr]), y[tr], rcond=None)
    pred = X(idx[te], mon[te]) @ b
    mape = float(np.mean(np.abs(pred - y[te]) / np.maximum(np.abs(y[te]), 1e-9)) * 100)
    resid = y[tr] - X(idx[tr], mon[tr]) @ b
    b, *_ = np.linalg.lstsq(X(idx, mon), y, rcond=None)
    fi = np.arange(n, n + months_ahead, dtype=float)
    fm = (mon[-1] + 1 + np.arange(months_ahead)) % 12
    f = X(fi, fm) @ b
    sd = float(np.std(resid, ddof=13)) if len(resid) > 13 else float(np.std(resid))
    return {"available": True, "months": n, "backtestMapePct": round(mape, 2), "forecast": [round(float(v), 3) for v in f],
            "interval95": [[round(float(v - 1.96 * sd), 3), round(float(v + 1.96 * sd), 3)] for v in f],
            "method": "tendência linear + sazonalidade mensal (mínimos quadrados); teste fora da amostra nos últimos 12 meses"}


# ---------------------------------------------------------------- indicators

def runs(flags) -> tuple[int, int]:
    """Longest run of True and number of runs."""
    best = cur = n = 0
    for f in flags:
        if f:
            cur += 1
            n += cur == 1
            best = max(best, cur)
        else:
            cur = 0
    return best, n


def indicators(res: dict, wn, sectors: dict[str, list[str]], names: dict[str, str], emap: dict, unavailable: list[dict]) -> dict:
    t = np.array(res["times"], float)
    hrs = t / 3600
    step = (t[1] - t[0]) / 3600 if len(t) > 1 else 0
    integ = lambda s: float(np.trapezoid(np.asarray(s, float), t)) / 1000  # noqa: E731  L/s over seconds -> m³
    nodes_out, sys_bad, sys_def, sys_low = {}, np.zeros(len(t), bool), np.zeros(len(t), bool), np.zeros(len(t), bool)
    crit_count = np.zeros(len(t), int)
    unmet_ls = np.zeros(len(t))
    pmin, pmin_at = math.inf, None
    neg_h, neg_del = 0.0, 0.0
    for sid, els in sectors.items():
        for e in els:
            n = res["nodes"][e]
            req, dem, p = np.array(n["req"]), np.array(n["dem"]), np.array(n["p"])
            ratio = np.divide(dem, req, out=np.ones_like(req), where=req > 1e-3)
            short, out, low = (req > 1e-3) & (ratio < SHORT), (req > 1e-3) & (ratio < OUT), p < LOW
            bad = short | low
            sys_bad |= bad
            sys_def |= short
            sys_low |= low
            crit_count += bad
            unmet_ls += np.clip(req - dem, 0, None)
            i = int(np.argmin(p))
            if p[i] < pmin:
                pmin, pmin_at = float(p[i]), (e, float(hrs[i]))
            lb, nb = runs(bad)
            lo, _ = runs(out)
            neg = p < 0
            neg_h += float(neg.sum() * step)
            neg_del += integ((dem + np.asarray(n["leak"])) * neg)  # must stay 0: the PDD gives nothing below 0 mca
            nodes_out[e] = {"insufficientH": round(bad.sum() * step, 2), "interruptionH": round(out.sum() * step, 2), "longestInsufficientH": round(lb * step, 2),
                            # the three conditions apart: delivery below 5% (interruption), partial delivery, full delivery at low pressure
                            "partialH": round(((req > 1e-3) & (ratio >= OUT) & (ratio < SHORT)).sum() * step, 2),
                            "lowPressureOnlyH": round((low & ~short).sum() * step, 2), "negativePressureH": round(neg.sum() * step, 2),
                            "longestInterruptionH": round(lo * step, 2), "events": nb, "firstInsufficientH": float(hrs[bad.argmax()]) if bad.any() else None,
                            "minPressure": round(float(p.min()), 2), "minPressureH": float(hrs[i]),
                            "unmetM3": round(integ(np.clip(req - dem, 0, None)), 1), "requiredM3": round(integ(req), 1), "periodH": float(hrs[-1] - hrs[0])}
    sec_out, daily = {}, []
    for sid, els in sectors.items():
        req = sum(np.array(res["nodes"][e]["req"]) for e in els)
        dem = sum(np.array(res["nodes"][e]["dem"]) for e in els)
        leak = sum(np.array(res["nodes"][e]["leak"]) for e in els)
        bad = np.any([np.array(res["nodes"][e]["p"]) < LOW for e in els], axis=0) | (dem < SHORT * req)
        lb, nb = runs(bad)
        per = [nodes_out[e] for e in els]
        R, Dv = integ(req), integ(dem)
        sec_out[sid] = {"name": names.get(sid, sid), "requiredM3": round(R, 1), "deliveredM3": round(Dv, 1), "unmetM3": round(max(R - Dv, 0), 1),
                        "servedVolPct": round(Dv / R * 100, 2) if R else 100.0, "leakM3": round(integ(leak), 1),
                        "insufficientH": round(bad.sum() * step, 2), "longestInsufficientH": round(lb * step, 2), "events": nb,
                        "firstInsufficientH": float(hrs[bad.argmax()]) if bad.any() else None,
                        "nodeInsufficientMeanH": round(float(np.mean([x["insufficientH"] for x in per])), 2) if per else 0.0,
                        "nodeInsufficientMaxH": round(max((x["insufficientH"] for x in per), default=0.0), 2)}
    # per day (aggregated view of long runs)
    days = max(int(round((t[-1] - t[0]) / 86400)), 1) if len(t) > 1 else 1
    allreq = sum(np.array(res["nodes"][e]["req"]) for els in sectors.values() for e in els)
    alldem = sum(np.array(res["nodes"][e]["dem"]) for els in sectors.values() for e in els)
    for d in range(days):
        m = (t >= d * 86400) & (t <= (d + 1) * 86400)
        R = float(np.trapezoid(allreq[m], t[m])) / 1000
        Dv = float(np.trapezoid(alldem[m], t[m])) / 1000
        pm = min(float(np.min(np.array(res["nodes"][e]["p"])[m])) for els in sectors.values() for e in els)
        daily.append({"day": d + 1, "requiredM3": round(R, 1), "deliveredM3": round(Dv, 1), "servedVolPct": round(Dv / R * 100, 2) if R else 100.0,
                      "minPressure": round(pm, 2), "insufficientH": round(float(sys_bad[m].sum() * step), 2)})
    sources = {}
    for r_ in wn.reservoir_name_list:
        aid = (emap.get(r_) or {}).get("asset")
        q = np.clip(np.array(res["nodes"][r_]["q"]), 0, None)
        sources[r_] = {"asset": aid, "name": names.get(aid, r_), "withdrawnM3": round(integ(q), 1), "meanLs": round(integ(q) * 1000 / max(t[-1] - t[0], 1), 2)}
    tanks = {}
    for k, v in res["tanks"].items():
        lv, vol = np.array(v["level"]), np.array(v["volume"])
        tk = wn.get_node(k)
        emp = lv <= tk.min_level + 0.05
        below = lv < lv[0] - 0.05
        tanks[k] = {"asset": (emap.get(k) or {}).get("asset"), "volumeStartM3": float(vol[0]), "volumeEndM3": float(vol[-1]), "volumeMinM3": float(vol.min()),
                    "minLevelH": float(hrs[lv.argmin()]), "firstFallH": float(hrs[below.argmax()]) if below.any() else None,
                    "firstEmptyH": float(hrs[emp.argmax()]) if emp.any() else None, "emptyH": round(float(emp.sum() * step), 2)}
    # mass over the period, independent of the solver's per-instant continuity: what left the fixed-level sources minus what
    # stayed in the tanks (their VOLUME change, not the integral of their reported flow) must equal what the junctions took
    src = sum(float(np.trapezoid(np.asarray(res["nodes"][r_]["q"], float), t)) / 1000 for r_ in wn.reservoir_name_list)
    dtank = sum(v["volume"][-1] - v["volume"][0] for v in res["tanks"].values())
    nodes_all = sum(integ(np.asarray(res["nodes"][n]["dem"]) + np.asarray(res["nodes"][n]["leak"])) for n in wn.junction_name_list)
    gap = 100 * (nodes_all - (src - dtank)) / max(src, 1e-9)
    mass = {"sourcesM3": round(src), "tanksDeltaM3": round(dtank), "nodesM3": round(nodes_all), "gapPct": round(gap, 2),
            "note": "fontes − variação de volume dos tanques (pelo nível, que o EPANET integra exatamente) = água tomada pelos nós (integrada nos instantes calculados). "
                    "A diferença é erro de integração das amostras: bombas e controles mudam de estado entre dois instantes. Acima de 3% o resultado é invalidado"}
    first_unavail = sorted(unavailable, key=lambda x: x["t_h"])[:1]
    for k, v in tanks.items():
        if v["firstEmptyH"] is not None and (not first_unavail or v["firstEmptyH"] < first_unavail[0]["t_h"]):
            first_unavail = [{"target": k, "name": names.get(v["asset"], k), "t_h": v["firstEmptyH"], "cause": "reservatório no nível mínimo"}]
    R = sum(s["requiredM3"] for s in sec_out.values())
    Dv = sum(s["deliveredM3"] for s in sec_out.values())
    ic = int(np.argmax(unmet_ls)) if len(t) else 0
    ik = int(np.argmax(crit_count)) if len(t) else 0
    return {
        "definitions": {"servedVolPct": "volume entregue aos consumidores ÷ volume requerido pelos consumidores × 100, integrado no passo calculado (perdas reais à parte)",
                        "insufficient": f"pressão < {LOW:.0f} mca ou entrega < {SHORT * 100:.0f}% da demanda do nó", "interruption": f"entrega < {OUT * 100:.0f}% da demanda do nó",
                        "stepMin": round(step * 60, 1), "units": "m³, h, mca, L/s"},
        "first": {"lowPressureH": float(hrs[sys_low.argmax()]) if sys_low.any() else None, "deficitH": float(hrs[sys_def.argmax()]) if sys_def.any() else None,
                  "unavailable": first_unavail[0] if first_unavail else None},
        "critical": {"maxUnmetLs": round(float(unmet_ls[ic]), 2), "maxUnmetH": float(hrs[ic]) if unmet_ls[ic] > 0.01 else None,
                     "maxCriticalNodes": int(crit_count[ik]), "maxCriticalNodesH": float(hrs[ik]) if crit_count[ik] else None,
                     "minPressure": round(pmin, 2) if pmin < math.inf else None, "minPressureNode": pmin_at[0] if pmin_at else None, "minPressureH": pmin_at[1] if pmin_at else None},
        "balance": {"requiredM3": round(R, 1), "deliveredM3": round(Dv, 1), "unmetM3": round(max(R - Dv, 0), 1), "servedVolPct": round(Dv / R * 100, 2) if R else 100.0,
                    "leakM3": round(sum(s["leakM3"] for s in sec_out.values()), 1), "sources": sources, "tanks": tanks},
        "duration": {"nodeInsufficientMeanH": round(float(np.mean([x["insufficientH"] for x in nodes_out.values()])), 2) if nodes_out else 0.0,
                     "nodeInsufficientMaxH": round(max((x["insufficientH"] for x in nodes_out.values()), default=0.0), 2),
                     "longestContinuousH": round(max((x["longestInsufficientH"] for x in nodes_out.values()), default=0.0), 2),
                     "systemInsufficientH": round(float(sys_bad.sum() * step), 2),
                     **{k: round(float(np.mean([x[k] for x in nodes_out.values()])), 2) if nodes_out else 0.0 for k in ("interruptionH", "partialH", "lowPressureOnlyH")},
                     "consumerNodes": len(nodes_out)},
        "physical": {"negativePressureNodeH": round(neg_h, 2), "deliveredAtNegativePressureM3": round(neg_del, 1),
                     "note": "pressão negativa calculada = trecho da rede esvaziado (sem água); o EPANET não representa escoamento parcialmente cheio nem ar. "
                             "Convergência numérica e conservação de massa não tornam esse valor físico; a entrega nesses instantes é zero"},
        "sectors": sec_out, "nodes": nodes_out, "daily": daily, "mass": mass,
    }


# ---------------------------------------------------------------- pressure on the sources

def source_stress(res: dict, wn, emap: dict, assets: dict, hydro: dict | None) -> dict:
    """Per source (surface intake, well): withdrawal, cumulative volume, limits used, utilization and the stress classes.
    Classes are kept apart: operational stress (near the registered capacity), hydrological restriction (the run was
    limited by water availability), potential environmental risk (calls for an assessment) and quantified impact (never
    computed here: no river or aquifer model)."""
    t = np.asarray(res["times"], float)
    out = {}
    for aid, a in assets.items():
        if a["kind"] not in ("captacao", "poco"):
            continue
        els = [e for e, m in emap.items() if m.get("asset") == aid and e in wn.link_name_list]
        fcv = next((e for e in els if wn.get_link(e).link_type == "Valve"), None)
        if not fcv or fcv not in res["links"]:
            continue
        at = a["attrs"] or {}
        q = np.abs(np.asarray(res["links"][fcv]["q"], float))
        vol = float(np.trapezoid(q, t)) / 1000
        cap, grant, mx = at.get("capacidade_nominal_ls"), at.get("vazao_outorgada_ls"), at.get("capacidade_maxima_ls")
        lim = min([v for v in (cap, grant) if v is not None], default=None)
        hy = hydro if hydro and hydro.get("asset") == aid else None
        limited = [d for d in (hy or {}).get("days", []) if lim and d["availabilityLs"] < lim - 1e-6]
        peak, mean = float(q.max()) if len(q) else 0.0, float(vol * 1000 / max(float(t[-1] - t[0]), 1.0))
        classes = []
        if cap and peak >= 0.95 * (mx if mx and peak > cap else cap):
            classes.append({"code": "estresse_operacional", "label": f"Estresse operacional: pico de {peak:.0f} L/s, {100 * peak / cap:.0f}% da capacidade nominal cadastrada"})
        if limited:
            classes.append({"code": "restricao_hidrica", "label": f"Restrição hídrica: disponibilidade limitada pela condição do manancial em {len(limited)} de {len(hy['days'])} dia(s)"})
        if a["kind"] == "poco" and cap and peak > cap * 1.01:
            classes.append({"code": "risco_ambiental_potencial", "label": "Risco ambiental potencial: retirada acima da capacidade nominal do poço — exige avaliação hidrogeológica (rebaixamento não modelado)"})
        if hy:
            share = [d["availabilityLs"] / 1000 / d["intakeFlowEstM3s"] for d in hy["days"] if d.get("intakeFlowEstM3s")]
            if share and max(share) > 0.05:
                classes.append({"code": "risco_ambiental_potencial", "label": f"Risco ambiental potencial: retirada de até {100 * max(share):.1f}% da vazão estimada no rio — avaliar vazão remanescente e outros usos"})
        out[aid] = {"name": a["name"], "kind": a["kind"], "meanLs": round(mean, 2), "peakLs": round(peak, 2), "volumeM3": round(vol, 1),
                    "capacityLs": cap, "maxCapacityLs": mx, "authorizedLs": grant, "limitLs": lim,
                    "utilizationPct": round(100 * mean / lim, 1) if lim else None,
                    "missing": [k for k, v in (("capacidade nominal", cap), ("retirada autorizada (outorga)", grant if a["kind"] == "captacao" else 1)) if v is None],
                    "hydro": {"minLs": min(d["availabilityLs"] for d in hy["days"]), "meanLs": round(sum(d["availabilityLs"] for d in hy["days"]) / len(hy["days"]), 1),
                              "limitedDays": len(limited), "station": hy["station"], "mode": hy["mode"], "confidence": hy["confidence"], "gaps": hy["gaps"]} if hy else None,
                    "classes": classes,
                    "impact": "Impacto ambiental quantificado: não calculado (sem modelo do rio ou do aquífero); não se afirma dano ambiental nem rebaixamento."}
    return out
