"""YbyGIS Engine without server or database. Run with `pytest tests_engine` (the other suite needs PostGIS)."""

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from importlib.util import find_spec

import pytest
from pydantic import ValidationError

from ybygis_engine.contract import RunRequest, issues_of
from ybygis_engine.epanet import DISCONNECTED, MASS, UNSUPPORTED, EngineError, Model
from ybygis_engine.runner import execute
from ybygis_engine.store import Store

CLOSED_FLOW = 1e-4  # L/s that EPANET leaves in a closed pipe (it is a very large resistance, not a cut)
BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLE = os.path.join(BACKEND, "examples", "rede_sintetica.json")
with open(EXAMPLE, encoding="utf-8") as f:
    BASE = json.load(f)


def request(net=None, **sim) -> RunRequest:
    raw = copy.deepcopy(BASE)
    raw["simulation"].update(sim)
    if net:
        raw["network"], raw["source_map"] = net, []
    return RunRequest.model_validate(raw)


def solve(req):
    with Model(req) as m:
        return m, list(m.run())


def value(m, x, variable, element):
    cls = "links" if variable in ("flow", "velocity", "status") else "nodes"
    kinds = {"pressure": "junction", "level": "tank", "stored_volume": "tank", "withdrawal": "reservoir", "withdrawn_volume": "reservoir"}
    ids = [e["id"] for e in getattr(m, cls) if cls == "links" or variable == "head" or e["type"] == kinds.get(variable, "junction")]
    i = ids.index(element)
    return x.values[variable][i], x.quality[variable][i]


def simple(tank=False, **pipe):
    """One source, one pipe, one consumer (and, when asked, only a tank as source)."""
    src = {"tanks": [{"id": "S", "elevation_m": 50, "init_level_m": 1, "min_level_m": 0, "max_level_m": 2, "diameter_m": 5}]} if tank else {"reservoirs": [{"id": "S", "head_m": 50}]}
    return {"format": "structured", "junctions": [{"id": "J", "elevation_m": 0, "demand_ls": 10}], **src,
            "pipes": [{"id": "P", "from_node": "S", "to_node": "J", "length_m": 1000, "diameter_mm": 200, "roughness": 100, **pipe}]}


# ---------------------------------------------------------------- numbers

def test_headloss_matches_the_hazen_williams_formula():
    m, xs = solve(request(simple(), duration_s=3600))
    loss = 10.667 * 100**-1.852 * 0.2**-4.871 * 1000 * 0.010**1.852  # calculated outside the engine
    assert value(m, xs[0], "head", "J")[0] == pytest.approx(50 - loss, abs=2e-3)
    assert value(m, xs[0], "flow", "P")[0] == pytest.approx(10, abs=1e-4)
    assert xs[1].balance["served_m3"] == pytest.approx(10 * 900 / 1000, rel=1e-5)  # 10 L/s for 15 min


def test_requested_volume_and_tank_balance_by_hand():
    m, xs = solve(request())
    pattern = BASE["network"]["patterns"]["consumo"]
    assert sum(x.balance["requested_m3"] for x in xs[1:]) == pytest.approx(15 * sum(pattern) * 3.6, rel=1e-9)
    assert all(x.balance["within_tolerance"] and x.balance["residual_pct"] < 0.05 for x in xs[1:])
    area = 3.141592653589793 * 12**2 / 4
    for a, b in zip(xs, xs[1:]):
        assert value(m, a, "stored_volume", "r02")[0] == pytest.approx(value(m, a, "level", "r02")[0] * area, rel=1e-6)
        stored = value(m, b, "stored_volume", "r02")[0] - value(m, a, "stored_volume", "r02")[0]
        assert b.balance["withdrawn_m3"] - b.balance["served_m3"] == pytest.approx(stored, abs=0.02)


@pytest.mark.parametrize("name", ["Net1", "Net3"])
def test_matches_wntr_on_the_epa_reference_networks(name):
    """Same solver, independent path: WNTR writes its own .inp and reads EPANET's binary output in SI."""
    import wntr

    path = os.path.join(find_spec("wntr").submodule_search_locations[0], "library", "networks", f"{name}.inp")
    wn = wntr.network.WaterNetworkModel(path)
    o = wn.options.time
    o.duration, o.hydraulic_timestep, o.report_timestep, o.report_start = 86400, 3600, 3600, 0
    with tempfile.TemporaryDirectory() as d:
        r = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=os.path.join(d, "w"), version=2.2)
    with open(path, encoding="utf-8") as f:
        m, xs = solve(request({"format": "epanet-inp", "inp": f.read()}, duration_s=86400, hydraulic_step_s=3600, output_interval_s=3600, demand_model=None,
                              minimum_pressure_mca=None, required_pressure_mca=None, pressure_exponent=None))
    assert [x.t for x in xs] == list(range(0, 86401, 3600))
    nodes, links = [n["id"] for n in m.nodes], [k["id"] for k in m.links]
    for x in xs:
        for i, n in enumerate(nodes):
            if x.values["head"][i] is not None:
                assert x.values["head"][i] == pytest.approx(r.node["head"].at[x.t, n], abs=0.01), (x.t, n)
        for i, k in enumerate(links):
            assert x.values["flow"][i] == pytest.approx(r.link["flowrate"].at[x.t, k] * 1000, abs=0.05), (x.t, k)


# ---------------------------------------------------------------- physical limits

def test_closed_source_gives_no_pressure_instead_of_zero():
    m, xs = solve(request(simple(status="CLOSED"), duration_s=1800))
    for x in xs:
        assert value(m, x, "pressure", "J") == (None, DISCONNECTED)
        assert value(m, x, "demand_served", "J")[0] == pytest.approx(0, abs=CLOSED_FLOW)
        assert value(m, x, "demand_deficit", "J")[0] == pytest.approx(10, abs=CLOSED_FLOW)


@pytest.mark.parametrize("level", [1, 1.02, 0.777])
def test_empty_tank_delivers_exactly_what_it_stored(level):
    """Plain EPANET 2.2 delivers 27 m3 from the 19.6 m3 of the first case (see Model._at_limit)."""
    net = simple(tank=True)
    net["tanks"][0]["init_level_m"] = level
    m, xs = solve(request(net, duration_s=6 * 3600))
    assert sum(x.balance["served_m3"] for x in xs[1:]) == pytest.approx(level * 3.141592653589793 * 25 / 4, abs=0.011)  # 1 s at 10 L/s
    assert value(m, xs[-1], "stored_volume", "S")[0] == pytest.approx(0, abs=1e-3)
    assert value(m, xs[-1], "demand_served", "J")[0] == pytest.approx(0, abs=CLOSED_FLOW)


def test_mass_gap_marks_every_value_of_the_interval(monkeypatch):
    monkeypatch.setattr(Model, "_at_limit", lambda *_: False)  # EPANET as it is
    m, xs = solve(request(simple(tank=True), duration_s=3600))
    bad = [x for x in xs[1:] if not x.balance["within_tolerance"]]
    assert len(bad) == 1 and bad[0].balance["residual_pct"] > 80
    assert value(m, bad[0], "served_volume", "J")[1] == MASS


def test_without_pressure_driven_demand_nothing_false_is_published():
    m, xs = solve(request(simple(status="CLOSED"), duration_s=900, demand_model="DDA"))
    assert value(m, xs[-1], "served_volume", "J") == (None, DISCONNECTED)
    assert value(m, xs[-1], "demand_deficit", "J") == (None, UNSUPPORTED)


def test_reverse_flow_is_negative():
    m, xs = solve(request())
    flows = [value(m, x, "flow", "t02")[0] for x in xs]
    assert min(flows) < -1 < 1 < max(flows)  # the tank fills at night and supplies at peak


# ---------------------------------------------------------------- input

def codes(raw) -> set:
    try:
        with Model(RunRequest.model_validate(raw)):
            return set()
    except ValidationError as e:
        return {(i["code"], i["element_id"], i["field"], i["expected_unit"]) for i in issues_of(e, raw)}
    except EngineError as e:
        return {(i["code"], i["element_id"], i["field"], i["expected_unit"]) for i in e.issues}


def test_issues_name_element_field_and_unit():
    raw = copy.deepcopy(BASE)
    del raw["network"]["junctions"][1]["elevation_m"]
    raw["network"]["pipes"][0]["diameter_mm"] = -1
    raw["network"]["pipes"][1]["diametro"] = 200
    got = codes(raw)
    assert ("missing", "n17", "network.junctions.1.elevation_m", "m") in got
    assert ("greater_than", "t01", "network.pipes.0.diameter_mm", "mm") in got
    assert any(c == "extra_forbidden" and e == "t02" for c, e, _, _ in got)


def test_topology_is_checked_before_running():
    raw = copy.deepcopy(BASE)
    raw["network"]["pipes"][5]["to_node"] = "n99"
    raw["network"]["junctions"].append({"id": "n17", "elevation_m": 1})
    assert {("unknown_node", "t06", "to_node", None), ("duplicate_id", "n17", "id", None)} <= codes(raw)
    raw = copy.deepcopy(BASE)
    raw["network"]["junctions"] += [{"id": "a", "elevation_m": 1}, {"id": "b", "elevation_m": 1}]  # an island, though it may cross others on the map
    raw["network"]["pipes"].append({"id": "ab", "from_node": "a", "to_node": "b", "length_m": 1, "diameter_mm": 100, "roughness": 100})
    assert {(c, e) for c, e, *_ in codes(raw)} == {("no_source", "a"), ("no_source", "b")}


def test_source_map_keeps_leading_zeros_and_refuses_ambiguity():
    raw = copy.deepcopy(BASE)
    assert RunRequest.model_validate(raw).source_map[0].source_id == "0017"
    raw["source_map"][0]["source_id"] = 17  # a number would have lost the zeros
    assert codes(raw)
    raw = copy.deepcopy(BASE)
    raw["source_map"].append({**raw["source_map"][0], "source_id": "17"})  # two assets, one element
    raw["source_map"].append({**raw["source_map"][3], "element_id": "t05"})  # the same part twice
    raw["source_map"].append({**raw["source_map"][3], "source_id": "x", "element_id": "t99"})
    assert {c for c, *_ in codes(raw)} == {"map_ambiguous", "map_unknown_element"}


def test_start_needs_a_time_zone():
    assert any(c == "timezone_aware" for c, *_ in codes({**BASE, "start": "2027-01-01T00:00:00"}))


def test_inp_cannot_touch_files(tmp_path):
    target = tmp_path / "escrito.hyd"
    with Model(request()) as m:
        inp = os.path.join(m.dir.name, "m.inp")
        text = open(inp, encoding="utf-8").read()
    text = text.replace("[OPTIONS]", f'[OPTIONS]\n "HYDRAULICS" SAVE "{target}"\n Map {target}').replace("[END]", f"[REPORT]\nFILE {target}\nSTATUS FULL\n[END]")
    m, xs = solve(request({"format": "epanet-inp", "inp": text}))
    assert len(xs) == 97 and not list(tmp_path.iterdir())
    assert [i["code"] for i in m.issues] == ["file_option_ignored"] * 2


def test_broken_inp_is_an_issue_not_a_crash():
    with pytest.raises(EngineError) as e:
        solve(request({"format": "epanet-inp", "inp": "[JUNCTIONS]\nJ1 abc\n[RESERVOIRS]\nR 10\n[PIPES]\nP R J1 10 100 100\n[END]"}))
    assert any("J1 abc" in i["message"] for i in e.value.issues)


# ---------------------------------------------------------------- storage

def test_failure_in_the_middle_keeps_what_was_confirmed(tmp_path, monkeypatch):
    store, req = Store(str(tmp_path / "r.sqlite")), request()
    run = Model.run

    def breaks(self):
        for x in run(self):
            if x.t == 1800:
                raise RuntimeError("boom")
            yield x

    monkeypatch.setattr(Model, "run", breaks)
    rid = store.create(req)[0]["run_id"]
    assert execute(store, req.project_id, rid) == "failed"
    r = store.get(req.project_id, rid)
    assert r["partial"] and r["last_valid_at"] == "2027-01-01T00:15:00-03:00"
    assert "boom" not in json.dumps(r)  # internals stay in the server's log
    last = store.events(req.project_id, rid, 0, 1000)[0][-1]
    assert last["event"] == "run.failed" and last["partial"]


def test_restart_marks_the_running_and_returns_the_queued(tmp_path):
    store = Store(str(tmp_path / "r.sqlite"))
    a, b = (store.create(request())[0]["run_id"] for _ in range(2))
    store.begin(a, {"crs": None, "nodes": [], "links": []}, {}, [])
    assert Store(store.path).recover() == [("demo-sintetico", b)]
    assert store.get("demo-sintetico", a)["state"] == "failed"


def test_large_instants_are_split_and_the_last_batch_closes_them(tmp_path, monkeypatch):
    monkeypatch.setattr("ybygis_engine.store.BATCH", 7)
    store, req = Store(str(tmp_path / "r.sqlite")), request(duration_s=1800)
    rid = store.create(req)[0]["run_id"]
    execute(store, req.project_id, rid)
    ev = [e for e in store.events(req.project_id, rid, 0, 1000)[0] if e["event"] == "results.available"]
    assert max(len(e["values"]) for e in ev) == 7
    for when in {e["simulated_at"] for e in ev}:
        parts = [e for e in ev if e["simulated_at"] == when]
        assert [e["batch"]["completes_instant"] for e in parts] == [False] * (len(parts) - 1) + [True]
        assert [v for e in parts for v in e["values"]] == store.instant(req.project_id, rid, __import__("datetime").datetime.fromisoformat(when))["values"]


# ---------------------------------------------------------------- independence

def test_runs_in_a_clean_environment(tmp_path):
    """Only the standard library, pydantic and the EPANET library are there: importing any client, server, GIS or
    database package from the engine makes this fail."""
    site = tmp_path / "site"
    site.mkdir()
    for name in ("pydantic", "pydantic_core", "annotated_types", "typing_extensions", "typing_inspection"):
        src = find_spec(name)
        (shutil.copytree if src.submodule_search_locations else shutil.copy)(src.submodule_search_locations[0] if src.submodule_search_locations else src.origin, site / os.path.basename(src.submodule_search_locations[0] if src.submodule_search_locations else src.origin))
    shutil.copytree(os.path.join(BACKEND, "ybygis_engine"), site / "ybygis_engine", ignore=shutil.ignore_patterns("__pycache__"))
    from ybygis_engine.epanet import _library

    env = {**{k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}, "YBY_EPANET_LIB": _library()._name}
    # -S: no site-packages; -I: nothing from the current folder or from PYTHON* variables
    code = f"import sys; sys.path.insert(0, {str(site)!r}); from ybygis_engine.__main__ import main; sys.exit(main(sys.argv[1:]))"
    out = tmp_path / "r.csv"
    p = subprocess.run([sys.executable, "-I", "-S", "-c", code, "run", EXAMPLE, "--db", str(tmp_path / "r.sqlite"), "--csv", str(out)], capture_output=True, text=True, encoding="utf-8", env=env)
    assert p.returncode == 0, p.stdout + p.stderr
    assert json.loads(p.stdout)["state"] == "completed" and len(out.read_text(encoding="utf-8").splitlines()) == 5045


def test_matches_the_calculation_of_the_register_scenarios():
    """Equivalence with app/hydraulics.py (the register scenarios), which rounds to 2 decimals."""
    import sys
    from pathlib import Path

    from app import hydraulics
    sys.path.insert(0, str(Path(__file__).parents[1] / "tests"))
    import synthetic

    wn, _ = synthetic.build()
    inp = hydraulics.write_inp(wn)
    old = hydraulics.run(hydraulics.load_wn(inp), 900)
    m, xs = solve(request({"format": "epanet-inp", "inp": inp}, demand_model=None, minimum_pressure_mca=None, required_pressure_mca=None, pressure_exponent=None))
    for k, x in enumerate(xs):
        for i, link in enumerate(m.links):
            assert x.values["flow"][i] == pytest.approx(old["links"][link["id"]]["q"][k], abs=0.0051)
        for node, p in zip((n["id"] for n in m.nodes if n["type"] == "junction"), x.values["pressure"]):
            assert p is None or p == pytest.approx(old["nodes"][node]["p"][k], abs=0.0051)
