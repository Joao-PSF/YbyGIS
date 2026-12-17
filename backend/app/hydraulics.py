"""Detailed hydraulic simulation with EPANET 2.2 (US EPA), driven by WNTR (EpanetSimulator).

The model is an EPANET network kept once as .inp text (hyd_models). Scenario values are applied to an in-memory copy
of it for each run; neither the .inp nor the asset register is changed by a scenario.

Units: WNTR works in SI (m3/s, m, m/s). Everything returned by this API is converted once, here:
flow L/s (x1000), pressure and head mca (= m of water column), velocity m/s, unit head loss m/km, length m, diameter mm.
"""

import csv
import io
import json
import math
import os
import re
import tempfile
import time
import uuid
from datetime import datetime, timezone
from typing import Annotated

import networkx as nx
import numpy as np
import wntr
from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session
from wntr.network.base import LinkStatus

from .db import get_db
from .hyd_common import LEAK_CATEGORY
from . import hyd_scenario as hs

router = APIRouter(prefix="/api/hydraulic", tags=["Simulação hidráulica (EPANET)"])
Db = Annotated[Session, Depends(get_db)]


def model_of(db: Session, system: str) -> str | None:
    """Default hydraulic model of a system: the first one registered."""
    return db.execute(text("SELECT id FROM hyd_models WHERE system = :s ORDER BY created_at, id LIMIT 1"), {"s": system}).scalar()

EDITED = "source = CASE WHEN source LIKE '%editado%' THEN source ELSE coalesce(source, '') || ' · editado pelo usuário' END"
LOW_PRESSURE = 10.0  # mca, NBR 12218 minimum dynamic pressure: below it a node is shown as insufficient pressure
HIGH_VELOCITY = 2.5  # m/s, velocity alert
MAX_INP = 2_000_000  # bytes: a prototype model, not a city network
ENGINE = {"engine": "EPANET", "epanetVersion": "2.2", "wntrVersion": wntr.__version__, "simulator": "wntr.sim.EpanetSimulator",
          "source": "US EPA — EPANET 2.2 (github.com/USEPA/EPANET2.2) via WNTR (github.com/USEPA/WNTR)"}
ROLE_LABEL = {"Junction": "nó", "Reservoir": "reservatório de nível fixo (EPANET)", "Tank": "tanque (reservatório com nível variável)",
              "Pipe": "tubulação", "Pump": "bomba", "Valve": "válvula"}


def now():
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- model I/O and validation

def load_wn(inp: str) -> wntr.network.WaterNetworkModel:
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.inp")
        with open(p, "w", encoding="utf-8") as f:
            f.write(inp)
        return wntr.network.WaterNetworkModel(p)


def write_inp(wn) -> str:
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.inp")
        wntr.network.write_inpfile(wn, p, units=wn.options.hydraulic.inpfile_units or "LPS", version=2.2)
        with open(p, encoding="utf-8") as f:
            return f.read()


def validate(wn) -> dict:
    """Problems that block a run (errors) and those that only qualify the result (warnings)."""
    errors, warnings = [], []
    o = wn.options.hydraulic
    sources = list(wn.reservoir_name_list) + list(wn.tank_name_list)
    if not sources:
        errors.append("Sem fonte hidráulica: o modelo precisa de ao menos um reservatório de nível fixo ou tanque.")
    for n, p in wn.pipes():
        if not p.length or p.length <= 0 or math.isnan(p.length):
            errors.append(f"Tubulação {n}: comprimento inválido ({p.length}).")
        if not p.diameter or p.diameter <= 0 or math.isnan(p.diameter):
            errors.append(f"Tubulação {n}: diâmetro inválido ({p.diameter}).")
        elif not 0.01 <= p.diameter <= 5:
            warnings.append(f"Tubulação {n}: diâmetro de {p.diameter * 1000:.0f} mm fora da faixa usual (10 a 5000 mm) — confira a unidade.")
        if p.roughness is None or p.roughness <= 0:
            errors.append(f"Tubulação {n}: rugosidade inválida.")
    for n, j in wn.junctions():
        if j.elevation is None or math.isnan(j.elevation):
            errors.append(f"Nó {n}: cota ausente.")
        for d in j.demand_timeseries_list:
            if d.base_value < 0:
                warnings.append(f"Nó {n}: demanda negativa ({d.base_value * 1000:.2f} L/s) — representa injeção de água; confirme se é intencional.")
    if wn.num_junctions and all(j.elevation == 0 for _, j in wn.junctions()):
        warnings.append("Todas as cotas dos nós são zero: confira se as cotas foram informadas.")
    for n, pu in wn.pumps():
        if pu.pump_type == "HEAD" and (not pu.pump_curve_name or pu.pump_curve_name not in wn.curve_name_list):
            errors.append(f"Bomba {n}: curva altura × vazão inexistente.")
    for n, t in wn.tanks():
        if not (t.min_level <= t.init_level <= t.max_level):
            errors.append(f"Tanque {n}: nível inicial {t.init_level} fora do intervalo mínimo–máximo ({t.min_level}–{t.max_level} m).")
        if (t.diameter or 0) <= 0 and not t.vol_curve_name:
            errors.append(f"Tanque {n}: diâmetro ou curva de volume ausente.")
    if o.demand_model in ("PDD", "PDA"):
        if o.required_pressure <= o.minimum_pressure:
            errors.append(f"PDD: pressão requerida ({o.required_pressure} mca) deve ser maior que a mínima ({o.minimum_pressure} mca).")
        if o.required_pressure <= 0:
            errors.append("PDD: pressão requerida deve ser positiva.")
    if (o.inpfile_units or "").upper() in ("CFS", "GPM", "MGD", "IMGD", "AFD"):
        warnings.append(f"Arquivo em unidades americanas ({o.inpfile_units}); o YbyGIS converte para L/s, m e mca.")
    # connectivity: every junction must reach a source through links that can be open
    g = nx.Graph()
    g.add_nodes_from(wn.node_name_list)
    g.add_edges_from((l.start_node_name, l.end_node_name) for _, l in wn.links())
    reach = set()
    for s in sources:
        reach |= nx.node_connected_component(g, s)
    cut = [n for n in wn.junction_name_list if n not in reach]
    if cut:
        errors.append(f"{len(cut)} nó(s) sem ligação com nenhuma fonte: {', '.join(cut[:8])}{'…' if len(cut) > 8 else ''}.")
    isolated = [n for n in wn.junction_name_list if g.degree(n) == 0]
    if isolated:
        errors.append(f"Nós isolados (sem tubulação): {', '.join(isolated[:8])}.")
    if any(j.emitter_coefficient for _, j in wn.junctions()):
        warnings.append("Emissores no modelo: no EPANET 2.2 um emissor com pressão negativa injeta água; o YbyGIS sinaliza o resultado como não validado quando isso ocorre.")
    if wn.options.time.duration == 0:
        warnings.append("Duração zero: simulação de um único instante (sem período estendido).")
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def summary(wn) -> dict:
    o = wn.options
    return {"nodes": wn.num_nodes, "junctions": wn.num_junctions, "reservoirs": wn.num_reservoirs, "tanks": wn.num_tanks, "links": wn.num_links,
            "pipes": wn.num_pipes, "pumps": wn.num_pumps, "valves": wn.num_valves, "patterns": wn.num_patterns, "controls": wn.num_controls,
            "durationH": o.time.duration / 3600, "hydraulicStepMin": o.time.hydraulic_timestep / 60, "reportStepMin": o.time.report_timestep / 60,
            "headloss": o.hydraulic.headloss, "demandModel": o.hydraulic.demand_model, "minimumPressure": o.hydraulic.minimum_pressure,
            "requiredPressure": o.hydraulic.required_pressure, "pressureExponent": o.hydraulic.pressure_exponent, "inpUnits": o.hydraulic.inpfile_units}


def geographic(wn) -> bool:
    xy = [n.coordinates for _, n in wn.nodes() if n.coordinates]
    return bool(xy) and all(-180 <= x <= 180 and -60 <= y <= 15 for x, y in xy) and len(xy) == wn.num_nodes  # Brazil-ish lon/lat


def element_props(wn, name: str, kind: str) -> dict:
    if kind == "node":
        n = wn.get_node(name)
        d = {"type": n.node_type, "elevation": getattr(n, "elevation", None)}
        if n.node_type == "Junction":
            d.update({"baseDemandLs": round(sum(x.base_value for x in n.demand_timeseries_list if x.category != LEAK_CATEGORY) * 1000, 3),
                      "realLossLs": round(sum(x.base_value for x in n.demand_timeseries_list if x.category == LEAK_CATEGORY) * 1000, 3),
                      "pattern": n.demand_timeseries_list[0].pattern_name if n.demand_timeseries_list else None,
                      "emitterCoef": n.emitter_coefficient, "minimumPressure": wn.options.hydraulic.minimum_pressure,
                      "requiredPressure": wn.options.hydraulic.required_pressure})
        elif n.node_type == "Tank":
            d.update({"initLevel": n.init_level, "minLevel": n.min_level, "maxLevel": n.max_level, "diameterM": n.diameter,
                      "volumeM3": round(math.pi * n.diameter ** 2 / 4 * (n.max_level - n.min_level), 0)})
        else:
            d.update({"head": n.base_head})
        return d
    lk = wn.get_link(name)
    d = {"type": lk.link_type, "from": lk.start_node_name, "to": lk.end_node_name, "initialStatus": str(lk.initial_status)}
    if lk.link_type == "Pipe":
        d.update({"lengthM": round(lk.length, 1), "diameterMm": round(lk.diameter * 1000, 1), "roughness": lk.roughness, "roughnessModel": wn.options.hydraulic.headloss})
    elif lk.link_type == "Pump":
        d.update({"pumpType": lk.pump_type, "curve": [[round(q * 1000, 2), round(h, 2)] for q, h in wn.get_curve(lk.pump_curve_name).points] if lk.pump_type == "HEAD" else None,
                  "speed": lk.base_speed})
    elif lk.link_type == "Valve":
        d.update({"valveType": lk.valve_type, "diameterMm": round(lk.diameter * 1000, 1),
                  "setting": round(lk.initial_setting * 1000, 2) if lk.valve_type == "FCV" else lk.initial_setting,
                  "settingUnit": "L/s" if lk.valve_type == "FCV" else "mca" if lk.valve_type in ("PRV", "PSV", "PBV") else ""})
    return d


def geojson(wn, emap: dict) -> dict:
    """Nodes and links as GeoJSON (lon/lat); each feature carries its EPANET id and its YbyGIS association."""
    nodes, links = [], []
    for name, n in wn.nodes():
        nodes.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(n.coordinates)},
                      "properties": {"id": name, "etype": n.node_type, **(emap.get(name) or {})}})
    for name, lk in wn.links():
        a, b = wn.get_node(lk.start_node_name).coordinates, wn.get_node(lk.end_node_name).coordinates
        coords = [list(a), *[list(v) for v in (getattr(lk, "vertices", None) or [])], list(b)]
        links.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
                      "properties": {"id": name, "etype": lk.link_type, "valveType": getattr(lk, "valve_type", None), **(emap.get(name) or {})}})
    return {"nodes": {"type": "FeatureCollection", "features": nodes}, "links": {"type": "FeatureCollection", "features": links}}


# ---------------------------------------------------------------- scenario -> model

def apply_scenario(wn, emap: dict, p: dict, assets: dict[str, dict]) -> list[str]:
    """Apply the scenario values to the in-memory model; returns the changes, in words (also for the report).
    Operational limits of sources come from the registered asset (the asset card), so editing the card changes the run."""
    changes = []
    by_asset: dict[str, list[str]] = {}
    for el, m in emap.items():
        if m.get("asset"):
            by_asset.setdefault(m["asset"], []).append(el)
    links = set(wn.link_name_list)
    for aid, els in by_asset.items():
        a = assets.get(aid)
        if not a:
            continue
        at, ov = a["attrs"] or {}, (p.get("assets") or {}).get(aid) or {}
        fcvs = [e for e in els if e in links and wn.get_link(e).link_type == "Valve" and wn.get_link(e).valve_type == "FCV"]
        pumps = [e for e in els if e in links and wn.get_link(e).link_type == "Pump"]
        # registered operational limit (nominal; intake also limited by its granted flow)
        lim = at.get("capacidade_nominal_ls")
        if a["kind"] == "captacao" and at.get("vazao_outorgada_ls") is not None and lim is not None:
            lim = min(lim, at["vazao_outorgada_ls"])
        if a["kind"] == "poco" and ov.get("intensive") and at.get("capacidade_maxima_ls"):
            lim = at["capacidade_maxima_ls"]
            changes.append(f"{a['name']}: regime intensivo, limite de {lim:.0f} L/s (capacidade máxima cadastrada).")
        if ov.get("capacity_ls") is not None:  # never above the registered limits (nominal, granted, maximum when intensive)
            want = ov["capacity_ls"]
            lim = min(want, lim) if lim is not None else want
            changes.append(f"{a['name']}: disponibilidade operacional definida em {lim:.0f} L/s (hipótese do cenário)"
                           + (f"; pedido de {want:.0f} L/s limitado pelo cadastro." if want > lim + 1e-9 else "."))
        if ov.get("expansion_ls") is not None:  # explicit hypothetical works: the only override above the register
            lim = ov["expansion_ls"]
            over = at.get("vazao_outorgada_ls") is not None and a["kind"] == "captacao" and lim > at["vazao_outorgada_ls"]
            changes.append(f"{a['name']}: AMPLIAÇÃO HIPOTÉTICA para {lim:.0f} L/s (obra suposta no cenário; não existe no cadastro)"
                           + (f"; acima da outorga cadastrada de {at['vazao_outorgada_ls']:.0f} L/s — exigiria nova outorga." if over else "."))
        if lim is not None:
            for e in fcvs:
                wn.get_link(e).initial_setting = lim / 1000
        off = ov.get("on") is False or (ov.get("on") is None and at.get("situacao") in ("desligado", "manutenção"))
        if off:
            targets = pumps + fcvs or [e for e in els if e in links]
            for e in targets:
                wn.get_link(e).initial_status = LinkStatus.Closed
            # a control that would reopen a switched-off element is dropped for this run
            for cname in list(wn.control_name_list):
                if any(getattr(x, "name", None) in targets for x in wn.get_control(cname).requires()):
                    wn.remove_control(cname)
            changes.append(f"{a['name']}: fora de operação no cenário ({', '.join(targets)} fechado).")
    for lid, ov in (p.get("links") or {}).items():
        if lid not in links or ov.get("on") is None:
            continue
        lk = wn.get_link(lid)
        lk.initial_status = LinkStatus.Open if ov["on"] else LinkStatus.Closed
        for cname in list(wn.control_name_list):
            if any(getattr(x, "name", None) == lid for x in wn.get_control(cname).requires()):
                wn.remove_control(cname)
        changes.append(f"{ROLE_LABEL.get(lk.link_type, lk.link_type).capitalize()} {lid}: {'aberta' if ov['on'] else 'fechada'} no cenário.")
    for pid, ov in (p.get("pumps") or {}).items():
        if pid in links and wn.get_link(pid).link_type == "Pump" and ov.get("speed"):
            wn.get_link(pid).base_speed = ov["speed"]
            changes.append(f"Bomba {pid}: rotação relativa {ov['speed']:.2f}.")
    if p.get("demand_change_pct"):
        k = 1 + p["demand_change_pct"] / 100
        for _, j in wn.junctions():
            for d in j.demand_timeseries_list:
                if d.category != LEAK_CATEGORY:
                    d.base_value *= k
        changes.append(f"Demanda de consumo {p['demand_change_pct']:+.0f}% em todos os nós (perdas reais à parte).")
    pat = p.get("pattern") or "residencial"
    if pat != "residencial" and pat in wn.pattern_name_list:
        for _, j in wn.junctions():
            for d in j.demand_timeseries_list:
                if d.pattern_name == "residencial":
                    d.pattern_name = pat
        changes.append(f"Padrão horário de consumo: {pat.replace('_', ' ')}.")
    r = p.get("real_loss_reduction_pct") or 0
    if r:
        for _, j in wn.junctions():
            for d in j.demand_timeseries_list:
                if d.category == LEAK_CATEGORY:
                    d.base_value *= 1 - r / 100
            if j.emitter_coefficient:
                j.emitter_coefficient *= 1 - r / 100
        changes.append(f"Perdas reais reduzidas {r:.0f}% (demanda de perdas de cada nó).")
    return changes


# ---------------------------------------------------------------- run

WARN_RE = re.compile(r"WARNING:\s*(.+?) at ([\d:]+) hrs", re.I)


def run(wn, step_s: int = 900) -> dict:
    """Run EPANET 2.2 on the model; results every `step_s` (15 min) converted to L/s, mca, m/s, m/km. Volumes and
    served shares are integrated on these instants; `thin` keeps the hourly instants for the map and the stored result."""
    t0 = time.perf_counter()
    wn.options.time.report_timestep = step_s
    with tempfile.TemporaryDirectory() as d:
        prefix = os.path.join(d, "run")
        try:
            r = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=prefix, version=2.2)
        except Exception as e:  # EPANET errors (e.g. 110 cannot solve hydraulic equations) never become a result
            raise HTTPException(422, {"message": "O EPANET não conseguiu resolver o modelo.", "detail": str(e)[:600]})
        rpt = open(prefix + ".rpt", encoding="utf-8", errors="replace").read() if os.path.exists(prefix + ".rpt") else ""
    elapsed = time.perf_counter() - t0
    raw = [(m.group(1).strip(), m.group(2)) for m in WARN_RE.finditer(rpt)]
    serious = [w for w in raw if re.search(r"unbalanced|disconnected|negative pressure|cannot solve|ill-conditioned", w[0], re.I)]
    info: dict[str, int] = {}
    for w, _ in raw:
        info[w] = info.get(w, 0) + 1
    P, H, D = r.node["pressure"], r.node["head"], r.node["demand"]
    Q, V, HL, S = r.link["flowrate"], r.link["velocity"], r.link["headloss"], r.link["status"]
    times = [int(t) for t in P.index]
    hours = [round(t / 3600, 2) for t in times]
    if not np.isfinite(P.values).all() or not np.isfinite(Q.values).all():
        raise HTTPException(422, {"message": "Resultado inválido do EPANET (valores não numéricos).", "detail": rpt[-600:]})
    o = wn.options.hydraulic
    mult = o.demand_multiplier or 1.0
    nodes, tanks, lk, pumps = {}, {}, {}, {}
    intrusion: list[str] = []
    rnd = lambda s, k=2: np.round(np.asarray(s, float), k).tolist()  # noqa: E731
    tt = np.asarray(times)
    pstep = wn.options.time.pattern_timestep or 3600

    def series(d):  # demand value at each instant (same as d.at(t), vectorised)
        name = d.pattern_name or wn.options.hydraulic.pattern
        m = np.asarray(wn.get_pattern(name).multipliers, float) if name and name in wn.pattern_name_list else np.ones(1)
        return d.base_value * m[(tt // pstep).astype(int) % len(m)]

    zero = np.zeros(len(tt))
    for n in wn.junction_name_list:
        j = wn.get_node(n)
        rc = sum((series(d) for d in j.demand_timeseries_list if d.category != LEAK_CATEGORY), zero) * mult
        rl = sum((series(d) for d in j.demand_timeseries_list if d.category == LEAK_CATEGORY), zero) * mult
        pv = P[n].values
        emit = j.emitter_coefficient * np.sign(pv) * np.power(np.abs(pv), o.emitter_exponent) if j.emitter_coefficient else np.zeros(len(times))
        if j.emitter_coefficient and (pv < 0).any():
            intrusion.append(n)
        out_ = D[n].values - emit  # demand categories share one PDD factor: split the outflow in proportion to what each requires
        share = np.divide(rc, rc + rl, out=np.zeros_like(rc), where=(rc + rl) > 0)
        dem, lkv = out_ * share, out_ * (1 - share) + np.clip(emit, 0, None)
        nodes[n] = {"p": rnd(pv), "h": rnd(H[n]), "req": rnd(rc * 1000, 3), "dem": rnd(np.clip(dem, 0, None) * 1000, 3), "leak": rnd(np.clip(lkv, 0, None) * 1000, 3)}
    for n in wn.reservoir_name_list:
        nodes[n] = {"h": rnd(H[n]), "q": rnd(-D[n] * 1000)}  # supply (positive = water leaving the reservoir)
    for n in wn.tank_name_list:
        t = wn.get_node(n)
        lev = H[n] - t.elevation
        area = math.pi * t.diameter ** 2 / 4
        tanks[n] = {"level": rnd(lev), "volume": rnd(lev * area, 0), "maxLevel": t.max_level, "minLevel": t.min_level, "netInflowLs": rnd(D[n] * 1000)}
        nodes[n] = {"h": rnd(H[n]), "p": rnd(lev)}
    for name, l in wn.links():
        e = {"q": rnd(Q[name] * 1000), "s": [int(x) for x in S[name]]}
        if l.link_type == "Pipe":
            e.update({"v": rnd(V[name]), "hl": rnd(HL[name] * 1000, 3)})  # WNTR pipe headloss is per metre -> m/km
        else:
            e["v"] = rnd(V[name])
        if l.link_type == "Pump":
            gain = H[l.end_node_name] - H[l.start_node_name]
            e["head"] = rnd(np.where(S[name].values > 0, gain.values, 0))
            pumps[name] = {"q": e["q"], "head": e["head"], "s": e["s"]}
        lk[name] = e
    balance = float(np.abs(D.sum(axis=1).values).max() * 1000)  # continuity: Σ node outflows (tanks and reservoirs included) per instant
    neg = [n for n in wn.junction_name_list if P[n].min() < -0.5]
    if intrusion:  # EPANET 2.2 emitters let water in at negative pressure: that inflow is not supply
        serious.append((f"emissores com pressão negativa injetam água na rede em {len(intrusion)} nó(s) (limitação do EPANET 2.2)", "período simulado"))
    valid = not serious and balance < 0.05
    return {"times": times, "hours": hours, "nodes": nodes, "links": lk, "tanks": tanks, "pumps": pumps,
            "run": {**ENGINE, "elapsedS": round(elapsed, 3), "valid": valid, "continuityMaxLs": round(balance, 5),
                    "seriousWarnings": [f"{w} ({t})" for w, t in serious][:30], "warnings": [{"text": k, "count": v} for k, v in info.items()][:30],
                    "negativePressureNodes": neg, "demandModel": o.demand_model, "minimumPressure": o.minimum_pressure, "requiredPressure": o.required_pressure,
                    "pressureExponent": o.pressure_exponent, "emitterExponent": o.emitter_exponent, "headloss": o.headloss,
                    "durationH": wn.options.time.duration / 3600, "hydraulicStepMin": wn.options.time.hydraulic_timestep / 60,
                    "reportStepMin": wn.options.time.report_timestep / 60}}


# how each series becomes one value per hour of the timeline (window of ±30 min around the hour): pressure = the worst
# instant, demand/delivery/flows = the mean, states and levels = the instant itself. Intermittent supply (tanks at their
# minimum, pumps cycling every few minutes) is then visible in the hour instead of depending on where the sample falls.
HOURLY = {"p": "min", "req": "mean", "dem": "mean", "leak": "mean", "q": "mean", "v": "mean", "hl": "mean", "head": "mean"}


def thin(res: dict, every_s: int = 3600) -> dict:
    """One value per hour for the map timeline and the stored result; the indicators were computed before, at the
    computed step (1 or 5 min)."""
    t = np.asarray(res["times"])
    idx = [i for i, x in enumerate(res["times"]) if x % every_s == 0]
    wins = [np.flatnonzero(np.abs(t - t[i]) < every_s / 2) for i in idx]
    n = len(res["times"])

    def agg(k, v):
        if not isinstance(v, list) or len(v) != n:
            return v
        how = HOURLY.get(k)
        if not how:
            return [v[i] for i in idx]
        a = np.asarray(v, float)
        return [round(float(a[w].min() if how == "min" else a[w].mean()), 3) for w in wins]

    for key in ("nodes", "links", "tanks", "pumps"):
        res[key] = {name: {k: agg(k, v) for k, v in d.items()} for name, d in res[key].items()}
    for a in res.get("assets", {}).values():
        if "hourly" in a:
            a["hourly"] = {k: agg(k, v) for k, v in a["hourly"].items()}
    res["run"]["computedStepMin"] = (res["times"][1] - res["times"][0]) / 60 if len(res["times"]) > 1 else 0
    res["times"], res["hours"] = [res["times"][i] for i in idx], [res["hours"][i] for i in idx]
    return res


def state_from_indicators(i: dict) -> str:
    """Severity from the indicators computed at the fine step. Thresholds grow with the period, so a month-long run still
    tells a node with one bad hour from one that failed for days: interruption >= max(1 h, 2% of the period); critical >=
    max(2 h, 5% of the period) insufficient or >= 10% of the volume unmet; attention: any insufficient instant."""
    per = i.get("periodH", 24) or 24
    if i["interruptionH"] >= max(1.0, 0.02 * per):
        return "sem_oferta"
    if i["insufficientH"] >= max(2.0, 0.05 * per) or (i["requiredM3"] and i["unmetM3"] / i["requiredM3"] >= 0.10):
        return "deficit"
    return "atencao" if i["insufficientH"] > 0 else "atendido"


def node_state(n: dict, step_h: float = 1.0) -> str:
    """Severity of a demand node over the period, by duration and intensity (not a yes/no):
    sem_oferta (interruption) >= 1 h with < 5% delivered; deficit (critical) >= 2 h insufficient or >= 10% of the volume
    unmet; atencao (attention) any instant below 10 mca or with reduced delivery; atendido otherwise."""
    req, dem, p = n["req"], n["dem"], n["p"]
    out_h = step_h * sum(1 for r, d in zip(req, dem) if r > 1e-3 and d / r < 0.05)
    bad_h = step_h * sum(1 for r, d, pp in zip(req, dem, p) if (r > 1e-3 and d / r < 0.99) or pp < LOW_PRESSURE)
    unmet = 1 - (sum(dem) / sum(req)) if sum(req) > 0 else 0.0
    if out_h >= 1:
        return "sem_oferta"
    if bad_h >= 2 or unmet >= 0.10:
        return "deficit"
    return "atencao" if bad_h > 0 else "atendido"


def node_state_at(n: dict, i: int) -> str:
    r, d, p = n["req"][i], n["dem"][i], n["p"][i]
    if r > 1e-3 and d / r < 0.05:
        return "sem_oferta"
    if r > 1e-3 and d / r < 0.99:
        return "deficit"
    return "atencao" if p < LOW_PRESSURE else "atendido"


def mean_ls(series: list[float], hours: list[float]) -> float:
    """Time-weighted mean over the simulated period (trapezoid on the reported instants)."""
    if len(series) < 2:
        return series[0] if series else 0.0
    return float(np.trapezoid(series, hours) / (hours[-1] - hours[0]))


def aggregate(res: dict, wn, emap: dict, assets: dict[str, dict]) -> dict:
    """Per-sector and per-asset figures in the same shape as the operational result (so lists, comparison and the report
    read both), plus the hydraulic indicators."""
    # exact hours: res["hours"] is rounded to 0.01 h for display, and a 5-min step read from it (0.08 h instead of 0.0833 h)
    # understated every duration by 4% (109.04 h here against 113.58 h in the indicators for the same nodes and criterion)
    hours = [t / 3600 for t in res["times"]]
    out_assets, sectors = {}, {}
    for el, m in emap.items():
        if m.get("sector") and el in res["nodes"] and "req" in res["nodes"][el]:
            sectors.setdefault(m["sector"], []).append(el)
    for sid, els in sectors.items():
        a = assets.get(sid, {"name": sid, "attrs": {}})
        req = [sum(res["nodes"][e]["req"][i] for e in els) for i in range(len(hours))]
        dem = [sum(res["nodes"][e]["dem"][i] for e in els) for i in range(len(hours))]
        leak = [sum(res["nodes"][e]["leak"][i] for e in els) for i in range(len(hours))]
        r_, d_ = mean_ls(req, hours), mean_ls(dem, hours)
        pmin = min(min(res["nodes"][e]["p"]) for e in els)
        low = sorted({e for e in els if min(res["nodes"][e]["p"]) < LOW_PRESSURE})
        step_h = (hours[1] - hours[0]) if len(hours) > 1 else 0
        low_hours = round(step_h * sum(1 for i in range(len(hours)) if any(res["nodes"][e]["p"][i] < LOW_PRESSURE for e in els)), 2)
        states = {e: node_state(res["nodes"][e], step_h) for e in els}
        bad_h = [step_h * sum(1 for p, rq, d in zip(res["nodes"][e]["p"], res["nodes"][e]["req"], res["nodes"][e]["dem"])
                              if p < LOW_PRESSURE or (rq > 1e-3 and d / rq < 0.99)) for e in els]
        st = {"kind": "setor", "name": a["name"], "on": True, "requiredLs": round(r_, 2), "suppliedLs": round(d_, 2), "deficitLs": round(max(r_ - d_, 0), 2),
              "servedPct": round(d_ / r_ * 100, 1) if r_ else 100.0, "leakLs": round(mean_ls(leak, hours), 2), "minPressure": round(pmin, 2),
              "lowPressureNodes": low, "lowPressureHours": low_hours, "nodes": els, "nodeStates": states,
              "insufficientHours": round(sum(bad_h) / len(bad_h), 2) if bad_h else 0.0,  # mean per demand node: hours with p < 10 mca or reduced delivery
              "hourly": {"req": [round(x, 2) for x in req], "dem": [round(x, 2) for x in dem], "leak": [round(x, 2) for x in leak]},
              "alerts": []}
        if low:
            st["alerts"].append({"code": "pressao_insuficiente", "label": f"{len(low)} nó(s) abaixo de {LOW_PRESSURE:.0f} mca durante {low_hours:.2f} h; mínima {pmin:.1f} mca"})
        if st["deficitLs"] > 0.5:
            st["alerts"].append({"code": "deficit", "label": f"Déficit médio de {st['deficitLs']:.1f} L/s ({st['servedPct']:.1f}% atendido, PDD)"})
        out_assets[sid] = st
    links = set(wn.link_name_list)
    for aid, a in assets.items():
        if a["kind"] == "setor":
            continue
        els = [e for e, m in emap.items() if m.get("asset") == aid]
        if not els:
            continue
        at = a["attrs"] or {}
        fcv = next((e for e in els if e in links and wn.get_link(e).link_type == "Valve" and wn.get_link(e).valve_type == "FCV"), None)
        pump = next((e for e in els if e in links and wn.get_link(e).link_type == "Pump"), None)
        tank = next((e for e in els if e in res["tanks"]), None)
        pipes = [e for e in els if e in links and wn.get_link(e).link_type == "Pipe"]
        meas = fcv or pump or (pipes[0] if pipes else None)
        used = mean_ls([abs(x) for x in res["links"][meas]["q"]], hours) if meas else None
        avail = wn.get_link(fcv).initial_setting * 1000 if fcv else at.get("capacidade_nominal_ls")
        closed = (fcv and wn.get_link(fcv).initial_status == LinkStatus.Closed) or (pump and wn.get_link(pump).initial_status == LinkStatus.Closed)
        st = {"kind": a["kind"], "name": a["name"], "on": not closed, "usedLs": round(used, 2) if used is not None else None,
              "availableLs": round(avail, 2) if avail is not None else None, "elements": els, "alerts": []}
        if used is not None and avail:
            st["utilizationPct"] = round(used / avail * 100, 1)
        if closed:
            st["alerts"].append({"code": "desligado", "label": "Fora de operação no cenário"})
        elif st.get("utilizationPct", 0) >= 95:
            st["alerts"].append({"code": "proximo_limite", "label": f"Opera no limite operacional ({st['utilizationPct']:.0f}%)"})
        if a["kind"] == "poco" and not closed and avail and at.get("capacidade_nominal_ls") and avail > at["capacidade_nominal_ls"]:
            st["alerts"].append({"code": "pressao_operacional", "label": "Regime intensivo: pressão operacional adicional sobre o aquífero (rebaixamento não modelado)"})
        if tank:
            lv = res["tanks"][tank]["level"]
            st.update({"tank": tank, "levelStart": lv[0], "levelEnd": lv[-1], "levelMin": min(lv), "levelMax": max(lv)})
            if min(lv) <= wn.get_node(tank).min_level + 0.05:
                st["alerts"].append({"code": "reservatorio_vazio", "label": f"Reservatório atinge o nível mínimo ({min(lv):.2f} m)"})
        if pipes:
            vmax = max(max(abs(x) for x in res["links"][e]["v"]) for e in pipes)
            st["velocityMax"] = round(vmax, 2)
            if vmax > HIGH_VELOCITY:
                st["alerts"].append({"code": "velocidade_alta", "label": f"Velocidade máxima {vmax:.2f} m/s"})
        out_assets[aid] = st
    secs = [s for s in out_assets.values() if s["kind"] == "setor"]
    srcs = [s for s in out_assets.values() if s["kind"] in ("captacao", "poco") and s["on"]]
    req = sum(s["requiredLs"] for s in secs)
    sup = sum(s["suppliedLs"] for s in secs)
    totals = {"sourcesAvailableLs": round(sum(s["availableLs"] or 0 for s in srcs), 2), "requiredLs": round(req, 2), "suppliedLs": round(sup, 2),
              "deficitLs": round(max(req - sup, 0), 2), "servedPct": round(sup / req * 100, 1) if req else 100.0,
              "leakLs": round(sum(s["leakLs"] for s in secs), 2), "minPressure": min((s["minPressure"] for s in secs), default=None),
              "lowPressureNodes": sum(len(s["lowPressureNodes"]) for s in secs),
              "insufficientHours": round(sum(s["insufficientHours"] * len(s["nodes"]) for s in secs) / max(sum(len(s["nodes"]) for s in secs), 1), 2)}
    return {"assets": out_assets, "totals": totals}


def explain_h(res: dict, cons: dict[str, dict]) -> dict:
    """Sectors below full service and the method of the run. No text about what the numbers mean."""
    affected = []
    wells = any(a.get("kind") == "poco" for a in res["assets"].values())
    per = hs.DURATIONS.get(int(res["run"]["durationH"]), f"{res['run']['durationH']:.0f} h")
    for sid, a in res["assets"].items():
        if a["kind"] != "setor":
            continue
        n_aff = sum(1 for s in a["nodeStates"].values() if s != "atendido")
        vals = set(a["nodeStates"].values())
        state = next((k for k in ("sem_oferta", "deficit", "atencao") if k in vals), "atendido")
        a["state"] = state
        c = cons.get(sid, {"total": 0})
        if state != "atendido":
            affected.append({"id": sid, "name": a["name"], "deficitLs": a["deficitLs"], "servedPct": a["servedPct"], "consumers": c["total"], "state": state,
                             "nodesAffected": n_aff, "nodesTotal": len(a["nodes"])})
    return {"affectedSectors": affected,
            "assumptions": [
                f"Motor EPANET 2.2 (US EPA) executado pelo WNTR EpanetSimulator; período estendido de {per}, passo hidráulico de 15 min "
                f"(o EPANET intercala passos nos eventos de controle e tanques); indicadores calculados a cada {res['run'].get('reportStepMin', 1):.0f} min; séries guardadas de hora em hora.",
                "Atendimento no período = volume entregue aos consumidores ÷ volume requerido pelos consumidores (integrado no tempo); perdas reais à parte.",
                f"Demanda dependente da pressão (PDA/PDD): sem entrega abaixo de {res['run']['minimumPressure']:.0f} mca, entrega plena a partir de "
                f"{res['run']['requiredPressure']:.0f} mca (expoente {res['run']['pressureExponent']}).",
                "Perdas reais: uma demanda contínua por nó (taxa de perdas cadastrada) sujeita ao mesmo PDD do consumo; acima de 10 mca não varia com a pressão "
                "(simplificação: não reproduz a relação física contínua vazamento × pressão). "
                "Emissores não são usados porque, no EPANET 2.2, injetariam água com pressão negativa.",
                "Limites de produção das fontes: válvulas de controle de vazão (FCV) com a capacidade operacional cadastrada ou definida no cenário. "
                "A vazão do rio não é entrada do EPANET.",
                *(["Poços: aquífero no nível dinâmico cadastrado (carga fixa); rebaixamento não modelado."] if wells else []),
                *(["Manancial: nível fixo durante a execução hidráulica (cota do volume inicial); o volume evolui no balanço diário acoplado."] if res.get("reservoir") else []),
                "Pressões negativas calculadas indicam rede esvaziada (sem água): o EPANET não representa escoamento parcialmente cheio nem entrada de ar; "
                "nesses instantes a demanda dependente da pressão entrega zero.",
                "Matrícula → setor (polígono) → nó de demanda mais próximo dentro do mesmo setor. Condição estimada para o ponto, não medição no imóvel.",
                "Modelo sem calibração registrada."]}


def consumer_severity(db: Session, node_ind: dict, system: str) -> dict:
    """Matrículas by the severity of THEIR hydraulic node (not 'everyone in a sector with a deficit'); properties without a
    node of the model are counted apart as associated to the sector only."""
    out = {"atendido": 0, "atencao": 0, "deficit": 0, "sem_oferta": 0, "somente_setor": 0}
    for node, n in db.execute(text("""SELECT p.extra->>'no_hidraulico', count(*) FROM properties p JOIN ops_assets a ON a.kind = 'setor' AND a.attrs->>'system' = :sys
            AND ST_Intersects(a.geom, p.geom) GROUP BY 1"""), {"sys": system}):
        ind = node_ind.get(node or "")
        out[state_from_indicators(ind) if ind else "somente_setor"] += n
    return out


def project(db: Session, wn, emap: dict, proj: dict, assets: dict, changes: list[str]) -> dict:
    """Demand projection on the model: per-sector factors (conditional growth) and where the new units go."""
    from .system import sector_consumers
    sids = sorted({m["sector"] for m in emap.values() if m.get("sector")})
    cons = sector_consumers(db, sids)
    base = {sid: {"name": assets.get(sid, {"name": sid})["name"], "consumers": cons.get(sid, {}).get("total", 0),
                  "demandLs": sum(d.base_value for n, m in emap.items() if m.get("sector") == sid and n in wn.junction_name_list
                                  for d in wn.get_node(n).demand_timeseries_list if d.category != LEAK_CATEGORY) * 1000} for sid in sids}
    fac = hs.projection_factors(proj, base)
    area_nodes: dict[str, list[str]] = {}
    geom = proj.get("zone_geometry") if proj.get("area") == "zona" else None
    if proj.get("area") == "zona" and not geom:
        raise ValueError("Escolha a zona onde a expansão ocorre.")
    if geom:
        g = json.dumps(geom)
        hit = db.execute(text("""SELECT id FROM ops_assets WHERE id = ANY(:ids) AND ST_Intersects(geom, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))"""), {"ids": sids, "g": g}).scalars().all()
        if not hit:
            raise ValueError("A área de expansão não toca nenhum setor do sistema: a nova demanda não teria rede para atendê-la.")
        from shapely.geometry import Point, shape
        poly = shape(geom)
        for sid in sids:
            if sid not in hit:
                fac[sid]["addLs"], fac[sid]["projectedLs"], fac[sid]["addedLs"] = 0.0, round(fac[sid]["baseLs"] * fac[sid]["kUnit"], 3), round(fac[sid]["baseLs"] * (fac[sid]["kUnit"] - 1), 3)
                fac[sid]["consumersProjected"] = fac[sid]["consumersBase"]
                continue
            nodes = [n for n, m in emap.items() if m.get("sector") == sid and n in wn.junction_name_list]
            inside = [n for n in nodes if poly.contains(Point(*wn.get_node(n).coordinates))]
            area_nodes[sid] = inside or sorted(nodes, key=lambda n: poly.distance(Point(*wn.get_node(n).coordinates)))[:2]
    hs.apply_projection(wn, emap, proj, fac, area_nodes, changes, LEAK_CATEGORY)
    for f in fac.values():
        f.pop("kUnit", None)
        f.pop("addLs", None)
    return {"sectors": fac, "areaNodes": area_nodes, "area": proj.get("area", "setores"), "geometry": geom,
            "kind": "cenário condicional (crescimento definido pelo usuário; não é previsão estatística)", "params": proj}



def registered_sources(db: Session, r, wn) -> tuple[list[dict], list[dict], list[str]]:
    """The registered reservoirs of the model and the transfers registered between reservoirs, as the engine reads them, and what the register
    does not say. The inflow is not in the register: it goes as zero, a hypothesis to edit."""
    from .reservoir import lake_of
    from .system import load_system

    rows, flows = load_system(db, r["system"])
    assets, by_asset, emap = {a["id"]: a for a in rows}, {}, r["map"] or {}
    for el, m in emap.items():
        if m.get("asset"):
            by_asset.setdefault(m["asset"], []).append(el)
    is_lake = lambda i: (assets.get(i) or {}).get("kind") == "manancial"  # noqa: E731
    flows = [x for x in flows if x["kind"] == "transferencia" and is_lake(x["source_id"]) and is_lake(x["target_id"])]
    in_model = list(dict.fromkeys(m["asset"] for n, m in emap.items() if n in wn.reservoir_name_list and is_lake(m.get("asset"))))
    daily = lambda v, kind: {"values": [v], "kind": kind}  # noqa: E731
    sources, transfers, notes, key = [], [], [], {}
    for i in dict.fromkeys([*(in_model or [None]), *(x for f in flows for x in (f["source_id"], f["target_id"]))]):
        try:
            if i is None or i in in_model:
                lake, intake, valves, _ = lake_link(wn, emap, by_asset, assets, i)
                if not any(v in wn.valve_name_list for v in valves):
                    raise HTTPException(422, f"{assets[intake]['name']}: o modelo não tem válvula de controle de vazão (FCV) na captação.")
                at = {"node_id": next(n for n in by_asset[lake.id] if n in wn.reservoir_name_list), "intake_link": valves[0]}
            else:
                lake, at = lake_of(assets[i]), {"id": f"MANANCIAL-{len(sources) + 1}"}
            if lake.volume is None:
                raise HTTPException(422, f"{lake.name}: cadastre o volume armazenado.")
        except HTTPException as e:  # this one stays at a fixed level (or out of the balance), and the screen says why
            notes.append(e.detail)
            continue
        key[lake.id] = at.get("node_id") or at["id"]
        sources.append({**at, "name": lake.name[:120], "level_volume": [[float(h), float(v)] for h, v in zip(lake.levels, lake.volumes)],
                        "capacity_hm3": lake.cap, "initial_volume_hm3": lake.volume, "inflow_m3s": daily(0, "hipotese"), "evaporation_mm_day": daily(lake.evap_mm_day, "declarado"),
                        "other_use": {"name": "outras saídas cadastradas", "demand_m3s": daily(lake.other_hm3_day * 1e6 / 86400, "declarado"), "priority": "before_supply"} if lake.other_hm3_day else None})
    for x in flows:
        a, b = x["source_id"], x["target_id"]
        name = f"{assets[a]['name']} → {assets[b]['name']}"
        if not x["capacity_ls"]:
            notes.append(f"Transferência {name}: cadastre a capacidade.")
        elif a in key and b in key:
            transfers.append({"id": f"TRANSF-{len(transfers) + 1}", "name": name[:120], "from_source": key[a], "to_source": key[b], "capacity_ls": x["capacity_ls"]})
    return sources, transfers, notes


def STEP_S(dur_h: int) -> int:
    """Computed (report) step of the run. Pumps and tank controls switch between the 15-min hydraulic steps, and sampling them
    coarsely biases the volumes. Measured on a 30-day scenario with restricted intake: served 89.45% with a 5.7% mass gap at 15 min,
    86.11% / 2.2% at 5 min, 84.79% / 0.8% at 1 min. 1 min for every duration (about 3 times the run time of 5 min)."""
    return 60


def lake_link(wn, emap: dict, by_asset: dict, assets: dict, aid: str | None = None):
    """(reservoir, intake asset, its control valves or pumps, intake limit in L/s): the fixed-level node mapped to an asset "manancial" and its intake."""
    from .reservoir import lake_of
    aid = aid or next((m["asset"] for n, m in emap.items() if n in wn.reservoir_name_list and (assets.get(m.get("asset")) or {}).get("kind") == "manancial"), None)
    if not aid:
        raise HTTPException(422, "O modelo não tem um nível fixo associado a um manancial: associe o nó em Dados › Modelos hidráulicos.")
    near = [k for k in wn.link_name_list if {wn.get_link(k).start_node_name, wn.get_link(k).end_node_name} & set(by_asset[aid])]
    intakes = [emap[k]["asset"] for k in near if (assets.get((emap.get(k) or {}).get("asset")) or {}).get("kind") == "captacao"]
    if not intakes:
        raise HTTPException(422, "Nenhuma captação ligada ao manancial no modelo: associe a bomba ou a válvula a uma captação.")
    fcvs, pumps, _ = hs.asset_links(wn, by_asset, intakes[0])
    cap = (assets[intakes[0]]["attrs"] or {}).get("capacidade_nominal_ls") or (wn.get_link(fcvs[0]).initial_setting * 1000 if fcvs else None)
    if not cap:
        raise HTTPException(422, f"{assets[intakes[0]]['name']}: cadastre a capacidade nominal da captação.")
    return lake_of(assets[aid]), intakes[0], fcvs or pumps, cap


def run_for_scenario(db: Session, system: str, params: dict) -> dict:
    """Full run of a saved scenario: model -> scenario values -> EPANET -> compact hourly result + sector/asset figures."""
    from .system import load_system, sector_consumers

    mid = params.get("model_id") or model_of(db, system)
    row = db.execute(text("SELECT id, name, inp, map, rev FROM hyd_models WHERE id = :id"), {"id": mid}).mappings().first()
    if not row:
        raise HTTPException(404, "Modelo hidráulico não encontrado: abra Dados › Modelos hidráulicos.")
    t0 = time.perf_counter()

    def build(restrict_day):
        """Model with the scenario applied; `restrict_day` (1-based) overrides the day the intake restriction starts."""
        extra: dict = {}
        rp = v0 = None
        wn = load_wn(row["inp"])
        v = validate(wn)
        if not v["ok"]:
            raise HTTPException(422, {"message": "O modelo tem inconsistências que impedem a execução.", "errors": v["errors"]})
        assets = {a["id"]: a for a in load_system(db, system)[0]}
        emap = row["map"] or {}
        extra = {}
        try:
            changes = apply_scenario(wn, emap, params, assets)
            by_asset: dict[str, list[str]] = {}
            for el, m in emap.items():
                if m.get("asset"):
                    by_asset.setdefault(m["asset"], []).append(el)
            unavailable = hs.initial_unavailable(params, assets, by_asset)
            consumer_pats = {d.pattern_name for _, j in wn.junctions() for d in j.demand_timeseries_list if d.category != LEAK_CATEGORY and d.pattern_name}
            dur = hs.apply_period(wn, params, changes, consumer_pats)
            if params.get("demand_basis") == "efetiva":  # expansion as new population: every sector at the version-3 rate per matrícula
                for n, mm in emap.items():
                    if mm.get("demEfetivaLs") is not None and n in wn.junction_name_list:
                        cons = [d for d in wn.get_node(n).demand_timeseries_list if d.category != LEAK_CATEGORY]
                        tot = sum(d.base_value for d in cons) or 1
                        for d in cons:
                            d.base_value = mm["demEfetivaLs"] / 1000 * d.base_value / tot * (1 + (params.get("demand_change_pct") or 0) / 100)
                changes.append("Demanda EFETIVA da expansão: os novos bairros são população nova — cada setor com 0,0356 L/s por matrícula "
                               "(Cohama 150 e Vinhais 135 L/s como antes; +427,5 L/s nos quatro setores novos; total 712,5 L/s).")
            if params.get("condition") == "elevado":
                k = float(params.get("peak_day_factor") or 1.2)
                for _, j in wn.junctions():
                    for d in j.demand_timeseries_list:
                        if d.category != LEAK_CATEGORY:
                            d.base_value *= k
                changes.append(f"Condição representativa: dia de demanda elevada (consumo × {k:.2f}, hipótese editável).")
            if params.get("projection"):
                extra["projection"] = project(db, wn, emap, params["projection"], assets, changes)
            events = list(params.get("events") or [])
            lims = {aid: wn.get_link(f).initial_setting * 1000 for aid in by_asset for f in hs.asset_links(wn, by_asset, aid)[0][:1]}
            events += hs.expand_ramps(params, dur, assets, lims)
            if params.get("hydro"):  # hydrological condition -> daily availability of the intake -> EPANET time controls
                from . import availability as av
                hp = av.HydroIn(**{**params["hydro"], "days": max(1, dur // 24)})
                extra["hydro"] = av.series(db, hp)
                events += av.events(extra["hydro"])
                changes.append(f"Condição hidrológica ({ {'historico': 'histórico observado', 'cenario': 'cenário manual', 'projecao': 'projeção estatística'}[hp.mode] }): "
                               f"disponibilidade da captação de {min(d['availabilityLs'] for d in extra['hydro']['days']):.0f} a "
                               f"{max(d['availabilityLs'] for d in extra['hydro']['days']):.0f} L/s, um valor por dia (regra-hipótese sobre Q/Q95 da estação {extra['hydro']['station']}).")
            rp = None
            if params.get("reservoir") is not None:  # storage reservoir coupled to the run
                from . import reservoir as rv
                rp = rv.ReservoirIn(**params["reservoir"])
                lake, capa, extra["_intake"], cap = lake_link(wn, emap, by_asset, assets)
                v0, origin0 = rv.initial(lake, rp)
                for n in by_asset[lake.id]:
                    if n in wn.reservoir_name_list:
                        wn.get_node(n).base_head = round(lake.cota(v0), 2)  # lake level of the initial volume (fixed in the run)
                pl = rv.pre_limits(lake, rp, max(1, dur // 24), cap, capa, day=restrict_day)
                extra["_lake"], extra["_limit"] = lake, cap * 86400 / 1e9
                events += pl
                extra["_restrictDay"] = pl[0]["t_h"] // 24 + 1 if pl else None
                changes.append(f"{lake.name}: volume inicial {v0:.2f} hm³ ({100 * v0 / lake.cap:.1f}%, {origin0}); nível {lake.cota(v0):.2f} m no EPANET; "
                               f"referência operacional {rp.ref_min_pct:g}%; abaixo dela a captação fica a {100 * rp.restricted_fraction:.0f}%.")
            if params.get("flood"):
                from .flood import exposure, flood_events
                extra["flood"] = exposure(db, system, params["flood"])
                events += flood_events(extra["flood"], dur)
            if rp is not None and rp.treatment_loss_pct:
                # the intake limits RAW water and EPANET carries the water that leaves treatment: the produced water can be at most
                # intake × (1 − loss). Before, the limit was applied to the produced water, so a loss raised the raw withdrawal above
                # the intake capacity (30%: 198 L/s raw through a 166.7 L/s intake) and never reduced supply.
                k = 1 - rp.treatment_loss_pct / 100
                for f in hs.asset_links(wn, by_asset, capa)[0]:
                    wn.get_link(f).initial_setting *= k
                events = [{**e, "value": e["value"] * k} if e.get("action") == "capacity" and e.get("target") == capa and e.get("value") is not None else e for e in events]
                changes.append(f"Perda no tratamento de {rp.treatment_loss_pct:.0f}% (hipótese): a captação limita a água bruta; a produção máxima fica em "
                               f"{cap * k:.1f} L/s ({cap:.1f} L/s × {k:.2f}).")
            unavailable += hs.apply_events(wn, by_asset, assets, events, dur, changes)
        except ValueError as e:
            raise HTTPException(422, str(e))
        # computed step: 1 min (see STEP_S). Pumps cycle between 15 min instants, and sampling them every
        # 15 min overstated the served share (77.1% vs 73.7% at 1 min, 72 h failure) and left a 5% gap in the mass balance.
        return wn, v, assets, emap, changes, unavailable, extra, rp, v0, dur

    # Coupling with the lake: the restriction starts on the day the stored volume crosses the operational reference. The
    # first pass plans it with the intake at its limit (an upper bound of the withdrawal, so the crossing can only come
    # later); when the balance with the withdrawals EPANET computed crosses on another day, the run is repeated with that
    # day (at most 3 passes). Without this the alternative with less withdrawal (loss reduction) was restricted too early.
    day, tried = None, []
    for _ in range(3):
        wn, v, assets, emap, changes, unavailable, extra, rp, v0, dur = build(day)
        res = run(wn, STEP_S(dur))
        if rp is None:
            break
        from . import reservoir as rv
        b = rv.balance(extra["_lake"], rp, rv.daily_withdrawal(res, extra["_intake"], rp.treatment_loss_pct), max(1, dur // 24))
        used = extra.get("_restrictDay")
        post = b["firstBelowRefDay"] if b["firstBelowRefDay"] and b["firstBelowRefDay"] <= max(1, dur // 24) else None
        tried.append({"restrictionDay": used, "crossingDay": post})
        if post == used or post is None and used is None:
            break
        if any(t["restrictionDay"] == post for t in tried):
            # oscillation (restricting on day d crosses on d+1, restricting on d+1 crosses on d): no fixed point. Keep the
            # conservative pass, the EARLIER restriction, so the result never favours the scenario (flagged as inconsistent)
            early = min(t["restrictionDay"] for t in tried if t["restrictionDay"] is not None)
            if used == early:
                break
            day = early
            continue
        day = post if post is not None else 10**6
    extra.pop("_restrictDay", None)
    lake, intake, limit = extra.pop("_lake", None), extra.pop("_intake", None), extra.pop("_limit", None)

    res.update(aggregate(res, wn, emap, assets))
    secs = {sid: a["nodes"] for sid, a in res["assets"].items() if a["kind"] == "setor"}
    res["indicators"] = hs.indicators(res, wn, secs, {k: v["name"] for k, v in assets.items()}, emap, unavailable)
    m = res["indicators"]["mass"]
    if abs(m["gapPct"]) > 3:
        res["run"]["valid"] = False
        res["run"]["seriousWarnings"].append(f"balanço de massa do período não fecha: {m['gapPct']:+.1f}% (nós × fontes − tanques)")
    res["run"]["massGapPct"] = m["gapPct"]
    res["sources"] = hs.source_stress(res, wn, emap, assets, extra.get("hydro"))
    res["consumerSeverity"] = consumer_severity(db, res["indicators"]["nodes"], system)
    if rp is not None:  # the withdrawals EPANET computed feed the daily balance of the lake (after the run: no circularity)
        from . import reservoir as rv
        sup = rv.daily_withdrawal(res, intake, rp.treatment_loss_pct)
        b = rv.balance(lake, rp, sup, max(1, dur // 24), limit)
        ind = rv.indicators(lake, b, rp, v0, max(1, dur // 24), res["sources"])
        produced = rv.daily_withdrawal(res, intake, 0)
        raw_m3, prod_m3 = ind["storage"]["supplyHm3"] * 1e6, sum(produced) * 1e6
        last = tried[-1] if tried else {}
        res["reservoir"] = {"name": lake.name, "params": rp.model_dump(), "origin": b["origin"], "rates": b["rates"], "refHm3": b["refHm3"],
                            "days": b["days"], "indicators": ind,
                            # EPANET carries the flow that enters the treated-water side; the loss in treatment is a hypothesis
                            # applied only to the lake (raw = produced / (1 - loss)), never subtracted twice
                            "treatment": {"lossPct": rp.treatment_loss_pct, "rawM3": round(raw_m3), "producedM3": round(prod_m3), "lossM3": round(raw_m3 - prod_m3),
                                          "note": ("água bruta retirada do açude = água que o EPANET leva à ETA ÷ (1 − perda no tratamento, hipótese); a rede EPANET começa na produção"
                                                   if rp.treatment_loss_pct else "sem perda no tratamento: água bruta retirada = água que o EPANET leva à ETA")},
                            "withdrawalLink": f"{', '.join(intake)} (vazão da captação no EPANET)" + (f"; água bruta = vazão ÷ {1 - rp.treatment_loss_pct / 100:.2f} (perda no tratamento de {rp.treatment_loss_pct:.0f}%, hipótese)" if rp.treatment_loss_pct else ""),
                            "couplingPasses": tried, "couplingConsistent": last.get("restrictionDay") == last.get("crossingDay"),
                            "coupling": "A captação é restringida a partir do dia em que o volume do manancial cruza a referência operacional. A primeira execução estima esse dia "
                                        "com a captação no limite; se o balanço com as retiradas calculadas pelo EPANET cruzar em outro dia, a execução é repetida com esse dia "
                                        f"(até 3 execuções; nesta: {len(tried)})."}
        if not res["reservoir"]["couplingConsistent"]:
            res["run"]["warnings"].append({"text": f"acoplamento açude × EPANET sem ponto fixo: restrição no dia {last.get('restrictionDay')}, cruzamento no dia {last.get('crossingDay')}", "count": 1})
    res.update(extra)
    thin(res)
    cons = sector_consumers(db, [i for i, a in res["assets"].items() if a["kind"] == "setor"])
    res.update({"method": "hidraulica", "model": {"id": row["id"], "name": row["name"], "rev": row["rev"], **summary(wn)},
                "changes": changes, "validation": v, "consumers": cons, "explanation": explain_h(res, cons)})
    res["nodeXY"] = {n: [round(c, 6) for c in wn.get_node(n).coordinates] for n in wn.junction_name_list if wn.get_node(n).coordinates}
    res["run"]["totalS"] = round(time.perf_counter() - t0, 3)
    return res


# ---------------------------------------------------------------- API

def get_model(db: Session, mid: str):
    r = db.execute(text("SELECT * FROM hyd_models WHERE id = :id"), {"id": mid}).mappings().first()
    if not r:
        raise HTTPException(404, "Modelo hidráulico não encontrado.")
    return r


def model_out(r, full=True) -> dict:
    wn = load_wn(r["inp"])
    d = {"id": r["id"], "system": r["system"], "name": r["name"], "synthetic": r["synthetic"], "source": r["source"], "rev": r["rev"],
         "updatedAt": r["updated_at"].isoformat(), "summary": summary(wn), "validation": validate(wn), "geographic": geographic(wn),
         "inpBytes": len(r["inp"].encode()), "engine": ENGINE}
    if full:
        emap = r["map"] or {}
        d["map"] = emap
        d["geojson"] = geojson(wn, emap) if d["geographic"] else None
        d["elements"] = {"nodes": {n: element_props(wn, n, "node") for n in wn.node_name_list},
                         "links": {n: element_props(wn, n, "link") for n in wn.link_name_list}}
        d["patterns"] = {n: list(wn.get_pattern(n).multipliers) for n in wn.pattern_name_list}
    return d


@router.get("/engine")
def engine_info():
    return ENGINE


@router.get("/models")
def list_models(db: Db, system: str):
    rows = db.execute(text("SELECT * FROM hyd_models WHERE system = :s ORDER BY created_at"), {"s": system}).mappings().all()
    return {"system": system, "models": [model_out(r, full=False) for r in rows], "engine": ENGINE}


@router.get("/models/{mid}")
def read_model(mid: str, db: Db):
    return model_out(get_model(db, mid))


@router.get("/models/{mid}/engine-input")
def engine_input(mid: str, db: Db):
    """The registered network in the form of the simulation engine (/api/v1): the .inp, which register asset each element belongs to,
    its sectors and the demand category that stands for real losses."""
    r = get_model(db, mid)
    wn = load_wn(r["inp"])
    links, parts, out = set(wn.link_name_list), {}, []
    for el, m in (r["map"] or {}).items():
        if m.get("asset"):
            kind = "link" if el in links else "node"
            key = (kind, m["asset"])
            parts[key] = parts.get(key, 0) + 1
            out.append({"source": "cadastro", "layer": f"ativos-{'trechos' if kind == 'link' else 'nos'}", "source_id": m["asset"], "element_kind": kind, "element_id": el, "part": parts[key]})
    sectors: dict[str, list[str]] = {}
    for el, m in (r["map"] or {}).items():
        if m.get("sector") and el in wn.junction_name_list:
            sectors.setdefault(m["sector"], []).append(el)
    names = dict(db.execute(text("SELECT id, name FROM ops_assets WHERE id = ANY(:ids)"), {"ids": list(sectors)}).all())
    losses = any(d.category == LEAK_CATEGORY for _, j in wn.junctions() for d in j.demand_timeseries_list)
    sources, transfers, notes = registered_sources(db, r, wn)
    return {"inp": r["inp"], "map": out, "sources": sources, "transfers": transfers, "source_notes": notes, "sectors": [{"id": k, "name": names.get(k, k), "nodes": v} for k, v in sectors.items()],
            # nobody measures the loss of each node: how it is spread over the network is a hypothesis
            "water_uses": [{"use": "loss", "kind": "hipotese", "category": LEAK_CATEGORY}] if losses else []}


@router.get("/models/{mid}/inp")
def export_inp(mid: str, db: Db):
    r = get_model(db, mid)
    return Response(r["inp"], media_type="text/plain; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{mid}.inp"'})


def reproject(wn, crs: str):
    if crs in ("", "4326", "EPSG:4326"):
        return
    from pyproj import Transformer

    tr = Transformer.from_crs(crs if ":" in crs else f"EPSG:{crs}", "EPSG:4326", always_xy=True)
    for _, n in wn.nodes():
        if n.coordinates:
            n.coordinates = tr.transform(*n.coordinates)
    for _, l in wn.links():
        if getattr(l, "vertices", None):
            l.vertices = [tr.transform(*v) for v in l.vertices]


@router.post("/models", status_code=201)
async def import_model(db: Db, file: UploadFile = File(...), name: str = Form(...), system: str = Form(...), crs: str = Form("4326")):
    """Import an EPANET .inp. It is read by WNTR, validated and stored once; coordinates in another CRS are converted to lon/lat."""
    raw = await file.read(MAX_INP + 1)
    if len(raw) > MAX_INP:
        raise HTTPException(413, "Arquivo .inp acima de 2 MB: este protótipo trabalha com redes pequenas.")
    try:
        inp = raw.decode("utf-8")
    except UnicodeDecodeError:
        inp = raw.decode("latin-1")
    try:
        wn = load_wn(inp)
        reproject(wn, crs.strip().upper())
    except Exception as e:
        raise HTTPException(422, {"message": "Arquivo .inp inválido (elementos, conexões ou parâmetros).", "detail": str(e)[:500]})
    v = validate(wn)
    mid = str(uuid.uuid4())
    emap = {}
    for name_, n in wn.nodes():  # an existing [TAGS] entry may name a YbyGIS asset
        if getattr(n, "tag", None):
            emap[name_] = {"asset": n.tag}
    for name_, l in wn.links():
        if getattr(l, "tag", None):
            emap[name_] = {"asset": l.tag}
    t = now()
    db.execute(text("""INSERT INTO hyd_models (id, system, name, inp, map, synthetic, source, rev, created_at, updated_at)
        VALUES (:id, :s, :n, :inp, CAST(:m AS jsonb), false, :src, 1, :t, :t)"""),
               {"id": mid, "s": system, "n": name.strip()[:120] or file.filename, "inp": write_inp(wn), "m": json.dumps(emap), "t": t,
                "src": f"Importado de {file.filename}"})
    db.commit()
    return {**model_out(get_model(db, mid), full=False), "validation": v}


class MapIn(BaseModel):
    base_rev: int
    map: dict[str, dict[str, str | int | float | None]]  # asset, link, sector (checked) + layout notes of the demonstration


@router.put("/models/{mid}/map")
def set_map(mid: str, body: MapIn, db: Db):
    """Associate EPANET elements with YbyGIS assets, connections and sectors (ids checked against the register)."""
    r = get_model(db, mid)
    if body.base_rev != r["rev"]:
        raise HTTPException(409, "O modelo foi alterado em outra janela.")
    wn = load_wn(r["inp"])
    names = set(wn.node_name_list) | set(wn.link_name_list)
    assets = {x for (x,) in db.execute(text("SELECT id FROM ops_assets"))}
    links = {x for (x,) in db.execute(text("SELECT id FROM ops_links"))}
    errs, clean = [], {}
    for el, m in body.map.items():
        if el not in names:
            errs.append(f"Elemento {el} não existe no modelo.")
            continue
        m = {k: v for k, v in m.items() if v}
        for k, v in m.items():
            if k in ("asset", "sector") and v not in assets:
                errs.append(f"{el}: ativo {v} não cadastrado.")
            if k == "link" and v not in links:
                errs.append(f"{el}: conexão {v} não cadastrada.")
        if m:
            clean[el] = m
    if errs:
        raise HTTPException(422, {"message": "Vínculos inválidos.", "errors": errs[:30]})
    db.execute(text(f"UPDATE hyd_models SET map = CAST(:m AS jsonb), rev = rev + 1, updated_at = :t, {EDITED} WHERE id = :id"),
               {"m": json.dumps(clean), "t": now(), "id": mid})
    db.commit()
    return model_out(get_model(db, mid))


@router.delete("/models/{mid}", status_code=204)
def delete_model(mid: str, db: Db):
    get_model(db, mid)
    db.execute(text("DELETE FROM hyd_models WHERE id = :id"), {"id": mid})
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- tabular templates (CSV)

TEMPLATES = {
    "nos": ["id", "x_lon", "y_lat", "cota_m", "demanda_base_ls", "padrao", "pressao_minima_mca", "pressao_requerida_mca"],
    "tubulacoes": ["id", "no_inicial", "no_final", "comprimento_m", "diametro_mm", "rugosidade_hw", "estado", "material"],
    "bombas": ["id", "no_inicial", "no_final", "curva_vazao_ls_altura_m", "estado", "rotacao_relativa"],
    "reservatorios": ["id", "tipo", "x_lon", "y_lat", "cota_fundo_m", "nivel_inicial_m", "nivel_min_m", "nivel_max_m", "diametro_m", "carga_fixa_m"],
    "padroes": ["padrao", "hora", "fator"],
    "vinculos": ["elemento_epanet", "ativo_id", "conexao_id", "setor_id"],
}
TEMPLATE_HELP = {
    "nos": "cotas em m; demanda em L/s; pressões em mca (não bar: 1 bar ≈ 10,2 mca)",
    "tubulacoes": "comprimento em m; diâmetro em mm; rugosidade C de Hazen-Williams; estado ABERTA ou FECHADA",
    "bombas": "curva como pares vazão(L/s):altura(m) separados por ';', ex. 0:110;430:85;600:50",
    "reservatorios": "tipo TANQUE (nível variável) ou NIVEL_FIXO (carga fixa); níveis e cotas em m",
    "padroes": "fatores horários (média 1,0), hora 0 a 23",
    "vinculos": "associa o elemento do EPANET ao ativo, conexão ou setor cadastrado no YbyGIS",
}


@router.get("/templates/{kind}.csv")
def template(kind: str, db: Db, mid: str | None = None):
    """Template (header + unit notes), or with `mid` the current values of that model to edit and re-import."""
    if kind not in TEMPLATES:
        raise HTTPException(404, "Modelo de planilha inexistente.")
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(TEMPLATES[kind])
    w.writerow([f"# {TEMPLATE_HELP[kind]}"])
    if mid:
        r = get_model(db, mid)
        wn, emap = load_wn(r["inp"]), r["map"] or {}
        if kind == "nos":
            for n, j in wn.junctions():
                w.writerow([n, *j.coordinates, j.elevation, round(sum(d.base_value for d in j.demand_timeseries_list) * 1000, 3),
                            j.demand_timeseries_list[0].pattern_name if j.demand_timeseries_list else "", wn.options.hydraulic.minimum_pressure, wn.options.hydraulic.required_pressure])
        elif kind == "tubulacoes":
            for n, p in wn.pipes():
                w.writerow([n, p.start_node_name, p.end_node_name, round(p.length, 1), round(p.diameter * 1000, 1), p.roughness,
                            "FECHADA" if p.initial_status == LinkStatus.Closed else "ABERTA", ""])
        elif kind == "bombas":
            for n, p in wn.pumps():
                pts = ";".join(f"{q * 1000:g}:{h:g}" for q, h in wn.get_curve(p.pump_curve_name).points) if p.pump_type == "HEAD" else ""
                w.writerow([n, p.start_node_name, p.end_node_name, pts, "FECHADA" if p.initial_status == LinkStatus.Closed else "ABERTA", p.base_speed])
        elif kind == "reservatorios":
            for n, t in wn.tanks():
                w.writerow([n, "TANQUE", *t.coordinates, t.elevation, t.init_level, t.min_level, t.max_level, t.diameter, ""])
            for n, t in wn.reservoirs():
                w.writerow([n, "NIVEL_FIXO", *t.coordinates, "", "", "", "", "", t.base_head])
        elif kind == "padroes":
            for n in wn.pattern_name_list:
                for h, f in enumerate(wn.get_pattern(n).multipliers):
                    w.writerow([n, h, f])
        else:
            for el, m in emap.items():
                w.writerow([el, m.get("asset", ""), m.get("link", ""), m.get("sector", "")])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{kind}{"_" + mid if mid else ""}.csv"'})


def num(v, label, errs, lo=None):
    try:
        x = float(str(v).replace(",", "."))
    except ValueError:
        errs.append(f"{label}: número esperado, recebido “{v}”.")
        return None
    if lo is not None and x <= lo:
        errs.append(f"{label}: deve ser maior que {lo}.")
        return None
    return x


@router.post("/models/{mid}/csv/{kind}")
async def import_csv(mid: str, kind: str, db: Db, file: UploadFile = File(...), base_rev: int = Form(...)):
    """Update the model from a spreadsheet: nós and tubulações change existing elements (by id), padrões replace factors,
    vínculos replace the associations. Validated column by column; the model is validated again before it is saved."""
    if kind not in ("nos", "tubulacoes", "padroes", "vinculos"):
        raise HTTPException(422, "Importação por planilha disponível para nós, tubulações, padrões e vínculos; bombas e reservatórios pelo arquivo .inp.")
    r = get_model(db, mid)
    if base_rev != r["rev"]:
        raise HTTPException(409, "O modelo foi alterado em outra janela.")
    raw = (await file.read(MAX_INP)).decode("utf-8-sig", errors="replace")
    rows = [x for x in csv.DictReader(io.StringIO(raw), delimiter=";" if raw.count(";") >= raw.count(",") else ",") if not str(next(iter(x.values()), "")).startswith("#")]
    missing = [c for c in TEMPLATES[kind] if c not in (rows[0].keys() if rows else [])]
    if missing and kind != "vinculos":
        raise HTTPException(422, f"Colunas ausentes: {', '.join(missing)}.")
    wn, errs = load_wn(r["inp"]), []
    emap = r["map"] or {}
    if kind == "nos":
        for i, x in enumerate(rows, 2):
            if x["id"] not in wn.junction_name_list:
                errs.append(f"Linha {i}: nó {x['id']} não existe no modelo.")
                continue
            j = wn.get_node(x["id"])
            z, dmd = num(x["cota_m"], f"Linha {i} cota_m", errs), num(x["demanda_base_ls"], f"Linha {i} demanda_base_ls", errs)
            if z is not None:
                j.elevation = z
            if dmd is not None:
                if dmd < 0:
                    errs.append(f"Linha {i}: demanda negativa.")
                elif j.demand_timeseries_list:
                    j.demand_timeseries_list[0].base_value = dmd / 1000
    elif kind == "tubulacoes":
        for i, x in enumerate(rows, 2):
            if x["id"] not in wn.pipe_name_list:
                errs.append(f"Linha {i}: tubulação {x['id']} não existe no modelo.")
                continue
            p = wn.get_link(x["id"])
            L, D, C = num(x["comprimento_m"], f"Linha {i} comprimento_m", errs, 0), num(x["diametro_mm"], f"Linha {i} diametro_mm", errs, 0), num(x["rugosidade_hw"], f"Linha {i} rugosidade_hw", errs, 0)
            if D is not None and D < 10:
                errs.append(f"Linha {i}: diâmetro {D} — informe em mm (não em metros).")
            if None not in (L, D, C) and D >= 10:
                p.length, p.diameter, p.roughness = L, D / 1000, C
            st = (x.get("estado") or "").strip().upper()
            if st and st not in ("ABERTA", "FECHADA"):
                errs.append(f"Linha {i}: estado deve ser ABERTA ou FECHADA.")
            elif st:
                p.initial_status = LinkStatus.Closed if st == "FECHADA" else LinkStatus.Open
    elif kind == "padroes":
        pats: dict[str, dict[int, float]] = {}
        for i, x in enumerate(rows, 2):
            f = num(x["fator"], f"Linha {i} fator", errs)
            h = num(x["hora"], f"Linha {i} hora", errs)
            if f is not None and h is not None:
                if f < 0:
                    errs.append(f"Linha {i}: fator negativo.")
                pats.setdefault(x["padrao"].strip(), {})[int(h)] = f
        for n, hs in pats.items():
            vals = [hs.get(h) for h in range(max(hs) + 1)]
            if None in vals:
                errs.append(f"Padrão {n}: horas faltantes.")
            elif n in wn.pattern_name_list:
                wn.get_pattern(n).multipliers = vals
            else:
                wn.add_pattern(n, vals)
    else:
        new = {}
        for i, x in enumerate(rows, 2):
            el = (x.get("elemento_epanet") or "").strip()
            m = {k: (x.get(c) or "").strip() for k, c in (("asset", "ativo_id"), ("link", "conexao_id"), ("sector", "setor_id")) if (x.get(c) or "").strip()}
            if el:
                new[el] = m
        if errs:
            raise HTTPException(422, {"message": "Planilha com erros.", "errors": errs[:40]})
        return set_map(mid, MapIn(base_rev=base_rev, map=new), db)
    if errs:
        raise HTTPException(422, {"message": "Planilha com erros; nada foi alterado.", "errors": errs[:40]})
    v = validate(wn)
    if not v["ok"]:
        raise HTTPException(422, {"message": "Depois da planilha o modelo ficaria inconsistente; nada foi alterado.", "errors": v["errors"]})
    db.execute(text(f"UPDATE hyd_models SET inp = :inp, rev = rev + 1, updated_at = :t, {EDITED} WHERE id = :id"), {"inp": write_inp(wn), "t": now(), "id": mid})
    db.commit()
    return model_out(get_model(db, mid), full=False)


# ---------------------------------------------------------------- engine validation (reference network)

_CHECK: dict | None = None


def engine_check(force: bool = False) -> dict:
    """Run EPANET's reference network Net1 (US EPA, shipped with WNTR) three ways and compare: WNTR EpanetSimulator
    (what YbyGIS uses) against a direct, independent call of the EPANET 2.2 toolkit, and against WNTR's own Python solver
    (WNTRSimulator, a different implementation of the same equations). Heads in m, flows in L/s."""
    global _CHECK
    if _CHECK and not force:
        return _CHECK
    from wntr.epanet.toolkit import ENepanet

    path = os.path.join(os.path.dirname(wntr.__file__), "library", "networks", "Net1.inp")
    wn = wntr.network.WaterNetworkModel(path)
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as d:
        r = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=os.path.join(d, "n1"), version=2.2)
        H, Q = r.node["head"], r.link["flowrate"]
        en = ENepanet(version=2.2)
        en.ENopen(path, os.path.join(d, "tk.rpt"), os.path.join(d, "tk.bin"))
        en.ENopenH()
        en.ENinitH(0)
        dh = dq = 0.0
        n = 0
        ft, gpm = 0.3048, 0.0283168466 / 448.831  # Net1 is in feet and GPM: same factors as EPANET's own unit conversion
        while True:
            t = en.ENrunH()
            if t % 3600 == 0 and t in H.index:
                for name in wn.junction_name_list:
                    dh = max(dh, float(abs(en.ENgetnodevalue(en.ENgetnodeindex(name), 10) * ft - H.at[t, name])))
                for name in wn.pipe_name_list:
                    dq = max(dq, float(abs(en.ENgetlinkvalue(en.ENgetlinkindex(name), 8) * gpm - Q.at[t, name])) * 1000)
                n += 1
            if en.ENnextH() <= 0:
                break
        en.ENcloseH()
        en.ENclose()
    tk_s = time.perf_counter() - t0
    w = wntr.sim.WNTRSimulator(wntr.network.WaterNetworkModel(path)).run_sim()
    common = H.index.intersection(w.node["head"].index)
    jn = wn.junction_name_list
    dh_w = float((H.loc[common, jn] - w.node["head"].loc[common, jn]).abs().max().max())
    dq_w = float((Q.loc[common] - w.link["flowrate"].loc[common]).abs().max().max() * 1000)
    _CHECK = {"network": "Net1 (EPANET, US EPA)", "instants": n, "elapsedS": round(tk_s, 3),
              "toolkit": {"maxHeadDiffM": dh, "maxFlowDiffLs": dq, "toleranceHeadM": 1e-3, "toleranceFlowLs": 1e-2,
                          "ok": dh < 1e-3 and dq < 1e-2},
              "wntrSimulator": {"maxHeadDiffM": round(dh_w, 4), "maxFlowDiffLs": round(dq_w, 4), "toleranceHeadM": 0.05, "toleranceFlowLs": 0.5,
                                "ok": dh_w < 0.05 and dq_w < 0.5},
              **ENGINE}
    _CHECK["ok"] = _CHECK["toolkit"]["ok"] and _CHECK["wntrSimulator"]["ok"]
    return _CHECK


@router.get("/engine/check")
def engine_check_api(force: bool = False):
    return engine_check(force)
