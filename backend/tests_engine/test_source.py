"""Source (Ribasim) coupled to the network (EPANET). Expected values by hand: 4 km2, so 1 m = 4 hm3, and 10 L/s = 864 m3 a day.
Skipped without YBY_RIBASIM_HOME: the official package has 500 MB and is not part of the project."""

import copy
import json
import math
import os
import subprocess
import sys

import pytest
from pydantic import ValidationError

from ybygis_engine import ribasim
from ybygis_engine.contract import RunRequest, canonical
from ybygis_engine.epanet import EngineError, Model
from ybygis_engine.runner import execute

from .test_consistency import P, request, store  # noqa: F401
from .test_engine import BACKEND, BASE

real = pytest.mark.skipif(not ribasim.library(), reason="YBY_RIBASIM_HOME sem o Ribasim")
DAY = 86400
const = lambda v: {"values": [v], "kind": "sintetico"}  # noqa: E731


def network(demand=10.0, fcv=20.0, controls=()):
    """Fixed-level source, intake valve and one consumer, with pressure to spare."""
    return {"format": "structured", "reservoirs": [{"id": "S", "head_m": 100}], "junctions": [{"id": "A", "elevation_m": 0}, {"id": "B", "elevation_m": 0}, {"id": "J", "elevation_m": 0, "demand_ls": demand}],
            "pipes": [{"id": "P1", "from_node": "S", "to_node": "A", "length_m": 10, "diameter_mm": 400, "roughness": 120}, {"id": "P2", "from_node": "B", "to_node": "J", "length_m": 10, "diameter_mm": 400, "roughness": 120}],
            "valves": [{"id": "V", "from_node": "A", "to_node": "B", "type": "FCV", "diameter_mm": 400, "setting": fcv}], "controls": list(controls)}


def source(**kw):
    return {"node_id": "S", "intake_link": "V", "level_volume": [[110, 0], [120, 40]], "capacity_hm3": 40, "initial_volume_hm3": 20, "inflow_m3s": const(0), "evaporation_mm_day": const(0), **kw}


def entry(days=3, net=None, start=None, **kw) -> RunRequest:
    raw = json.loads(canonical(request(net or network(), hours=24 * days, out=3600)))
    return RunRequest.model_validate({**raw, **({"start": start} if start else {}), "sources": [source(**kw)]})


def run(store, *a, **kw):  # noqa: F811
    rid = store.create(entry(*a, **kw))[0]["run_id"]
    assert execute(store, P, rid) == "completed", store.get(P, rid)["errors"]
    return rid


def days(store, rid, variable):  # noqa: F811
    return [p["value"] for p in store.series(P, rid, variable, "S")["points"] if p["value"] is not None]


# ---------------------------------------------------------------- input

def test_what_is_wrong_in_the_source_is_named():
    for bad, words in (({"level_volume": [[110, 0], [109, 40]]}, "crescentes"), ({"initial_volume_hm3": 41}, "fora da curva"), ({"capacity_hm3": 50}, "fora da curva"), ({"capacity_hm3": 10}, "acima da capacidade")):
        with pytest.raises(ValidationError, match=words):
            entry(**bad)

    def codes(req):
        with pytest.raises(EngineError) as e, Model(req):
            pass
        return {i["code"] for i in e.value.issues} - {"ribasim_missing"}

    assert codes(entry(node_id="J", intake_link="P1")) == {"source_unknown_node", "source_intake"}
    assert codes(entry(net=network(controls=["LINK V CLOSED AT TIME 5"]))) == {"source_intake_controlled"}
    assert codes(entry(days=5, inflow_m3s={"values": [1, 2], "kind": "hipotese"})) == {"source_series_short"}


def test_without_the_program_the_input_is_refused_and_never_run_without_the_source(monkeypatch):
    monkeypatch.delenv("YBY_RIBASIM_HOME", raising=False)
    with pytest.raises(EngineError) as e, Model(entry()):
        pass
    assert [i["code"] for i in e.value.issues] == ["ribasim_missing"]
    with Model(RunRequest.model_validate(json.loads(canonical(entry())) | {"sources": []})) as m:  # the rest of the engine does not need it
        assert "source_volume" not in m.variables


# ---------------------------------------------------------------- numbers

@real
def test_without_restriction_the_balance_closes_by_hand_and_the_network_gets_everything(store):  # noqa: F811
    """A day: 0.5 m3/s = 43 200 in; 5 mm over 4 km2 = 20 000 evaporated; 864 to the network; 0.1 m3/s = 8 640 to the other use."""
    rid = run(store, inflow_m3s=const(0.5), evaporation_mm_day=const(5), other_use={"name": "irrigação", "demand_m3s": const(0.1), "priority": "after_supply"})
    daily = 43200 - 20000 - 864 - 8640
    assert days(store, rid, "source_volume") == pytest.approx([20 + n * daily / 1e6 for n in range(4)], abs=1e-6)  # EPANET converges to 0.1% of the flow; the closure below is checked to a litre
    assert days(store, rid, "source_level")[-1] == pytest.approx(115 + 3 * daily / 4e6, abs=1e-6)
    assert days(store, rid, "source_evaporation_volume") == pytest.approx([20000] * 3, abs=0.01)
    assert days(store, rid, "source_limit")[:3] == [20] * 3  # the limit is the valve; the withdrawal is what the network asked
    r = store.get(P, rid)
    assert (r["engine"]["engine"], r["engine"]["source_engine"]["engine"], r["engine"]["source_engine"]["version"]) == ("EPANET", "Ribasim", ribasim.VERSION)
    assert r["totals"]["source_days_unmatched"] == 0
    x = store.summary(P, rid)["rows"][0]
    b = x["source_balance"]
    assert b["initial_m3"] + b["inflow_m3"] - b["evaporation_m3"] - b["spill_m3"] - b["supply_m3"] - b["other_m3"] == pytest.approx(b["final_m3"], abs=1e-3)
    assert x["withdrawn_volume"] == pytest.approx(b["withdrawn_m3"], abs=1e-3) == pytest.approx(3 * 864, rel=1e-3) and x["service"] == pytest.approx(100, abs=1e-3)
    assert abs(b["gap_m3"]) < 1e-3 and x["source_other_deficit_volume"] == pytest.approx(0, abs=1e-3)
    assert [d["source_balance"]["inflow_m3"] for d in store.summary(P, rid, "day")["rows"]] == pytest.approx([43200] * 3)


@real
def test_the_rule_restricts_the_intake_and_what_is_not_taken_stays_in_the_source(store):  # noqa: F811
    """Limit of 4 L/s below 19.9995 hm3: crossed on the first day by the 864 m3 of the network, in force from the second."""
    rid = run(store, limits=[{"below_hm3": 19.9995, "max_ls": 4}])
    assert days(store, rid, "source_limit") == pytest.approx([20, 4, 4, 4])
    assert days(store, rid, "source_supply_volume") == pytest.approx([864, 345.6, 345.6], rel=2e-3)
    x = store.summary(P, rid)["rows"][0]
    assert x["served_volume"] == pytest.approx(864 + 2 * 345.6, rel=2e-3) and x["service"] == pytest.approx(60, abs=0.2)
    assert 20e6 - x["source_volume"] * 1e6 == pytest.approx(x["withdrawn_volume"], abs=0.1)


@real
def test_the_minimum_is_reached_before_the_source_is_empty_and_the_intake_returns_with_the_water(store):  # noqa: F811
    """8 600 m3 above the minimum: 8 000 of them are the 2 mm band, so 600 are available on day 1 and none on day 2.
    On day 3 there is inflow, and the intake returns on day 4."""
    rid = run(store, days=4, initial_volume_hm3=10.0086, min_operable_volume_hm3=10, inflow_m3s={"values": [0, 0, 1, 1], "kind": "hipotese"})
    taken = days(store, rid, "source_supply_volume")
    assert taken == pytest.approx([600, 0, 0, 864], abs=2) and days(store, rid, "source_limit")[1] == 0
    assert min(days(store, rid, "source_volume")) > 10
    rows = store.summary(P, rid, "day")["rows"]
    assert [r["served_volume"] for r in rows] == pytest.approx(taken, abs=2) and [r["full_interruption"] for r in rows] == [0, 24, 24, 0]


@real
def test_the_level_of_the_node_follows_the_source_only_when_asked(store):  # noqa: F811
    """1 m3/s for 2 days over 4 km2 = 4.32 cm: the node starts at the level of the curve (115 m) and rises with it."""
    head = lambda rid: [p["value"] for p in store.series(P, rid, "head", "S")["points"]][::24]  # noqa: E731
    assert head(run(store, days=2, inflow_m3s=const(1), head_follows_level=True)) == pytest.approx([115, 115 + (86400 - 864) / 4e6, 115 + 2 * (86400 - 864) / 4e6], abs=1e-5)
    assert head(run(store, days=2, inflow_m3s=const(1))) == pytest.approx([100] * 3)


@real
def test_a_full_source_spills_only_what_does_not_fit(store):  # noqa: F811
    rid = run(store, initial_volume_hm3=40, inflow_m3s=const(1))
    b = store.summary(P, rid)["rows"][0]["source_balance"]
    assert 0 <= b["final_m3"] - 40e6 <= ribasim.SPILL_HEAD_M * 4e6  # the film of water over the crest: 0.01% of the storage
    assert b["initial_m3"] + b["inflow_m3"] - b["spill_m3"] - b["supply_m3"] == pytest.approx(b["final_m3"], abs=0.01)


@real
@pytest.mark.parametrize("priority, taken, other", [("before_supply", 136, 864), ("after_supply", 864, 136)])
def test_two_uses_compete_for_the_last_water(store, priority, taken, other):  # noqa: F811
    """1 000 m3 available and each use asks 864: the order is the one declared."""
    rid = run(store, days=1, initial_volume_hm3=10.009, min_operable_volume_hm3=10, other_use={"name": "irrigação", "demand_m3s": const(0.01), "min_volume_hm3": 10, "priority": priority})
    assert days(store, rid, "source_supply_volume") == pytest.approx([taken], abs=2) and days(store, rid, "source_other_served_volume") == pytest.approx([other], abs=2)


@real
def test_ribasim_and_the_reference_balance_agree(store):  # noqa: F811
    """60 days, three stretches of curve, daily inflow and evaporation: the same withdrawals through the balance in Python (app/reservoir.py)."""
    from app import reservoir as R
    import numpy as np
    curve = [[100, 0], [105, 5], [110, 20], [120, 80]]
    inflow = [2.0 if 10 <= d < 20 else 0.05 for d in range(60)]
    rid = run(store, days=60, level_volume=curve, capacity_hm3=80, initial_volume_hm3=19, inflow_m3s={"values": inflow, "kind": "sintetico"}, evaporation_mm_day=const(6),
              other_use={"name": "outras saídas", "demand_m3s": const(0.1), "priority": "before_supply"})
    supply = [x / 1e6 for x in days(store, rid, "source_supply_volume")]
    lake = R.Lake("x", "X", 80, np.array([c[0] for c in curve], float), np.array([c[1] for c in curve], float), 19, None, 6, 0)
    v, ref = 19.0, [19.0]
    for d in range(60):
        b = R.balance(lake, R.ReservoirIn(initial_pct=100 * v / 80, inflow_hm3_day=inflow[d] * DAY / 1e6, others="explicita", other_withdrawals_hm3_day=0.1 * DAY / 1e6, horizon_days=1), [supply[d]], 1)
        v = b["days"][0]["volumeHm3"]
        ref.append(v)
    got = days(store, rid, "source_volume")
    error, crossed = [abs(a - b) for a, b in zip(got, ref)], next(d for d, v in enumerate(ref) if v > 20)
    assert max(error[:crossed]) < 1e-6 and max(got) - min(got) > 1  # hm3: the same stretch of curve, the same numbers
    # the reference keeps the area of the start of the day: entering a stretch 3 km2 wider it misses up to a day of 6 mm over them
    assert max(error[crossed:]) < 3 * 0.006


# ---------------------------------------------------------------- continuity of the run

@real
def test_two_runs_in_sequence_are_the_same_as_one(store):  # noqa: F811
    kw = {"evaporation_mm_day": const(5), "limits": [{"below_hm3": 19.95, "max_ls": 4}]}
    whole = days(store, run(store, days=6, **kw), "source_volume")
    first = days(store, run(store, days=3, **kw), "source_volume")
    second = days(store, run(store, days=3, start="2027-01-04T00:00:00-03:00", initial_volume_hm3=first[-1], **kw), "source_volume")
    assert [*first, *second[1:]] == pytest.approx(whole, abs=1e-9)


@real
def test_a_crash_of_ribasim_is_an_error_of_the_run_with_the_days_before_it(store, monkeypatch):  # noqa: F811
    advance = ribasim.Basins.advance

    def dies(self, t, *a):
        if t == 2 * DAY:
            self.process.kill()
            self.process.join()
        return advance(self, t, *a)

    monkeypatch.setattr(ribasim.Basins, "advance", dies)
    rid = store.create(entry())[0]["run_id"]
    assert execute(store, P, rid) == "failed"
    r = store.get(P, rid)
    assert r["errors"][0]["code"] == "ribasim" and r["partial"] and r["last_confirmed_at"] == "2027-01-02T23:00:00-03:00"
    assert len(days(store, rid, "source_volume")) == 2


@real
def test_command_line_and_engine_give_the_same_source(store, tmp_path):  # noqa: F811
    f = tmp_path / "e.json"
    f.write_text(canonical(entry(evaporation_mm_day=const(5))), encoding="utf-8")
    p = subprocess.run([sys.executable, "-m", "ybygis_engine", "run", str(f), "--db", str(tmp_path / "c.sqlite"), "--csv", str(tmp_path / "c.csv")], cwd=BACKEND, capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["engine"]["source_engine"]["version"] == ribasim.VERSION  # stdout has only the answer, without the banner
    rid = run(store, evaporation_mm_day=const(5))
    line = [x.split(",") for x in (tmp_path / "c.csv").read_text(encoding="utf-8").splitlines() if ",S,source_volume," in x]
    assert [float(x[5]) for x in line if x[5]] == days(store, rid, "source_volume")
