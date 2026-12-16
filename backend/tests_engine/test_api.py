"""API v1 of the engine, without PostGIS and without the web app."""

import copy
import csv
import io
import json
import os
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from app import runs
from app.config import settings
from app.headless import app
from ybygis_engine import ribasim

from .test_engine import BACKEND, BASE, EXAMPLE

P = "/api/v1/projects/demo-sintetico"


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "runs_db", str(tmp_path / "runs.sqlite"))
    monkeypatch.setattr(settings, "mode", "local")
    monkeypatch.setattr(settings, "project_tokens", {})
    runs.store.cache_clear()
    with TestClient(app) as c:
        yield c
    runs.store.cache_clear()


def body(**sim):
    b = copy.deepcopy(BASE)
    b["simulation"].update(sim)
    return b


def wait(api, rid, states=("completed", "cancelled", "failed"), path=P, **kw):
    for _ in range(600):
        r = api.get(f"{path}/runs/{rid}", **kw).json()
        if r["state"] in states:
            return r
        time.sleep(0.05)
    raise AssertionError(r)


def all_events(api, rid, after=0, limit=1000):
    out = []
    while True:
        page = api.get(f"{P}/runs/{rid}/events", params={"after": after, "limit": limit}).json()
        out += page["events"]
        after = page["next_cursor"]
        if page["done"]:
            return out


def test_the_same_numbers_by_command_line_events_stream_history_and_export(api, tmp_path):
    rid = api.post(f"{P}/runs", json=BASE).json()["run_id"]
    assert wait(api, rid)["state"] == "completed"
    key = lambda v, when: (when, v["element_kind"], v["element_id"], v["variable"])  # noqa: E731
    ev = all_events(api, rid, limit=7)
    assert [e["sequence"] for e in ev] == list(range(1, len(ev) + 1))
    events = {key(v, e["simulated_at"]): v["value"] for e in ev for v in e.get("values", ())}
    sse = [json.loads(x[6:]) for x in api.get(f"{P}/runs/{rid}/stream").text.splitlines() if x.startswith("data: ")]
    assert sse == ev
    table = {(x["simulated_at"], x["element_kind"], x["element_id"], x["variable"]): x["value"] for x in csv.DictReader(io.StringIO(api.get(f"{P}/runs/{rid}/export.csv").text))}
    assert {k: "" if v is None else repr(v) for k, v in events.items()} == table
    out = tmp_path / "cli.csv"
    subprocess.run([sys.executable, "-m", "ybygis_engine", "run", EXAMPLE, "--db", str(tmp_path / "cli.sqlite"), "--csv", str(out)], cwd=BACKEND, check=True, capture_output=True)
    cli = {(x["simulated_at"], x["element_kind"], x["element_id"], x["variable"]): x["value"] for x in csv.DictReader(io.StringIO(out.read_text(encoding="utf-8")))}
    assert cli == table
    s = api.get(f"{P}/runs/{rid}/series", params={"variable": "flow", "element_id": "t02", "since": "2027-01-01T06:00:00Z", "until": "2027-01-01T04:00:00-03:00"}).json()
    assert [p["simulated_at"][11:16] for p in s["points"]] == ["03:00", "03:15", "03:30", "03:45", "04:00"]
    assert all(p["value"] == events[p["simulated_at"], "link", "t02", "flow"] for p in s["points"])


def test_resume_from_cursor_and_cursor_ahead(api):
    rid = api.post(f"{P}/runs", json=body(duration_s=3600)).json()["run_id"]
    wait(api, rid)
    ev = all_events(api, rid)
    text = api.get(f"{P}/runs/{rid}/stream", headers={"Last-Event-ID": "4"}).text
    assert f"id: {ev[4]['sequence']}\n" == text.splitlines()[0] + "\n"
    r = api.get(f"{P}/runs/{rid}/events", params={"after": 999})
    assert r.status_code == 409 and r.json()["detail"]["resume_from"] == len(ev)
    light = api.get(f"{P}/runs/{rid}/events", params={"values": False}).json()["events"]
    assert all("values" not in e for e in light) and len(light) == len(ev)


def test_instant_pages_and_map(api):
    rid = api.post(f"{P}/runs", json=body(duration_s=3600)).json()["run_id"]
    wait(api, rid)
    whole = api.get(f"{P}/runs/{rid}/instant").json()
    assert whole["simulated_at"] == "2027-01-01T01:00:00-03:00" and whole["total"] == len(whole["values"])
    got, offset = [], 0
    while offset is not None:
        x = api.get(f"{P}/runs/{rid}/instant", params={"variable": ["pressure", "flow"], "offset": offset, "limit": 3}).json()
        got, offset = got + x["values"], x["next_offset"]
    assert got == [v for v in whole["values"] if v["variable"] in ("pressure", "flow")]
    assert api.get(f"{P}/runs/{rid}/instant", params={"at": "2027-01-01T00:07:00-03:00"}).status_code == 404  # never interpolated
    m = api.get(f"{P}/runs/{rid}/map").json()
    assert m["model_revision"] == "r01" and {x["source_id"] for x in m["source_map"]} >= {"0017", "20"}
    assert next(n for n in m["nodes"] if n["id"] == "n17")["coordinates"] == [-39.015, -4.97]


def test_invalid_requests(api):
    b = body()
    del b["network"]["junctions"][1]["elevation_m"]
    r = api.post(f"{P}/runs", json=b)
    assert r.status_code == 422 and r.json()["detail"]["issues"][0]["element_id"] == "n17"
    assert api.post(f"{P}/runs", json=[1]).status_code == 422
    assert api.post("/api/v1/projects/outro/runs", json=BASE).status_code == 422
    assert api.post(f"{P}/validate", json=BASE).json() | {"input_hash": None} == {"ok": True, "issues": [], "input_hash": None}
    assert api.get(f"{P}/runs").json() == []  # nothing was created
    rid = api.post(f"{P}/runs", json=BASE).json()["run_id"]
    r = api.get(f"{P}/runs/{rid}/series", params={"variable": "chlorine", "element_id": "n17"})
    assert r.status_code == 422 and "pressure" in r.json()["detail"]["supported"]
    wait(api, rid)
    assert api.get(f"{P}/runs/{rid}/series", params={"variable": "pressure", "element_id": "nada"}).status_code == 404


def test_idempotency(api):
    h = {"Idempotency-Key": "k1"}
    a, b = api.post(f"{P}/runs", json=BASE, headers=h), api.post(f"{P}/runs", json=BASE, headers=h)
    assert (a.status_code, b.status_code) == (202, 200) and a.json()["run_id"] == b.json()["run_id"]
    assert api.post(f"{P}/runs", json=body(duration_s=3600), headers=h).status_code == 409
    assert len(api.get(f"{P}/runs").json()) == 1


def test_runs_without_subscribers_and_stops_when_cancelled(api):
    rid = api.post(f"{P}/runs", json=body(duration_s=3600 * 24 * 900)).json()["run_id"]
    wait(api, rid, ("running",))
    while not (seen := api.get(f"{P}/runs/{rid}").json())["last_confirmed_at"]:
        time.sleep(0.02)
    api.post(f"{P}/runs/{rid}/cancel")
    r = wait(api, rid)
    assert r["state"] == "cancelled" and r["partial"] and r["last_confirmed_at"] >= seen["last_confirmed_at"]
    n = len(api.get(f"{P}/runs/{rid}/series", params={"variable": "pressure", "element_id": "n17"}).json()["points"])
    assert 0 < n < 24 * 4 * 900
    assert api.post(f"{P}/runs/{rid}/cancel").json()["state"] == "cancelled"


def test_projects_are_isolated(api, monkeypatch):
    monkeypatch.setattr(settings, "project_tokens", {"demo-sintetico": "segredo-a", "outro": "segredo-b"})
    a, b = {"Authorization": "Bearer segredo-a"}, {"Authorization": "Bearer segredo-b"}
    assert api.post(f"{P}/runs", json=BASE).status_code == 401
    assert api.post(f"{P}/runs", json=BASE, headers=b).status_code == 401
    rid = api.post(f"{P}/runs", json=BASE, headers=a).json()["run_id"]
    wait(api, rid, headers=a)
    for path in ("", "/input", "/map", "/events", "/stream", "/instant", "/export.csv", "/series?variable=pressure&element_id=n17"):
        assert api.get(f"{P}/runs/{rid}{path}", headers=a).status_code == 200, path
        assert api.get(f"{P}/runs/{rid}{path}").status_code == 401, path
        assert api.get(f"/api/v1/projects/outro/runs/{rid}{path}", headers=b).status_code == 404, path  # its own token, another project's run
    assert api.post(f"/api/v1/projects/outro/runs/{rid}/cancel", headers=b).status_code == 404
    monkeypatch.setattr(settings, "mode", "publico")
    assert api.get("/api/v1/projects/sem-token/runs").status_code == 401
    assert api.get(f"{P}/runs", headers=a).status_code == 200


def test_compare_shows_inputs_and_differences(api):
    alt = body()
    alt["scenario_id"] = "demanda-maior"
    alt["network"]["junctions"][1]["demand_ls"] = 8
    a, b = (api.post(f"{P}/runs", json=x).json()["run_id"] for x in (BASE, alt))
    wait(api, a), wait(api, b)
    r = api.get(f"{P}/compare", params={"base": a, "alternative": b, "variable": "requested_volume", "element_id": "n17"}).json()
    assert {"field": "network.junctions.n17.demand_ls", "base": 6.0, "alternative": 8.0} in r["input_differences"]
    assert r["warnings"] == [] and len(r["points"]) == 97
    assert r["points"][0]["difference"] is None and r["points"][1]["difference"] == pytest.approx(2 * 0.5 * 0.9)  # 2 L/s × 0.5 × 900 s
    short = api.post(f"{P}/runs", json=body(duration_s=3600)).json()["run_id"]
    wait(api, short)
    assert "different_period" in api.get(f"{P}/compare", params={"base": a, "alternative": short, "variable": "pressure", "element_id": "n17"}).json()["warnings"]


LONG = {"duration_s": 60 * 86400, "output_interval_s": 900}


def running(api):
    rid = api.post(f"{P}/runs", json=body(**LONG)).json()["run_id"]
    while not api.get(f"{P}/runs/{rid}").json()["last_confirmed_at"]:
        time.sleep(0.02)
    return rid


def test_a_crash_of_the_engine_process_fails_its_run_and_only_that(api):
    rid = running(api)
    for p in list(runs._pool._processes.values()):
        p.kill()
    r = wait(api, rid)
    assert r["state"] == "failed" and r["partial"] and r["errors"][0]["code"] == "engine_process"
    assert wait(api, api.post(f"{P}/runs", json=BASE).json()["run_id"])["state"] == "completed"  # the server goes on


def test_stopping_the_server_keeps_the_confirmed_part(api):
    rid = running(api)
    runs.stop()
    r = api.get(f"{P}/runs/{rid}").json()
    assert r["state"] == "failed" and r["partial"] and r["errors"][0]["code"] == "interrupted"
    runs.start()


def test_a_client_may_follow_only_some_variables(api):
    rid = api.post(f"{P}/runs", json=body(duration_s=3600)).json()["run_id"]
    wait(api, rid)
    full, some = all_events(api, rid), api.get(f"{P}/runs/{rid}/events", params={"variable": ["flow", "pressure"], "limit": 1000}).json()["events"]
    assert [e["sequence"] for e in some] == [e["sequence"] for e in full]
    for a, b in zip(full, some):
        assert [v for v in a.get("values", ()) if v["variable"] in ("flow", "pressure")] == b.get("values", [])
    assert api.get(f"{P}/runs/{rid}/stream", params={"variable": "nada"}).status_code == 422


@pytest.mark.skipif(not ribasim.library(), reason="YBY_RIBASIM_HOME sem o Ribasim")
def test_the_source_by_the_api_is_the_one_of_the_engine(api, tmp_path):
    """Ribasim runs in a child of the engine process of the server: same numbers as without the server, by cursor, summary and export."""
    from ybygis_engine.runner import execute
    from ybygis_engine.store import Store

    from .test_source import const, entry
    assert api.get("/api/v1/engine").json()["source_engine"]["available"]
    req = entry(evaporation_mm_day=const(5), limits=[{"below_hm3": 19.99, "max_ls": 4}])
    rid = api.post(f"{P}/runs", json=req.model_dump(mode="json")).json()["run_id"]
    r = wait(api, rid)
    assert r["state"] == "completed", r["errors"]
    local = Store(str(tmp_path / "local.sqlite"))
    other = local.create(req)[0]["run_id"]
    assert execute(local, "demo-sintetico", other) == "completed"
    read = lambda v: [p["value"] for p in api.get(f"{P}/runs/{rid}/series", params={"variable": v, "element_id": "S"}).json()["points"]]  # noqa: E731
    for v in ("source_volume", "source_limit", "source_supply_volume"):
        assert read(v) == [p["value"] for p in local.series("demo-sintetico", other, v, "S")["points"]]
    # a client that comes back in the middle gets the rest of the same series
    values = lambda es: [x["value"] for e in es for x in e.get("values", []) if x["variable"] == "source_volume"]  # noqa: E731
    whole = all_events(api, rid)
    cut = len(whole) // 2
    assert values(whole) == read("source_volume") == values(whole[:cut]) + values(all_events(api, rid, after=whole[cut - 1]["sequence"]))
    b = api.get(f"{P}/runs/{rid}/summary").json()["rows"][0]["source_balance"]
    assert b["final_m3"] == read("source_volume")[-1] * 1e6
    c = api.get(f"{P}/compare/summary", params={"base": rid, "alternative": rid}).json()["rows"][0]
    assert c["values"]["source_volume"]["difference"] == 0 and c["source_balance"]["base"] == b
