"""Longer hydraulic runs (72 h, 7 d, 30 d), period indicators, demand projection, flood exposure, manual editing of the
EPANET model and the street-based synthetic matrículas."""

import math

import numpy as np
import pytest

from app import hyd_scenario as hs
from app import hydraulics as H
from app import study_city as sc
from app.hydraulic_demo import SECTORS, build
from app.system import italuis_assets

ASSETS = {a["id"]: a for a in italuis_assets()}
FAIL = {"assets": {"demo-captacao-0": {"capacity_ls": 220}, "ita-poco-vinhais": {"on": False}}}


@pytest.fixture(scope="module")
def demo():
    wn, emap = build()
    return H.write_inp(wn), emap


def run(demo, p, step=900):
    inp, emap = demo
    wn = H.load_wn(inp)
    changes = H.apply_scenario(wn, emap, p, ASSETS)
    pats = {d.pattern_name for _, j in wn.junctions() for d in j.demand_timeseries_list if d.category != H.LEAK_CATEGORY}
    dur = hs.apply_period(wn, p, changes, pats)
    by = {}
    for el, m in emap.items():
        if m.get("asset"):
            by.setdefault(m["asset"], []).append(el)
    unav = hs.initial_unavailable(p, ASSETS, by) + hs.apply_events(wn, by, ASSETS, list(p.get("events") or []), dur, changes)
    r = H.run(wn, step)
    r.update(H.aggregate(r, wn, emap, ASSETS))
    secs = {sid: a["nodes"] for sid, a in r["assets"].items() if a["kind"] == "setor"}
    r["indicators"] = hs.indicators(r, wn, secs, {k: v["name"] for k, v in ASSETS.items()}, emap, unav)
    return r, wn, changes


@pytest.mark.parametrize("dur", [24, 72, 168, 720])
def test_durations_run_with_mass_and_tank_continuity(demo, dur):
    r, wn, _ = run(demo, {"duration_h": dur}, step=60 if dur <= 72 else 900)  # 1 min instants for the tank integral
    assert r["run"]["valid"] and r["hours"][-1] == dur and r["run"]["durationH"] == dur
    assert r["run"]["continuityMaxLs"] < 0.05
    i = r["indicators"]
    assert i["balance"]["servedVolPct"] == pytest.approx(r["totals"]["servedPct"], abs=0.06)  # same volumetric definition
    assert i["balance"]["requiredM3"] > 0 and abs(i["balance"]["requiredM3"] - i["balance"]["deliveredM3"] - i["balance"]["unmetM3"]) < 2e-5 * i["balance"]["requiredM3"] + 1  # rounding of 3 decimals in L/s per node
    # tank volume change = integrated net inflow. Over 72 h the clear well (T-ETA) cycles its pump dozens of times between
    # EPANET steps and the sampled integral drifts ~7%: checked on the distribution reservoir only (limitation reported)
    if dur <= 72:
        for t in ("T-COHAMA", "T-ETA") if dur == 24 else ("T-COHAMA",):
            tk, k = r["tanks"][t], wn.get_node(t)
            area = math.pi * k.diameter ** 2 / 4
            dv = (tk["level"][-1] - tk["level"][0]) * area
            inflow = float(np.trapezoid(np.array(tk["netInflowLs"]) / 1000, np.array(r["times"])))
            assert abs(dv - inflow) < 0.02 * max(abs(inflow), area * 0.5)


def test_no_artificial_water_from_leakage_under_failure(demo):
    r, wn, _ = run(demo, {**FAIL, "duration_h": 72}, step=60)  # 1 min instants: pumps cycle between 15 min instants
    assert r["run"]["valid"]
    for n in wn.junction_name_list:
        x = r["nodes"][n]
        for p, req, dem, lk in zip(x["p"], x["req"], x["dem"], x["leak"]):
            assert dem <= req * 1.02 + 1e-3 and lk >= 0  # solver tolerance and instants on a pattern boundary (requirement already switched)
            if p < -0.01:  # no pressure (pressures kept with 2 decimals): neither delivery nor leakage (PDD), never inflow
                assert dem < 1e-2 and lk < 1e-2
    supplied = sum(v["withdrawnM3"] for v in r["indicators"]["balance"]["sources"].values())
    used = r["indicators"]["balance"]["deliveredM3"] + r["indicators"]["balance"]["leakM3"]
    tank_loss = sum(v["volumeStartM3"] - v["volumeEndM3"] for v in r["indicators"]["balance"]["tanks"].values())
    assert used == pytest.approx(supplied + tank_loss, rel=0.03)  # what reached consumers + leaks came from sources or storage


def test_first_failure_duration_and_worst_moment(demo):
    r, _, _ = run(demo, {**FAIL, "duration_h": 72})
    i = r["indicators"]
    assert i["first"]["unavailable"]["target"] == "ita-poco-vinhais" and i["first"]["unavailable"]["t_h"] == 0
    assert i["first"]["deficitH"] is not None and 0 < i["first"]["deficitH"] < 72
    assert i["critical"]["maxUnmetLs"] > 0 and i["critical"]["maxUnmetH"] >= i["first"]["deficitH"]
    assert 0 < i["duration"]["nodeInsufficientMeanH"] <= i["duration"]["nodeInsufficientMaxH"] <= 72
    assert i["duration"]["longestContinuousH"] <= i["duration"]["nodeInsufficientMaxH"]
    assert len(i["daily"]) == 3 and all(d["servedVolPct"] <= 100 for d in i["daily"])
    normal, _, _ = run(demo, {"duration_h": 72})
    assert normal["indicators"]["first"]["deficitH"] is None and normal["indicators"]["balance"]["unmetM3"] == 0


def test_scheduled_events_and_drought_ramp(demo):
    r, _, ch = run(demo, {"duration_h": 72, "events": [{"t_h": 10, "action": "off", "target": "ita-poco-cohama"}, {"t_h": 40, "action": "on", "target": "ita-poco-cohama"}]})
    q = dict(zip(r["hours"], r["links"]["FCV-P1"]["q"]))
    assert abs(q[5]) > 1 and abs(q[20]) < 0.01 and abs(q[50]) > 1  # off between 10 h and 40 h only
    assert r["indicators"]["first"]["unavailable"]["t_h"] == 10 and any("Poço P1" in c for c in ch)
    with pytest.raises(ValueError):
        run(demo, {"duration_h": 24, "events": [{"t_h": 30, "action": "off", "target": "ita-poco-cohama"}]})
    ev = hs.expand_ramps({"source_ramps": [{"asset": "demo-captacao-0", "end_ls": 200}]}, 168, ASSETS, {"demo-captacao-0": 420})
    assert len(ev) == 7 and ev[-1]["value"] == 200 and ev[0]["value"] > ev[-1]["value"]


def test_multiday_pattern_is_an_explicit_assumption(demo):
    r, wn, ch = run(demo, {"duration_h": 168, "weekend_factor": 0.8, "ref_date": "2026-11-30"})  # a Monday
    assert any("fatores diários" in c for c in ch)
    sat = [r["nodes"]["C-00"]["req"][i] for i, h in enumerate(r["hours"]) if 5 * 24 <= h < 6 * 24]
    mon = [r["nodes"]["C-00"]["req"][i] for i, h in enumerate(r["hours"]) if h < 24]
    assert sum(sat) == pytest.approx(0.8 * sum(mon), rel=0.01)
    _, _, ch2 = run(demo, {"duration_h": 72})
    assert any("repetição assumida" in c for c in ch2)


def test_projection_compound_growth_horizons_and_no_double_counting():
    base = {"s1": {"name": "S1", "demandLs": 100.0, "consumers": 1000}}
    f = lambda **p: hs.projection_factors(p, base)["s1"]  # noqa: E731
    assert f(horizon_months=12, rate_pct=2)["projectedLs"] == pytest.approx(102.0)
    assert f(horizon_months=60, rate_pct=2)["projectedLs"] == pytest.approx(100 * 1.02 ** 5, abs=1e-3)  # values kept with 3 decimals
    assert f(horizon_months=1, rate_pct=2)["projectedLs"] == pytest.approx(100 * 1.02 ** (1 / 12), abs=1e-3)
    assert f(horizon_months=6, rate_pct=2)["projectedLs"] == pytest.approx(100 * 1.02 ** 0.5, abs=1e-3)
    for y in (1, 2, 3, 4, 5):
        assert f(horizon_months=12 * y, rate_pct=2)["growthPct"] == pytest.approx((1.02 ** y - 1) * 100, abs=0.01)
    m = f(horizon_months=60, rate_pct=2, origin="matriculas")
    assert m["projectedLs"] == pytest.approx(100 * 1.02 ** 5, abs=1e-3) and m["consumersProjected"] == round(1000 * 1.02 ** 5)  # 2% once, not twice
    d = f(horizon_months=60, rate_pct=2, origin="desmembramento", split_ratio=0.5)
    assert d["addedLs"] == pytest.approx(100 * (1.02 ** 5 - 1) * 0.5, abs=1e-3)
    c = f(horizon_months=60, origin="combinado", rate_units_pct=1, rate_per_unit_pct=1)
    assert c["projectedLs"] == pytest.approx(100 * 1.01 ** 5 * 1.01 ** 5, abs=1e-3)
    two = hs.projection_factors({"horizon_months": 12, "rate_pct": 2, "sector_rates": {"s2": 5}}, {**base, "s2": {"name": "S2", "demandLs": 50.0}})
    assert two["s2"]["projectedLs"] == pytest.approx(52.5) and two["s1"]["projectedLs"] == pytest.approx(102)
    with pytest.raises(ValueError):
        hs.projection_factors({"horizon_months": 7}, base)


def test_statistical_projection_out_of_sample_and_insufficient_data():
    assert not hs.statistical_projection([("202601", 1.0)] * 10, 12)["available"]
    rng = np.random.default_rng(1)
    ser = [(f"{2020 + k // 12}{k % 12 + 1:02d}", 1000 + 5 * k + 80 * math.sin(2 * math.pi * k / 12) + rng.normal(0, 5)) for k in range(48)]
    r = hs.statistical_projection(ser, 12)
    assert r["available"] and r["backtestMapePct"] < 3 and len(r["forecast"]) == 12 and all(lo < v < hi for v, (lo, hi) in zip(r["forecast"], r["interval95"]))


def setup(client):
    assert client.post("/api/system/italuis").status_code == 200


def scenario(client, params, name="t"):
    s = client.post("/api/scenarios?system=italuis", json={"name": name, "event": "estiagem", "params": {"method": "hidraulica", **params}}).json()
    r = client.post(f"/api/scenarios/{s['id']}/run")
    assert r.status_code == 200, r.text
    return s["id"], r.json()["result"]


def test_projection_feeds_epanet_and_keeps_the_model(client):
    setup(client)
    inp0 = client.get("/api/hydraulic/models/italuis-demo/inp").text
    _, today = scenario(client, {}, "Hoje")
    _, fut = scenario(client, {"projection": {"horizon_months": 60, "rate_pct": 2}}, "Hoje + 5 anos")
    assert fut["indicators"]["balance"]["requiredM3"] == pytest.approx(today["indicators"]["balance"]["requiredM3"] * 1.02 ** 5, rel=0.01)
    assert fut["projection"]["sectors"]["demo-setor-4"]["growthPct"] == pytest.approx(10.41, abs=0.01)
    _, exp = scenario(client, {"projection": {"horizon_months": 60, "rate_pct": 2, "origin": "matriculas", "area": "expansao"}}, "Expansão")
    assert exp["projection"]["areaNodes"] and exp["projection"]["sectors"]["ita-setor-vinhais"]["addedLs"] == 0  # the area is in Cohama only
    assert client.get("/api/hydraulic/models/italuis-demo/inp").text == inp0  # scenarios never change the model


def test_flood_exposure_failures_and_protection(client):
    from app.flood import DEMO_AREAS
    setup(client)
    e = client.post("/api/flood/italuis/exposure", json={"areas": DEMO_AREAS, "start_h": 6}).json()
    st = {a["id"]: a["state"] for a in e["assets"]}
    assert st == {"demo-captacao-0": "indisponivel", "ita-poco-vinhais": "indisponivel"} and e["lines"]
    no_level = client.post("/api/flood/italuis/exposure", json={"areas": [{**DEMO_AREAS[1], "water_level_m": None}]}).json()
    assert no_level["assets"][0]["state"] == "dados_insuficientes"  # never switched off without elevation data
    _, f = scenario(client, {"duration_h": 72, "flood": {"areas": DEMO_AREAS, "start_h": 6}}, "Inundação")
    _, p = scenario(client, {"duration_h": 72, "flood": {"areas": DEMO_AREAS, "start_h": 6, "protection_extra_m": 1.0}}, "Inundação + proteção")
    assert f["indicators"]["first"]["unavailable"]["t_h"] == 6 and f["indicators"]["balance"]["servedVolPct"] < 90
    assert p["indicators"]["balance"]["servedVolPct"] > f["indicators"]["balance"]["servedVolPct"]
    assert all(a["state"] == "exposto" for a in p["flood"]["assets"])


def test_compare_warns_on_different_periods(client):
    setup(client)
    a, _ = scenario(client, {}, "24 h")
    b, _ = scenario(client, {"duration_h": 72}, "72 h")
    c = client.get(f"/api/scenarios/compare?a={a}&b={b}").json()
    assert any("Períodos diferentes" in w for w in c["warnings"]) and c["indicators"]["a"]["servedVolPct"] == 100


def test_manual_elements_validated_and_dependencies(client):
    setup(client)
    m = client.get("/api/hydraulic/models/italuis-demo").json()
    xy = m["geojson"]["nodes"]["features"][0]["geometry"]["coordinates"]
    stale = client.post("/api/hydraulic/models/italuis-demo/elements", json={"etype": "Junction", "id": "N-X", "coordinates": xy, "base_rev": m["rev"] - 1})
    assert stale.status_code == 409  # edited elsewhere: reload first
    r = client.post("/api/hydraulic/models/italuis-demo/elements", json={"etype": "Junction", "id": "N-NOVO", "coordinates": [xy[0] + 0.001, xy[1]], "props": {"elevation": 20}, "base_rev": m["rev"]})
    assert r.status_code == 422  # an isolated node would leave the model inconsistent: nothing saved
    r = client.post("/api/hydraulic/models/italuis-demo/elements", json={"etype": "Junction", "id": "N-NOVO", "coordinates": [xy[0] + 0.001, xy[1]], "props": {"elevation": 20},
                    "connect_to": "C-00", "connect_diameter_mm": 100})
    assert r.status_code == 201, r.text
    bad = client.post("/api/hydraulic/models/italuis-demo/elements", json={"etype": "Tank", "id": "T-NOVO", "coordinates": [-44.255, -2.505],
                      "props": {"elevation": 50, "init_level": 9, "min_level": 0.3, "max_level": 5, "diameter_m": 20}})
    assert bad.status_code == 422  # initial level outside min-max: nothing saved

    r = client.post("/api/hydraulic/models/italuis-demo/elements", json={"etype": "Pipe", "id": "P-NOVO", "start": "C-00", "end": "C-11", "props": {"diameter_mm": 200, "roughness": 110}})
    assert r.status_code == 201, r.text
    assert r.json()["element"]["lengthM"] > 100  # geometric length by default
    pump = {"etype": "Pump", "id": "PB-NOVA", "start": "C-00", "end": "C-01", "props": {"curve": [[0, 30], [20, 25], [40, 10]], "status": "CLOSED"}}
    assert client.post("/api/hydraulic/models/italuis-demo/elements", json=pump).status_code == 201
    assert client.patch("/api/hydraulic/models/italuis-demo/elements/T-COHAMA", json={"props": {"init_level": 99}}).status_code == 422
    assert client.patch("/api/hydraulic/models/italuis-demo/elements/T-COHAMA", json={"props": {"init_level": 4.0}}).json()["element"]["initLevel"] == 4.0
    assert client.delete("/api/hydraulic/models/italuis-demo/elements/C-00").status_code == 409  # still connected
    assert client.delete("/api/hydraulic/models/italuis-demo/elements/PB-NOVA").status_code == 200
    assert client.get("/api/hydraulic/models/italuis-demo").json()["source"].endswith("editado pelo usuário")
    assert client.post("/api/system/assets", json={"kind": "poco", "name": "Poço P3", "geometry": {"type": "Point", "coordinates": [-44.25, -2.50]},
                                                    "attrs": {"capacidade_nominal_ls": 20}}).status_code == 201
    assert client.delete("/api/system/assets/ita-poco-cohama").status_code == 409  # linked to connections and EPANET elements


def test_street_based_matriculas(client):
    setup(client)
    from app.db import engine
    from sqlalchemy import text
    with engine.connect() as c:
        rows = c.execute(text("""SELECT matricula, ST_X(geom), ST_Y(geom), extra FROM properties WHERE dataset_id = 'italuis-ruas'""")).all()
    assert 20000 <= len(rows) <= 30000 and len({r[0] for r in rows}) == len(rows)
    city = sc.city()
    boxes = {a: sc.box_m((x0, y0, x1, y1)) for a, x0, y0, x1, y1, *_ in SECTORS.values()}
    nodes = {}
    for mat, x, y, ex in rows[::40]:
        p = sc.to_m(x, y)
        d = min(sc.seg_dist(p, a, b) for a, b in city["segs"].near(*p, r=2))
        assert 6 <= d <= 16, (mat, d)  # beside a street, never on its axis
        assert sc.inside(p, boxes[ex["setor_id"]]) and ex["sistema"] == "italuis"  # in its own sector
        nodes.setdefault(ex["setor_id"], set()).add(ex["no_hidraulico"])
    code = {v[0]: k for k, v in SECTORS.items()}
    assert len(nodes) == 6 and all(all(n.split("-")[0] == code[s] for n in ns) for s, ns in nodes.items())  # node of the same sector
    dem = sum(float(r[3]["demanda_ls"]) for r in rows)
    assert dem == pytest.approx(150 + 135, rel=0.001)  # more properties share the same consumption, never multiply it
    a = client.post("/api/system/italuis").json()
    assert sum(v["total"] for v in a["consumers"].values()) == len(rows)  # one sector per property  # older random synthetic base not counted
    sug = client.get("/api/consumers/italuis/suggest?lon=-44.255&lat=-2.5").json()
    assert sug["sector"]["id"] == "demo-setor-4" and sug["nodes"][0]["id"].startswith("C-")
    body = {"matricula": "IT-TESTE-1", "lon": -44.255, "lat": -2.5, "setor_id": "demo-setor-4", "consumo": 20}
    r = client.post("/api/consumers/italuis", json={**body, "no_hidraulico": "V-00"})
    assert r.status_code == 422  # a node of another sector is refused
    r = client.post("/api/consumers/italuis", json={**body, "confirmado": True})
    assert r.status_code == 201 and r.json()["node"].startswith("C-")
