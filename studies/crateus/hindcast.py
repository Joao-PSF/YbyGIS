"""Reconstitution of the 2012–2014 fall of Carnaubal with the YbyGIS engine (EPANET + Ribasim), from the files of fetch.py.

    YBY_RIBASIM_HOME=... python studies/crateus/hindcast.py

Writes the engine inputs to model/ and prints observed × simulated. Nothing here is fitted to 2012–2014: the evaporation comes from
Aug–Nov 2025 only, the withdrawal from the drought plan, the operation from the sanitation plan. Hypotheses are listed in each input.
"""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

from triage import LS, Reservoir

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent.parent / "backend"))
from ybygis_engine.contract import RunRequest  # noqa: E402
from ybygis_engine.runner import execute  # noqa: E402
from ybygis_engine.store import Store  # noqa: E402

CAP = {"carnaubal": 46.62, "batalhao": 2.77}  # 2022 survey; spill level of the portal curve
CITY_LS = 130  # mean operated by Cagece 2008–2014, drought plan [1]
BAT_KEEP = 1.7  # hypothesis: Cogerh releases while Batalhão is below its first reading (May 2013)
# Calendar: the intake moved to Carnaubal from 26/08/2013 to 02/04/2014 [10]; the windows avoid that and the Flor do Campo release
WINDOWS = [("2012-01-01", "2013-08-08"), ("2014-05-20", "2014-12-31")]
# 2026: direct intake at Carnaubal since 2022, resolution 01/2026 (105 L/s there, 50 L/s at Batalhão); the 2025 fit already saw the method, not these days
NOW = ("2026-06-29", "2026-12-17", 105, 50)


def nearest(read: dict, day: str) -> str:
    d = dt.date.fromisoformat(day)
    return min(read, key=lambda k: abs((dt.date.fromisoformat(k) - d).days))


def monthly_evaporation(car: Reservoir) -> dict[int, float]:
    """mm/day for Aug–Nov from the 2025 readings at 163 L/s (resolution 01/2025); other months: the mean of the four (hypothesis)."""
    mm = {}
    for m in (8, 9, 10, 11):
        a, b = nearest(car.read, f"2025-{m:02d}-01"), nearest(car.read, f"2025-{m + 1:02d}-01")
        mm[m] = round(car.evaporation(a, b, 163), 2)
    mean = round(sum(mm.values()) / 4, 2)
    return {m: mm.get(m, mean) for m in range(1, 13)}


def curve(r: Reservoir) -> list[list[float]]:
    out = []
    for h, v, _ in r.curve:
        if not out or (h > out[-1][0] and v > out[-1][1]):
            out.append([h, round(v, 6)])
    return out


def model(start: str, end: str, mm: dict[int, float], car: Reservoir, bat: Reservoir, city_ls: float, now: tuple | None = None, v0: tuple | None = None) -> dict:
    """v0: initial volumes (Carnaubal, Batalhão) from a previous run instead of the readings of `start`."""
    car_ls, bat_ls = (now[2], now[3]) if now else (city_ls, city_ls)
    d0, d1 = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    days = (d1 - d0).days
    evap = [mm[(d0 + dt.timedelta(i)).month] for i in range(days + 1)]
    v_car, v_bat = v0 or (car.read[start], bat.read.get(start, BAT_KEEP))

    def source(node, link, r, name, v0, ref):
        return {"node_id": node, "intake_link": link, "name": name, "level_volume": curve(r), "capacity_hm3": CAP[name.lower().replace("ã", "a")],
                "initial_volume_hm3": v0, "inflow_m3s": {"values": [0], "kind": "hipotese"}, "evaporation_mm_day": {"values": evap, "kind": "derivado"},
                "initial_reference": {"dataset": "Portal Hidrológico do Ceará", "origin": ref or f"sem leitura: {v0} hm³ por hipótese", "kind": "observado" if ref else "hipotese"}}

    return {
        "schema_version": "1.0", "project_id": "crateus", "system_id": "crateus-sede", "model_revision": "r01",
        "scenario_id": f"teste-{start[:7]}" if now else f"reconstituicao-{start[:7]}-{city_ls}ls", "start": f"{start}T00:00:00-03:00",
        "network": {"format": "structured",
                    "reservoirs": [{"id": "CAR", "head_m": 400}, {"id": "BAT", "head_m": 400}],
                    "junctions": [{"id": "JC", "elevation_m": 250}, {"id": "JB", "elevation_m": 250}, {"id": "CIDADE", "elevation_m": 250, "demand_ls": car_ls + bat_ls if now else city_ls}],
                    "pipes": [{"id": "PC", "from_node": "CAR", "to_node": "JC", "length_m": 100, "diameter_mm": 300, "roughness": 130, "status": "CV"},
                              {"id": "PB", "from_node": "BAT", "to_node": "JB", "length_m": 100, "diameter_mm": 300, "roughness": 130, "status": "CV"}],
                    "valves": [{"id": "VC", "from_node": "JC", "to_node": "CIDADE", "type": "FCV", "diameter_mm": 300, "setting": car_ls},
                               {"id": "VB", "from_node": "JB", "to_node": "CIDADE", "type": "FCV", "diameter_mm": 300, "setting": bat_ls}]},
        "simulation": {"duration_s": days * 86400, "hydraulic_step_s": 3600, "output_interval_s": 86400, "demand_model": "PDA",
                       "minimum_pressure_mca": 0, "required_pressure_mca": 10},
        "provenance": [{"dataset": "Portal Hidrológico do Ceará", "origin": "curvas cota-área-volume e leituras, acesso 17/12/2026", "kind": "observado"},
                       {"dataset": "Plano de Gestão Proativa de Secas do Carnaubal", "origin": "captação média operada 2008–2014", "kind": "observado"},
                       {"dataset": "Plano Municipal de Saneamento de Crateús (2015)", "origin": "captação no Batalhão e período da adutora do Carnaubal", "kind": "observado"}],
        "fidelity": {"representation": "sectors", "calibration": "none",
                     "hypotheses": ["A cidade é um nó: sem rede, sem pressão por setor.",
                                    f"Captação constante de {car_ls} L/s no Carnaubal e {bat_ls} L/s no Batalhão, a alocação aprovada." if now else f"Captação constante de {city_ls} L/s, toda no Batalhão (rodízio não representado).",
                                    "Afluência zero: chuva e escoamento da bacia não entram.",
                                    "Evaporação de ago–nov ajustada nas leituras de 2025 com a captação aprovada; demais meses com a média dos quatro.",
                                    "A mesma evaporação em mm/dia nos dois açudes.",
                                    *([] if now else [f"A Cogerh solta água do Carnaubal enquanto o Batalhão está abaixo de {BAT_KEEP} hm³; comporta de até 300 L/s; um dia de percurso; sem perda no rio."])]},
        "sectors": [{"id": "sede", "name": "Sede", "nodes": ["CIDADE"]}],
        "sources": [source("CAR", "VC", car, "Carnaubal", v_car, start) | ({} if now else {"intake_periods": [{"since": "2013-08-26", "until": "2014-04-02"}]}),
                    source("BAT", "VB", bat, "Batalhão", min(v_bat, CAP["batalhao"]), start if start in bat.read else None)],
        "transfers": [] if now else [{"id": "RIO", "name": "Rio Poti, Carnaubal → Batalhão", "from_source": "CAR", "to_source": "BAT", "capacity_ls": 300,
                       "to_below_hm3": BAT_KEEP, "travel_days": 1}],
    }


def compare(sim: dict[str, float], read: dict[str, float], cap: float) -> dict:
    days = [d for d in sim if d in read]
    err = [sim[d] - read[d] for d in days]
    low = [sim[d] - read[d] for d in days if read[d] < 0.1 * cap]
    out = {"leituras": len(days), "erro_medio_hm3": round(sum(map(abs, err)) / len(err), 3), "vies_hm3": round(sum(err) / len(err), 3),
           "erro_abaixo_10pct_hm3": round(sum(map(abs, low)) / len(low), 3) if low else None}
    for pct in (5, 2, 1):
        x = pct / 100 * cap
        first = lambda s: next((d for d in sorted(s) if s[d] <= x), None)  # noqa: E731
        a, b = first({d: read[d] for d in days}), first(sim)
        if a == days[0]:  # already below at the start: nothing to date
            a = b = None
        out[f"cruza_{pct}pct"] = {"lido": a, "simulado": b, "dias": (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days if a and b else None}
    # criteria of README, fixed before the model for Carnaubal; None: not evaluated (no reading below 10 %, no crossing in the readings)
    ok = lambda v, limit: None if v is None else abs(v) <= limit  # noqa: E731
    out["aceite"] = {"erro_medio": ok(out["erro_medio_hm3"], 0.02 * cap), "abaixo_10pct": ok(out["erro_abaixo_10pct_hm3"], 0.25),
                     **{f"cruza_{pct}pct": None if out[f"cruza_{pct}pct"]["lido"] is None else bool(out[f"cruza_{pct}pct"]["simulado"]) and ok(out[f"cruza_{pct}pct"]["dias"], 30) for pct in (5, 2, 1)}}
    return out


def main() -> None:
    car, bat = Reservoir("carnaubal"), Reservoir("batalhao")
    car.read = {d: v for d, v in car.read.items() if not "2016-07-04" <= d <= "2018-02-28"}  # gauge stuck at 287.05 m
    mm = monthly_evaporation(car)
    print("evaporação mm/dia por mês:", mm)
    (HERE / "model").mkdir(exist_ok=True)
    report = {"evaporacao_mm_dia": mm, "janelas": []}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        store = Store(str(Path(tmp) / "runs.sqlite"))
        for start, end, ls, now in [(a, b, ls, None) for a, b in WINDOWS for ls in (CITY_LS, 101, 140)] + [(NOW[0], NOW[1], None, NOW)]:
            raw = model(start, end, mm, car, bat, ls, now)
            if ls in (CITY_LS, None):
                (HERE / "model" / f"{raw['scenario_id']}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
            req = RunRequest.model_validate(raw)
            run, _ = store.create(req)
            state = execute(store, req.project_id, run["run_id"])
            assert state == "completed", store.get(req.project_id, run["run_id"])["errors"]
            w = {"inicio": start, "fim": end, "captacao_ls": ls or f"{now[2]} + {now[3]}", "estado": state}
            for node, name, r in (("CAR", "carnaubal", car), ("BAT", "batalhao", bat)):
                pts = store.series(req.project_id, run["run_id"], "source_volume", node)["points"]
                sim = {p["simulated_at"][:10]: p["value"] for p in pts if p["value"] is not None}
                w[name] = compare(sim, r.read, CAP[name])
                w[name]["fim_simulado_hm3"], w[name]["fim_lido_hm3"] = round(sim[max(sim)], 2), r.read.get(end)
            out = [] if now else store.series(req.project_id, run["run_id"], "source_transfer_out_volume", "CAR")["points"]
            w["soltura_carnaubal_hm3"] = round(sum(p["value"] or 0 for p in out) / 1e6, 2)
            report["janelas"].append(w)
            print(json.dumps(w, ensure_ascii=False))
    (HERE / "hindcast.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
