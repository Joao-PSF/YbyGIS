"""Hydrology -> EPANET: intake availability card, observed / scenario / projection modes, gaps, conversion into
operating limits (never above capacity or grant), effect on the network, mass balance, and the expanded study."""

import json
import math
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app import availability as A
from app.db import engine

STATION = {"level": 7, "trecho": {"name": "Rio Itapecuru", "cotrecho": 4990281, "cocursodag": "732", "areaUpstreamKm2": 49914.0}, "cobacia": "7321735"}
INTAKE = {"level": 7, "trecho": {"name": "Rio Itapecuru", "cotrecho": 4521227, "cocursodag": "732", "areaUpstreamKm2": 52849.0}, "cobacia": "7321119",
          "anaBalance": {"q95M3s": 43.74, "note": "milionésimo"}}
D0 = date(2010, 1, 1)


def flow(d: date) -> float:
    """Synthetic gauge record (seasonal, with a dry spell in September 2016): test data, not the real series."""
    q = 80 + 50 * math.sin(2 * math.pi * (d.timetuple().tm_yday - 60) / 365)
    if date(2016, 9, 1) <= d <= date(2016, 10, 15):
        q = 18.0
    return round(q, 2)


@pytest.fixture()
def hydro(client):
    assert client.post("/api/system/italuis").status_code == 200
    with engine.begin() as c:
        c.execute(text("INSERT INTO water_sources (id, institution, name) VALUES ('teste', 'teste', 'série sintética de teste') ON CONFLICT DO NOTHING"))
        c.execute(text("""INSERT INTO water_stations (code, name, kind, river, drainage_km2, measures, source_id, bho, geom)
            VALUES (33680000, 'CANTANHEDE', 'fluviometrica', 'RIO ITAPECURU', 49900, '{}'::jsonb, 'teste', CAST(:b AS jsonb), ST_SetSRID(ST_MakePoint(-44.3792, -3.6278), 4326))"""),
                  {"b": json.dumps(STATION)})
        rows = [{"d": D0 + timedelta(days=k), "v": flow(D0 + timedelta(days=k))} for k in range(365 * 8)]
        rows = [r for r in rows if not (date(2016, 9, 10) <= r["d"] <= date(2016, 9, 12))]  # a 3-day gap inside the dry spell
        c.execute(text("""INSERT INTO water_series (station_code, variable, obs_date, consistency, value, source_id, imported_at)
            VALUES (33680000, 'vazao', :d, 1, :v, 'teste', now())"""), rows)
        c.execute(text("""INSERT INTO water_intakes (id, name, water_body, synthetic, bho, geom, created_at, updated_at)
            VALUES ('demo-captacao-itapecuru', 'Captação teste', 'Rio Itapecuru', true, CAST(:b AS jsonb), ST_SetSRID(ST_MakePoint(-44.247, -2.94), 4326), now(), now())
            ON CONFLICT (id) DO UPDATE SET bho = EXCLUDED.bho"""), {"b": json.dumps(INTAKE)})
    return client


def test_intake_profile_keeps_concepts_apart(hydro):
    p = hydro.get("/api/hydro/demo-captacao-0/profile").json()
    g = p["gauge"]
    assert g["code"] == 33680000 and g["relation"]["kind"] == "montante" and g["usable"] and g["areaRatio"] == pytest.approx(52849 / 49914, abs=1e-3)
    assert "não é medição" in g["use"]  # an upstream gauge is never presented as a measurement at the intake
    lim = {x["key"]: x for x in p["limits"]}
    assert lim["capacidade"]["ls"] == 420 and lim["outorga"]["ls"] == 450 and "DEMONSTRATIVO" in lim["outorga"]["origin"] and lim["ambiental"]["missing"]
    assert p["reference"]["q95M3s"] < p["reference"]["medianM3s"] and "não vazão atual" in p["reference"]["label"]
    assert "CONTEXTO" in p["national"]["note"]  # national Q95 is context, not availability
    assert p["droughts"][0]["year"] == 2016  # the dry spell of the record is the first candidate


def test_observed_mode_dates_units_gaps_and_limits(hydro):
    s = hydro.post("/api/hydro/series", json={"mode": "historico", "start": "2016-09-08", "days": 7}).json()
    assert [d["date"] for d in s["days"]][:2] == ["2016-09-08", "2016-09-09"]
    assert s["gaps"] == ["2016-09-10", "2016-09-11", "2016-09-12"]
    g = [d for d in s["days"] if d["gap"]]
    assert all(d["gaugeFlowM3s"] is None and d["availabilityLs"] == s["days"][1]["availabilityLs"] for d in g)  # kept, flagged, never invented
    ok = s["days"][0]
    assert ok["gaugeFlowM3s"] == 18.0 and ok["intakeFlowEstM3s"] == pytest.approx(18 * 52849 / 49914, abs=0.01)
    assert all(d["availabilityLs"] <= 420 for d in s["days"])  # never above capacity / grant
    wet = hydro.post("/api/hydro/series", json={"mode": "historico", "start": "2014-04-01", "days": 3}).json()
    assert all(d["availabilityLs"] == 420 and d["limitedBy"] == "capacidade/outorga" for d in wet["days"])  # plenty of water: equipment limits rule
    assert hydro.post("/api/hydro/series", json={"mode": "historico", "start": "1990-01-01", "days": 3}).status_code == 422  # no data, no result


def test_scenario_and_projection_modes(hydro):
    s = hydro.post("/api/hydro/series", json={"mode": "cenario", "days": 7, "start_index": 1.2, "min_index": 0.4, "decline_days": 2, "low_days": 2, "recovery_days": 2, "end_index": 1.0}).json()
    av = [d["availabilityLs"] for d in s["days"]]
    assert av[0] > av[1] == av[2] == av[3] == 210 and av[4] < av[5] == av[6] == 420  # decline (reaches the minimum on its last day), low (f_min 0.5 × 420), recovery
    assert "condicional" in s["confidence"]
    p = hydro.post("/api/hydro/series", json={"mode": "projecao", "days": 30}).json()
    assert p["projection"]["lastObserved"] == "2017-12" and "não é previsão para a data atual" in p["projection"]["warning"]
    assert len({d["availabilityLs"] for d in p["days"]}) == 1  # monthly model: one value for the month, no invented daily detail


def scenario(client, params):
    s = client.post("/api/scenarios?system=italuis", json={"name": "t", "event": "estiagem", "params": {"method": "hidraulica", **params}}).json()
    r = client.post(f"/api/scenarios/{s['id']}/run")
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_availability_restricts_epanet_and_never_creates_water(hydro):
    base = scenario(hydro, {"duration_h": 72})
    dry = scenario(hydro, {"duration_h": 72, "assets": {"ita-poco-vinhais": {"on": False}}, "hydro": {"asset": "demo-captacao-0", "mode": "historico", "start": "2016-09-01"}})
    q = dry["sources"]["demo-captacao-0"]
    assert q["peakLs"] <= q["hydro"]["minLs"] + 0.5 or q["hydro"]["limitedDays"] == 3  # production follows the daily availability
    assert q["peakLs"] <= min(420, 450) + 0.5 and any(c["code"] == "restricao_hidrica" for c in q["classes"])
    assert dry["indicators"]["balance"]["servedVolPct"] < base["indicators"]["balance"]["servedVolPct"]
    b = dry["indicators"]["balance"]
    supplied = sum(v["withdrawnM3"] for v in b["sources"].values()) + sum(v["volumeStartM3"] - v["volumeEndM3"] for v in b["tanks"].values())
    assert b["deliveredM3"] + b["leakM3"] == pytest.approx(supplied, rel=0.03)  # mass: nothing reaches consumers that no source or tank gave
    assert dry["run"]["continuityMaxLs"] < 0.05
    # more water in the river never lifts production above the equipment or the grant
    wet = scenario(hydro, {"duration_h": 24, "assets": {"demo-captacao-0": {"capacity_ls": 900}}, "hydro": {"asset": "demo-captacao-0", "mode": "historico", "start": "2014-04-01"}})
    assert wet["sources"]["demo-captacao-0"]["peakLs"] <= 420 + 0.5
    ext = scenario(hydro, {"duration_h": 24, "assets": {"demo-captacao-0": {"expansion_ls": 560}}})
    assert any("AMPLIAÇÃO HIPOTÉTICA" in c and "nova outorga" in c for c in ext["changes"])  # only explicit works go above the register


def test_expanded_study_network_and_readings(hydro):
    m = hydro.get("/api/hydraulic/models/italuis-demo").json()
    assert m["validation"]["ok"] and m["summary"]["junctions"] >= 60
    sectors = {v.get("sector") for v in m["map"].values() if v.get("sector")}
    assert len(sectors) == 6
    a = scenario(hydro, {})
    e = scenario(hydro, {"demand_basis": "efetiva"})
    ra, re_ = a["indicators"]["balance"]["requiredM3"], e["indicators"]["balance"]["requiredM3"]
    assert ra == pytest.approx(285 * 86.4, rel=0.01) and re_ == pytest.approx(712.5 * 86.4, rel=0.01)  # cadastral 285 L/s vs effective 712.5 L/s
    assert a["indicators"]["balance"]["servedVolPct"] == 100 and e["indicators"]["balance"]["servedVolPct"] < 90  # expansion deficit is a legitimate result
    assert all(not any(c["code"] == "risco_ambiental_potencial" for c in s["classes"]) for s in a["sources"].values())
    with engine.connect() as c:
        n, dup, nodes = c.execute(text("""SELECT count(*), count(*) - count(DISTINCT matricula), count(DISTINCT extra->>'no_hidraulico')
            FROM properties WHERE dataset_id = 'italuis-ruas'""")).first()
    assert 20000 <= n <= 30000 and dup == 0 and nodes >= 60  # demand spread over the sectors' nodes, never one node per neighbourhood
