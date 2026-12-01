"""Quixadá/CE: SINISA import, reservoir water balance (conservation, retrospective test), coupling with EPANET and the
environmental-benefit rules (tests A–F of the specification)."""

import pytest

from app import reservoir as R


def test_balance_conserves_volume_spill_and_no_negative_storage():
    p = R.ReservoirIn(initial_pct=99.0, inflow_hm3_day=2.0, evaporation="informada", evap_mm_day=6.0, others="explicita",
                      other_withdrawals_hm3_day=0.05, release_hm3_day=0.1, horizon_days=10)
    b = R.balance(p, [0.012] * 5, 5)
    v = R.CAP * 0.99
    for d in b["days"]:
        out = d["evap"] + d["supply"] + d["other"] + d["release"]
        assert d["volumeHm3"] == pytest.approx(v + d["inflow"] - out - d["spill"] + d["unmet"], abs=2e-4)  # V1 = V0 + in − out − spill
        assert d["volumeHm3"] <= R.CAP + 1e-6
        v = d["volumeHm3"]
    assert sum(d["spill"] for d in b["days"]) > 0  # full reservoir with inflow: the excess spills, never stored
    assert b["days"][0]["evap"] == pytest.approx(6.0 / 1000 * R.area_of(R.CAP * 0.99), rel=1e-3)  # evaporation = rate × area of the day
    dry = R.balance(R.ReservoirIn(initial_pct=0.05, others="explicita", other_withdrawals_hm3_day=1.0, horizon_days=5), [0.012] * 5, 5)
    assert all(d["volumeHm3"] >= 0 for d in dry["days"]) and any(d["unmet"] > 0 for d in dry["days"])  # cannot give what it does not have
    # flows -> volumes: 1 m³/s for one day = 0.0864 hm³
    one = {"times": list(range(0, 86401, 60)), "links": {"X": {"q": [1000.0] * 1441}}}
    assert R.daily_withdrawal(one, "X", 0) == [pytest.approx(0.0864, rel=1e-6)]
    assert R.daily_withdrawal(one, "X", 20)[0] == pytest.approx(0.0864 / 0.8, rel=1e-6)  # loss between intake and production


def test_retrospective_validation_uses_independent_inputs():
    f = R.fit()
    assert f["months"] > 30 and "2010-07" in f["excludedMonths"] and f["evapMmDay"] > 0 and f["constHm3d"] >= R.SUPPLY_REF
    v = R.validation()
    years = [s["year"] for s in v["seasons"]]
    assert years and min(years) >= 2020  # fitted until 2019, tested afterwards
    assert all(s["rmseHm3"] < 10 for s in v["seasons"]) and "não é validação completa" in v["verdict"]
    lt = R.latest()
    assert lt["volumeHm3"] > 0 and R.cota_of(lt["volumeHm3"]) == pytest.approx(lt["cota"], abs=0.3)  # derived curve reproduces the observed pair


def run(client, params, name="t"):
    s = client.post("/api/scenarios?system=quixada", json={"name": name, "event": "estiagem", "params": {"method": "hidraulica", **params}}).json()
    r = client.post(f"/api/scenarios/{s['id']}/run")
    assert r.status_code == 200, r.text
    return s["id"], r.json()["result"]


def test_quixada_study_coupling_and_environmental_rules(client):
    st = client.post("/api/system/quixada")
    assert st.status_code == 200, st.text
    feats = {f["properties"]["id"]: f["properties"] for f in st.json()["assets"]["features"]}
    assert feats["qx-eta-quixada"]["capacidade_nominal_ls"] == 166.7 and feats["qx-eta-juatama"]["capacidade_nominal_ls"] == 22.2
    assert "fora_do_modelo" in feats["qx-eta-juatama"] and "alerta_coordenadas" in feats["qx-eta-quixada"]  # not summed; coordinates flagged
    assert sum(f.get("consumers") or 0 for f in feats.values() if f["kind"] == "setor") == 21833  # SINISA active connections
    m = client.get("/api/hydraulic/models/quixada-demo").json()
    assert m["validation"]["ok"] and m["system"] == "quixada"
    assert client.get("/api/scenarios?system=italuis").json()["scenarios"] == []  # studies never mix

    base = {"duration_h": 168, "reservoir": {"horizon_days": 30}}
    a_id, a = run(client, base, "A")
    w = a["reservoir"]["indicators"]["storage"]["supplyHm3"] * 1e6 / 7 / 86400 * 1000
    assert w == pytest.approx(138.07, rel=0.03)  # EPANET withdrawal reproduces the SINISA production (demand calibrated on it)
    assert a["run"]["valid"] and a["run"]["continuityMaxLs"] < 0.05

    # B — loss reduction with the intake free to follow demand: lower withdrawal, shown in the balance
    b_id, b = run(client, {**base, "real_loss_reduction_pct": 30}, "B")
    e = client.get(f"/api/scenarios/compare?a={a_id}&b={b_id}").json()["environment"]
    assert e["effectiveSavingM3"] > 1000 and e["storageBenefitHm3"] == pytest.approx(e["effectiveSavingM3"] / 1e6, rel=0.02)  # slightly more water stored -> slightly more area and evaporation
    assert e["verdict"].startswith("economia efetiva") and e["potentialSavingM3"] > 0

    # A (test) — loss reduction with the intake held at a limit below demand: efficiency, but no saving in the source
    lim = {"assets": {"qx-captacao-pb": {"capacity_ls": 110}}}
    c_id, c = run(client, {**base, **lim}, "lim")
    d_id, d = run(client, {**base, **lim, "real_loss_reduction_pct": 30}, "lim-perdas")
    e2 = client.get(f"/api/scenarios/compare?a={c_id}&b={d_id}").json()["environment"]
    assert abs(e2["effectiveSavingM3"]) <= 0.01 * e2["withdrawalA_m3"] and e2["potentialSavingM3"] > 0
    assert e2["deliveredB_m3"] > e2["deliveredA_m3"] and "sem redução da retirada" in e2["verdict"]

    # D — restriction: the intake never exceeds the limit and consumers are affected
    q = c["sources"]["qx-captacao-pb"]
    assert q["peakLs"] <= 110 + 0.5 and c["indicators"]["balance"]["servedVolPct"] < 100
    for res_ in (a, b):  # period mass: sources − tank volume change = junction outflow (no artificial water)
        assert abs(res_["indicators"]["mass"]["gapPct"]) < 3, res_["indicators"]["mass"]
    for res_ in (c, d):  # harsh restriction: a gap above 3% must invalidate the result (never shown as valid)
        assert res_["run"]["valid"] == (abs(res_["indicators"]["mass"]["gapPct"]) <= 3 and not res_["run"]["seriousWarnings"])
    sev = c["consumerSeverity"]
    assert sev["atencao"] + sev["deficit"] + sev["sem_oferta"] > 0

    # C — demand growth: more withdrawal, lower final storage
    g_id, g = run(client, {**base, "projection": {"horizon_months": 60, "rate_pct": 2}}, "G")
    assert g["reservoir"]["indicators"]["storage"]["supplyHm3"] > a["reservoir"]["indicators"]["storage"]["supplyHm3"]
    assert g["reservoir"]["indicators"]["storage"]["finalHm3"] < a["reservoir"]["indicators"]["storage"]["finalHm3"]

    # E — other uses and releases counted once: explicit values appear as given; in derived mode releases are inside 'other'
    x_id, x = run(client, {"duration_h": 24, "reservoir": {"others": "explicita", "other_withdrawals_hm3_day": 0.02, "release_hm3_day": 0.03,
                                                          "release_reference_hm3_day": 0.05, "horizon_days": 1}}, "E")
    s1 = x["reservoir"]["indicators"]["storage"]
    assert s1["otherHm3"] == pytest.approx(0.02) and s1["releaseHm3"] == pytest.approx(0.03)
    assert any(al["level"] == "restricao" and "abaixo da referência" in al["text"] for al in x["reservoir"]["indicators"]["alerts"])
    assert a["reservoir"]["indicators"]["storage"]["releaseHm3"] == 0  # derived mode: no separate release (no double count)

    # F — insufficient data: flagged, no ecological indicator invented
    al = a["reservoir"]["indicators"]["alerts"]
    assert any(x_["level"] == "insuficiente" for x_ in al)
    txt = str(a["reservoir"]).lower()
    assert not any(k in txt for k in ("mortalidade", "biodiversidade perdida", "habitat degradado", "contaminação confirmada"))

    # restriction from the reservoir: starting just above the reference, the intake is limited from the day it is crossed
    r_id, r = run(client, {"duration_h": 168, "reservoir": {"initial_pct": 5.02, "ref_min_pct": 5.0, "restricted_fraction": 0.5, "horizon_days": 30}}, "I")
    assert any("armazenamento abaixo da referência" in ch for ch in r["changes"])
    assert r["sources"]["qx-captacao-pb"]["peakLs"] <= 166.7 + 0.5


def test_regressions_of_the_scenario_audit(client):
    """Errors found in the audit of scenario I and of the C x D comparison (30/11/2026)."""
    client.post("/api/system/quixada")
    # 1. treatment loss: EPANET carries the produced water; raw = produced / (1 - loss), the loss counted once
    t_id, t = run(client, {"duration_h": 24, "reservoir": {"treatment_loss_pct": 12, "horizon_days": 2}}, "perda-tratamento")
    tr = t["reservoir"]["treatment"]
    epanet = sum(x["withdrawnM3"] for x in t["indicators"]["balance"]["sources"].values())
    assert tr["producedM3"] == pytest.approx(epanet, rel=0.002)
    assert tr["rawM3"] == pytest.approx(tr["producedM3"] / 0.88, rel=1e-3) and tr["lossM3"] == tr["rawM3"] - tr["producedM3"]
    assert t["reservoir"]["indicators"]["storage"]["supplyHm3"] * 1e6 == pytest.approx(tr["rawM3"], abs=1)
    # 2. one duration, one value: the sector table and the indicators read the same hours (the rounded 0.08 h step gave 4% less)
    assert t["totals"]["insufficientHours"] == pytest.approx(t["indicators"]["duration"]["nodeInsufficientMeanH"], abs=0.02)
    # 3. coupling: with less withdrawal (loss reduction) the restriction starts on the day the lake really crosses the reference
    base = {"duration_h": 168, "reservoir": {"initial_pct": 5.06, "horizon_days": 7}}
    c_id, c = run(client, base, "c-acopl")
    d_id, d = run(client, {**base, "real_loss_reduction_pct": 30}, "d-acopl")
    for x in (c, d):
        last = x["reservoir"]["couplingPasses"][-1]
        assert x["reservoir"]["couplingConsistent"] and last["restrictionDay"] == last["crossingDay"], x["reservoir"]["couplingPasses"]
    # 4. negative pressure is an empty network, never delivery: nothing is delivered below 0 mca
    for x in (c, d):
        assert x["indicators"]["physical"]["deliveredAtNegativePressureM3"] == 0
        du = x["indicators"]["duration"]
        assert du["consumerNodes"] == 36  # the 36 sector nodes (export, ETA and passing junctions are not consumers)
        assert du["interruptionH"] + du["partialH"] + du["lowPressureOnlyH"] <= du["nodeInsufficientMeanH"] + 0.05
    # 5. comparability: a different lake condition is reported, the intended intervention is listed
    e_id, _ = run(client, {"duration_h": 168, "reservoir": {"treatment_loss_pct": 10, "horizon_days": 7}}, "c-editado")
    w = client.get(f"/api/scenarios/compare?a={e_id}&b={d_id}").json()
    assert any("CONDIÇÕES DO AÇUDE DIFERENTES" in x and "perda no tratamento" in x and "volume inicial" in x for x in w["warnings"])
    assert any("redução de perdas" in x for x in w["warnings"])
    assert "perdas no tratamento diferentes" in " ".join(w["environment"]["notComparable"])
    same = client.get(f"/api/scenarios/compare?a={c_id}&b={d_id}").json()["warnings"]
    assert not any("AÇUDE" in x for x in same)


def test_treatment_loss_comes_out_of_the_intake_limit(client):
    """The intake limits RAW water: with a treatment loss the produced water is at most intake × (1 − loss), so a large loss
    reduces supply instead of pulling more raw water than the intake can carry. Values above the accepted range are refused
    when the scenario is saved (they used to fail only at run time, leaving the old result on screen)."""
    client.post("/api/system/quixada")
    base = {"duration_h": 24, "reservoir": {"horizon_days": 2}}
    _, a = run(client, base, "sem-perda")
    _, b = run(client, {**base, "reservoir": {"horizon_days": 2, "treatment_loss_pct": 30}}, "perda-30")
    tb = b["reservoir"]["treatment"]
    assert tb["rawM3"] / (24 * 3.6) <= 166.7 + 0.5  # mean raw flow never above the intake capacity
    assert b["sources"]["qx-captacao-pb"]["peakLs"] <= 166.7 * 0.7 + 0.5  # produced water capped at 116.7 L/s
    assert b["indicators"]["balance"]["servedVolPct"] < a["indicators"]["balance"]["servedVolPct"]
    s = client.post("/api/scenarios?system=quixada", json={"name": "perda-95", "event": "estiagem", "params": {"method": "hidraulica"}}).json()
    r = client.patch(f"/api/scenarios/{s['id']}", json={"base_rev": s["rev"], "params": {"method": "hidraulica", "reservoir": {"treatment_loss_pct": 95}}})
    assert r.status_code == 422 and "Perda entre captação e produção" in r.text and "30" in r.text
