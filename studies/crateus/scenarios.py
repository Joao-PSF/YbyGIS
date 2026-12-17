"""2027 scenarios for Crateús with the YbyGIS engine: climate and operation as independent dimensions, from 17/12/2026 to 31/12/2027.

    YBY_RIBASIM_HOME=... python studies/crateus/scenarios.py

Climate: each realisation is the inflow of a past year (Jan–Jun), derived from the readings of both reservoirs; Jul–Dec has no inflow.
Plus zero inflow all year: a stress test, not a forecast. No realisation is more likely than another; no scenario is recommended.
Writes scenarios.json; the inputs are rebuilt by this script (model/ keeps only the hindcast ones).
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
START, END, FROM = "2026-12-17", "2027-12-31", "2027-01-01"
# L/s at Carnaubal, Batalhão. Drought plan [1]: 2/3 from Carnaubal, 1/3 from Batalhão
OPERATIONS = {"alocacao-2026": (105, 50), "plano-escassez-101": (67.3, 33.7), "plano-normal-140": (93.3, 46.7)}
YEARS = range(2013, 2027)
SAVED = {("alocacao-2026", "zero", 1.0), ("alocacao-2026", "2016", 1.0)}  # kept in model/ for the regression test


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
    """Daily values from START: zero until 31/12/2026, the season from 1 January (day of year, 29/02 dropped), zero after June
    (written out to the end: the engine repeats the last value)."""
    d0, d1, d2 = (dt.date.fromisoformat(x) for x in (START, FROM, END))
    out = [0.0] * (d1 - d0).days + (season[:59] + season[60:] if len(season) == 182 else season)
    return out + [0.0] * ((d2 - d0).days + 1 - len(out))


def scenario(mm, car, bat, op, climate, inflows, evap_factor=1.0) -> dict:
    car_ls, bat_ls = OPERATIONS[op]
    raw = model(START, END, mm, car, bat, None, (START, END, car_ls, bat_ls))
    raw["scenario_id"] = f"2027-{op}-{climate}" + (f"-evap{evap_factor:g}" if evap_factor != 1 else "")
    h = raw["fidelity"]["hypotheses"]
    h[1] = f"Operação {op}: {car_ls} L/s no Carnaubal e {bat_ls} L/s no Batalhão o ano todo."
    h[2] = ("Afluência zero o ano todo: teste de estresse, não previsão." if climate == "zero" else
            f"Afluência de jan–jun de {climate}, derivada das leituras (subida mais evaporação; limite inferior); jul–dez sem afluência.")
    if evap_factor != 1:
        h.append(f"Evaporação multiplicada por {evap_factor:g} (sensibilidade).")
    for s, q in zip(raw["sources"], inflows):
        s["evaporation_mm_day"]["values"] = [round(v * evap_factor, 3) for v in s["evaporation_mm_day"]["values"]]
        if q:
            s["inflow_m3s"] = {"values": on_2027(q), "kind": "derivado"}
    return raw


def outcome(store: Store, req: RunRequest, rid: str, op: str) -> dict:
    demand = sum(OPERATIONS[op]) * 86.4  # m³/day
    def daily(var, node):
        return {p["simulated_at"][:10]: p["value"] or 0 for p in store.series(req.project_id, rid, var, node)["points"]}
    vol = {n: daily("source_volume", n) for n in ("CAR", "BAT")}
    sup = [daily("source_supply_volume", n) for n in ("CAR", "BAT")]
    days = sorted(d for d in sup[0] if FROM <= d <= END)
    # a daily sum is stamped at the end of its day: the day d is the value stamped at d + 1
    served = {d: sup[0].get(n, 0) + sup[1].get(n, 0) for d in days for n in [(dt.date.fromisoformat(d) + dt.timedelta(1)).isoformat()] if n in sup[0]}
    short = [d for d, v in served.items() if v < 0.95 * demand]
    low = min((vol["CAR"][d] + vol["BAT"].get(d, 0), d) for d in vol["CAR"] if FROM <= d <= END)
    return {"carnaubal_30jun": round(vol["CAR"]["2027-06-30"], 2), "carnaubal_31dez": round(vol["CAR"]["2027-12-31"], 2),
            "batalhao_30jun": round(vol["BAT"]["2027-06-30"], 2), "batalhao_31dez": round(vol["BAT"]["2027-12-31"], 2),
            "menor_volume_total_hm3": round(low[0], 2), "data_menor_volume": low[1],
            "atendido_pct": round(100 * sum(served.values()) / (demand * len(served)), 1), "dias_com_falta": len(short),
            "primeiro_dia_com_falta": short[0] if short else None}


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
    report = {"periodo": [FROM, END], "inicio_volumes": [START, car.read[START], bat.read[START]], "evaporacao_mm_dia": mm,
              "operacoes_ls": OPERATIONS, "afluencia_jan_jun_hm3": vol, "anos_sem_cobertura": skipped, "execucoes": []}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        store = Store(str(Path(tmp) / "runs.sqlite"))
        for op, c, f in runs:
            raw = scenario(mm, car, bat, op, c, climates[c], f)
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
