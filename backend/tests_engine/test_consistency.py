"""Physical consistency of the results: one series by node and interval behind volume, continuity, table and export. Every expected value is computed by hand."""

import copy
import csv
import io
import json
import math
from datetime import datetime

import pytest

from ybygis_engine.contract import RunRequest, canonical, input_hash
from ybygis_engine.epanet import EngineError, Model
from ybygis_engine.runner import execute
from ybygis_engine.store import Store

from .test_engine import BASE, simple

P = "demo-sintetico"


@pytest.fixture()
def store(tmp_path):
    return Store(str(tmp_path / "r.sqlite"))


def request(net, hours=6, out=900, **kw) -> RunRequest:
    raw = copy.deepcopy(BASE)
    raw |= {"network": net, "source_map": [], **{k: kw.pop(k) for k in ("water_uses", "sectors", "start") if k in kw}}
    raw["simulation"] = {"duration_s": hours * 3600, "hydraulic_step_s": 900, "output_interval_s": out, "demand_model": "PDA", "minimum_pressure_mca": 0, "required_pressure_mca": 10, **kw}
    return RunRequest.model_validate(raw)


def run(store, net, **kw) -> str:
    rid = store.create(request(net, **kw))[0]["run_id"]
    assert execute(store, P, rid) == "completed", store.get(P, rid)["errors"]
    return rid


def total(store, net, **kw) -> dict:
    sector = kw.pop("sector", None)
    return store.summary(P, run(store, net, **kw), sector=sector)["rows"][0]


def two(a=10, b=30, controls=()):
    """One source and two independent branches."""
    return {"format": "structured", "reservoirs": [{"id": "S", "head_m": 50}], "junctions": [{"id": "A", "elevation_m": 0, "demand_ls": a}, {"id": "B", "elevation_m": 0, "demand_ls": b}],
            "pipes": [{"id": f"P{x}", "from_node": "S", "to_node": x, "length_m": 100, "diameter_mm": 300, "roughness": 120} for x in "AB"], "controls": list(controls)}


def closed(link, since, until):
    return [f"LINK {link} CLOSED AT TIME {since}", f"LINK {link} OPEN AT TIME {until}"]


# ---------------------------------------------------------------- interruption

def test_closed_source(store):
    x = total(store, simple(status="CLOSED"))
    assert x["requested_volume"] == pytest.approx(216) and x["served_volume"] == pytest.approx(0, abs=1e-2) and x["service"] == pytest.approx(0, abs=1e-2)
    assert x["interruption"] == x["longest_interruption"] == x["full_interruption"] == 6


def test_empty_tank_and_the_hours_without_water(store):
    """19.635 m3 at 10 L/s last 1963.5 s: the interval of 1800-2700 s still receives 18% of what it asks, the rest nothing."""
    x = total(store, simple(tank=True), hours=3)
    assert x["served_volume"] == pytest.approx(math.pi * 25 / 4, abs=0.011) and x["deficit_volume"] == pytest.approx(108 - math.pi * 25 / 4, abs=0.011)
    assert x["longest_interruption"] == x["interruption"] == 3 - 0.75 and x["stored_volume"] == pytest.approx(0, abs=1e-3)


def test_source_that_comes_back(store):
    rid = run(store, two(controls=closed("PA", 1, 3) + closed("PB", 1, 3)))
    x = store.summary(P, rid)["rows"][0]
    assert (x["interruption"], x["longest_interruption"], x["full_interruption"]) == (2, 2, 2)
    assert x["deficit_volume"] == pytest.approx(40 * 7200 / 1000, abs=0.01) and x["service"] == pytest.approx(100 * 4 / 6, abs=0.01)
    last = store.instant(P, rid, variables=["demand_served"])["values"]
    assert sum(v["value"] for v in last) == pytest.approx(40, abs=1e-3)  # supplied again at the end


def test_the_three_interruptions_are_different_things(store):
    sectors = [{"id": "sA", "nodes": ["A"]}, {"id": "sB", "name": "Setor B", "nodes": ["B"]}]
    rid = run(store, two(controls=closed("PA", 0.5, 2.5) + closed("PB", 3, 4) + closed("PB", 4.5, 5.5)), sectors=sectors)
    x = store.summary(P, rid)["rows"][0]
    assert x["interruption"] == pytest.approx((2 * 10 + 2 * 30) / 40)  # weighted by the volume asked
    assert x["longest_interruption"] == 2 and x["longest_interruption_at"] == "A"
    assert x["full_interruption"] == 0  # never both at once
    b = store.summary(P, rid, sector="sB")["rows"][0]
    assert (b["interruption"], b["longest_interruption"], b["full_interruption"]) == (2, 1, 2) and b["requested_volume"] == pytest.approx(30 * 6 * 3.6)
    assert b["withdrawn_volume"] is None and b["balance"] is None  # the source does not belong to a sector
    assert store.get(P, rid)["sectors"] == [{"id": "sA", "name": "sA"}, {"id": "sB", "name": "Setor B"}]


def test_interruption_shorter_than_an_hour_depends_on_the_output_interval_and_says_so(store):
    net = two(controls=closed("PA", 1, 1.5) + closed("PB", 1, 1.5))
    fine, coarse = run(store, net), run(store, net, out=3600)
    a, b = (store.summary(P, r) for r in (fine, coarse))
    assert a["resolution_s"] == 900 and a["rows"][0]["interruption"] == 0.5
    assert b["resolution_s"] == 3600 and b["rows"][0]["interruption"] == 0
    assert a["rows"][0]["deficit_volume"] == pytest.approx(72, abs=0.01) and b["rows"][0]["deficit_volume"] == pytest.approx(72, abs=0.01)  # the volume is not lost


# ---------------------------------------------------------------- uses of the water

USES = [{"use": "process", "node_id": "eta", "kind": "declarado"}, {"use": "export", "node_id": "exp", "kind": "observado"}, {"use": "loss", "category": "perdas", "kind": "hipotese"}]
INP = """[JUNCTIONS]
eta 0
exp 0
J 0
[RESERVOIRS]
R 50
[PIPES]
p1 R eta 10 600 130
p2 eta exp 10 600 130
p3 eta J 10 600 130
[DEMANDS]
eta 3 ;processo
exp 5 ;exportacao
J 10 dia ;consumo
J 4 ;perdas
[PATTERNS]
dia 1 2
[TIMES]
Pattern Timestep 1:00
[OPTIONS]
Units LPS
Headloss H-W
Pattern *
[END]
"""


def test_each_use_of_the_water_is_a_separate_volume(store):
    rid = run(store, {"format": "epanet-inp", "inp": INP}, hours=2, water_uses=USES)
    x = store.summary(P, rid)["rows"][0]
    expected = {"process_volume": 3 * 7.2, "export_volume": 5 * 7.2, "loss_volume": 4 * 7.2, "served_volume": 10 * 3.6 + 20 * 3.6, "requested_volume": 30 * 3.6,
                "withdrawn_volume": 12 * 7.2 + 30 * 3.6, "treated_volume": 9 * 7.2 + 30 * 3.6, "service": 100, "deficit_volume": 0}
    for k, v in expected.items():
        assert x[k] == pytest.approx(v, rel=1e-4, abs=1e-3), k
    b = x["balance"]
    assert b["withdrawn_m3"] == pytest.approx(b["delivered_m3"] + b["emitters_m3"] + b["storage_change_m3"] + b["residual_m3"])
    assert b["delivered_m3"] == pytest.approx(sum(x[k] for k in ("process_volume", "export_volume", "loss_volume", "served_volume")))
    assert store.get(P, rid)["water_uses"] == {"process": ["declarado"], "export": ["observado"], "loss": ["hipotese"]}


def test_a_shortage_is_shared_by_the_demands_of_the_node_and_losses_do_not_count_as_service(store):
    """The source is at 2.5 mca: every demand receives (2.5 / 10)^0.5 = half of what it asks."""
    x = total(store, {"format": "epanet-inp", "inp": INP.replace("R 50", "R 2.5")}, hours=2, water_uses=USES)
    assert x["service"] == pytest.approx(50, abs=0.1) and x["requested_volume"] == pytest.approx(108)
    assert x["loss_volume"] == pytest.approx(14.4, rel=2e-3) and x["deficit_volume"] == pytest.approx(54, rel=2e-3)


def test_what_was_not_declared_is_unknown_not_zero(store):
    x = total(store, two())
    assert [x[k] for k in ("process_volume", "treated_volume", "export_volume", "loss_volume", "pump_energy")] == [None] * 5


@pytest.mark.parametrize("use,code", [({"node_id": "nada"}, "use_unknown_node"), ({"category": "nada"}, "use_unknown_category"), ({"category": "perdas", "node_id": "eta"}, "use_unknown_category")])
def test_uses_that_do_not_fit_the_network_are_refused(use, code):
    with pytest.raises(EngineError) as e, Model(request({"format": "epanet-inp", "inp": INP}, water_uses=[{"use": "loss", "kind": "declarado", **use}])):
        pass
    assert [i["code"] for i in e.value.issues] == [code]
    with pytest.raises(EngineError) as e, Model(request({"format": "epanet-inp", "inp": INP}, water_uses=[*USES, {"use": "export", "kind": "declarado", "node_id": "J"}], sectors=[{"id": "s", "nodes": ["R"]}])):
        pass
    assert {i["code"] for i in e.value.issues} == {"use_repeated", "sector_unknown_node"}


# ---------------------------------------------------------------- energy

def pumped(**kw):
    return {"format": "structured", "reservoirs": [{"id": "S", "head_m": 0}], "junctions": [{"id": "B", "elevation_m": 0}, {"id": "J", "elevation_m": 10, "demand_ls": 20}],
            "pumps": [{"id": "E", "from_node": "S", "to_node": "B", "curve": "c"}], "curves": {"c": [[20, 40]]},
            "pipes": [{"id": "P", "from_node": "B", "to_node": "J", "length_m": 10, "diameter_mm": 400, "roughness": 130}], **kw}


def test_energy_by_hand_and_only_with_a_declared_efficiency(store):
    kw = 9.81 * 0.020 * 40 / 0.6  # gamma Q H / efficiency; the design point of the curve is 20 L/s and 40 m
    assert total(store, pumped(), pump_efficiency_pct=60)["pump_energy"] == pytest.approx(6 * kw, rel=2e-3)
    assert total(store, pumped())["pump_energy"] is None
    half = total(store, pumped(controls=closed("E", 1, 4)), pump_efficiency_pct=60)
    assert half["pump_energy"] == pytest.approx(3 * kw, rel=2e-3) and half["service"] == pytest.approx(50, abs=0.01)  # less energy because less water was delivered
    rid = run(store, pumped(), pump_efficiency_pct=60, hours=1)
    assert [p["value"] for p in store.series(P, rid, "pump_energy", "E")["points"]] == [None, *[pytest.approx(kw / 4, rel=2e-3)] * 4]


def test_efficiency_of_the_inp_counts_as_declared(store):
    def inp(energy):
        return {"format": "epanet-inp", "inp": f"[JUNCTIONS]\nJ 10 20\n[RESERVOIRS]\nS 0\n[PUMPS]\nE S J HEAD c\n[CURVES]\nc 20 40\n[ENERGY]\n{energy}\n[OPTIONS]\nUnits LPS\nHeadloss H-W\n[END]\n"}
    assert total(store, inp(" Global Efficiency 60"), hours=1)["pump_energy"] == pytest.approx(9.81 * 0.8 / 0.6, rel=2e-3)
    assert total(store, inp(" Global Price 0.1"), hours=1)["pump_energy"] is None


# ---------------------------------------------------------------- comparison, period, export

def test_less_withdrawal_for_lack_of_water_shows_the_deficit_and_no_label(store):
    base, alt = run(store, two()), run(store, two(controls=closed("PB", 2, 5)))
    c = store.compare_summary(P, base, alt)
    d = {k: v["difference"] for k, v in c["rows"][0]["values"].items()}
    assert d["withdrawn_volume"] == pytest.approx(-324, abs=0.05) and d["served_volume"] == pytest.approx(-324, abs=0.05) and d["deficit_volume"] == pytest.approx(324, abs=0.05)
    assert not any(w in json.dumps(c, ensure_ascii=False).lower() for w in ("economi", "melhor", "pior", "saving"))


def test_periods_that_do_not_coincide_are_not_subtracted(store):
    a, b = run(store, two(), hours=48, out=3600, start="2027-01-30T00:00:00-03:00"), run(store, two(), hours=36, out=3600, start="2027-01-30T00:00:00-03:00")
    days = store.compare_summary(P, a, b, "day")
    assert [x["aligned"] for x in days["rows"]] == [True, False] and "different_period" in days["warnings"]
    assert days["rows"][0]["values"]["served_volume"]["difference"] == pytest.approx(0, abs=1e-6) and days["rows"][1]["values"]["served_volume"]["difference"] is None
    assert not store.compare_summary(P, a, b)["rows"][0]["aligned"]


def test_an_interruption_across_midnight_is_cut_at_the_border_of_the_day(store):
    rid = run(store, two(controls=closed("PA", 22, 27) + closed("PB", 22, 27)), hours=48, out=3600, start="2027-01-30T00:00:00-03:00")
    assert [x["longest_interruption"] for x in store.summary(P, rid, "day")["rows"]] == [2, 3]
    assert store.summary(P, rid)["rows"][0]["longest_interruption"] == 5


def test_table_map_series_and_export_hold_the_same_numbers(store):
    rid = run(store, {"format": "epanet-inp", "inp": INP}, hours=2, water_uses=USES, sectors=[{"id": "s", "nodes": ["J"]}])
    rows = list(csv.DictReader(io.StringIO("".join(store.csv(P, rid)))))
    col = lambda v, e=None: math.fsum(float(r["value"]) for r in rows if r["variable"] == v and r["value"] and e in (None, r["element_id"]))  # noqa: E731
    x, s = store.summary(P, rid)["rows"][0], store.summary(P, rid, sector="s")["rows"][0]
    assert x["withdrawn_volume"] == pytest.approx(col("withdrawn_volume"), rel=1e-12) and x["loss_volume"] == pytest.approx(col("loss_served_volume"), rel=1e-12)
    assert s["served_volume"] == pytest.approx(col("served_volume", "J") - col("loss_served_volume", "J"), rel=1e-12)
    for p in store.series(P, rid, "served_volume", "J")["points"][1:]:
        at = store.instant(P, rid, datetime.fromisoformat(p["simulated_at"]), ["served_volume"])["values"]
        assert next(v["value"] for v in at if v["element_id"] == "J") == p["value"]


def test_balance_of_each_period_flags_what_does_not_close(store, monkeypatch):
    monkeypatch.setattr(Model, "_at_limit", lambda *_: False)  # EPANET as it is: delivers more than the tank holds
    rid = run(store, simple(tank=True), hours=1)
    b = store.summary(P, rid)["rows"][0]["balance"]
    assert (b["intervals"], b["intervals_outside_tolerance"], b["tolerance_pct"]) == (4, 1, 1.0) and b["residual_m3"] < -5 and b["residual_pct"] > 20
    assert store.compare_summary(P, rid, rid)["warnings"] == ["mass_balance"]


# ---------------------------------------------------------------- what was saved before

def test_the_hash_of_an_input_already_saved_does_not_change():
    assert input_hash(RunRequest.model_validate(BASE)) == "40fbddb31bc22528f1043f94da8a6657005ca92870675d09ae6a35768c1d70c9"  # computed before the new fields existed


def test_results_of_the_first_version_still_open(store):
    rid = run(store, two(), hours=1)
    now = store.summary(P, rid)["rows"]
    with store.db as c:  # as the first version saved them
        e = json.loads(c.execute("SELECT engine FROM runs").fetchone()[0])
        del e["result"], e["settings"]["mass_balance_tolerance_pct"]
        c.execute("UPDATE runs SET engine=?, totals=json_remove(totals, '$.intervals', '$.intervals_unbalanced')", (json.dumps(e),))
        assert "water_uses" not in json.loads(c.execute("SELECT input FROM runs").fetchone()[0])
    old = Store(store.path)
    r = old.get(P, rid)
    assert r["provenance"] == BASE["provenance"] or [p["dataset"] for p in r["provenance"]] == [p["dataset"] for p in BASE["provenance"]]
    assert "pump_energy" not in r["variables"] and len(r["variables"]) == 14
    assert old.summary(P, rid)["rows"] == now and old.map(P, rid)["sectors"] == []
    assert len("".join(old.csv(P, rid)).splitlines()) == 1 + old.instant(P, rid)["total"] * 5


def test_canonical_keeps_the_new_fields_when_they_are_used():
    x = json.loads(canonical(request(two(), sectors=[{"id": "s", "nodes": ["A"]}], pump_efficiency_pct=70)))
    assert x["sectors"][0]["nodes"] == ["A"] and x["simulation"]["pump_efficiency_pct"] == 70 and "water_uses" not in x
