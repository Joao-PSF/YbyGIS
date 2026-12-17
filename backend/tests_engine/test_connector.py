"""Connector between a register and the engine, against a real server on loopback (same synthetic data as the GIS checks)."""

import copy
import hashlib
import importlib.util
import json
import os
import sqlite3
import sys
import threading
import time
from types import SimpleNamespace

import pytest
import uvicorn

from app import runs
from app.config import settings
from app.headless import app

from .test_engine import BACKEND, BASE

CONNECTORS = os.path.join(BACKEND, "..", "connectors")
sys.path[:0] = [CONNECTORS, os.path.join(CONNECTORS, "examples")]
import cadastro_sintetico  # noqa: E402
import ybygis_link as Y  # noqa: E402


@pytest.fixture(scope="module")
def url(tmp_path_factory):
    old = settings.runs_db, settings.mode, settings.project_tokens
    settings.runs_db, settings.mode, settings.project_tokens = str(tmp_path_factory.mktemp("api") / "runs.sqlite"), "local", {}
    runs.store.cache_clear()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    t = threading.Thread(target=server.run)
    t.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    t.join()
    settings.runs_db, settings.mode, settings.project_tokens = old
    runs.store.cache_clear()


@pytest.fixture()
def ctx(tmp_path, url):
    cadastro_sintetico.create(str(tmp_path / "cadastro.gpkg"))
    with open(os.path.join(CONNECTORS, "examples", "config.json"), encoding="utf-8") as f:
        cfg = {**json.load(f), "register": str(tmp_path / "cadastro.gpkg")}
    return SimpleNamespace(cfg=cfg, dir=tmp_path, register=Y.Register(cfg["register"]), api=Y.Client(url, "demo-sintetico"))


def follow(ctx, rid, name="r.gpkg"):
    r = Y.Results(str(ctx.dir / name), ctx.cfg, ctx.register, ctx.api, rid)
    out = r.follow(pause=0.02)
    r.close()
    return out


def test_results_join_the_right_assets(ctx):
    before = hashlib.sha256(open(ctx.cfg["register"], "rb").read()).hexdigest()
    rid = ctx.api.json("/runs", BASE)["run_id"]
    rep = follow(ctx, rid)
    assert rep["state"] == "completed" and rep["instants"] == 97
    assert {x["layer"]: (x["associated"], x["without_model"], x["errors"]) for x in rep["layers"]} == {"nos": (4, 0, []), "reservatorios": (2, 0, []), "trechos": (5, 1, [])}
    c = sqlite3.connect(ctx.dir / "r.gpkg")
    got = lambda layer, col, sid: [v for v, in c.execute(f"SELECT {col} FROM {layer}_tempo WHERE source_id=? ORDER BY simulated_at", (sid,))]  # noqa: E731
    api = lambda v, e: [p["value"] for p in ctx.api.json(f"/runs/{rid}/series?variable={v}&element_id={e}")["points"]]  # noqa: E731
    assert got("nos", "pressure_mca", "0017") == api("pressure", "n17")
    assert got("trechos", "flow_ls", "0017") == api("flow", "t03")  # same id, another layer
    assert got("trechos", "flow_ls", "17") == [-x for x in api("flow", "t05")]  # 17 is not 0017, and it is drawn backwards
    assert got("trechos", "flow_ls", "20") == api("flow", "t04")  # split: what enters part 1
    assert got("trechos", "velocity_m_s", "20") == [max(a, b) for a, b in zip(api("velocity", "t04"), api("velocity", "t06"))]
    assert got("reservatorios", "level_m", "R-2") == api("level", "r02") and got("reservatorios", "level_m", "R-1") == [None] * 97
    assert c.execute("SELECT simulated_at, local_time FROM nos_tempo ORDER BY 1 LIMIT 1").fetchone() == ("2027-01-01T03:00:00.000Z", "2027-01-01T00:00:00-03:00")
    assert hashlib.sha256(open(ctx.cfg["register"], "rb").read()).hexdigest() == before  # the official base is untouched
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        ctx.register.c.execute("DELETE FROM nos")


def test_results_arrive_during_the_run_and_resume_without_gaps(ctx):
    req = copy.deepcopy(BASE)
    req["simulation"]["duration_s"] = 60 * 86400
    rid = ctx.api.json("/runs", req)["run_id"]
    r = Y.Results(str(ctx.dir / "r.gpkg"), ctx.cfg, ctx.register, ctx.api, rid)
    states = []

    def stop(_):
        states.append(ctx.api.json(f"/runs/{rid}")["state"])
        if len(states) == 5:
            raise KeyboardInterrupt  # the connector is closed by the user

    with pytest.raises(KeyboardInterrupt):
        r.follow(stop, 0.02)
    assert states[:2] == ["running"] * 2
    reader = sqlite3.connect(ctx.dir / "r.gpkg")  # the GIS, while the run goes on
    assert reader.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert reader.execute("SELECT count(DISTINCT simulated_at) FROM nos_tempo").fetchone()[0] == 5
    reader.close()
    r.c.close()
    assert follow(ctx, rid)["instants"] == 60 * 96 + 1
    c = sqlite3.connect(ctx.dir / "r.gpkg")
    assert c.execute("SELECT min(n), max(n) FROM (SELECT count(*) n FROM nos_resultado GROUP BY simulated_at)").fetchone() == (4, 4)


def test_refuses_what_it_cannot_associate(ctx):
    rid = ctx.api.json("/runs", BASE)["run_id"]
    ctx.cfg["model_revision"] = "r02"
    with pytest.raises(Y.LinkError, match="revisão r01"):
        follow(ctx, rid)
    ctx.cfg["model_revision"] = "r01"
    follow(ctx, rid)
    other = ctx.api.json("/runs", BASE)["run_id"]
    with pytest.raises(Y.LinkError, match="não é desta execução"):
        follow(ctx, other)
    w = sqlite3.connect(ctx.cfg["register"])
    with w:
        w.execute("DELETE FROM nos WHERE codigo='0018'")
    assert follow(ctx, rid, "b.gpkg")["layers"][0]["errors"][0]["source_id"] == "0018"
    with w:
        w.execute("UPDATE nos SET codigo='0017' WHERE codigo='0019'")
    w.close()
    with pytest.raises(Y.LinkError, match="repetido"):
        follow(ctx, rid, "c.gpkg")


def mapped(cfg):
    """The field mapping of the same register, to build the model from it."""
    num = lambda f, unit=None, **k: {"field": f, **({"unit": unit} if unit else {}), **k}  # noqa: E731
    return {**cfg, "start": BASE["start"], "simulation": BASE["simulation"], "network": {"patterns": BASE["network"]["patterns"]}, "layers": [
        {"layer": "nos", "id": "codigo", "role": "junctions", "fields": {"elevation_m": num("cota"), "demand_ls": num("consumo_m3h", "m3/h"), "pattern": {"value": "consumo"}}},
        {"layer": "reservatorios", "id": "codigo", "role": "reservoirs", "fields": {"head_m": num("cota")}},
        {"layer": "trechos", "id": "codigo", "role": "pipes", "ends": {"from": "no_ini", "to": "no_fim"},
         "fields": {"length_m": num("extensao"), "diameter_mm": num("dn_mm"), "roughness": {"value": 120}}}]}


def test_model_from_the_register(ctx):
    req = Y.build_request(mapped(ctx.cfg), ctx.register)
    j = next(x for x in req["network"]["junctions"] if x["id"] == "J-0017")
    assert j["demand_ls"] == pytest.approx(6) and (j["x"], j["y"]) == (-39.015, -4.97)
    p = {x["id"]: x for x in req["network"]["pipes"]}
    assert p["P-20"]["vertices"] == [(-39.012, -4.97)] and p["P-17"]["from_node"] == "J-0019"
    assert req["crs"] == "EPSG:4326" and len(req["source_map"]) == 12
    assert ctx.api.json("/validate", req)["ok"]
    rid = ctx.api.json("/runs", req)["run_id"]
    assert [x["associated"] for x in follow(ctx, rid)["layers"]] == [4, 2, 6]


def test_register_problems_name_the_asset(ctx):
    w = sqlite3.connect(ctx.cfg["register"])
    with w:
        w.execute("UPDATE nos SET cota=NULL WHERE codigo='0018'")
        w.execute("UPDATE trechos SET no_fim='0099' WHERE codigo='20'")
        w.execute("INSERT INTO reservatorios (geom, codigo, cota) SELECT geom, '0001', 1 FROM reservatorios LIMIT 1")  # same id as a node
    w.close()
    with pytest.raises(Y.LinkError) as e:
        Y.build_request(mapped(ctx.cfg), ctx.register)
    got = {(i["layer"], i["source_id"], i["field"]) for i in e.value.issues}
    assert got == {("nos", "0018", "cota"), ("trechos", "20", "no_fim"), ("trechos", "1", "no_fim"), ("trechos", "2", "no_ini"), ("trechos", "0017", "no_ini")}


def test_connector_needs_only_the_standard_library():
    src = open(Y.__file__, encoding="utf-8").read()
    import ast

    names = {(n.module if isinstance(n, ast.ImportFrom) else a.name).split(".")[0] for n in ast.walk(ast.parse(src)) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
    assert names <= set(sys.stdlib_module_names)
    assert importlib.util.find_spec("arcpy") is None or "arcpy" not in names


def test_geometry_round_trip_and_open_by_gdal(ctx):
    import pyogrio

    assert Y.points(Y.blob([(1, 2)], 4326)) == [(1, 2)] and Y.points(Y.blob([(1, 2), (3, 4), (5, 6)], 4326)) == [(1, 2), (3, 4), (5, 6)]
    rid = ctx.api.json("/runs", BASE)["run_id"]
    follow(ctx, rid)
    info = pyogrio.read_info(ctx.dir / "r.gpkg", layer="trechos_tempo")
    assert info["crs"] == "EPSG:4326" and info["features"] == 97 * 5 and info["geometry_type"] == "LineString"
    assert dict(zip(info["fields"], info["dtypes"]))["simulated_at"].startswith("datetime64")


def test_sources_outside_the_network_and_transfers_have_their_own_columns():
    """A lake and a pipeline that exist only in the balance bind to their features without the variables of nodes and links."""
    from ybygis_engine.epanet import CAPABILITIES
    run_map = {"nodes": [{"id": "S", "type": "reservoir"}, {"id": "R", "type": "reservoir"}], "links": [], "sources": [{"id": "S", "in_network": True}, {"id": "A1", "in_network": False}], "transfers": [{"id": "T"}], "rivers": [{"id": "R"}],
               "source_map": [{"source": "c", "layer": la, "source_id": el, "element_kind": kind, "element_id": el, "part": 1} for la, kind, el in (("rede", "node", "S"), ("rios", "node", "R"), ("acudes", "node", "A1"), ("adutoras", "link", "T"))]}

    def variables(layer, el):
        register = SimpleNamespace(geometry=lambda _: "POINT", rows=lambda *_: [(el, b"", {})])
        return set(Y.Layer({"source": "c"}, {"layer": layer, "id": "id"}, register, run_map, CAPABILITIES["variables"]).variables)

    assert {"head", "withdrawal", "source_volume"} <= variables("rede", "S")
    assert {"head", "withdrawal", "river_level", "river_limit"} <= (river := variables("rios", "R")) and not any(v.startswith("source_") for v in river)
    assert variables("acudes", "A1") == {v for v in CAPABILITIES["variables"] if v.startswith("source_")}
    assert variables("adutoras", "T") == {v for v in CAPABILITIES["variables"] if v.startswith("transfer_")}
