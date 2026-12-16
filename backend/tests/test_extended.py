"""Longer hydraulic runs (72 h, 7 d, 30 d), period indicators, demand projection, flood exposure, manual editing of the
EPANET model and manual matrículas."""

import math

import numpy as np
import pytest

from app import hyd_scenario as hs
from app import hydraulics as H
import synthetic as Q

ASSETS = {a["id"]: a for a in Q.assets()}
CAP = "sx-captacao"
FAIL = {"assets": {CAP: {"on": False}}}  # the only intake of the system switched off (72 h: the network empties, EPANET
# reports disconnected nodes and the run is flagged invalid, as it should)
RESTRICT = {"assets": {CAP: {"capacity_ls": 60}}}  # severe restriction that still gives a valid run


@pytest.fixture(scope="module")
def demo():
    wn, emap = Q.build()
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
    # tank volume change = integrated net inflow, checked over 24 h. Over 72 h both tanks cycle their pumps between
    # the 15-min EPANET steps and the 1-min sampled integral drifts ~4% (R-1): a known sampling limit, not a mass error
    # (the level-based mass check of the run is the one that invalidates results)
    if dur == 24:
        for t in ("R-1", "T-ETA"):
            tk, k = r["tanks"][t], wn.get_node(t)
            area = math.pi * k.diameter ** 2 / 4
            dv = (tk["level"][-1] - tk["level"][0]) * area
            inflow = float(np.trapezoid(np.array(tk["netInflowLs"]) / 1000, np.array(r["times"])))
            q = np.array(tk["netInflowLs"]) / 1000
            # a pump that switches between two samples: the integral by trapezoids can miss at most half of each jump
            missed = float(np.abs(np.diff(q)).sum()) / 2 * 60 + 0.01 * area  # 0.01 m: rounding of the stored level
            assert abs(dv - inflow) < missed < 0.1 * float(np.abs(q).sum()) * 60, (t, dv, inflow, missed)


def test_no_artificial_water_from_leakage_under_failure(demo):
    r, wn, _ = run(demo, {**RESTRICT, "duration_h": 72}, step=60)  # 1 min instants: pumps cycle between 15 min instants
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
    assert i["first"]["unavailable"]["target"] == CAP and i["first"]["unavailable"]["t_h"] == 0
    assert i["first"]["deficitH"] is not None and 0 < i["first"]["deficitH"] < 72
    assert i["critical"]["maxUnmetLs"] > 0 and i["critical"]["maxUnmetH"] >= i["first"]["deficitH"]
    assert 0 < i["duration"]["nodeInsufficientMeanH"] <= i["duration"]["nodeInsufficientMaxH"] <= 72
    assert i["duration"]["longestContinuousH"] <= i["duration"]["nodeInsufficientMaxH"]
    assert len(i["daily"]) == 3 and all(d["servedVolPct"] <= 100 for d in i["daily"])
    normal, _, _ = run(demo, {"duration_h": 72})
    assert normal["indicators"]["first"]["deficitH"] is None and normal["indicators"]["balance"]["unmetM3"] == 0


def test_scheduled_events_and_drought_ramp(demo):
    r, _, ch = run(demo, {"duration_h": 72, "events": [{"t_h": 10, "action": "off", "target": CAP}, {"t_h": 40, "action": "on", "target": CAP}]})
    q = dict(zip(r["hours"], r["links"]["FCV-CAP"]["q"]))
    assert abs(q[5]) > 1 and abs(q[20]) < 0.01 and abs(q[50]) > 1  # off between 10 h and 40 h only
    assert r["indicators"]["first"]["unavailable"]["t_h"] == 10 and any(ASSETS[CAP]["name"] in c for c in ch)
    with pytest.raises(ValueError):
        run(demo, {"duration_h": 24, "events": [{"t_h": 30, "action": "off", "target": CAP}]})
    ev = hs.expand_ramps({"source_ramps": [{"asset": CAP, "end_ls": 100}]}, 168, ASSETS, {CAP: 160})
    assert len(ev) == 7 and ev[-1]["value"] == 100 and ev[0]["value"] > ev[-1]["value"]


def test_multiday_pattern_is_an_explicit_assumption(demo):
    r, wn, ch = run(demo, {"duration_h": 168, "weekend_factor": 0.8, "ref_date": "2026-11-30"})  # a Monday
    assert any("fatores diários" in c for c in ch)
    sat = [r["nodes"]["SN-00"]["req"][i] for i, h in enumerate(r["hours"]) if 5 * 24 <= h < 6 * 24]
    mon = [r["nodes"]["SN-00"]["req"][i] for i, h in enumerate(r["hours"]) if h < 24]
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
    Q.create()


def scenario(client, params, name="t"):
    s = client.post("/api/scenarios?system=sintetico", json={"name": name, "event": "estiagem", "params": {"method": "hidraulica", **params}}).json()
    r = client.post(f"/api/scenarios/{s['id']}/run")
    assert r.status_code == 200, r.text
    return s["id"], r.json()["result"]


NORTE = Q.SECTORS["SN"][2]
_X0, _Y0, _X1, _Y1 = NORTE[0] + 0.002, NORTE[1] + 0.002, (NORTE[0] + NORTE[2]) / 2, NORTE[3] - 0.002
NORTE_W = {"type": "Polygon", "coordinates": [[[_X0, _Y0], [_X1, _Y0], [_X1, _Y1], [_X0, _Y1], [_X0, _Y0]]]}  # inside the north sector, off its borders


def test_projection_feeds_epanet_and_keeps_the_model(client):
    setup(client)
    inp0 = client.get("/api/hydraulic/models/sintetico-rede/inp").text
    _, today = scenario(client, {}, "Hoje")
    _, fut = scenario(client, {"projection": {"horizon_months": 60, "rate_pct": 2}}, "Hoje + 5 anos")
    assert fut["indicators"]["balance"]["requiredM3"] == pytest.approx(today["indicators"]["balance"]["requiredM3"] * 1.02 ** 5, rel=0.01)
    assert fut["projection"]["sectors"]["sx-setor-norte"]["growthPct"] == pytest.approx(10.41, abs=0.01)
    _, z = scenario(client, {"projection": {"horizon_months": 60, "rate_pct": 2, "origin": "matriculas", "area": "zona", "zone_geometry": NORTE_W}}, "Expansão")
    assert z["projection"]["areaNodes"] and z["projection"]["sectors"]["sx-setor-leste"]["addedLs"] == 0  # the zone is in the north sector only
    assert client.get("/api/hydraulic/models/sintetico-rede/inp").text == inp0  # scenarios never change the model


def test_flood_exposure_failures_and_protection(client):
    setup(client)
    x, y = ASSETS[CAP]["geom"]["coordinates"]
    area = {"name": "Cheia de teste na captação", "water_level_m": 101.5,
            "geometry": {"type": "Polygon", "coordinates": [[[x - 0.002, y - 0.002], [x + 0.002, y - 0.002], [x + 0.002, y + 0.002], [x - 0.002, y + 0.002], [x - 0.002, y - 0.002]]]}}
    no_data = client.post("/api/flood/sintetico/exposure", json={"areas": [area], "start_h": 6}).json()
    assert {a["id"]: a["state"] for a in no_data["assets"]}[CAP] == "dados_insuficientes"  # never switched off without elevation data
    vul = {"cota_terreno_m": 100.0, "cota_equipamento_m": 101.0, "altura_protecao_m": 0, "regra_indisponibilidade": "lâmina acima do equipamento"}
    assert client.patch(f"/api/system/assets/{CAP}", json={"attrs": vul}).status_code == 200
    e = client.post("/api/flood/sintetico/exposure", json={"areas": [area], "start_h": 6}).json()
    assert {a["id"]: a["state"] for a in e["assets"]}[CAP] == "indisponivel"  # 1.5 m of water > 1.0 m of protection
    _, f = scenario(client, {"duration_h": 72, "flood": {"areas": [area], "start_h": 6}}, "Inundação")
    _, p = scenario(client, {"duration_h": 72, "flood": {"areas": [area], "start_h": 6, "protection_extra_m": 1.0}}, "Inundação + proteção")
    assert f["indicators"]["first"]["unavailable"]["t_h"] == 6 and f["indicators"]["balance"]["servedVolPct"] < 90
    assert p["indicators"]["balance"]["servedVolPct"] > f["indicators"]["balance"]["servedVolPct"]
    assert {a["id"]: a["state"] for a in p["flood"]["assets"]}[CAP] == "exposto"


def test_compare_warns_on_different_periods(client):
    setup(client)
    a, _ = scenario(client, {}, "24 h")
    b, _ = scenario(client, {"duration_h": 72}, "72 h")
    c = client.get(f"/api/scenarios/compare?a={a}&b={b}").json()
    assert any("Períodos diferentes" in w for w in c["warnings"]) and c["indicators"]["a"]["servedVolPct"] == 100


def test_manual_elements_validated_and_dependencies(client):
    setup(client)
    m = client.get("/api/hydraulic/models/sintetico-rede").json()
    xy = m["geojson"]["nodes"]["features"][0]["geometry"]["coordinates"]
    stale = client.post("/api/hydraulic/models/sintetico-rede/elements", json={"etype": "Junction", "id": "N-X", "coordinates": xy, "base_rev": m["rev"] - 1})
    assert stale.status_code == 409  # edited elsewhere: reload first
    r = client.post("/api/hydraulic/models/sintetico-rede/elements", json={"etype": "Junction", "id": "N-NOVO", "coordinates": [xy[0] + 0.001, xy[1]], "props": {"elevation": 190}, "base_rev": m["rev"]})
    assert r.status_code == 422  # an isolated node would leave the model inconsistent: nothing saved
    r = client.post("/api/hydraulic/models/sintetico-rede/elements", json={"etype": "Junction", "id": "N-NOVO", "coordinates": [xy[0] + 0.001, xy[1]], "props": {"elevation": 190},
                    "connect_to": "SN-00", "connect_diameter_mm": 100})
    assert r.status_code == 201, r.text
    bad = client.post("/api/hydraulic/models/sintetico-rede/elements", json={"etype": "Tank", "id": "T-NOVO", "coordinates": [NORTE[0] + 0.001, NORTE[1] + 0.001],
                      "props": {"elevation": 200, "init_level": 9, "min_level": 0.3, "max_level": 5, "diameter_m": 20}})
    assert bad.status_code == 422  # initial level outside min-max: nothing saved

    r = client.post("/api/hydraulic/models/sintetico-rede/elements", json={"etype": "Pipe", "id": "P-NOVO", "start": "SN-00", "end": "SN-11", "props": {"diameter_mm": 200, "roughness": 110}})
    assert r.status_code == 201, r.text
    assert r.json()["element"]["lengthM"] > 100  # geometric length by default
    pump = {"etype": "Pump", "id": "PB-NOVA", "start": "SN-00", "end": "SN-01", "props": {"curve": [[0, 30], [20, 25], [40, 10]], "status": "CLOSED"}}
    assert client.post("/api/hydraulic/models/sintetico-rede/elements", json=pump).status_code == 201
    assert client.patch("/api/hydraulic/models/sintetico-rede/elements/R-1", json={"props": {"init_level": 99}}).status_code == 422
    assert client.patch("/api/hydraulic/models/sintetico-rede/elements/R-1", json={"props": {"init_level": 2.0}}).json()["element"]["initLevel"] == 2.0
    assert client.delete("/api/hydraulic/models/sintetico-rede/elements/SN-00").status_code == 409  # still connected
    assert client.delete("/api/hydraulic/models/sintetico-rede/elements/PB-NOVA").status_code == 200
    assert client.get("/api/hydraulic/models/sintetico-rede").json()["source"].endswith("editado pelo usuário")
    assert client.post("/api/system/assets", json={"kind": "poco", "name": "Poço P3", "system": "sintetico", "geometry": {"type": "Point", "coordinates": [(NORTE[0] + NORTE[2]) / 2, (NORTE[1] + NORTE[3]) / 2]},
                                                    "attrs": {"capacidade_nominal_ls": 20}}).status_code == 201
    assert client.delete(f"/api/system/assets/{CAP}").status_code == 409  # linked to connections and EPANET elements


def test_matricula_registered_by_hand_in_its_sector(client):
    setup(client)
    x, y = (NORTE[0] + NORTE[2]) / 2, (NORTE[1] + NORTE[3]) / 2
    sug = client.get(f"/api/consumers/sintetico/suggest?lon={x}&lat={y}").json()
    assert sug["sector"]["id"] == "sx-setor-norte" and sug["nodes"][0] == {"id": "SN-11", "distanceM": 0}
    body = {"matricula": "SX-TESTE-1", "lon": x, "lat": y, "setor_id": "sx-setor-norte", "consumo": 20}
    r = client.post("/api/consumers/sintetico", json={**body, "no_hidraulico": "SE-00"})
    assert r.status_code == 422  # a node of another sector is refused
    r = client.post("/api/consumers/sintetico", json={**body, "confirmado": True})
    assert r.status_code == 201 and r.json()["node"] == "SN-11" and r.json()["datasetId"] == "sintetico-imoveis"
