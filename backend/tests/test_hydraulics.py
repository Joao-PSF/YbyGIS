"""EPANET 2.2 integration: engine check on the reference network, the demonstrative Italuís model, PDD, mass balance,
scenarios saved as layers (operational and hydraulic) and the consumer association."""

import math
import os
import tempfile

import morecantile
import numpy as np
import pytest
import wntr

from app import hydraulics as H
from app.hydraulic_demo import PMIN, PREQ, PEXP, build
from app.system import italuis_assets

ASSETS = {a["id"]: a for a in italuis_assets()}
B = {"assets": {"demo-captacao-0": {"capacity_ls": 220}, "ita-poco-vinhais": {"on": False}}}
C = {"assets": {"demo-captacao-0": {"capacity_ls": 220}, "ita-poco-vinhais": {"on": False}, "ita-poco-cohama": {"intensive": True}},
     "real_loss_reduction_pct": 30, "links": {"VR-INTERLIG": {"on": True}}}


@pytest.fixture(scope="module")
def demo():
    wn, emap = build()
    return H.write_inp(wn), emap


def simulate(demo, params=None, step=900):
    inp, emap = demo
    wn = H.load_wn(inp)
    H.apply_scenario(wn, emap, params or {}, ASSETS)
    r = H.run(wn, step)
    r.update(H.aggregate(r, wn, emap, ASSETS))
    return r, wn


def test_engine_matches_independent_epanet_and_wntr_solver():
    c = H.engine_check(force=True)
    assert c["instants"] == 25 and c["epanetVersion"] == "2.2"
    assert c["toolkit"]["maxHeadDiffM"] < 1e-3 and c["toolkit"]["maxFlowDiffLs"] < 1e-2
    assert c["wntrSimulator"]["maxHeadDiffM"] < 0.05 and c["ok"]


def test_demo_model_is_valid_and_sized_for_the_prototype(demo):
    wn = H.load_wn(demo[0])
    v = H.validate(wn)
    assert v["ok"], v["errors"]
    s = H.summary(wn)
    assert 20 <= s["nodes"] <= 90 and 25 <= s["links"] <= 130 and s["pumps"] == 4 and s["tanks"] == 2  # version 4: 6 sectors
    assert s["demandModel"] in ("PDD", "PDA") and s["requiredPressure"] == PREQ and s["inpUnits"] == "LPS"
    assert H.geographic(wn)


def test_inp_roundtrip_gives_the_same_results(demo):
    a, _ = simulate(demo)
    again = (H.write_inp(H.load_wn(demo[0])), demo[1])
    b, _ = simulate(again)
    assert max(abs(x - y) for n in a["nodes"] if "p" in a["nodes"][n] for x, y in zip(a["nodes"][n]["p"], b["nodes"][n]["p"])) < 1e-3


def test_normal_operation_24h_mass_balance_and_tanks(demo):
    r, wn = simulate(demo, step=60)
    assert r["run"]["valid"] and not r["run"]["seriousWarnings"]
    assert r["hours"][-1] == 24 and r["run"]["durationH"] == 24
    assert r["run"]["continuityMaxLs"] < 0.05  # Σ outflows of all nodes (tanks, reservoirs) = 0 at every instant
    assert r["totals"]["servedPct"] == 100 and r["totals"]["minPressure"] >= PREQ
    for t in ("T-COHAMA", "T-ETA"):  # level change = integrated net inflow (1 min instants; pumps switch in between)
        tk, k = r["tanks"][t], wn.get_node(t)
        area = math.pi * k.diameter ** 2 / 4
        dv = (tk["level"][-1] - tk["level"][0]) * area
        inflow = float(np.trapezoid(np.array(tk["netInflowLs"]) / 1000, np.array(r["times"])))
        assert abs(dv - inflow) < 0.02 * max(abs(inflow), area * 0.5), (t, dv, inflow)
    assert max(r["tanks"]["T-COHAMA"]["level"]) <= wn.get_node("T-COHAMA").max_level + 1e-6  # no overflow


def test_leakage_is_part_of_epanet_demand():
    """Consumer delivery = junction outflow − emitter flow: EPANET 2.2 reports the emitter inside the node demand."""
    wn = wntr.network.WaterNetworkModel()
    wn.add_reservoir("R", base_head=50)
    wn.add_junction("J", elevation=10, base_demand=0)
    wn.add_pipe("P", "R", "J", length=100, diameter=0.3, roughness=120)
    wn.get_node("J").emitter_coefficient = 0.001
    with tempfile.TemporaryDirectory() as d:
        r = wntr.sim.EpanetSimulator(wn).run_sim(file_prefix=os.path.join(d, "x"))
    p, q = float(r.node["pressure"]["J"].iloc[0]), float(r.node["demand"]["J"].iloc[0])
    assert q == pytest.approx(0.001 * p ** 0.5, rel=1e-3)


def test_pdd_delivers_less_only_below_required_pressure(demo):
    r, _ = simulate(demo, B)
    seen_low = False
    for n, x in r["nodes"].items():
        if "req" not in x:
            continue
        for p, req, dem in zip(x["p"], x["req"], x["dem"]):
            if req < 1e-3:
                continue
            if p >= PREQ + 0.05:
                assert dem == pytest.approx(req, rel=0.02, abs=0.01)
            elif p <= PMIN:
                assert dem < 0.02 * req + 0.01
            elif p >= 0.5:  # below 0.5 mca the stored pressure (2 decimals) is too coarse for the square root
                seen_low = True
                assert dem == pytest.approx(req * ((p - PMIN) / (PREQ - PMIN)) ** PEXP, rel=0.05, abs=0.02)
    assert seen_low and r["totals"]["servedPct"] < 100


def test_drought_and_failure_vs_mitigation(demo):
    a, _ = simulate(demo)
    b, _ = simulate(demo, B)
    c, _ = simulate(demo, C)
    assert max(b["links"]["PB-P2"]["q"]) == 0 and b["assets"]["ita-poco-vinhais"]["on"] is False  # pump switched off
    assert max(b["links"]["FCV-CAP"]["q"]) <= 220 + 0.5  # operational availability of the intake respected
    assert b["assets"]["demo-reservatorio-3"]["levelMin"] < a["assets"]["demo-reservatorio-3"]["levelMin"]
    assert b["totals"]["servedPct"] < c["totals"]["servedPct"] <= a["totals"]["servedPct"]
    low_h = lambda r: sum(x.get("lowPressureHours", 0) for x in r["assets"].values())  # noqa: E731
    assert low_h(b) > low_h(c) and a["totals"]["lowPressureNodes"] == 0
    assert b["totals"]["insufficientHours"] > c["totals"]["insufficientHours"] > a["totals"]["insufficientHours"] == 0
    assert c["totals"]["leakLs"] < b["totals"]["leakLs"]  # loss reduction acts through the emitters
    assert any(x["code"] == "pressao_operacional" for x in c["assets"]["ita-poco-cohama"]["alerts"])


def test_closing_a_pipe_and_raising_demand(demo):
    a, _ = simulate(demo)
    shut, _ = simulate(demo, {"links": {"MAIN-VINHAIS": {"on": False}}})
    assert max(abs(q) for q in shut["links"]["MAIN-VINHAIS"]["q"]) < 1e-3
    assert shut["assets"]["ita-setor-vinhais"]["minPressure"] < a["assets"]["ita-setor-vinhais"]["minPressure"]
    up, _ = simulate(demo, {"demand_change_pct": 30})
    assert up["totals"]["requiredLs"] == pytest.approx(a["totals"]["requiredLs"] * 1.3, rel=1e-3)


def test_invalid_model_is_not_run():
    wn, _ = build()
    wn.add_junction("SOLTO", elevation=10, base_demand=0.001, coordinates=(-44.25, -2.5))
    v = H.validate(wn)
    assert not v["ok"] and any("SOLTO" in e for e in v["errors"])
    wn2, _ = build()
    wn2.options.hydraulic.required_pressure = 0
    assert not H.validate(wn2)["ok"]


# ---------------------------------------------------------------- API: models, scenarios as layers, consumers

TMS = morecantile.tms.get("WebMercatorQuad")


def setup_study(client):
    assert client.post("/api/system/italuis").status_code == 200
    # consumers inside both sectors (Cohama north of -2.510, Vinhais south)
    recs = [{"matricula": f"c{i}", "lat": -2.50 + i * 0.001, "lon": -44.26 + i * 0.002, "cat": "RESIDENCIAL"} for i in range(5)]
    recs += [{"matricula": f"v{i}", "lat": -2.519 + i * 0.001, "lon": -44.26 + i * 0.002, "cat": "RESIDENCIAL"} for i in range(5)]
    assert client.post("/api/datasets", json={"id": "dsh", "name": "Base teste", "source": "arquivo", "records": recs}).status_code == 201


def test_model_api_export_import_and_map(client):
    setup_study(client)
    ms = client.get("/api/hydraulic/models?system=italuis").json()["models"]
    assert [m["id"] for m in ms] == ["italuis-demo"] and ms[0]["validation"]["ok"]
    m = client.get("/api/hydraulic/models/italuis-demo").json()
    assert m["map"]["PB-P2"]["asset"] == "ita-poco-vinhais" and m["geojson"]["links"]["features"]
    inp = client.get("/api/hydraulic/models/italuis-demo/inp").text
    assert "[PUMPS]" in inp and "PB-P1" in inp
    r = client.post("/api/hydraulic/models", data={"name": "Cópia", "system": "italuis"}, files={"file": ("copia.inp", inp.encode())})
    assert r.status_code == 201 and r.json()["validation"]["ok"]
    bad = client.put(f"/api/hydraulic/models/{r.json()['id']}/map", json={"base_rev": 1, "map": {"PB-P1": {"asset": "nao-existe"}}})
    assert bad.status_code == 422
    assert client.post("/api/hydraulic/models", data={"name": "x"}, files={"file": ("x.inp", b"[JUNCTIONS]\nJ1 abc\n")}).status_code == 422
    csv = client.get("/api/hydraulic/templates/tubulacoes.csv?mid=italuis-demo").text
    assert "diametro_mm" in csv and "ADU-BRUTA" in csv


def test_hydraulic_scenario_layer_lifecycle(client):
    setup_study(client)
    body = {"name": "Falha do Poço P2 — B", "event": "estiagem_falha", "params": {"method": "hidraulica", **B}}
    s = client.post("/api/scenarios?system=italuis", json=body).json()
    assert s["status"] == "aguardando" and s["method"] == "hidraulica"
    r = client.post(f"/api/scenarios/{s['id']}/run").json()
    assert r["status"] == "calculado" and r["result"]["method"] == "hidraulica"
    res = r["result"]
    assert len(res["hours"]) == 25 and res["run"]["valid"] and res["model"]["id"] == "italuis-demo"
    assert res["totals"]["servedPct"] < 100 and res["explanation"]["affectedSectors"]
    assert "PB-P2" in res["links"] and "T-COHAMA" in res["tanks"]
    # re-running updates the same layer
    r2 = client.post(f"/api/scenarios/{s['id']}/run").json()
    assert r2["id"] == s["id"] and len(client.get("/api/scenarios?system=italuis").json()["scenarios"]) == 1
    # an element that is not in the model is refused
    assert client.patch(f"/api/scenarios/{s['id']}", json={"base_rev": r2["rev"], "params": {"method": "hidraulica", "links": {"NAO": {"on": False}}}}).status_code == 422
    # consumers: each takes the nearest demand node of its own sector
    c = client.get(f"/api/scenarios/{s['id']}/consumer?lon=-44.26&lat=-2.519").json()
    assert c["sector"]["id"] == "ita-setor-vinhais" and c["node"]["id"].startswith("V-") and len(c["node"]["pressure"]) == 25
    t = TMS.tile(-44.255, -2.51, 13)
    tile = client.get(f"/api/scenarios/{s['id']}/consumers/tiles/{t.z}/{t.x}/{t.y}.pbf")
    assert tile.status_code == 200 and len(tile.content) > 0
    assert client.get(f"/api/scenarios/{s['id']}/consumers/tiles/{t.z}/{t.x}/{t.y}.pbf?t=19").status_code == 200
    # a model edit makes the stored result stale
    m = client.get("/api/hydraulic/models/italuis-demo").json()
    assert client.put("/api/hydraulic/models/italuis-demo/map", json={"base_rev": m["rev"], "map": m["map"]}).status_code == 200
    assert client.get(f"/api/scenarios/{s['id']}").json()["status"] == "desatualizado"


def test_scenarios_create_rename_persist_compare(client):
    setup_study(client)
    mk = lambda name, p, ev="normal": client.post("/api/scenarios?system=italuis", json={"name": name, "event": ev, "params": p}).json()  # noqa: E731
    a = mk("Operação normal — A", {"method": "hidraulica"})
    b = mk("Falha — B", {"method": "hidraulica", **B}, "estiagem_falha")
    c = mk("Mitigação — C", {"method": "hidraulica", **C}, "mitigacao")
    for x in (a, b, c):
        assert client.post(f"/api/scenarios/{x['id']}/run").status_code == 200
    ren = client.patch(f"/api/scenarios/{a['id']}", json={"base_rev": client.get(f"/api/scenarios/{a['id']}").json()["rev"], "name": "Normal"}).json()
    assert ren["name"] == "Normal" and ren["status"] == "calculado"  # renaming keeps the result
    assert client.patch(f"/api/scenarios/{a['id']}", json={"base_rev": 1, "name": "x"}).status_code == 409  # stale window
    lst = client.get("/api/scenarios?system=italuis").json()["scenarios"]
    assert [x["name"] for x in lst] == ["Normal", "Falha — B", "Mitigação — C"]  # persisted, no duplicates
    cmp = client.get(f"/api/scenarios/compare?a={b['id']}&b={c['id']}").json()
    assert cmp["delta"]["servedPts"] > 0 and any(s["change"] == "melhorou" for s in cmp["sectors"])
    # editing parameters marks the result stale until it runs again
    cur = client.get(f"/api/scenarios/{c['id']}").json()
    p = client.patch(f"/api/scenarios/{c['id']}", json={"base_rev": cur["rev"], "params": {"method": "hidraulica", **B}}).json()
    assert p["status"] == "desatualizado"
    # the operational method still works and keeps its own figures
    o = mk("Operacional sem déficit", {})
    ro = client.post(f"/api/scenarios/{o['id']}/run").json()
    assert ro["result"]["method"] == "operacional" and ro["totals"]["deficitLs"] == 0
    z = mk("Conexão sem capacidade", {"links": {"ita-l4": {"capacity_ls": 0}}})
    rz = client.post(f"/api/scenarios/{z['id']}/run").json()["result"]
    assert rz["assets"]["ita-setor-vinhais"]["suppliedLs"] <= 30 + 1e-6  # only the well P2 reaches Vinhais
    assert any(l.get("available") is False for l in rz["links"])
