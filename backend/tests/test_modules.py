import math
"""Águas, subterrâneas, operações and análises: parsers, rules, calculations and endpoints on local data only."""
from datetime import date

from shapely.geometry import box
from sqlalchemy import text

from app.analysis import Scenario, run_scenario
from app.db import engine
from app.ground import compute_balance, parse_levels
from app.water import hydro
from app.water.common import touch_source
from app.water.drought import exclusive_bands
from app.water.series import best_by_day, describe, parse_hidroweb, staleness, window

HIDRO = (
    "//  ANA - Agencia Nacional de Aguas\n//  Gerado pelo HidroWeb\n"
    "EstacaoCodigo;NivelConsistencia;Data;Hora;MediaDiaria;MetodoObtencaoVazoes;Maxima;Minima;Media;"
    + ";".join(f"Vazao{d:02d}" for d in range(1, 32)) + ";" + ";".join(f"Vazao{d:02d}Status" for d in range(1, 32)) + "\n"
    # February 2023 consistent: day 2 empty (gap), day 3 is a real zero
    + "33680000;2;01/02/2023;;1;1;;;;10,5;;0" + ";5" * 25 + ";;;" + ";1;0;1" + ";1" * 28 + "\n"
    # the same month raw, with a different value on day 1: consistent wins
    + "33680000;1;01/02/2023;;1;1;;;;99" + ";1" * 30 + ";" + ";1" * 31 + "\n"
)


def test_hidroweb_parser_gaps_zero_and_consistency():
    var, obs = parse_hidroweb(HIDRO.encode("cp1252"))
    assert var == "vazao"
    feb = [o for o in obs if o.consistency == 2]
    assert len(feb) == 28  # only the real days of February, never 31
    assert feb[0].value == 10.5 and feb[1].value is None and feb[2].value == 0.0  # gap stays None, zero stays zero
    best = best_by_day((o.day, o.consistency, o.value) for o in obs)
    assert best[date(2023, 2, 1)] == 10.5  # consistent preferred over raw
    assert best[date(2023, 2, 2)] == 1.0  # raw fills a day the consistent row left empty


def test_series_statistics_and_staleness():
    vals = {date(2020, 1, 1).fromordinal(date(2020, 1, 1).toordinal() + i): float(i % 10) for i in range(400)}
    s, e = window("90d", max(vals))
    st = describe(vals, s, e)
    assert st.days == 90 and st.valid == 90 and st.missing_pct == 0 and st.trend_per_year is None  # short period: no trend
    assert staleness(date(2023, 5, 23), date(2026, 11, 27), 90)["state"] == "defasada"
    assert staleness(None, date(2026, 11, 27), 90)["state"] == "sem-dados"


def test_pfafstetter_relations():
    up = {"cobacia": "7321735", "trecho": {"cocursodag": "732"}}
    down = {"cobacia": "7321119", "trecho": {"cocursodag": "732"}}
    other = {"cobacia": "7348", "trecho": {}}
    assert hydro.relation(up, down)["kind"] == "montante"
    assert hydro.relation(down, up)["kind"] == "jusante"
    assert hydro.relation(other, down)["kind"] == "outro-ramo"
    assert hydro.relation(None, down)["kind"] == "indeterminada"  # never decided by distance


def test_drought_bands_do_not_double_count():
    whole, s0, s1 = box(0, 0, 10, 10), box(0, 0, 6, 10), box(0, 0, 2, 10)
    bands = exclusive_bands({"SI": whole, "S0": s0, "S1": s1})
    assert round(sum(g.area for g in bands.values())) == 100
    assert bands["S0"].area == 40 and bands["S1"].area == 20 and bands["SI"].area == 40


def test_groundwater_balance_needs_components():
    r = compute_balance([{"component": "recarga", "value": 100, "hypothetical": False}])
    assert r["status"] == "indisponivel" and "Bombeamento (volume efetivamente extraído)" in r["missing"]
    r = compute_balance([{"component": k, "value": v, "hypothetical": k == "bombeamento"} for k, v in
                         (("recarga", 100), ("descarga", 60), ("bombeamento", 30))])
    assert r["status"] == "calculado" and r["deltaStorage"] == 10 and r["hypothetical"]


def test_level_file_parser():
    pts = parse_levels(b"data;nivel_m\n01/01/2024;12,5\n2024-02-01;\nxx;3\n")
    assert pts == [(date(2024, 1, 1), 12.5), (date(2024, 2, 1), None)]


def test_scenario_separates_real_and_apparent_losses():
    base = dict(demandLs=1000, growthPct=0, lossIndexPct=40, realLossFraction=0.5, lossReductionPct=50)
    real = run_scenario(Scenario(**base, reduce="reais"))
    apparent = run_scenario(Scenario(**base, reduce="aparentes"))
    assert real["scenario"]["productionLs"] < real["current"]["productionLs"]  # less water to produce
    assert abs(apparent["scenario"]["productionLs"] - apparent["current"]["productionLs"]) < 1e-6  # same water
    assert apparent["effects"]["billedGainLs"] > 0 and apparent["effects"]["waterSavedLs"] == 0
    assert any("não é possível dizer" in c for c in real["conclusions"])  # no reference availability informed


def seed_water():
    with engine.begin() as c:
        for s in ("ana-bho6", "ibge-ufs", "ana-snirh-estacoes", "ana-monitor-secas"):
            touch_source(c, s)
        c.execute(text("""INSERT INTO water_basins (code, level, area_km2, states, ma_share, main_river, source_id, geom, geom_low)
            VALUES ('732', 3, 53103, '{MA}', 1, 'Rio Itapecuru', 'ana-bho6', ST_Multi(ST_MakeEnvelope(-45, -4, -44, -2.5, 4326)),
                    ST_Multi(ST_MakeEnvelope(-45, -4, -44, -2.5, 4326)))"""))
        c.execute(text("""INSERT INTO water_stations (code, name, kind, operating, measures, river, uf, source_id, geom)
            VALUES (33680000, 'CANTANHEDE', 'fluviometrica', true, '{"vazao": {}}', 'RIO ITAPECURU', 'MA', 'ana-snirh-estacoes',
                    ST_SetSRID(ST_MakePoint(-44.38, -3.63), 4326))"""))
        c.execute(text("""INSERT INTO water_drought_maps (id, year, month, name, source_id, imported_at) VALUES (1, 2026, 10, 'Outubro de 2026', 'ana-monitor-secas', now())"""))
        c.execute(text("""INSERT INTO water_drought_areas (map_id, category, geom) VALUES
            (1, 'S1', ST_Multi(ST_MakeEnvelope(-45, -4, -44.5, -2.5, 4326))), (1, 'SI', ST_Multi(ST_MakeEnvelope(-44.5, -4, -44, -2.5, 4326)))"""))


def test_water_endpoints_series_import_and_assessment(client, monkeypatch):
    seed_water()
    b = client.get("/api/water/basins/732").json()
    assert b["name"] == "Bacia do Rio Itapecuru" and b["stations"][0]["n"] == 1
    shares = b["drought"]["latest"]["classes"]
    assert round(shares["S1"]["pct"]) == 50 and round(shares["SI"]["pct"]) == 50  # split, not one class
    r = client.post("/api/water/series/import", files={"file": ("v.csv", HIDRO.encode("cp1252"))})
    assert r.status_code == 200 and r.json()["unknownStations"] == []
    st = client.get("/api/water/stations/33680000").json()
    assert st["series"]["vazao"]["staleness"]["state"] == "defasada"  # 2023 data is never "current"
    s = client.get("/api/water/stations/33680000/series", params={"variable": "vazao", "period": "30d"}).json()
    assert any(v is None for _, v in s["points"])  # the gap is shown as a gap
    monkeypatch.setattr(hydro, "locate", lambda lon, lat: {"cobacia": "7321119" if lat > -3 else "7321735", "level": 7, "trecho": None})
    it = client.post("/api/water/intakes", json={"name": "Teste", "lat": -2.94, "lon": -44.7, "synthetic": True}).json()
    a = client.get(f"/api/water/intakes/{it['id']}/assessment").json()
    rel = {x["code"]: x["relation"]["kind"] for x in a["stations"]}
    assert rel[33680000] == "montante"
    assert any(al["rule"] == "seca-no-ponto" for al in a["diagnosis"]["alerts"])
    assert any(al["rule"] == "sem-operacionais" for al in a["diagnosis"]["alerts"])
    assert client.post("/api/water/intakes", json={"name": "x", "lat": -2.9}).status_code == 422  # never half a position


def test_ops_demo_leak_priority_commercial_and_scenario(client):
    assert client.post("/api/ops/demo").json()["created"] is True
    assert client.post("/api/ops/demo").json()["created"] is False  # idempotent
    lp = client.post("/api/ops/leak-priority", json={"radius_m": 50}).json()
    assert lp["features"] and 0 <= lp["features"][0]["properties"]["score"] <= 100 and "não" in lp["warning"]
    fc = client.get("/api/ops/assets").json()
    assert all(f["properties"]["synthetic"] for f in fc["features"])
    r = client.post("/api/analysis/scenario", json={"demandLs": 500, "lossIndexPct": 30, "capacityLs": 400}).json()
    assert r["scenario"]["capacityUsePct"] > 100 and "acima da capacidade" in r["conclusions"][0]
    pr = client.post("/api/analysis/priorities").json()
    assert pr["areas"][0]["type"] == "setor" and "não um índice de risco" in pr["warning"]


def test_ground_wells_import_and_balance_endpoint(client):
    rows = [{"name": "P1", "lat": -2.5, "lon": -44.2, "depthM": 80, "testFlowM3h": 12}, {"name": "sem posição"}]
    r = client.post("/api/ground/wells/import", json=rows).json()
    assert r["imported"] == 1 and r["rejected"][0]["row"] == 2
    wells = client.get("/api/ground/wells").json()["items"]
    assert wells[0]["test_flow_m3h"] == 12 and wells[0]["origin"] == "proprio"
    b = client.post("/api/ground/balance/components", json={"scope": "basin:732", "component": "recarga", "value": 50, "reference": "Estudo X, 2020"}).json()
    assert b["result"]["status"] == "indisponivel"


def test_ndvi_uses_red_nir_and_drops_cloud(monkeypatch):
    import numpy as np
    import pytest
    from fastapi import HTTPException
    from rio_tiler.models import ImageData

    from app import cbers

    with pytest.raises(HTTPException):
        cbers.ndvi_bbox("-45,-3,-44,-2")  # 1° side: above the NDVI window limit
    red = np.full((1, 2, 2), 1000, "int16")
    nir = np.array([[[3000, 1000], [9000, 1000]]], "int16")
    cm = np.array([[[127, 127], [255, 0]]], "uint8")  # clear, clear, cloud, no data
    bands = {"R": ImageData(red), "N": ImageData(nir), "C": ImageData(cm)}

    class FakeReader:
        def __init__(self, href): self.href = href
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def part(self, *a, **k): return bands[self.href]

    monkeypatch.setattr(cbers, "Reader", FakeReader)
    out = cbers.ndvi_compute({"BAND7": "R", "BAND8": "N", "CMASK": "C"}, (-44.3, -2.6, -44.2, -2.5))
    assert out["coverage"] == {"clear": 0.5, "cloud": 0.25, "noData": 0.25}
    assert out["stats"]["median"] == pytest.approx(0.25)  # NDVI 0.5 and 0.0; the cloudy 0.8 pixel is excluded
    assert out["image"].startswith("data:image/png;base64,")
    # zone polygon covering only the west column: the east pixels (one clear, one no data) leave the indicators
    from shapely.geometry import mapping
    zone = cbers.ndvi_compute({"BAND7": "R", "BAND8": "N", "CMASK": "C"}, (-44.3, -2.6, -44.2, -2.5), mapping(box(-44.3, -2.6, -44.26, -2.5)))
    assert zone["pixels"] == 2 and zone["coverage"] == {"clear": 0.5, "cloud": 0.5, "noData": 0.0}
    assert zone["stats"]["median"] == pytest.approx(0.5)


def test_relation_validation_rules():
    from app.water.api import validate_relation, validate_upstream

    assert hydro.area_check(49900, {"trecho": {"areaUpstreamKm2": 49914}})["status"] == "confere"
    bad = hydro.area_check(329000, {"trecho": {"areaUpstreamKm2": 36.5}})
    assert bad["status"] == "diverge" and bad["errorPct"] < -99
    intake = {"cobacia": "7321119", "trecho": {"distanceM": 312}}
    good = validate_relation({"kind": "montante", "sameCourse": True}, hydro.area_check(49900, {"trecho": {"areaUpstreamKm2": 49914}}), intake)
    assert good["validated"]
    assert not validate_relation({"kind": "montante"}, bad, intake)["validated"]  # gauge snapped to a tributary
    far = validate_relation({"kind": "jusante"}, hydro.area_check(49900, {"trecho": {"areaUpstreamKm2": 49914}}), {"trecho": {"distanceM": 2000}})
    assert not far["validated"] and far["validation"].startswith("relação não validada")
    st = [{"code": 33680000, "name": "CANTANHEDE", "relation": good}]
    assert validate_upstream({"segmentAreaKm2": 52849}, st)["validated"]  # upstream gauge 49 900 km² <= intake 52 849 km²
    assert not validate_upstream({"segmentAreaKm2": 40000}, st)["validated"]  # order contradicts: not confirmed


def test_system_simulation_uses_each_asset_and_the_graph(client):
    from app.system import SimIn, simulate

    assets = [
        {"id": "c", "kind": "captacao", "name": "Captação", "attrs": {"capacidade_nominal_ls": 100, "vazao_outorgada_ls": 90}},
        {"id": "p1", "kind": "poco", "name": "P1", "attrs": {"capacidade_nominal_ls": 20, "capacidade_maxima_ls": 30}},
        {"id": "p2", "kind": "poco", "name": "P2", "attrs": {"capacidade_nominal_ls": 10}},
        {"id": "e", "kind": "eta", "name": "ETA", "attrs": {"capacidade_nominal_ls": 80}},
        {"id": "s1", "kind": "setor", "name": "S1", "attrs": {"consumo_ls": 60, "perdas_reais_pct": 25}},
        {"id": "s2", "kind": "setor", "name": "S2", "attrs": {"consumo_ls": 30, "perdas_reais_pct": 0}},
    ]
    links = [{"id": "l1", "source_id": "c", "target_id": "e", "capacity_ls": None}, {"id": "l2", "source_id": "e", "target_id": "s1", "capacity_ls": None},
             {"id": "l3", "source_id": "e", "target_id": "s2", "capacity_ls": None}, {"id": "l4", "source_id": "p1", "target_id": "s1", "capacity_ls": None},
             {"id": "l5", "source_id": "p2", "target_id": "s2", "capacity_ls": None}]
    a = simulate(assets, links, SimIn())
    assert a["assets"]["c"]["availableLs"] == 90  # limited to the granted flow, not the nominal 100
    assert a["assets"]["s1"]["requiredLs"] == 80  # 60 / (1 - 0.25)
    assert a["totals"]["deficitLs"] == 0 and a["assets"]["e"]["usedLs"] <= 80
    b = simulate(assets, links, SimIn(drought_pct=50, assets={"p2": {"on": False}}))
    assert b["assets"]["c"]["availableLs"] == 45 and b["assets"]["p2"]["availableLs"] == 0
    # equitable rationing: both sectors get the same share first (65 L/s for 110 required)
    assert abs(b["assets"]["s1"]["servedPct"] - b["assets"]["s2"]["servedPct"]) < 1
    assert round(b["totals"]["suppliedLs"]) == 65
    c = simulate(assets, links, SimIn(drought_pct=50, real_loss_reduction_pct=100, assets={"p2": {"on": False}, "p1": {"intensive": True}}))
    assert c["assets"]["p1"]["availableLs"] == 30 and c["assets"]["s1"]["requiredLs"] == 60
    assert any("pressão operacional adicional" in n for n in c["assets"]["p1"]["notes"])
    assert c["totals"]["deficitLs"] < b["totals"]["deficitLs"]
    # P2 is linked only to S2: P1 water never reaches S2 directly
    d = simulate(assets, links, SimIn(assets={"c": {"on": False}}))
    assert d["assets"]["s2"]["suppliedLs"] == 10 and d["assets"]["s1"]["suppliedLs"] == 20


def test_italuis_study_card_edit_and_simulation(client):
    r = client.post("/api/system/italuis").json()
    assert {f["properties"]["kind"] for f in r["assets"]["features"]} >= {"captacao", "poco", "eta", "reservatorio", "setor"}
    assert len(r["links"]["features"]) == 11  # version 4: 6 + 5 links to the new sectors and the planned well
    card = client.get("/api/system/assets/ita-poco-cohama").json()
    assert card["kind"] == "poco" and any(f["key"] == "profundidade_m" for f in card["fields"]) and card["servedSectors"]
    assert not any(f["key"] == "profundidade_m" for f in client.get("/api/system/assets/demo-eta-1").json()["fields"])
    assert client.patch("/api/system/assets/ita-poco-cohama", json={"attrs": {"capacidade_nominal_ls": "-3"}}).status_code == 422
    ed = client.patch("/api/system/assets/ita-poco-cohama", json={"attrs": {"capacidade_nominal_ls": "44,5", "profundidade_m": 160}}).json()
    assert ed["attrs"]["capacidade_nominal_ls"] == 44.5
    assert client.get("/api/system/assets/ita-poco-vinhais").json()["attrs"]["capacidade_nominal_ls"] == 30  # the other well keeps its own value
    assert client.post("/api/system/italuis").json()["assets"]  # idempotent, does not overwrite the edit
    assert client.get("/api/system/assets/ita-poco-cohama").json()["attrs"]["capacidade_nominal_ls"] == 44.5
    b = client.post("/api/system/italuis/simulate", json=r["presets"][1]["body"]).json()
    assert b["totals"]["deficitLs"] > 0 and b["explanation"]["affectedSectors"]
    assert client.get("/api/system/assets/ita-poco-cohama").json()["attrs"]["capacidade_nominal_ls"] == 44.5  # scenario never writes


def test_import_contract_validates_before_writing(client):
    cts = {c["type"]: c for c in client.get("/api/imports/contracts").json()}
    assert {"pocos", "captacoes", "etas", "reservatorios", "setores", "redes", "relacoes", "ocorrencias", "series"} <= set(cts)
    assert [c["name"] for c in cts["pocos"]["columns"]][:4] == ["id_ativo", "nome", "latitude", "longitude"]
    rows = [{"id_ativo": "P-1", "nome": "P1", "latitude": "-2,5", "longitude": "-44,2", "vazao_nominal_ls": "40"},
            {"id_ativo": "P-1", "nome": "dup", "latitude": -2.5, "longitude": -44.2},
            {"id_ativo": "P-3", "nome": "troca", "latitude": -44.2, "longitude": -2.5}]
    v = client.post("/api/imports/pocos/validate", json={"rows": rows}).json()
    assert v["valid"] == 1 and v["invalidRows"] == 2 and any("trocadas" in e["message"] for e in v["errors"])
    assert client.post("/api/imports/pocos/commit", json={"rows": rows}).status_code == 422  # nothing written silently
    ok = client.post("/api/imports/pocos/commit", json={"rows": rows, "skip_invalid": True}).json()
    assert ok["imported"] == 1 and ok["rejectedRows"] == 2
    rel = client.post("/api/imports/relacoes/validate", json={"rows": [{"id_relacao": "R1", "origem_id": "P-1", "destino_id": "NAO-EXISTE", "tipo_conexao": "distribuicao"}]}).json()
    assert rel["valid"] == 0 and "não cadastrado" in rel["errors"][0]["message"]


def test_forecast_backtest_uses_only_past_data():
    from datetime import date, timedelta

    from app.forecast import backtest, monthly_means

    daily = {}
    d = date(2000, 1, 1)
    while d < date(2012, 1, 1):
        daily[d] = 100 + 80 * math.sin((d.month - 1) / 12 * 2 * math.pi) + (d.year - 2000)
        d += timedelta(days=1)
    q = monthly_means(daily)
    rows = backtest(q, 1)
    assert rows and rows[0]["historyMonths"] >= 36
    # changing a future value must not change an earlier forecast
    first = rows[10]
    q2 = dict(q)
    q2[max(q2)] = 1e6
    assert next(r for r in backtest(q2, 1) if r["month"] == first["month"])["ar1"] == first["ar1"]
