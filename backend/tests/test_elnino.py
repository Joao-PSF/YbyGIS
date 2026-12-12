"""El Niño 2027 (Quixadá): drought-plan rules, unit conversions, the coupled month run under stress (intake unavailable,
empty lake, pump out of service, demand above capacity), mass conservation and the stored 365-day results."""

import json
import os
from datetime import date

import pytest

from app import elnino as E
from app import reservoir as R

DAYS = [date(2027, 1, k) for k in range(1, 4)]
HEAD = [R.cota_of(68.0)] * 3
TANKS = {"T-ETA-QX": 2.5, "R-QXD": 3.0}


def month(allowed, fac=(1.0, 1.0), off=()):
    return E.run_month(DAYS, list(allowed), HEAD, [fac] * 3, TANKS, off)


def served(r):
    req = sum(float(s["req"].sum()) for s in r["sectors"].values())
    return 100 * sum(float(s["dlv"].sum()) for s in r["sectors"].values()) / req


def test_units_and_plan_rules():
    assert E.LS_HM3D == pytest.approx(86400 / 1e9)  # 1 L/s for a day = 86.4 m³ = 8.64e-5 hm³
    assert E.state_of(1, 0.1501 * E.CAP) == "normal" and E.state_of(1, 0.1499 * E.CAP) == "alerta"  # VM1 of January = 15%
    assert E.state_of(7, 0.15 * E.CAP) == "alerta" and E.state_of(7, 0.12 * E.CAP) == "seca" and E.state_of(7, 0.10 * E.CAP) == "seca_severa"  # July: 22/14/11%
    n, ss = E.allocation("normal"), E.allocation("seca_severa")
    assert n["quixadaLs"] == 140 and n["multipleUsesLs"] == 250 and n["humanCutPct"] == 0
    assert ss["multipleUsesLs"] == 0 and ss["quixadaLs"] == pytest.approx(140 * 0.91, abs=0.01)  # Table 5.2: human −9% in Seca severa
    assert E.allocation("seca")["quixadaLs"] == 140 and E.allocation("seca")["totalLs"] == pytest.approx(230)  # 165 + 250 × 0.26 (Fig. 5.6)
    assert E.allocation("alerta")["multipleUsesLs"] == pytest.approx(250 * 0.53)


def test_operable_volume_and_supply_chain_hypotheses():
    assert E.operable(40) == 1 and E.operable(11) == 1 and E.operable(3) == 0 and 0 < E.operable(7) < 1
    o = E.outflow_fit()
    low, _ = E.daily_allowed(7.0, 0.0, 0.0, 140, 1, o)
    assert low[0] < 140 * E.operable(7.0) + 0.01  # authorized ∧ operable
    cm, lm = E.consumer_multipliers()  # apparent losses are consumed: required demand grows, leaks shrink, total unchanged
    d = E.Q.cagece()["derived"]
    cons = d["consumoLs"] + d["autorizadoNaoFaturadoLs"]
    assert cons * cm + d["perdasReaisLs"] * lm == pytest.approx(cons + d["perdasReaisLs"])


def test_replaying_2016_with_its_own_inflows_reproduces_the_observed_volume():
    """No artificial recharge: the El Niño inflows (2016) with the scenario's outflow rules land on the observed volume."""
    o = E.outflow_fit()
    by = R.sar()["by"]
    inflow = E.derived_inflows()[2016]
    v = by["2015-12-31"][1]
    for m in range(1, 7):
        nd = [31, 29, 31, 30, 31, 30][m - 1]
        st = E.state_of(m, v)
        for _ in range(nd):
            v += inflow[m - 1] / nd - o["evapMmDay"] / 1000 * R.area_of(v) - E.RELEASE_LS[st] * E.LS_HM3D - o["residualHm3d"]
    assert v == pytest.approx(by["2016-06-30"][1], abs=1.0)


def test_lake_never_gives_more_than_it_holds():
    o = E.outflow_fit()
    full, _ = E.daily_allowed(60.0, 0.0, 0.03, 140, 5, o)
    assert full == [140] * 5
    empty, heads = E.daily_allowed(0.05, 0.0, 0.03, 140, 5, o)  # empty lake: no intake at all
    assert empty[-1] == 0 and all(a <= 140 for a in empty) and heads[0] >= heads[-1]


def test_month_conserves_mass_and_respects_the_allocation():
    r = month([140, 140, 140])
    assert not r["warnings"] and abs(r["massGapPct"]) < 3
    assert max(r["rawM3"]) <= 140 * 86.4 * 1.005  # never more raw water than allocated (FCV solver tolerance)
    lim = month([100, 100, 100])
    assert sum(lim["rawM3"]) <= 3 * 100 * 86.4 * 1.005 and served(lim) < served(r)


def test_intake_unavailable_and_pump_out_of_service():
    r = month([0, 0, 0])
    assert sum(r["rawM3"]) < 1  # nothing comes from the lake
    assert not r["warnings"] and abs(r["massGapPct"]) < 3  # a closed source is physical unavailability, not a numerical failure
    last = {k: float(s["intH"][-1]) for k, s in r["sectors"].items()}
    assert all(h > 6 for h in last.values())  # the town reservoir empties: interruption in every sector on day 3
    p = month([140, 140, 140], off=("EEAT",))  # treated-water booster out of service
    assert served(p) < 50 and sum(p["rawM3"]) < sum(month([140, 140, 140])["rawM3"])


def test_demand_above_capacity_is_a_deficit_not_extra_water():
    r = month([140, 140, 140], fac=(1.6, 1.0))
    assert served(r) < 95 and max(r["rawM3"]) <= 140 * 86.4 * 1.005


def test_no_source_and_no_storage_gives_zero_supply():
    for off in ((), ("FCV-ETA",)):
        r = E.run_month(DAYS, [0, 0, 0] if not off else [140] * 3, HEAD, [(1.0, 1.0)] * 3, {"T-ETA-QX": 0.31, "R-QXD": 0.31}, off)
        assert served(r) < 0.5 and not r["warnings"]


def test_mitigation_ramps_are_progressive():
    assert E.factors(["perdas"], date(2027, 1, 15)) == (1.0, 1.0)
    mid = E.factors(["perdas"], date(2027, 4, 30))[1]
    assert 0.85 < mid < 1.0 and E.factors(["perdas"], date(2027, 9, 1))[1] == pytest.approx(0.85)  # 15% only after 6 months
    assert all(E.factors([m["id"] for m in E.MEASURES], date(2027, k, 1))[0] == 1.0 for k in range(1, 13))  # reference demand never reduced


@pytest.mark.skipif(not os.path.exists(E.path("meta")), reason="run app.elnino.run_all() first")
def test_stored_year_is_complete_and_consistent():
    sc = {k: json.load(open(E.path(k), encoding="utf-8")) for k in "BC"}
    for k, r in sc.items():
        ds = r["days"]
        assert len(ds) == 365 and ds[0]["date"] == "2027-01-01" and ds[-1]["date"] == "2027-12-31"
        assert all(d["volumeHm3"] >= 0 and d["dlvM3"] <= d["reqM3"] * 1.001 + 1 for d in ds)
        assert all(d["withdrawLs"] <= d["allowedLs"] * 1.005 + 0.1 for d in ds)  # never more raw water than authorized and operable
        assert all(d["treatedM3"] <= d["capturedM3"] * 1.005 + 1 for d in ds)  # treated ≤ captured
        v = r["initial"]["volumeHm3"]
        for d in ds:  # daily balance closes
            v = v + d["inflowHm3"] - d["evapHm3"] - d["withdrawQxHm3"] - d["otherHm3"] - d["residualHm3"]
            assert d["volumeHm3"] == pytest.approx(max(v, 0), abs=1e-3)
            v = d["volumeHm3"]
        assert all(m["valid"] == (abs(m["massGapPct"]) <= 3 and not m["warnings"]) for m in r["months"])
    assert sc["B"]["initial"] == sc["C"]["initial"] and sc["B"]["climate"] == sc["C"]["climate"]  # same climate and start
    assert sc["C"]["indicators"]["water"]["finalHm3"] >= sc["B"]["indicators"]["water"]["finalHm3"]
