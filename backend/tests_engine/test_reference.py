"""The reference case (examples/referencia_acoplada.json) against a calculation that shares no code with the engine: the hydraulics by the
solver WNTR wrote in Python (not EPANET), one day at a time, and the lake and the river by the arithmetic below (not Ribasim, not river.py)."""

import json
import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from ybygis_engine.contract import RunRequest, canonical
from ybygis_engine.epanet import EngineError, Model
from ybygis_engine.runner import execute

from .test_consistency import request, store  # noqa: F401
from .test_engine import BACKEND
from .test_source import real

RAW = json.loads((Path(BACKEND) / "examples" / "referencia_acoplada.json").read_text(encoding="utf-8"))
DAYS = RAW["simulation"]["duration_s"] // 86400


def case(**simulation) -> RunRequest:
    raw = json.loads(json.dumps(RAW))
    raw["simulation"] |= simulation
    return RunRequest.model_validate(raw)


def run(store, req) -> str:  # noqa: F811
    rid = store.create(req)[0]["run_id"]
    assert execute(store, req.project_id, rid) == "completed", store.get(req.project_id, rid)["errors"]
    return rid


def series(store, rid, variable, element):  # noqa: F811
    return [p["value"] for p in store.series(RAW["project_id"], rid, variable, element)["points"] if p["value"] is not None]


def apart(lake_ls: list[float], river_ls: list[float]) -> dict:
    """The network with these limits on the two intakes, then the lake and the river by hand. `limits` are the ones that the volumes and levels
    found here ask for: if they are the ones that came in, the two calculations agree on when each restriction starts and ends. m3 a day."""
    wntr = pytest.importorskip("wntr")
    logging.getLogger("wntr").setLevel(logging.ERROR)
    net = RAW["network"]
    wn = wntr.network.WaterNetworkModel()
    wn.add_pattern("consumo", net["patterns"]["consumo"])
    for r in net["reservoirs"]:
        wn.add_reservoir(r["id"], base_head=r["head_m"])
    for j in net["junctions"]:
        wn.add_junction(j["id"], base_demand=j.get("demand_ls", 0) / 1000, demand_pattern=j.get("pattern"), elevation=j["elevation_m"])
    for t in net["tanks"]:
        wn.add_tank(t["id"], elevation=t["elevation_m"], init_level=t["init_level_m"], min_level=t["min_level_m"], max_level=t["max_level_m"], diameter=t["diameter_m"])
    for p in net["pipes"]:
        wn.add_pipe(p["id"], p["from_node"], p["to_node"], length=p["length_m"], diameter=p["diameter_mm"] / 1000, roughness=p["roughness"], check_valve=p.get("status") == "CV")
    wn.add_curve("bomba", "HEAD", [(q / 1000, h) for q, h in net["curves"]["bomba"]])
    wn.add_pump("B1", "SUC", "REL", pump_type="HEAD", pump_parameter="bomba")
    for v in net["valves"]:
        wn.add_valve(v["id"], v["from_node"], v["to_node"], diameter=v["diameter_mm"] / 1000, valve_type="FCV", initial_setting=v["setting"] / 1000)
    C, rel, eta = wntr.network.controls, wn.get_node("REL"), wn.get_node("ETA")
    act = lambda link, what, value: C.ControlAction(wn.get_link(link), what, value)  # noqa: E731
    for name, condition, action in (("on", C.ValueCondition(rel, "level", "<", 1.5), act("B1", "status", 1)), ("off", C.ValueCondition(rel, "level", ">", 3.5), act("B1", "status", 0)),
                                    ("low", C.ValueCondition(eta, "level", "<", 0.5), act("P7", "status", 0)), ("enough", C.ValueCondition(eta, "level", ">", 1.5), act("P7", "status", 1)),
                                    ("night", C.TimeOfDayCondition(wn, "=", "22:00:00"), act("P5", "status", 0)), ("morning", C.TimeOfDayCondition(wn, "=", "05:00:00"), act("P5", "status", 1)),
                                    *((f"{link}-{d}", C.SimTimeCondition(wn, "=", d * 86400), act(link, "setting", max(v, 1e-6) / 1000)) for link, xs in (("V1", lake_ls), ("V2", river_ls)) for d, v in enumerate(xs) if d)):
        wn.add_control(name, C.Control(condition, action))
    o = wn.options
    o.hydraulic.demand_model, o.hydraulic.required_pressure, o.hydraulic.minimum_pressure = "PDD", 10, 0
    o.time.duration, o.time.hydraulic_timestep, o.time.pattern_timestep, o.time.report_timestep = DAYS * 86400, 300, 3600, "ALL"
    r = wntr.sim.WNTRSimulator(wn).run_sim()
    flow, demand = r.link["flowrate"], r.node["demand"]
    assert flow.index[-1] == DAYS * 86400, (flow.index[-1], r.error_code)

    def daily(xs):  # each solution holds until the next one
        out = [0.0] * DAYS
        for a, b in zip(xs.index, xs.index[1:]):
            out[min(int(a // 86400), DAYS - 1)] += xs.at[a] * (b - a)
        return out

    out = {"lake": daily(flow["P1"]), "river": daily(flow["P2"]), "s1": daily(demand["S1"]), "s2": daily(demand["S2"]), "volume": [], "lake_limit": [], "river_limit": []}
    lake, river = RAW["sources"][0], RAW["rivers"][0]
    volume, stopped = lake["initial_volume_hm3"] * 1e6, False
    for day, taken in enumerate(out["lake"]):
        out["lake_limit"].append(min([10.0] + [x["max_ls"] for x in lake["limits"] if volume < x["below_hm3"] * 1e6]))
        gauge = river["gauge_m"]["values"][day]
        passing = 0.01 + (gauge - 1) * 0.1 if gauge <= 1.5 else 0.06 + (gauge - 1.5) * 0.48
        stopped = gauge < 1.3 + (0.1 if stopped else 0) - 1e-9
        out["river_limit"].append(0.0 if stopped else min(6.0, max(passing - 0.03, 0) * 1000))
        for _ in range(240):  # the area changes inside the day in which the volume enters another stretch of the curve
            area = 0.2e6 / 4 if volume <= 0.2e6 else 0.6e6 / 4
            volume += (0.003 * 86400 - 0.006 * area - taken - 0.004 * 86400) / 240
        out["volume"].append(volume)
    return out


@real
def test_the_reference_case_agrees_with_a_calculation_that_shares_nothing_with_the_engine(store):  # noqa: F811
    rid = run(store, case())
    limits = series(store, rid, "source_limit", "LAGO")[:DAYS], series(store, rid, "river_limit", "RIO")[:DAYS]
    other = apart(*limits)
    assert limits[0] == pytest.approx(other["lake_limit"]) and limits[1] == pytest.approx(other["river_limit"], abs=1e-6)
    assert len(set(limits[0])) == 3 and min(limits[1]) == 0 < limits[1][-1]  # both rules, and the stop and return of the raft, happen in the period
    rows = store.summary(RAW["project_id"], rid, "day")["rows"]
    served = [[r["served_volume"] for r in store.summary(RAW["project_id"], rid, "day", s)["rows"]] for s in ("s1", "s2")]
    for name, got in (("lake", series(store, rid, "source_supply_volume", "LAGO")), ("river", series(store, rid, "river_supply_volume", "RIO")), ("s1", served[0]), ("s2", served[1])):
        assert sum(got) == pytest.approx(sum(other[name]), rel=0.01), name
    assert series(store, rid, "source_volume", "LAGO")[1:] == pytest.approx([v / 1e6 for v in other["volume"]], abs=2e-5)
    assert all(r["system_balance"]["residual_pct"] < 0.1 for r in rows)


def without_lake(**simulation) -> dict:
    """The same case with the lake at a fixed level, which runs without Ribasim."""
    raw = json.loads(json.dumps(RAW))
    raw["simulation"] |= simulation
    raw["sources"] = []
    return raw


def go(store, raw) -> tuple[str, dict]:  # noqa: F811
    rid = run(store, RunRequest.model_validate(raw))
    return rid, store.summary(RAW["project_id"], rid)["rows"][0]


# ---------------------------------------------------------------- steps of the calculation

def test_the_same_input_gives_the_same_bytes(store):  # noqa: F811
    a, b = (list(store.csv(RAW["project_id"], go(store, without_lake(duration_s=3 * 86400))[0])) for _ in range(2))
    assert [x.replace(x.split(",", 1)[0], "") for x in a[:1]] == [x.replace(x.split(",", 1)[0], "") for x in b[:1]]
    assert [line.split(",", 1)[1] for x in a for line in x.splitlines()] == [line.split(",", 1)[1] for x in b for line in x.splitlines()]


def test_volumes_do_not_depend_on_the_output_interval_and_continuity_only_up_to_it(store):  # noqa: F811
    fine, hour, coarse = (go(store, without_lake(output_interval_s=s))[1] for s in (900, 3600, 10800))
    for x in (hour, coarse):
        assert x["served_volume"] == pytest.approx(fine["served_volume"], rel=1e-9) and x["withdrawn_volume"] == pytest.approx(fine["withdrawn_volume"], rel=1e-9)
    # the rationing is from 22:00 to 05:00: 7 h, which a 3 h interval only partly sees (0:00 to 3:00 and no more)
    assert fine["longest_interruption"] == hour["longest_interruption"] == 7 and coarse["longest_interruption"] < 7


def test_a_smaller_hydraulic_step_changes_little(store):  # noqa: F811
    a, b = (go(store, without_lake(hydraulic_step_s=s))[1] for s in (900, 60))
    assert a["served_volume"] == pytest.approx(b["served_volume"], rel=0.005) and a["withdrawn_volume"] == pytest.approx(b["withdrawn_volume"], rel=0.005)


@real
def test_a_shorter_exchange_acts_sooner_and_still_closes(store):  # noqa: F811
    """With one exchange a day a rule waits for midnight. Crossed twice in the period, it can let pass at most two days of 2 L/s more."""
    got = {}
    for step in (86400, 21600, 3600):
        rid = run(store, case(exchange_step_s=step, duration_s=18 * 86400))
        r = store.summary(RAW["project_id"], rid)["rows"][0]
        assert store.get(RAW["project_id"], rid)["engine"]["settings"]["exchange_step_s"] == step
        assert len(series(store, rid, "source_limit", "LAGO")) == 18 * 86400 // step + 1
        s = r["source_balance"]
        assert s["initial_m3"] + s["inflow_m3"] - s["evaporation_m3"] - s["supply_m3"] - s["other_m3"] == pytest.approx(s["final_m3"], abs=0.01)
        assert r["system_balance"]["residual_pct"] < 0.1 and sum(r["rivers"][0]["restriction_days"].values()) == pytest.approx(18)
        got[step] = s["supply_m3"]
    assert got[3600] <= got[21600] <= got[86400] <= got[3600] + 2 * 172.8


def test_the_exchange_step_has_to_fit_the_day_and_the_output():
    for step in (5 * 3600, 1800):
        with pytest.raises(EngineError) as e, Model(RunRequest.model_validate(without_lake(exchange_step_s=step))):
            pass
        assert {i["code"] for i in e.value.issues} == {"exchange_step"}


# ---------------------------------------------------------------- extremes

def test_without_any_source_the_system_delivers_exactly_what_its_tanks_held(store):  # noqa: F811
    raw = without_lake(duration_s=6 * 86400)
    raw["rivers"][0]["license_ls"] = 0
    raw["changes"] = [{"element_kind": "link", "element_id": "P1", "field": "status", "value": 0}]
    raw["network"]["pipes"][0]["status"] = "OPEN"  # EPANET does not let the status of a check valve change
    rid, x = go(store, raw)
    b = x["balance"]
    assert x["withdrawn_volume"] == pytest.approx(0, abs=0.1) and b["delivered_m3"] == pytest.approx(-b["storage_change_m3"], abs=0.1) and b["delivered_m3"] > 500
    last = store.summary(RAW["project_id"], rid, "day")["rows"][-1]
    assert last["served_volume"] < 0.1 and last["full_interruption"] == 24 and last["service"] < 0.1


def test_a_full_tank_does_not_hold_the_calculation_one_second_at_a_time():
    with Model(RunRequest.model_validate(without_lake(demand_multiplier=0, duration_s=5 * 86400))) as m:
        calls, check = [], m._at_limit
        m._at_limit = lambda *a: calls.append(check(*a)) or calls[-1]
        assert all(x.balance is None or x.balance["within_tolerance"] for x in m.run())
    assert sum(calls) < 100


@pytest.mark.parametrize("factor", [0, 4])
def test_no_demand_and_a_demand_far_above_the_system(store, factor):  # noqa: F811
    rid, x = go(store, without_lake(demand_multiplier=factor, duration_s=5 * 86400))
    t = store.get(RAW["project_id"], rid)["totals"]
    assert t["intervals_outside_tolerance"] == t["intervals_unbalanced"] == 0
    if factor:
        assert 0 < x["service"] < 60 and x["served_volume"] < x["withdrawn_volume"] + 900  # no more than what came in and what was stored
    else:
        assert x["requested_volume"] == 0 and x["service"] is None and x["served_volume"] == pytest.approx(0, abs=1e-6)


# ---------------------------------------------------------------- failures that cannot pass as results

LOOP = """[JUNCTIONS]\nJ 0 10\nK 0 10\n[RESERVOIRS]\nR 50\n[PIPES]\nP R J 1000 200 120 0 OPEN\nQ J K 1000 150 120 0 OPEN\nS R K 900 150 120 0 OPEN
[OPTIONS]\nUNITS LPS\nHEADLOSS H-W\nTRIALS 1\nUNBALANCED {}\n[END]\n"""


def test_a_solution_that_does_not_converge_is_marked_or_stops_the_run(store):  # noqa: F811
    net = lambda how: {"format": "epanet-inp", "inp": LOOP.format(how)}  # noqa: E731
    req = request(net("CONTINUE 0"), hours=2, out=3600)
    rid = run(store, req)
    r = store.get(req.project_id, rid)
    assert r["totals"]["intervals_unbalanced"] == 1 and r["last_valid_at"] == "2027-01-01T02:00:00-03:00"
    points = store.series(req.project_id, rid, "served_volume", "J")["points"]
    assert [p["quality"] for p in points] == ["missing", "unbalanced", "valid"]
    rid = store.create(request(net("STOP"), hours=2, out=3600))[0]["run_id"]
    assert execute(store, req.project_id, rid) == "failed" and store.get(req.project_id, rid)["errors"][0]["code"] == "not_converged"


def test_water_that_runs_back_through_an_intake_stops_the_run(store):  # noqa: F811
    """With the tank full, the lake (30 m) would feed the river (28 m) through the two valves."""
    raw = without_lake(demand_multiplier=0, duration_s=10 * 86400)
    for p in raw["network"]["pipes"]:
        p["status"] = "OPEN"
    raw["network"]["tanks"][0] |= {"max_level_m": 3}
    req = RunRequest.model_validate(raw)
    rid = store.create(req)[0]["run_id"]
    assert execute(store, req.project_id, rid) == "failed"
    e = store.get(req.project_id, rid)["errors"][0]
    assert (e["code"], e["element_id"]) == ("intake_backflow", "RIO") and store.get(req.project_id, rid)["partial"]


def test_levels_of_different_datums_are_pointed_out():
    raw = without_lake()
    raw["rivers"][0]["head_follows_level"] = True
    with Model(RunRequest.model_validate(raw)) as m:
        assert not m.issues  # 21.8 and 28 m
    raw["rivers"][0]["gauge_zero_m"] = 320
    with Model(RunRequest.model_validate(raw)) as m:
        assert [i["code"] for i in m.issues] == ["level_datum"]


# ---------------------------------------------------------------- periods in sequence

def test_two_runs_in_sequence_are_one_when_tanks_and_links_are_handed_over(store):  # noqa: F811
    """A run starts its tanks and links as the model says; `changes` carries them from the end of the run before."""
    cut, P = 7, RAW["project_id"]
    whole, _ = go(store, without_lake(duration_s=12 * 86400))
    first, _ = go(store, without_lake(duration_s=cut * 86400))
    raw = without_lake(duration_s=(12 - cut) * 86400) | {"start": f"2027-01-{cut + 1:02d}T00:00:00-03:00"}
    raw["rivers"][0]["gauge_m"]["values"] = raw["rivers"][0]["gauge_m"]["values"][cut:]
    end = {(v["element_id"], v["variable"]): v["value"] for v in store.instant(P, first)["values"]}
    raw["changes"] = [{"element_kind": "node", "element_id": t, "field": "init_level_m", "value": end[t, "level"]} for t in ("ETA", "REL")]
    raw["changes"] += [{"element_kind": "link", "element_id": k, "field": "status", "value": end[k, "status"]} for k in ("B1", "P5", "P7")]
    second, _ = go(store, raw)
    days = lambda rid: [x["served_volume"] for x in store.summary(P, rid, "day")["rows"]]  # noqa: E731
    assert [*days(first), *days(second)] == pytest.approx(days(whole), rel=1e-4)


# ---------------------------------------------------------------- what the network is

def test_what_the_network_is_goes_with_the_result(store):  # noqa: F811
    rid, _ = go(store, without_lake(duration_s=86400))
    f = store.get(RAW["project_id"], rid)["fidelity"]
    assert (f["representation"], f["calibration"]) == ("sectors", "none") and len(f["hypotheses"]) == 2
    raw = without_lake()
    raw["fidelity"]["calibration"] = "calibrated"
    with pytest.raises(ValidationError, match="medições"):
        RunRequest.model_validate(raw)
    assert "fidelity" not in canonical(RunRequest.model_validate(without_lake() | {"fidelity": None})) and "exchange_step_s" not in canonical(case())
