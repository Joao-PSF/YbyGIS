"""2027 scenarios for Crateús with the YbyGIS engine: climate and operation as independent dimensions, over 2027 (365 whole days).

    YBY_RIBASIM_HOME=... python studies/crateus/scenarios.py

Climate: each realisation is the inflow of a past year (Jan–Jun), derived from the readings of both reservoirs; Jul–Dec has no inflow.
Plus zero inflow all year: a stress test, not a forecast. No realisation is more likely than another; no scenario is recommended.
A common preparation run takes the readings of 17/12/2026 to 01/01/2027 00h with the allocation then in force; every 2027 run starts
from that state, so the alternatives differ only from January. Writes scenarios.json; two inputs are kept in model/ for the regression test.
"""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

from hindcast import model, monthly_evaporation
from triage import Reservoir

from ybygis_engine.contract import RunRequest
from ybygis_engine.runner import execute
from ybygis_engine.store import Store

HERE = Path(__file__).parent
READ, FROM, END = "2026-12-17", "2027-01-01", "2028-01-01"  # END is exclusive: the state at 00h closes 31/12
PREP = "alocacao-2026"  # in force until 31/01/2027 (resolution 01/2026): the operation of the preparation
# Gross intake target, L/s at Carnaubal, Batalhão. Drought plan [1]: 2/3 from Carnaubal, 1/3 from Batalhão
OPERATIONS = {"alocacao-2026": (105, 50), "plano-escassez-101": (67.3, 33.7), "plano-normal-140": (93.3, 46.7)}
URBAN_LS = {"alocacao-2026": 98 + 45}  # resolution 01/2026: the rest (12 L/s) is rural and other uses; the plan does not split its figures
YEARS = range(2013, 2027)
SAVED = {("alocacao-2026", "zero", 1.0), ("plano-escassez-101", "2016", 1.0)}  # kept in model/ for the regression test


def derived_inflow(r: Reservoir, year: int, mm: dict[int, float]) -> list[float] | None:
    """m³/s for each day of Jan–Jun: rise of the volume plus evaporation, between consecutive readings, never negative.
    A lower bound: the withdrawal of that year, unknown, is not added back, and a spill above the curve is not seen.
    None when the readings do not cover the season (first after 15/01, last before 15/06 or a gap above 31 days)."""
    a, b = dt.date(year, 1, 1), dt.date(year, 6, 30)
    days = sorted(d for d in r.read if a - dt.timedelta(15) <= dt.date.fromisoformat(d) <= b + dt.timedelta(15))
    ds = [dt.date.fromisoformat(d) for d in days]
    if not ds or ds[0] > a + dt.timedelta(14) or ds[-1] < b - dt.timedelta(15) or max((y - x).days for x, y in zip(ds, ds[1:])) > 31:
        return None
    out = [0.0] * ((b - a).days + 1)
    for (d0, x0), (d1, x1) in zip(zip(ds, days), zip(ds[1:], days[1:])):
        n = (d1 - d0).days
        evap = sum(mm[(d0 + dt.timedelta(i)).month] for i in range(n)) / 1000 * r.area(r.read[x0])
        q = max(0.0, r.read[x1] - r.read[x0] + evap) * 1e6 / (n * 86400)
        for i in range(n):
            k = (d0 + dt.timedelta(i) - a).days
            if 0 <= k < len(out):
                out[k] = round(q, 4)
    return out


def on_2027(season: list[float]) -> list[float]:
    """Daily values from 1 January 2027: the season by day of year (29/02 dropped), zero after June, written out to the end
    (the engine repeats the last value)."""
    out = season[:59] + season[60:] if len(season) == 182 else season
    return out + [0.0] * ((dt.date.fromisoformat(END) - dt.date.fromisoformat(FROM)).days + 1 - len(out))


def preparation(mm, car, bat) -> dict:
    raw = model(READ, FROM, mm, car, bat, None, (READ, FROM, *OPERATIONS[PREP]))
    raw["scenario_id"] = "2027-preparacao"
    raw["fidelity"]["hypotheses"][2] = "Afluência zero de 17 a 31/12/2026 (estação seca)."
    return raw


def scenario(mm, car, bat, op, climate, inflows, v0, evap_factor=1.0) -> dict:
    car_ls, bat_ls = OPERATIONS[op]
    raw = model(FROM, END, mm, car, bat, None, (FROM, END, car_ls, bat_ls), v0)
    raw["scenario_id"] = f"2027-{op}-{climate}" + (f"-evap{evap_factor:g}" if evap_factor != 1 else "")
    for s in raw["sources"]:
        s["initial_reference"] = {"dataset": "YbyGIS", "origin": f"preparação comum: leituras de {READ}, {PREP} e afluência zero até {FROM}", "kind": "simulado"}
    h = raw["fidelity"]["hypotheses"]
    h[1] = f"Operação {op}: meta de captação bruta de {car_ls} L/s no Carnaubal e {bat_ls} L/s no Batalhão o ano todo; outros usos não separados."
    h[2] = ("Afluência zero o ano todo: teste de estresse, não previsão." if climate == "zero" else
            f"Afluência de jan–jun de {climate}, derivada das leituras (subida mais evaporação; limite inferior); jul–dez sem afluência.")
    if evap_factor != 1:
        h.append(f"Evaporação multiplicada por {evap_factor:g} (sensibilidade).")
    for s, q in zip(raw["sources"], inflows):
        s["evaporation_mm_day"]["values"] = [round(v * evap_factor, 3) for v in s["evaporation_mm_day"]["values"]]
        if q:
            s["inflow_m3s"] = {"values": on_2027(q), "kind": "derivado"}
    return raw


def points(store: Store, req: RunRequest, rid: str, var: str, node: str) -> dict[str, tuple]:
    """(value, quality) by instant, as the engine wrote them: a null stays null."""
    return {p["simulated_at"][:10]: (p["value"], p["quality"]) for p in store.series(req.project_id, rid, var, node)["points"]}


def outcome(store: Store, req: RunRequest, rid: str, op: str) -> dict:
    target = sum(OPERATIONS[op]) * 86.4  # m³/day
    vol = {n: points(store, req, rid, "source_volume", n) for n in ("CAR", "BAT")}
    sup = [points(store, req, rid, "source_supply_volume", n) for n in ("CAR", "BAT")]
    days = [(dt.date.fromisoformat(FROM) + dt.timedelta(i)).isoformat() for i in range((dt.date.fromisoformat(END) - dt.date.fromisoformat(FROM)).days)]
    # a daily sum is stamped at the end of its day: the day d is the value stamped at d + 1 (31/12 is the value of 01/01/2028 00h)
    stamp = {d: (dt.date.fromisoformat(d) + dt.timedelta(1)).isoformat() for d in days}
    known = [d for d in days if all(s.get(stamp[d], (None,))[0] is not None for s in sup)]
    taken = {d: sup[0][stamp[d]][0] + sup[1][stamp[d]][0] for d in known}
    short = [d for d in known if taken[d] < 0.95 * target]
    marked = sorted({q for s in (*sup, *vol.values()) for t, (_, q) in s.items() if FROM < t <= END and q != "valid"})
    instants = [t for t in vol["CAR"] if FROM <= t <= END and vol["CAR"][t][0] is not None and vol["BAT"].get(t, (None,))[0] is not None]
    low = min((vol["CAR"][t][0] + vol["BAT"][t][0], t) for t in instants)
    totals = store.get(req.project_id, rid)["totals"] or {}
    return {"dias_com_valor": len(known), "dias_esperados": len(days), "qualidade_nao_valida": marked,
            "intervalos_fora_da_tolerancia": totals.get("intervals_outside_tolerance"), "intervalos_sem_convergencia": totals.get("intervals_unbalanced"),
            "dias_fonte_rede_divergem": totals.get("source_days_unmatched"),
            "carnaubal_01jan": round(vol["CAR"][FROM][0], 3), "batalhao_01jan": round(vol["BAT"][FROM][0], 3),
            "carnaubal_fim_30jun": round(vol["CAR"]["2027-07-01"][0], 2), "carnaubal_fim_31dez": round(vol["CAR"][END][0], 2),
            "batalhao_fim_30jun": round(vol["BAT"]["2027-07-01"][0], 2), "batalhao_fim_31dez": round(vol["BAT"][END][0], 2),
            "menor_volume_total_hm3": round(low[0], 2), "instante_menor_volume": low[1] + " 00h",
            "meta_bruta_ls": round(sum(OPERATIONS[op]), 1), "meta_urbana_ls": URBAN_LS.get(op), "captado_m3": round(sum(taken.values())),
            "captado_sobre_meta_pct": round(100 * sum(taken.values()) / (target * len(known)), 1) if known else None,
            "dias_captacao_abaixo_95pct_meta": len(short), "primeiro_dia_abaixo_95pct": short[0] if short else None}


def main() -> None:
    car, bat = Reservoir("carnaubal"), Reservoir("batalhao")
    car.read = {d: v for d, v in car.read.items() if not "2016-07-04" <= d <= "2018-02-28"}  # gauge stuck at 287.05 m
    mm = monthly_evaporation(car)
    climates, skipped = {"zero": (None, None)}, []
    for y in YEARS:
        q = (derived_inflow(car, y, mm), derived_inflow(bat, y, mm))
        if None in q:
            skipped.append(y)
        else:
            climates[str(y)] = q
    vol = {c: [round(sum(x) * 86400 / 1e6, 2) if x else 0 for x in q] for c, q in climates.items()}
    print("afluência jan–jun derivada, hm³ (Carnaubal, Batalhão):", vol, "anos sem cobertura:", skipped)
    runs = [(op, c, 1.0) for op in OPERATIONS for c in climates] + [(op, "zero", f) for op in OPERATIONS for f in (0.8, 1.2)]
    report = {"periodo": [FROM, END, "fim exclusivo"], "leituras": [READ, car.read[READ], bat.read[READ]], "evaporacao_mm_dia": mm,
              "operacoes_meta_bruta_ls": OPERATIONS, "meta_urbana_ls": URBAN_LS, "afluencia_jan_jun_hm3": vol, "anos_sem_cobertura": skipped, "execucoes": []}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        store = Store(str(Path(tmp) / "runs.sqlite"))
        req = RunRequest.model_validate(preparation(mm, car, bat))
        rid = store.create(req)[0]["run_id"]
        assert execute(store, req.project_id, rid) == "completed", store.get(req.project_id, rid)["errors"]
        v0 = tuple(points(store, req, rid, "source_volume", n)[FROM][0] for n in ("CAR", "BAT"))
        report["preparacao"] = {"carnaubal_01jan": round(v0[0], 6), "batalhao_01jan": round(v0[1], 6), "totais": store.get(req.project_id, rid)["totals"]}
        print("preparação, volumes em 01/01/2027:", v0)
        for op, c, f in runs:
            raw = scenario(mm, car, bat, op, c, climates[c], v0, f)
            if (op, c, f) in SAVED:
                (HERE / "model" / f"{raw['scenario_id']}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
            req = RunRequest.model_validate(raw)
            rid = store.create(req)[0]["run_id"]
            assert execute(store, req.project_id, rid) == "completed", store.get(req.project_id, rid)["errors"]
            row = {"operacao": op, "clima": c, "evaporacao_fator": f, **outcome(store, req, rid, op)}
            report["execucoes"].append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    (HERE / "scenarios.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
