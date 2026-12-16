"""Projects, conditions of a scenario and period indicators of the API used by the web app."""

import copy

import pytest

from .test_api import P, api, body, wait  # noqa: F401

BALANCE = {  # one node fed by a reservoir: 10 L/s in the first day, 20 L/s in the second, so every volume is known by hand
    "schema_version": "1.0", "project_id": "demo-sintetico", "system_id": "s", "model_revision": "r01", "scenario_id": "base", "start": "2027-01-31T00:00:00-03:00", "crs": "EPSG:31984",
    "network": {"format": "structured", "junctions": [{"id": "a", "elevation_m": 0, "demand_ls": 10, "pattern": "p", "x": 500000, "y": 9450000}, {"id": "b", "elevation_m": 0, "x": 500100, "y": 9450000}],
                "reservoirs": [{"id": "r", "head_m": 50, "x": 500200, "y": 9450000}],
                "pipes": [{"id": "t1", "from_node": "r", "to_node": "b", "length_m": 100, "diameter_mm": 300, "roughness": 120}, {"id": "t2", "from_node": "b", "to_node": "a", "length_m": 100, "diameter_mm": 300, "roughness": 120}],
                "patterns": {"p": [1, 2]}},
    "simulation": {"duration_s": 172800, "hydraulic_step_s": 3600, "output_interval_s": 3600, "pattern_step_s": 86400, "demand_model": "PDA", "minimum_pressure_mca": 0, "required_pressure_mca": 10}}


def start(api, b):  # noqa: F811
    r = api.post(f"{P}/runs", json=b)
    assert r.status_code == 202, r.text
    assert wait(api, r.json()["run_id"])["state"] == "completed"
    return r.json()["run_id"]


def test_a_project_is_created_saved_and_listed_without_running_anything(api):  # noqa: F811
    assert api.get("/api/v1/projects").json() == []
    assert api.put(P, json={"name": "Meu sistema", "new": True}).json()["elements"] is None
    assert api.put(P, json={"name": "Outro", "new": True}).status_code == 409
    p = api.put(P, json={"name": "Meu sistema", "input": BALANCE}).json()
    assert p["elements"]["crs"] == "EPSG:4326" and p["elements"]["nodes"][0]["coordinates"] == pytest.approx([-39.0, -4.976], abs=0.01)  # UTM 24S, central meridian
    bad = copy.deepcopy(BALANCE)
    bad["network"]["pipes"][0]["from_node"] = "nada"
    assert api.put(P, json={"name": "Meu sistema", "input": bad}).status_code == 422
    assert api.put(P, json={"name": "Meu sistema", "input": {**BALANCE, "crs": "EPSG:999999"}}).status_code == 422
    assert api.get(P).json()["input_hash"] == p["input_hash"]  # a refused input never replaces the saved one
    assert api.get("/api/v1/projects").json() == [{"project_id": "demo-sintetico", "name": "Meu sistema", "has_model": 1, "runs": None, "last_run_at": None}]


def test_full_cycle_base_change_alternative_and_back_makes_two_runs(api):  # noqa: F811
    saved = api.put(P, json={"name": "Ciclo", "input": BALANCE}).json()
    base = start(api, BALANCE)
    assert api.get(f"{P}/runs/{base}").json()["input_hash"] == saved["input_hash"]
    changed = {**BALANCE, "changes": [{"element_kind": "node", "element_id": "a", "field": "demand_ls", "value": 15}]}
    assert api.post(f"{P}/validate", json=changed).json()["input_hash"] != saved["input_hash"]  # the result on screen is of another version
    alt = start(api, changed)
    c = api.get(f"{P}/compare/summary", params={"base": base, "alternative": alt, "period": "day"}).json()
    assert c["warnings"] == [] and c["input_differences"] == [{"field": "changes.node:a.demand_ls", "base": None, "alternative": 15.0}]
    assert [x["values"]["served_volume"]["difference"] for x in c["rows"]] == pytest.approx([432, 864], rel=1e-5)  # 5 and 10 L/s during a day
    for path in (f"runs/{base}/instant", f"runs/{base}/summary", f"runs/{base}/export.csv", f"runs/{alt}/map?crs=EPSG:4326", "runs"):
        assert api.get(f"{P}/{path}").status_code == 200
    runs = api.get(f"{P}/runs").json()
    assert len(runs) == 2 and {r["scenario_id"] for r in runs} == {"base"}  # reading and exporting never calculate


def test_indicators_by_period_match_the_hand_balance(api):  # noqa: F811
    rid = start(api, BALANCE)
    total = api.get(f"{P}/runs/{rid}/summary").json()["rows"]
    assert len(total) == 1 and total[0]["requested_volume"] == pytest.approx(2592) and total[0]["withdrawn_volume"] == pytest.approx(2592, rel=1e-5)  # 864 + 1728 m3; EPANET's own convergence is 1e-3
    assert total[0]["service"] == pytest.approx(100) and total[0]["deficit_volume"] == pytest.approx(0, abs=1e-6) and total[0]["interruption"] == 0
    days = api.get(f"{P}/runs/{rid}/summary", params={"period": "day"}).json()["rows"]
    assert [x["requested_volume"] for x in days] == pytest.approx([864, 1728]) and [x["hours"] for x in days] == [24, 24]
    months = api.get(f"{P}/runs/{rid}/summary", params={"period": "month"}).json()["rows"]
    assert [x["until"][:10] for x in months] == ["2027-02-01", "2027-02-02"]  # 31 January and 1 February, in the time zone of the start
    assert months[0]["minimum_pressure_at"]["element_id"] == "a"


def test_interruption_is_weighted_and_undefined_for_demand_driven_runs(api):  # noqa: F811
    b = copy.deepcopy(BALANCE)
    b["network"]["junctions"].append({"id": "alto", "elevation_m": 60, "demand_ls": 10, "pattern": "p"})  # above the source: never served
    b["network"]["pipes"].append({"id": "t3", "from_node": "b", "to_node": "alto", "length_m": 10, "diameter_mm": 300, "roughness": 120})
    x = api.get(f"{P}/runs/{start(api, b)}/summary").json()["rows"][0]
    assert x["service"] == pytest.approx(50, abs=0.1) and x["interruption"] == pytest.approx(24, abs=0.1)  # half of the demand, 48 h
    assert (x["interrupted_nodes"], x["demand_nodes"]) == (1, 2) and x["minimum_pressure"] < 0
    b["simulation"]["demand_model"] = "DDA"
    x = api.get(f"{P}/runs/{start(api, b)}/summary").json()["rows"][0]
    assert x["service"] is None and x["deficit_volume"] is None and x["interruption"] is None  # that method delivers everything by construction


@pytest.mark.parametrize("change,code", [
    (("link", "t9", "status", 0), "change_unknown_element"), (("link", "t1", "demand_ls", 1), "change_not_applicable"), (("link", "t1", "status", 2), "change_value"),
    (("link", "t1", "diameter_mm", 0), "change_value"), (("node", "r02", "init_level_m", 99), "epanet_")])
def test_conditions_that_do_not_fit_are_refused(api, change, code):  # noqa: F811
    b = {**body(), "changes": [dict(zip(("element_kind", "element_id", "field", "value"), change))]}
    if change[1] == "t1" or change[1] == "t9":
        b["changes"][0]["element_id"] = {"t1": "t01", "t9": "t99"}[change[1]]
    r = api.post(f"{P}/validate", json=b)
    assert r.status_code == 422 and r.json()["detail"]["issues"][0]["code"].startswith(code), r.text


def test_a_condition_gives_the_same_result_as_editing_the_network(api):  # noqa: F811
    edited = body()
    next(p for p in edited["network"]["pipes"] if p["id"] == "t03")["diameter_mm"] = 100
    a = start(api, {**body(), "changes": [{"element_kind": "link", "element_id": "t03", "field": "diameter_mm", "value": 100}]})
    b = start(api, edited)
    q = {"variable": "pressure"}
    assert api.get(f"{P}/runs/{a}/instant", params=q).json()["values"] == api.get(f"{P}/runs/{b}/instant", params=q).json()["values"]


def test_export_follows_the_interval_on_screen(api):  # noqa: F811
    rid = start(api, BALANCE)
    q = {"variable": "served_volume", "since": "2027-02-01T01:00:00-03:00", "until": "2027-02-02T00:00:00-03:00"}
    rows = api.get(f"{P}/runs/{rid}/export.csv", params=q).text.splitlines()[1:]
    assert len(rows) == 24 * 2 and sum(float(r.split(",")[5]) for r in rows) == pytest.approx(1728, rel=1e-5)


def test_public_mode_lists_only_what_the_token_opens(api, monkeypatch):  # noqa: F811
    from app.config import settings
    api.put(P, json={"name": "Privado", "input": BALANCE})
    monkeypatch.setattr(settings, "mode", "publico")
    assert api.get("/api/v1/projects").json() == [] and api.get(P).status_code == 401
    monkeypatch.setattr(settings, "project_tokens", {"demo-sintetico": "t"})
    assert api.get("/api/v1/projects").json() == [] and len(api.get("/api/v1/projects", headers={"Authorization": "Bearer t"}).json()) == 1
