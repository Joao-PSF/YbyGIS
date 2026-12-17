"""Several sources and the transfers between them. By hand: every lake has 4 km2 (1 m = 4 hm3), so 1 mm = 4 000 m3 and 10 L/s = 864 m3 a day."""

import json

import pytest
from pydantic import ValidationError

from ybygis_engine import ribasim
from ybygis_engine.contract import RunRequest, canonical, input_hash
from ybygis_engine.epanet import EngineError, Model
from ybygis_engine.runner import execute

from .test_consistency import P, request, store  # noqa: F401
from .test_source import DAY, const, entry, network, real, source

A, B = {"node_id": None, "intake_link": None, "id": "A1"}, {"node_id": None, "intake_link": None, "id": "B1"}  # lakes outside the network


def two_intakes(demand=10.0):
    """S and S2, each with its own valve, into the same node (the plant)."""
    n = network(demand)
    n["reservoirs"].append({"id": "S2", "head_m": 100})
    n["junctions"].append({"id": "A2", "elevation_m": 0})
    n["pipes"].append({"id": "P3", "from_node": "S2", "to_node": "A2", "length_m": 10, "diameter_mm": 400, "roughness": 120})
    n["valves"].append({"id": "V2", "from_node": "A2", "to_node": "B", "type": "FCV", "diameter_mm": 400, "setting": 20})
    return n


def system(sources, transfers=(), days=3, net=None) -> RunRequest:
    raw = json.loads(canonical(request(net or network(), hours=24 * days, out=3600)))  # starts on 2027-01-01
    return RunRequest.model_validate({**raw, "sources": [source(**s) for s in sources], "transfers": [{"id": "T", "from_source": "A1", "to_source": "S", "capacity_ls": 100, **t} for t in transfers]})


def run(store, *a, **kw):  # noqa: F811
    rid = store.create(system(*a, **kw))[0]["run_id"]
    assert execute(store, P, rid) == "completed", store.get(P, rid)["errors"]
    return rid


def series(store, rid, variable, element="T"):  # noqa: F811
    return [p["value"] for p in store.series(P, rid, variable, element)["points"] if p["value"] is not None]


def closes(store, rid, evaporation_mm=0.0):  # noqa: F811
    """Each source, each transfer and their sum, day by day and over the run. Ribasim's evaporation is a closure, so it is checked by hand."""
    for period in ("day", "total"):
        for r in store.summary(P, rid, period)["rows"]:
            for x in [*r["sources"], r["source_balance"]]:
                inn, out = ("inflow_m3", "rain_m3", "transfer_in_m3"), ("evaporation_m3", "extra_loss_m3", "spill_m3", "supply_m3", "release_m3", "other_m3", "transfer_out_m3")
                assert x["initial_m3"] + sum(x[k] for k in inn) - sum(x[k] for k in out) == pytest.approx(x["final_m3"], abs=0.01)
            for x in r["sources"]:
                assert x["evaporation_m3"] == pytest.approx(evaporation_mm * 4000 * r["hours"] / 24, abs=0.5)
                assert abs(x["gap_m3"]) < 1e-2
            for x in r["transfers"]:
                assert x["sent_m3"] - x["loss_m3"] - x["received_m3"] == pytest.approx(x["transit_final_m3"] - x["transit_initial_m3"], abs=0.01)
            assert r["source_balance"]["transfer_in_m3"] == pytest.approx(sum(x["received_m3"] for x in r["transfers"]), abs=0.01)
            assert r["source_balance"]["transfer_out_m3"] == pytest.approx(sum(x["sent_m3"] for x in r["transfers"]), abs=0.01)


# ---------------------------------------------------------------- input

def test_what_is_wrong_in_a_transfer_is_named():
    for bad, words in (({"loss_pct": 10}, "loss_kind"), ({"to_source": "A1"}, "mesmo manancial"), ({"periods": [{"since": "2027-02-01", "until": "2027-01-01"}]}, "antes do início")):
        with pytest.raises(ValidationError, match=words):
            system([{}, A], [bad])
    with pytest.raises(ValidationError, match="só id"):
        system([{"id": "X"}])
    with pytest.raises(ValidationError, match="ligado à rede"):
        system([{**A, "license_ls": 5}])

    def codes(*a, **kw):
        with pytest.raises(EngineError) as e, Model(system(*a, **kw)):
            pass
        return {i["code"] for i in e.value.issues} - {"ribasim_missing"}

    assert codes([{}, A], [{"to_source": "nada"}]) == codes([], [{}]) == {"transfer_unknown_source"}
    assert codes([{}, A, A]) == codes([{}, A], [{"id": "P1"}]) == {"duplicate_id"}
    assert codes([{}, {**A, "rain_mm_day": {"values": [1, 2], "kind": "hipotese"}}]) == {"source_series_short"}


def test_an_intake_that_the_valve_does_not_control_is_refused():
    n = network()
    n["pipes"].append({"id": "BY", "from_node": "S", "to_node": "J", "length_m": 10, "diameter_mm": 100, "roughness": 120})
    with pytest.raises(EngineError) as e, Model(system([{}], net=n)):
        pass
    assert "source_intake_bypassed" in {i["code"] for i in e.value.issues}


def test_the_hash_of_an_input_saved_before_the_transfers_does_not_change():
    assert input_hash(entry(limits=[{"below_hm3": 10, "max_ls": 4}], other_use={"name": "x", "demand_m3s": const(0.1), "priority": "after_supply"})) == "deeda80e2ac1d4013dbf8336ae28c15a7a370b0b97fdaa7be0a8176622ed946b"


# ---------------------------------------------------------------- transfers

@real
def test_a_transfer_has_a_limit_and_a_loss_and_creates_no_water(store):  # noqa: F811
    """100 L/s of pipeline, 50 of pumping station, 12 h a day: 25 L/s = 2 160 m3 a day leave A1, 216 are lost and 1 944 reach S."""
    rid = run(store, [{"evaporation_mm_day": const(5)}, {**A, "evaporation_mm_day": const(5)}], [{"pump_capacity_ls": 50, "hours_per_day": 12, "loss_pct": 10, "loss_kind": "declarado"}])
    closes(store, rid, 5)
    assert series(store, rid, "transfer_limit") == [25] * 4
    for v, x in (("sent", 2160), ("loss", 216), ("received", 1944)):
        assert series(store, rid, f"transfer_{v}_volume") == pytest.approx([x] * 3, abs=0.01)
    assert series(store, rid, "source_volume", "A1")[-1] == pytest.approx(20 - 3 * (20000 + 2160) / 1e6, abs=1e-7)
    assert series(store, rid, "source_volume", "S")[-1] == pytest.approx(20 - 3 * (20000 + 864 - 1944) / 1e6, abs=1e-5)
    assert store.summary(P, rid)["rows"][0]["source_transferred_volume"] == pytest.approx(3 * 1944, abs=0.03)


@real
def test_the_origin_limits_the_transfer(store):  # noqa: F811
    """9 000 m3 above the minimum of the origin, 8 000 of them in the 2 mm band: 1 000 of the 8 640 leave, then nothing."""
    rid = run(store, [{}, {**A, "initial_volume_hm3": 10.009}], [{"from_min_volume_hm3": 10}])
    closes(store, rid)
    assert series(store, rid, "transfer_sent_volume") == pytest.approx([1000, 0, 0], abs=2)
    assert series(store, rid, "transfer_limit") == [100] * 4  # what the pipeline could carry is not what there was to carry


@real
def test_a_pipeline_works_only_when_it_exists_and_in_its_periods(store):  # noqa: F811
    def sent(**kw):
        rid = run(store, [{}, A], [kw], days=4)
        closes(store, rid)
        return [round(v) for v in series(store, rid, "transfer_sent_volume")]

    assert sent(stage="planned") == [0] * 4  # a work that is only planned carries nothing
    assert sent(stage="planned", periods=[{"since": "2027-01-03"}]) == [0, 0, 8640, 8640]
    assert sent(periods=[{"since": "2026-01-01", "until": "2027-01-01"}, {"since": "2027-01-04"}]) == [8640, 0, 0, 8640]  # stopped on the 2nd and the 3rd
    assert sent(to_below_hm3=20.005) == [8640, 0, 0, 0]  # the destination passes 20.005 hm3 on the first day


@real
def test_water_on_its_way_is_accounted(store):  # noqa: F811
    rid = run(store, [{}, A], [{"travel_days": 2, "loss_pct": 25, "loss_kind": "hipotese"}], days=4)
    closes(store, rid)
    assert series(store, rid, "transfer_received_volume") == pytest.approx([0, 0, 6480, 6480], abs=0.01)
    assert series(store, rid, "transfer_transit_volume") == pytest.approx([0, 6480, 12960, 12960, 12960], abs=0.01)
    assert series(store, rid, "source_transfer_in_volume", "S") == pytest.approx([0, 0, 6480, 6480], abs=0.01)


@real
@pytest.mark.parametrize("priority, sent, taken", [("before_supply", 864, 136), ("after_supply", 136, 864)])
def test_a_transfer_competes_with_the_supply_of_its_origin(store, priority, sent, taken):  # noqa: F811
    """1 000 m3 above the minimum in S, and the network and the transfer ask 864 each."""
    rid = run(store, [{"initial_volume_hm3": 10.009, "min_operable_volume_hm3": 10}, A], [{"from_source": "S", "to_source": "A1", "capacity_ls": 10, "from_min_volume_hm3": 10, "priority": priority}], days=1)
    closes(store, rid)
    assert series(store, rid, "transfer_sent_volume") == pytest.approx([sent], abs=2) and series(store, rid, "source_supply_volume", "S") == pytest.approx([taken], abs=2)


@real
def test_transfers_in_a_chain_and_in_a_ring_close(store):  # noqa: F811
    ring = [{"id": "T1"}, {"id": "T2", "from_source": "S", "to_source": "B1", "capacity_ls": 60, "travel_days": 1}, {"id": "T3", "from_source": "B1", "to_source": "A1", "capacity_ls": 30, "loss_pct": 5, "loss_kind": "hipotese"}]
    rid = run(store, [{"evaporation_mm_day": const(4)}, {**A, "evaporation_mm_day": const(4)}, {**B, "evaporation_mm_day": const(4)}], ring, days=5)
    closes(store, rid, 4)
    assert series(store, rid, "source_volume", "A1")[-1] == pytest.approx(20 + 5 * (-16000 - 8640 + 2592 * 0.95) / 1e6, abs=1e-6)


# ---------------------------------------------------------------- sources

@real
def test_two_sources_supply_the_same_plant_and_one_covers_the_other(store):  # noqa: F811
    """The plant asks 30 L/s. S is at its minimum from the second day on: S2 gives its nominal 20 L/s and the delivery falls to 2/3."""
    rid = run(store, [{"license_ls": 10, "intake_periods": [{"since": "2027-01-01", "until": "2027-01-01"}]}, {"node_id": "S2", "intake_link": "V2"}], days=2, net=two_intakes(30))
    closes(store, rid)
    s, s2 = (series(store, rid, "source_supply_volume", x) for x in ("S", "S2"))
    assert s == pytest.approx([864, 0], abs=2) and s2 == pytest.approx([1728, 1728], abs=4)
    assert series(store, rid, "source_authorized", "S") == [10, 0, 0]
    rows = store.summary(P, rid, "day")["rows"]
    assert [r["service"] for r in rows] == pytest.approx([100, 200 / 3], abs=0.2)
    assert [r["withdrawn_volume"] for r in rows] == pytest.approx([a + b for a, b in zip(s, s2)], abs=0.1)


@real
def test_the_transfer_keeps_the_network_supplied(store):  # noqa: F811
    """The same crisis with and without the transfer: S starts 600 m3 above what the intake may take."""
    low = {"initial_volume_hm3": 10.0086, "min_operable_volume_hm3": 10}
    without, with_ = run(store, [low, A], days=3), run(store, [low, A], [{}], days=3)
    a, b = (store.summary(P, r, "day")["rows"] for r in (without, with_))
    assert [r["served_volume"] for r in a] == pytest.approx([600, 0, 0], abs=2)
    assert [r["served_volume"] for r in b] == pytest.approx([600, 864, 864], abs=2)  # what arrives in a day can be used from the next
    c = store.compare_summary(P, without, with_)["rows"][0]
    assert c["transfers"]["base"] == [] and c["transfers"]["alternative"][0]["received_m3"] == pytest.approx(3 * 8640, abs=0.1)
    assert [x["id"] for x in c["sources"]["base"]] == ["S", "A1"]
    assert store.compare_summary(P, without, with_)["input_differences"][0]["field"].startswith("transfers")


@real
def test_rain_loss_and_release_have_their_own_terms_and_nobody_draws_dead_volume(store):  # noqa: F811
    """A day: 3 mm of rain = 12 000; 0.01 m3/s lost = 864; release of 0.1 m3/s = 8 640, which comes before the other use.
    B1: 1 000 m3 above its dead volume (and the 2 mm band), for a release that asks 8 640."""
    rid = run(store, [{}, {**A, "rain_mm_day": const(3), "extra_loss": {"m3s": const(0.01), "reason": "teste"}, "release_m3s": const(0.1)},
                      {**B, "dead_volume_hm3": 10, "initial_volume_hm3": 10.009, "release_m3s": const(0.1), "other_use": {"name": "x", "demand_m3s": const(0.1), "priority": "before_supply"}}], days=2)
    closes(store, rid)
    a, b = store.summary(P, rid, "day")["rows"][0]["sources"][1:]
    assert (a["rain_m3"], a["extra_loss_m3"], a["release_m3"]) == pytest.approx((12000, 864, 8640), abs=0.5)
    assert b["release_m3"] == pytest.approx(1000, abs=2) and b["other_m3"] == pytest.approx(0, abs=2)
    last = store.summary(P, rid)["rows"][0]["sources"][2]
    assert last["operable_m3"] is None  # no intake
    assert last["final_m3"] > 10e6 and last["useful_m3"] == pytest.approx(last["final_m3"] - 10e6) and last["release_requested_m3"] == 2 * 8640


@real
def test_a_mixed_system_agrees_with_a_balance_written_apart(store):  # noqa: F811
    """40 days, three lakes and two transfers against a dozen lines of arithmetic that share nothing with the engine but the rules."""
    inflow = {"S": [0.02] * 40, "A1": [1.5 if 8 <= d < 14 else 0.0 for d in range(40)], "B1": [0.0] * 40}
    rid = run(store, [{"initial_volume_hm3": 11, "min_operable_volume_hm3": 10, "inflow_m3s": {"values": inflow["S"], "kind": "sintetico"}, "evaporation_mm_day": const(6)},
                      {**A, "inflow_m3s": {"values": inflow["A1"], "kind": "sintetico"}, "evaporation_mm_day": const(6), "release_m3s": const(0.05)},
                      {**B, "initial_volume_hm3": 30, "evaporation_mm_day": const(6)}],
              [{"id": "T1", "capacity_ls": 200, "loss_pct": 8, "loss_kind": "hipotese", "travel_days": 3, "periods": [{"since": "2027-01-06", "until": "2027-01-25"}]},
               {"id": "T2", "from_source": "B1", "to_source": "A1", "capacity_ls": 400, "stage": "planned", "periods": [{"since": "2027-01-11"}]}], days=40)
    closes(store, rid, 6)
    v = {"S": 11e6, "A1": 20e6, "B1": 30e6}
    taken = series(store, rid, "source_supply_volume", "S")
    for d in range(40):
        t1 = [0.2 * DAY if 5 <= k <= 24 else 0 for k in (d, d - 3)]
        t2 = 0.4 * DAY if d >= 10 else 0
        v["S"] += inflow["S"][d] * DAY - 24000 - taken[d] + 0.92 * t1[1]
        v["A1"] += inflow["A1"][d] * DAY - 24000 - 0.05 * DAY - t1[0] + t2
        v["B1"] -= 24000 + t2
        for k, x in v.items():
            assert series(store, rid, "source_volume", k)[d + 1] * 1e6 == pytest.approx(x, abs=2), (k, d)
