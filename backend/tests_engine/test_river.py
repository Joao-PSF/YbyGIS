"""Intakes in rivers and wells. By hand: the network asks 10 L/s = 864 m3 a day, the valve allows 20 L/s, and 1 m3/s = 86 400 m3 a day.
None of this needs Ribasim, because rivers and wells have no storage here."""

import json

import pytest
from pydantic import ValidationError

from ybygis_engine.contract import RunRequest, canonical
from ybygis_engine.epanet import EngineError, Model
from ybygis_engine.runner import execute

from .test_consistency import P, request, store  # noqa: F401
from .test_source import const, network, real, source
from .test_transfers import two_intakes


def obs(*values, **kw):
    return {"values": list(values), "kind": "sintetico", **kw}


def river(**kw):
    """Plenty of water, and level 100 + gauge."""
    return {"node_id": "S", "intake_link": "V", "at_intake": True, "flow_m3s": obs(5), "gauge_m": obs(2), "gauge_zero_m": 100, "remaining_m3s": const(0), **kw}


def pumps(**kw):
    return {"name": "bombas", "type": "fixed", "capacity_ls": 15, "limits_kind": "sintetico", **kw}


def raft(**kw):
    """Needs 1.5 m of water: with the bed at 100, the level has to be at 101.5."""
    return pumps(name="balsa", type="floating", bed_m=100, min_depth_m=1.5, **kw)


def entry(rivers=(), days=3, net=None, wells=(), **kw) -> RunRequest:
    raw = json.loads(canonical(request(net or network(), hours=24 * days, out=3600)))  # starts on 2027-01-01
    return RunRequest.model_validate({**raw, "rivers": [river(**r) for r in rivers], "wells": list(wells), **kw})


def run(store, *a, **kw):  # noqa: F811
    rid = store.create(entry(*a, **kw))[0]["run_id"]
    assert execute(store, P, rid) == "completed", store.get(P, rid)["errors"]
    closes(store, rid)
    return rid


def series(store, rid, variable, element="S"):  # noqa: F811
    """By day; the last value of the limits belongs to the day after the end."""
    return [p["value"] for p in store.series(P, rid, variable, element)["points"] if p["value"] is not None]


def closes(store, rid):  # noqa: F811
    for period in ("day", "total"):
        for r in store.summary(P, rid, period)["rows"]:
            for x in r["rivers"]:
                assert x["flow_m3"] - x["upstream_m3"] - x["other_served_m3"] - x["supply_m3"] == pytest.approx(x["downstream_m3"], abs=1e-3)
            assert sum(x["supply_m3"] for k in ("sources", "rivers", "wells") for x in r[k]) == pytest.approx(r["withdrawn_volume"], abs=0.01)  # what the river lost is what EPANET took


def why(store, rid, i=0):  # noqa: F811
    return store.summary(P, rid)["rows"][0]["rivers"][i]["restriction_days"]


# ---------------------------------------------------------------- scarcity of flow

def test_flow_is_not_all_available(store):
    """1 m3/s less 0.990 that has to remain and 0.004 of another use: 6 L/s for a network that asks 10."""
    rid = run(store, [{"flow_m3s": obs(1), "remaining_m3s": const(0.99), "other_use": {"name": "irrigação", "demand_m3s": const(0.004), "priority": "before_supply"}}])
    assert series(store, rid, "river_available") == pytest.approx([6] * 4)
    assert series(store, rid, "river_supply_volume") == pytest.approx([518.4] * 3, abs=0.6)
    r = store.summary(P, rid)["rows"][0]
    assert r["service"] == pytest.approx(60, abs=0.1) and why(store, rid) == {"flow": 3} and r["river_below_remaining"] == 0
    assert r["minimum_pressure"] < 10  # less water produced also lowers the pressure in the network


def test_a_use_after_the_supply_gets_what_the_supply_left(store):
    rid = run(store, [{"flow_m3s": obs(1), "remaining_m3s": const(0.985), "other_use": {"name": "x", "demand_m3s": const(0.02), "priority": "after_supply"}}])
    x = store.summary(P, rid)["rows"][0]["rivers"][0]
    assert x["supply_m3"] == pytest.approx(3 * 864, abs=2) and x["other_served_m3"] == pytest.approx(3 * 432, abs=2)  # 15 - 10 = 5 L/s


def test_a_river_below_what_has_to_remain_gives_nothing_and_the_days_are_counted(store):
    rid = run(store, [{"flow_m3s": obs(0.5, 0.5, 2), "remaining_m3s": const(1)}])
    assert series(store, rid, "river_limit")[:3] == pytest.approx([0, 0, 20])
    r = store.summary(P, rid)["rows"][0]
    assert r["river_below_remaining"] == 2 and why(store, rid) == {"none": 1, "flow": 2}


def test_share_licence_rule_and_plant(store):
    rid = run(store, [{"flow_m3s": obs(1, 1, 0.1), "max_share_pct": 5, "license_ls": 18, "plant_limit_ls": {"values": [17, 30, 30], "kind": "sintetico"}, "limits": [{"below_m3s": 0.5, "max_ls": 3}]}])
    assert series(store, rid, "river_limit")[:3] == pytest.approx([17, 18, 3])
    assert series(store, rid, "river_available")[:3] == pytest.approx([50, 50, 5])
    assert why(store, rid) == {"licence": 1, "rule": 1, "plant": 1}


# ---------------------------------------------------------------- physical failure

def test_enough_flow_and_level_below_the_minimum(store):
    """The raft runs aground at 1.4 m of depth, with 5 m3/s passing by."""
    rid = run(store, [{"gauge_m": obs(1.6, 1.4, 1.4), "bed_m": 100, "structures": [raft()]}])
    assert series(store, rid, "river_physical")[:3] == [15, 0, 0] and series(store, rid, "river_available")[:3] == [5000] * 3
    assert series(store, rid, "river_depth")[:3] == pytest.approx([1.6, 1.4, 1.4]) and series(store, rid, "river_margin")[:3] == pytest.approx([0.1, -0.1, -0.1])
    assert series(store, rid, "river_supply_volume") == pytest.approx([864, 0, 0], abs=1)
    r = store.summary(P, rid)["rows"][0]
    assert why(store, rid) == {"level": 2, "pumping": 1} and r["service"] == pytest.approx(100 / 3, abs=0.1) and r["rivers"][0]["minimum_margin_m"] == pytest.approx(-0.1)


def test_the_condition_that_needs_the_highest_level_applies():
    with Model(entry([{"structures": [pumps(mouth_m=100, min_submergence_m=0.5, pump_axis_m=107, max_suction_lift_m=6, min_level_m=100.2), raft()]}])) as m:
        a, b = m.elements()["rivers"][0]["structures"]
    assert (a["required_level_m"], a["condition"], b["required_level_m"], b["condition"]) == (101, "suction", 101.5, "grounding")


def test_recovery_with_hysteresis(store):
    """Stops below 101; returns at 101.3 only."""
    rid = run(store, [{"gauge_m": obs(1.1, 0.9, 1.1, 1.3, 1.1), "structures": [pumps(min_level_m=101, restart_margin_m=0.3)]}], days=5)
    assert series(store, rid, "river_physical")[:5] == [15, 0, 0, 15, 15]


def test_moving_the_raft_and_a_new_pump(store):
    """The raft moves to a deeper point on the second day; a second pump comes into operation on the third. A planned one without a date does nothing."""
    where = [raft(periods=[{"since": "2027-01-01", "until": "2027-01-01"}]), {**raft(stage="planned", periods=[{"since": "2027-01-02"}]), "bed_m": 99},
             pumps(name="nova", capacity_ls=4, min_level_m=100, stage="planned", periods=[{"since": "2027-01-03"}]), pumps(name="sem data", stage="planned")]
    rid = run(store, [{"gauge_m": obs(1), "structures": where}])
    assert series(store, rid, "river_physical")[:3] == [0, 15, 19]


def test_new_pumps_do_not_take_water_that_the_river_does_not_have(store):
    rid = run(store, [{"flow_m3s": obs(1), "remaining_m3s": const(0.994), "structures": [pumps(capacity_ls=15), pumps(capacity_ls=15)]}])
    assert series(store, rid, "river_physical")[0] == 30 and series(store, rid, "river_limit")[0] == pytest.approx(6) and why(store, rid) == {"flow": 3}


def test_gradual_reduction_by_level(store):
    rid = run(store, [{"gauge_m": obs(3, 2, 1.5), "structures": [pumps(capacity_by_level=[[101, 0], [103, 20]])]}])
    assert series(store, rid, "river_physical")[:3] == pytest.approx([15, 10, 5]) and why(store, rid) == {"level": 2, "pumping": 1}


def test_the_range_of_an_assumed_limit_is_shown(store):
    rid = run(store, [{"gauge_m": obs(1.6, 1.2, 0.5), "structures": [pumps(min_level_m=101, limits_kind="hipotese", limits_range_m=0.3)]}])
    assert series(store, rid, "river_uncertain")[:3] == [0, 1, 0] and store.summary(P, rid)["rows"][0]["rivers"][0]["uncertain_days"] == 1


# ---------------------------------------------------------------- causes

def test_each_declared_stop_keeps_its_cause_and_a_tie_is_not_blamed_on_one(store):
    day = lambda d: [{"since": f"2027-01-0{d}", "until": f"2027-01-0{d}"}]  # noqa: E731
    stops = [{"cause": c, "periods": day(d)} for d, c in enumerate(("maintenance", "energy", "quality", "energy"), 1)]
    rid = run(store, [{"gauge_m": obs(2, 2, 2, 0), "structures": [pumps(min_level_m=101)], "stops": stops}], days=4)
    assert why(store, rid) == {"maintenance": 1, "energy": 1, "quality": 1, "several": 1}  # on the fourth day the level also stops it
    assert series(store, rid, "river_supply_volume") == pytest.approx([0] * 4, abs=0.01)  # what EPANET lets through a closed valve


def test_a_river_with_water_and_no_limit_shows_no_cause(store):
    rid = run(store, [{}])
    assert why(store, rid) == {"none": 3} and store.summary(P, rid)["rows"][0]["service"] == pytest.approx(100, abs=0.01)


# ---------------------------------------------------------------- station and rating curve

RATING = {"points": [[1, 2], [2, 6], [3, 14]]}


def test_flow_from_the_gauge_and_gauge_from_the_flow(store):
    rid = run(store, [{"flow_m3s": None, "gauge_m": obs(1.5, 2, 3), "rating": RATING, "bed_m": 99}])
    assert [series(store, rid, f"river_{k}")[:3] for k in ("gauge", "level", "depth", "flow")] == [[1.5, 2, 3], [101.5, 102, 103], [2.5, 3, 4], [4, 6, 14]]
    rid = run(store, [{"flow_m3s": obs(4, 6, 14), "gauge_m": None, "rating": RATING}])
    assert series(store, rid, "river_level")[:3] == pytest.approx([101.5, 102, 103])


def test_a_station_elsewhere_needs_the_relation_with_the_intake(store):
    move = {"kind": "hipotese", "reason": "razão entre áreas de drenagem, ±20%"}
    for bad in ({"at_intake": False}, {"at_intake": False, "to_intake": {**move, "level_offset_m": 1}}, {"at_intake": False, "to_intake": {**move, "flow_factor": 2}, "structures": [raft()]}):
        with pytest.raises(ValidationError, match="ponto da captação|ponto de captação"):
            entry([bad])
    rid = run(store, [{"at_intake": False, "to_intake": {**move, "flow_factor": 0.5}}])  # without the offset the level there is unknown, not zero
    assert series(store, rid, "river_flow")[0] == 2.5 and series(store, rid, "river_level") == []
    rid = run(store, [{"at_intake": False, "to_intake": {**move, "flow_factor": 0.5, "level_offset_m": -1}, "structures": [raft()]}])
    assert series(store, rid, "river_level")[0] == 101 and series(store, rid, "river_physical")[0] == 0


def test_gaps_and_the_limits_of_the_curve_are_refused_or_marked(store):
    def codes(**kw):
        with pytest.raises(EngineError) as e, Model(entry([kw])):
            pass
        return [(i["code"], i["element_id"]) for i in e.value.issues]

    assert codes(flow_m3s=obs(1, None, 1)) == codes(flow_m3s=obs(1, 1, None, gaps="interpolate")) == [("river_gap", "S")]
    assert codes(flow_m3s=None, gauge_m=obs(0.5, 2, 2), rating=RATING) == [("river_rating_outside", "S")]
    assert codes(flow_m3s=obs(1, 1)) == [("source_series_short", "S")]
    rid = run(store, [{"flow_m3s": None, "gauge_m": obs(1, None, 2, gaps="interpolate"), "rating": RATING}])
    points = [p for p in store.series(P, rid, "river_flow", "S")["points"] if p["value"] is not None]
    assert [(p["value"], p["quality"]) for p in points][:3] == [(2, "valid"), (4, "estimated"), (6, "valid")]
    rid = run(store, [{"flow_m3s": None, "gauge_m": obs(0.75, 0.2, 3.5), "rating": {**RATING, "outside": "extrapolate"}}])
    assert series(store, rid, "river_flow")[:3] == pytest.approx([1, 0, 18]) and why(store, rid) == {"none": 2, "flow": 1}


def test_what_is_wrong_in_the_river_is_named():
    for bad, words in (({"flow_m3s": None}, "curva-chave"), ({"structures": [{**raft(), "mouth_m": 1, "min_submergence_m": 1}]}, "flutuante"), ({"structures": [{**raft(), "min_depth_m": None}]}, "informe os dois"),
                       ({"structures": [{**raft(), "limits_kind": None}]}, "limits_kind"), ({"structures": [{**raft(), "limits_kind": "hipotese"}]}, "limits_range_m"), ({"flow_m3s": obs(-1)}, "negativo"),
                       ({"rating": {"points": [[1, 2], [2, 2]]}}, "crescentes"), ({"remaining_m3s": None}, "remaining_m3s"), ({"gauge_zero_m": None, "structures": [raft()]}, "cota do zero")):
        with pytest.raises(ValidationError, match=words):
            entry([bad])

    def codes(*a, **kw):
        with pytest.raises(EngineError) as e, Model(entry(*a, **kw)):
            pass
        return {i["code"] for i in e.value.issues}

    assert codes([{"upstream": ["X"]}]) == {"river_unknown_upstream"} and codes([{"upstream": ["S"]}]) == {"river_loop"}
    assert codes([{"node_id": "J", "intake_link": "P1"}]) == {"source_unknown_node", "source_intake"}
    assert codes([{}], wells=[{"node_id": "S", "intake_link": "V", "sustainable_ls": const(1)}]) == {"duplicate_id"}


# ---------------------------------------------------------------- several intakes, wells and reservoirs

def test_two_intakes_do_not_take_the_same_water(store):
    """S2 is downstream of S. 12 L/s may be taken: the first is allowed all it can, and the second what is left for sure."""
    both = [{"node_id": "S2", "intake_link": "V2", "flow_m3s": obs(1), "remaining_m3s": const(0.988), "upstream": ["S"]}, {"flow_m3s": obs(1), "remaining_m3s": const(0.988), "license_ls": 8}]
    rid = run(store, both, net=two_intakes())
    assert series(store, rid, "river_limit")[0] == pytest.approx(8) and series(store, rid, "river_limit", "S2")[0] == pytest.approx(4)
    r = store.summary(P, rid)["rows"][0]
    down, up = r["rivers"]
    assert down["upstream_m3"] == up["supply_m3"] > 0 and r["river_downstream_volume"] == down["downstream_m3"] and r["river_below_remaining"] == 0


def test_a_well_replaces_the_river_from_its_date_up_to_what_it_sustains(store):
    """Installed 20 L/s, sustainable 6: the battery never gives 20."""
    well = {"node_id": "S2", "intake_link": "V2", "sustainable_ls": const(6), "stage": "planned", "periods": [{"since": "2027-01-02"}]}
    rid = run(store, [{"gauge_m": obs(2, 0, 0), "structures": [pumps(min_level_m=101)]}], net=two_intakes(), wells=[well])
    r = store.summary(P, rid, "day")["rows"]
    assert [x["service"] for x in r] == pytest.approx([100, 60, 60], abs=0.1)
    assert series(store, rid, "well_supply_volume", "S2") == pytest.approx([0, 518.4, 518.4], abs=0.6) and store.summary(P, rid)["rows"][0]["wells"][0]["stopped_days"] == 1


def test_runs_compare_and_resume(store):
    a, b = run(store, [{}]), run(store, [{"flow_m3s": obs(1), "remaining_m3s": const(0.995)}])
    c = store.compare_summary(P, a, b)
    assert c["rows"][0]["values"]["river_supply_volume"]["difference"] == pytest.approx(-1296, abs=2)
    assert {x["field"] for x in c["input_differences"]} == {"rivers.S.flow_m3s.values", "rivers.S.remaining_m3s.values"}
    assert "river_supply_volume" in "".join(store.csv(P, b)) and store.map(P, b)["rivers"][0]["id"] == "S"


def test_the_level_of_the_river_moves_the_head_of_the_network(store):
    rid = run(store, [{"gauge_m": obs(3, 1, 1), "head_follows_level": True}])
    head = [p["value"] for p in store.series(P, rid, "head", "S")["points"]]
    assert head[1] == 103 and head[30] == 101


@real
def test_a_river_and_a_reservoir_in_the_same_network(store):
    rid = run(store, [{"node_id": "S2", "intake_link": "V2", "flow_m3s": obs(1), "remaining_m3s": const(0.995)}], net=two_intakes(), sources=[source(license_ls=3)])
    r = store.summary(P, rid)["rows"][0]
    assert r["service"] == pytest.approx(80, abs=0.1) and r["sources"][0]["supply_m3"] == pytest.approx(3 * 259.2, abs=1) and r["rivers"][0]["supply_m3"] == pytest.approx(3 * 432, abs=1)
