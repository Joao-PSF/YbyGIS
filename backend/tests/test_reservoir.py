"""Reservoir balance on a synthetic basin whose numbers can be checked by hand (constant area of 4 km²: 1 m = 4 hm³), its
coupling with EPANET and the comparison of two scenarios."""

from datetime import date

import pytest
import synthetic

from app import reservoir as R
from ybygis_engine import ribasim

ASSET = next(a for a in synthetic.assets() if a["kind"] == "manancial")
LAKE = R.lake_of(ASSET)


def test_one_day_by_hand():
    """20 hm³; evaporation 5 mm over 4 km² = 0.02 hm³; 100 L/s in a day = 0.00864 hm³; other outflows 0.01 hm³."""
    assert R.daily_withdrawal({"times": [0, 86400], "links": {"X": {"q": [100, 100]}}}, ["X"], 0) == [pytest.approx(0.00864)]
    b = R.balance(LAKE, R.ReservoirIn(horizon_days=1, inflow_hm3_day=0.1), [0.00864], 1)
    d = b["days"][0]
    assert (d["evap"], d["supply"], d["other"], d["inflow"]) == (0.02, 0.00864, 0.01, 0.1)
    assert d["volumeHm3"] == pytest.approx(20 + 0.1 - 0.02 - 0.00864 - 0.01, abs=1e-9) and d["cota"] == pytest.approx(115.02)  # 115 m + 0.0154 m
    assert LAKE.cota(20) == 115 and LAKE.area(20) == 4


def test_balance_conserves_volume_spills_and_never_goes_negative():
    full = R.balance(LAKE, R.ReservoirIn(initial_pct=99, inflow_hm3_day=1, evaporation="informada", evap_mm_day=6, others="explicita", other_withdrawals_hm3_day=0.05, release_hm3_day=0.1, horizon_days=10), [0.012] * 5, 5)
    dry = R.balance(LAKE, R.ReservoirIn(initial_pct=0.5, others="explicita", other_withdrawals_hm3_day=0.15, horizon_days=5), [0.012] * 5, 5)
    for b, v in ((full, 39.6), (dry, 0.2)):
        for d in b["days"]:
            assert d["volumeHm3"] == pytest.approx(v + d["inflow"] - d["evap"] - d["supply"] - d["other"] - d["release"] - d["spill"] + d["outflowCut"], abs=2e-5)
            assert 0 <= d["volumeHm3"] <= LAKE.cap
            v = d["volumeHm3"]
    assert sum(d["spill"] for d in full["days"]) > 0 and any(d["unmet"] > 0 for d in dry["days"])


def test_a_year_with_monthly_climate():
    """Rain from February to May, evaporation by month: the year closes with the sums, whatever the length of each month."""
    rain, evap = [0, 2, 4, 3, 1, 0, 0, 0, 0, 0, 0, 0], [150, 120, 110, 100, 110, 120, 150, 180, 190, 200, 190, 170]
    b = R.balance(LAKE, R.ReservoirIn(first_day=date(2027, 1, 1), inflow_hm3_month=rain, evap_mm_month=evap, others="explicita", horizon_days=365), [0.0] * 365, 365)
    assert sum(d["inflow"] for d in b["days"]) == pytest.approx(10, abs=1e-4) and sum(d["evap"] for d in b["days"]) == pytest.approx(4 * sum(evap) / 1000, abs=1e-4)
    assert b["days"][-1]["volumeHm3"] == pytest.approx(20 + 10 - 4 * 1.79, abs=1e-3)
    assert max(b["days"], key=lambda d: d["volumeHm3"])["day"] in range(120, 152)  # highest at the end of the rains


def test_volume_below_the_intake_is_not_withdrawn():
    b = R.balance(LAKE, R.ReservoirIn(initial_pct=25, evaporation="nenhuma", others="explicita", min_operable_hm3=9.99, horizon_days=3), [0.008] * 3, 3)
    assert [d["supply"] for d in b["days"]] == pytest.approx([0.008, 0.002, 0]) and [d["unmet"] for d in b["days"]] == pytest.approx([0, 0.006, 0.008])


def test_what_is_missing_in_the_register_is_named_not_assumed():
    from fastapi import HTTPException
    for attrs, words in (({}, "capacidade máxima e curva"), ({"capacidade_hm3": 40, "curva_cota_volume": "110:0"}, "ao menos dois pontos"), ({"capacidade_hm3": 40, "curva_cota_volume": "a"}, "cota:volume")):
        with pytest.raises(HTTPException) as e:
            R.lake_of({"id": "x", "name": "X", "attrs": attrs})
        assert words in e.value.detail
    with pytest.raises(HTTPException) as e:  # a scenario saved with the series that was removed never runs with another volume in silence
        R.initial(LAKE, R.ReservoirIn(start_date="2020-07-01"))
    assert "armazenamento inicial" in e.value.detail


def run(client, params, name="t"):
    s = client.post("/api/scenarios?system=sintetico", json={"name": name, "event": "estiagem", "params": {"method": "hidraulica", **params}}).json()
    r = client.post(f"/api/scenarios/{s['id']}/run")
    assert r.status_code == 200, r.text
    return s["id"], r.json()["result"]


def test_coupling_with_epanet_and_comparison(client):
    synthetic.create()
    base = {"duration_h": 168, "reservoir": {"horizon_days": 30}}
    a_id, a = run(client, base, "A")
    st = a["reservoir"]["indicators"]["storage"]
    assert a["reservoir"]["name"] == "Reservatório sintético" and a["run"]["valid"] and a["run"]["continuityMaxLs"] < 0.05
    epanet = sum(x["withdrawnM3"] for x in a["indicators"]["balance"]["sources"].values())
    assert st["supplyHm3"] * 1e6 == pytest.approx(epanet, rel=0.002)  # what leaves the reservoir is what EPANET takes
    assert st["finalHm3"] == pytest.approx(20 - 7 * (0.02 + 0.01) - st["supplyHm3"], abs=1e-4)  # by hand: constant area

    # loss reduction: less withdrawal, side by side and without a verdict
    b_id, b = run(client, {**base, "real_loss_reduction_pct": 30}, "B")
    c = client.get(f"/api/scenarios/compare?a={a_id}&b={b_id}").json()
    e = c["environment"]
    assert e["withdrawalB_m3"] < e["withdrawalA_m3"] and e["storageFinalB_hm3"] > e["storageFinalA_hm3"] and e["leakB_m3"] < e["leakA_m3"]
    assert "verdict" not in e and not any(w in str(c).lower() for w in ("economia", "melhor", "eficiência"))
    assert any("redução de perdas" in w for w in c["warnings"])

    # intake limited by the stored volume from the day the reference (2 hm³) is crossed: 2.10 − 0.0413 a day crosses on day 3
    low = lambda pct: run(client, {"duration_h": 168, "reservoir": {"initial_pct": pct, "ref_min_pct": 5.0, "restricted_fraction": 0.5, "horizon_days": 30}}, "I")[1]  # noqa: E731
    r = low(5.25)
    assert any("armazenamento abaixo da referência" in x for x in r["changes"])
    last = r["reservoir"]["couplingPasses"][-1]
    assert r["reservoir"]["couplingConsistent"] and last["restrictionDay"] == last["crossingDay"] == 3
    # 2.12 hm³: restricting on day 3 avoids the crossing of day 3 and the other way round. There is no solution, and the result says so
    r = low(5.3)
    assert not r["reservoir"]["couplingConsistent"] and any("sem ponto fixo" in w["text"] for w in r["run"]["warnings"])

    # outflows informed apart are counted once, and the reference of release is checked against them
    _, x = run(client, {"duration_h": 24, "reservoir": {"others": "explicita", "other_withdrawals_hm3_day": 0.02, "release_hm3_day": 0.03, "release_reference_hm3_day": 0.05, "horizon_days": 1}}, "E")
    s1 = x["reservoir"]["indicators"]["storage"]
    assert s1["otherHm3"] == pytest.approx(0.02) and s1["releaseHm3"] == pytest.approx(0.03) and st["releaseHm3"] == 0
    assert any(al["level"] == "restricao" and "abaixo da referência" in al["text"] for al in x["reservoir"]["indicators"]["alerts"])


def test_treatment_loss_comes_out_of_the_intake_limit(client):
    """The intake limits RAW water: with a loss the produced water is at most intake × (1 − loss), and the loss is counted once."""
    synthetic.create()
    base = {"duration_h": 24, "reservoir": {"horizon_days": 2}}
    _, a = run(client, base, "sem-perda")
    _, b = run(client, {**base, "reservoir": {"horizon_days": 2, "treatment_loss_pct": 30}}, "perda-30")
    tb = b["reservoir"]["treatment"]
    assert tb["rawM3"] == pytest.approx(tb["producedM3"] / 0.7, rel=1e-3) and tb["rawM3"] / (24 * 3.6) <= synthetic.LIMIT + 0.5
    assert b["sources"]["sx-captacao"]["peakLs"] <= synthetic.LIMIT * 0.7 + 0.5
    assert b["indicators"]["balance"]["servedVolPct"] < a["indicators"]["balance"]["servedVolPct"]
    s = client.post("/api/scenarios?system=sintetico", json={"name": "perda-95", "event": "estiagem", "params": {"method": "hidraulica"}}).json()
    r = client.patch(f"/api/scenarios/{s['id']}", json={"base_rev": s["rev"], "params": {"method": "hidraulica", "reservoir": {"treatment_loss_pct": 95}}})
    assert r.status_code == 422 and "Perda entre captação e produção" in r.text and "30" in r.text


def test_no_system_is_created_or_offered_by_the_software(client):
    assert client.get("/api/system").json() == []
    for path in ("/api/system/quixada", "/api/elnino", "/api/reservoir/pedras-brancas", "/api/analysis/forecast/pedras-brancas"):
        assert client.get(path).status_code == 404
    assert client.post("/api/system/quixada").status_code in (404, 405) and client.get("/api/system").json() == []
    synthetic.create()
    assert client.get("/api/system").json() == [{"id": "sintetico", "assets": 10, "synthetic": True, "models": 1, "scenarios": 0}]


def test_the_extension_keeps_the_limit_the_run_applies():
    """Limit of 0.012 hm³/day, half of it below the reference (2 hm³). No climate, so only the withdrawal moves the volume."""
    p = lambda pct: R.ReservoirIn(initial_pct=pct, evaporation="nenhuma", others="explicita", restricted_fraction=0.5, horizon_days=15)  # noqa: E731
    # crossed inside the run (day 4): the run already has the restricted days, which are not restricted a second time
    b = R.balance(LAKE, p(5.1), [0.012] * 3 + [0.006] * 7, 10, 0.012)
    assert b["firstBelowRefDay"] == 4 and [d["supply"] for d in b["days"][10:]] == pytest.approx([0.006] * 5)
    # crossed only in the extension (2.07 hm³: day 6)
    b = R.balance(LAKE, p(5.175), [0.012] * 3, 3, 0.012)
    assert b["firstBelowRefDay"] == 6 and [d["supply"] for d in b["days"]] == pytest.approx([0.012] * 6 + [0.006] * 9)
    # an intake that already works below the restricted limit is not reduced
    b = R.balance(LAKE, p(5.1), [0.005] * 3, 3, 0.012)
    assert b["firstBelowRefDay"] and [d["supply"] for d in b["days"]] == pytest.approx([0.005] * 15)


def test_the_registered_model_goes_to_the_engine_with_sectors_and_losses(client):
    """The same network by the two calculations: consumption, losses and intake agree."""
    from ybygis_engine.contract import RunRequest
    from ybygis_engine.epanet import Model
    synthetic.create()
    x = client.get(f"/api/hydraulic/models/{synthetic.MODEL_ID}/engine-input").json()
    assert {s["name"]: len(s["nodes"]) for s in x["sectors"]} == {v[1]: 9 for v in synthetic.SECTORS.values()}
    s, = x["sources"]
    assert x["source_notes"] == x["transfers"] == [] and (s["node_id"], s["intake_link"], s["initial_volume_hm3"], s["inflow_m3s"]) == ("LAGO", "FCV-CAP", 20, {"values": [0], "kind": "hipotese"})
    assert s["other_use"]["demand_m3s"]["values"][0] * 86400 == pytest.approx(10_000)
    req = RunRequest.model_validate({"schema_version": "1.0", "project_id": "p", "system_id": "s", "model_revision": "r01", "scenario_id": "base", "start": "2027-01-01T00:00:00-03:00",
                                     "network": {"format": "epanet-inp", "inp": x["inp"]}, "source_map": x["map"], "sectors": x["sectors"], "water_uses": x["water_uses"],
                                     "simulation": {"duration_s": 86400, "hydraulic_step_s": 900, "output_interval_s": 3600}})
    with Model(req) as m:
        xs = list(m.run())
    tot = lambda k: sum(v for i in xs for v in i.values[k] if v is not None)  # noqa: E731
    _, r = run(client, {"duration_h": 24}, "cadastro")
    b = r["indicators"]["balance"]
    assert tot("loss_served_volume") == pytest.approx(b["leakM3"], rel=0.01) and tot("loss_requested_volume") == pytest.approx(synthetic.LEAKS * 86.4, rel=1e-6)
    assert tot("served_volume") - tot("loss_served_volume") == pytest.approx(b["deliveredM3"], rel=0.01)
    assert tot("withdrawn_volume") == pytest.approx(sum(s["withdrawnM3"] for s in b["sources"].values()), rel=0.01)


@pytest.mark.skipif(not ribasim.library(), reason="YBY_RIBASIM_HOME sem o Ribasim")
def test_the_registered_reservoir_by_ribasim_and_by_the_reference(client):
    """The same lake, network and days by the two paths: the volumes of every day agree once the withdrawals are the same."""
    from ybygis_engine.contract import RunRequest
    from ybygis_engine.epanet import Model
    synthetic.create()
    x = client.get(f"/api/hydraulic/models/{synthetic.MODEL_ID}/engine-input").json()
    req = RunRequest.model_validate({"schema_version": "1.0", "project_id": "p", "system_id": "s", "model_revision": "r01", "scenario_id": "base", "start": "2027-01-01T00:00:00-03:00",
                                     "network": {"format": "epanet-inp", "inp": x["inp"]}, "sources": x["sources"],
                                     "simulation": {"duration_s": 3 * 86400, "hydraulic_step_s": 900, "output_interval_s": 3600}})
    with Model(req) as m:
        days = [{k: next(v for v in i.values[k] if v is not None) for k in ("source_volume", *(("source_supply_volume", "source_gap_volume") if i.t else ()))} for i in m.run() if i.t % 86400 == 0]
        assert "source_volume" in m.variables
    ref = R.balance(LAKE, R.ReservoirIn(horizon_days=3), [d["source_supply_volume"] / 1e6 for d in days[1:]], 3)
    assert [d["source_volume"] for d in days[1:]] == pytest.approx([d["volumeHm3"] for d in ref["days"]], abs=2e-6)
    assert all(d["source_supply_volume"] > 5000 and abs(d["source_gap_volume"]) < 1e-3 for d in days[1:])


def test_registered_transfers_between_reservoirs_go_to_the_engine(client):
    """A second lake, registered outside the network and linked to the first, becomes a source with its transfer; a link without capacity is named."""
    import json

    from sqlalchemy import text

    from app.db import SessionLocal
    from ybygis_engine.contract import RunRequest
    synthetic.create()
    with SessionLocal() as db:
        for i, name in (("sx-lago-2", "Açude dois"), ("sx-lago-3", "Açude três")):
            db.execute(text("INSERT INTO ops_assets (id, kind, name, attrs, synthetic, source, geom) VALUES (:id, 'manancial', :n, CAST(:a AS jsonb), true, 'teste', ST_SetSRID(ST_MakePoint(-40, -5), 4326))"),
                       {"id": i, "n": name, "a": json.dumps({**ASSET["attrs"], "system": synthetic.SYSTEM})})
        for i, a, cap in (("sx-t1", "sx-lago-2", 50), ("sx-t2", "sx-lago-3", None)):
            db.execute(text("INSERT INTO ops_links (id, source_id, target_id, kind, capacity_ls, system, attrs, synthetic, source) VALUES (:id, :a, 'sx-manancial', 'transferencia', :c, :s, '{}'::jsonb, true, 'teste')"),
                       {"id": i, "a": a, "c": cap, "s": synthetic.SYSTEM})
        db.commit()
    x = client.get(f"/api/hydraulic/models/{synthetic.MODEL_ID}/engine-input").json()
    assert [(s.get("node_id"), s.get("id"), s["name"]) for s in x["sources"]] == [("LAGO", None, "Reservatório sintético"), (None, "MANANCIAL-2", "Açude dois"), (None, "MANANCIAL-3", "Açude três")]
    assert [(t["from_source"], t["to_source"], t["capacity_ls"]) for t in x["transfers"]] == [("MANANCIAL-2", "LAGO", 50)]
    assert len(x["source_notes"]) == 1 and "cadastre a capacidade" in x["source_notes"][0]
    RunRequest.model_validate({"schema_version": "1.0", "project_id": "p", "system_id": "s", "model_revision": "r01", "scenario_id": "base", "start": "2027-01-01T00:00:00-03:00",
                               "network": {"format": "epanet-inp", "inp": x["inp"]}, "sources": x["sources"], "transfers": x["transfers"], "simulation": {"duration_s": 86400, "output_interval_s": 3600}})
