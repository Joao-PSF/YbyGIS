import morecantile
import pytest
from sqlalchemy import text

TMS = morecantile.tms.get("WebMercatorQuad")


def tile_url(z, lon=-44.25, lat=-2.51):
    t = TMS.tile(lon, lat, z)
    return f"/api/datasets/ds1/tiles/{t.z}/{t.x}/{t.y}.pbf"

SQUARE = {"type": "Polygon", "coordinates": [[[-44.26, -2.52], [-44.24, -2.52], [-44.24, -2.50], [-44.26, -2.50], [-44.26, -2.52]]]}


def rec(m, lon=-44.25, lat=-2.51, **kw):
    return {"matricula": m, "lat": lat, "lon": lon, "cat": kw.pop("cat", "RESIDENCIAL"), **kw}


def make_dataset(client, records, id="ds1", **kw):
    r = client.post("/api/datasets", json={"id": id, "name": "Base teste", "source": "arquivo", "records": records, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_health(client):
    r = client.get("/api/health").json()
    assert r["database"] is True and r["postgis"]


def test_dataset_create_counts_and_meta(client):
    ds = make_dataset(client, [rec("1"), rec("2"), {"matricula": "3", "lat": None, "lon": None, "cat": "COMERCIAL"}])
    assert ds["remote"] == {"count": 3, "noGeo": 1, "rev": 2}
    r = client.patch("/api/datasets/ds1", json={"name": "Renomeada", "colorMode": "unica", "visible": False}).json()
    assert (r["name"], r["colorMode"], r["visible"]) == ("Renomeada", "unica", False)
    assert client.post("/api/datasets", json={"id": "ds1", "name": "x"}).status_code == 409


def test_records_merge_and_replace(client):
    make_dataset(client, [rec("1", consumo=10), rec("2")])
    r = client.post("/api/datasets/ds1/records", json={"mode": "merge", "records": [rec("2", consumo=99), rec("3")]}).json()
    assert r["remote"]["count"] == 3
    assert client.get("/api/properties/ds1/2").json()["consumo"] == 99
    assert client.get("/api/properties/ds1/1").json()["consumo"] == 10  # untouched by merge
    r = client.post("/api/datasets/ds1/records", json={"mode": "replace", "records": [rec("9")]}).json()
    assert r["remote"]["count"] == 1
    assert client.get("/api/properties/ds1/1").status_code == 404


def test_property_card_omits_missing_fields(client):
    make_dataset(client, [rec("77", economias=2, extra={"bairro": "Cohama"})])
    p = client.get("/api/properties/ds1/77").json()
    assert p == {"datasetId": "ds1", "lat": -2.51, "lon": -44.25, "matricula": "77", "cat": "RESIDENCIAL", "economias": 2, "extra": {"bairro": "Cohama"}}


def test_search_by_prefix_bbox_category_and_escaping(client):
    make_dataset(client, [rec("1001"), rec("1002", cat="COMERCIAL"), rec("2001", lon=-44.0), rec("10%x")])
    q = lambda **p: client.get("/api/properties", params=p).json()
    assert [i["matricula"] for i in q(q="100")["items"]] == ["1001", "1002"]
    assert q(q="10%")["total"] == 1  # % is literal, not a wildcard
    assert q(cat="COMERCIAL")["total"] == 1
    assert q(bbox="-44.1,-2.6,-43.9,-2.4")["items"][0]["matricula"] == "2001"
    assert q(limit=2, offset=0)["total"] == 4 and len(q(limit=2)["items"]) == 2
    assert client.get("/api/properties", params={"bbox": "x"}).status_code == 400


def test_upsert_single_property(client):
    make_dataset(client, [rec("1")])
    r = client.put("/api/properties/ds1/1", json=rec("1", situacao="ATIVA"))
    assert r.json()["situacao"] == "ATIVA"
    assert client.put("/api/properties/ds1/1", json=rec("2")).status_code == 400


def test_zone_crud_and_validation(client):
    z = {"name": "Zona 01", "color": "#3b82f6", "visible": True, "version": 1, "geometry": SQUARE}
    assert client.put("/api/zones/z1", json=z).json()["geometry"]["type"] == "Polygon"
    z2 = client.put("/api/zones/z1", json={**z, "name": "Centro", "version": 2}).json()
    assert (z2["name"], z2["version"]) == ("Centro", 2)
    assert [x["id"] for x in client.get("/api/zones").json()] == ["z1"]
    bad = {**z, "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 0]]]}}
    assert client.put("/api/zones/z2", json=bad).status_code == 422
    assert client.delete("/api/zones/z1").status_code == 204
    assert client.get("/api/zones/z1").status_code == 404


def test_zone_stats_latest_competencia(client):
    # mirrors importer.test.ts: sums use only the most recent competência
    make_dataset(
        client,
        [
            rec("1", consumo=10, faturamento=100, competencia="03/2025", economias=1),
            rec("2", consumo=20, faturamento=200, competencia="2025-04", economias=2, cat="COMERCIAL"),
            rec("3", consumo=5, competencia="202504"),
            rec("4", lon=-44.0),  # outside the zone
        ],
    )
    client.put("/api/zones/z1", json={"name": "Z", "color": "#fff", "geometry": SQUARE})
    st = client.get("/api/zones/z1/stats").json()
    assert st["total"] == 3 and st["economias"] == 3
    assert st["byCat"]["RESIDENCIAL"] == 2 and st["byCat"]["COMERCIAL"] == 1
    assert st["consumo"] == {"value": 25, "competencia": "202504", "mixed": True}
    assert st["faturamento"] == {"value": 200, "competencia": "202504", "mixed": True}
    assert client.get("/api/zones/stats").json()["z1"]["total"] == 3
    page = client.get("/api/zones/z1/properties", params={"limit": 2}).json()
    assert page["total"] == 3 and len(page["items"]) == 2


def test_zone_stats_without_data(client):
    client.put("/api/zones/z1", json={"name": "Z", "color": "#fff", "geometry": SQUARE})
    st = client.get("/api/zones/z1/stats").json()
    assert st["total"] == 0 and st["consumo"] is None and st["economias"] is None


def test_vector_tiles(client):
    make_dataset(client, [rec(str(i), lon=-44.25 + i * 1e-4) for i in range(20)])
    # z16 tile containing -44.25,-2.51 and a far away tile
    near = client.get(tile_url(16))
    assert near.status_code == 200 and near.headers["content-type"] == "application/vnd.mapbox-vector-tile"
    assert len(near.content) > 50
    assert client.get("/api/datasets/ds1/tiles/16/0/0.pbf").content == b""
    clustered = client.get(tile_url(10)).content
    assert b"point_count" in clustered
    # scope "zonas": nothing outside the listed zones
    assert client.get(tile_url(16), params={"zones": ""}).content == b""
    client.put("/api/zones/z1", json={"name": "Z", "color": "#fff", "geometry": SQUARE})
    assert len(client.get(tile_url(16), params={"zones": "z1:1"}).content) > 50
    assert client.get("/api/datasets/ds1/tiles/3/99/0.pbf").status_code == 400


def test_dataset_records_paging_and_delete(client):
    make_dataset(client, [rec(str(i)) for i in range(7)])
    assert len(client.get("/api/datasets/ds1/records", params={"limit": 5}).json()) == 5
    assert len(client.get("/api/datasets/ds1/records", params={"limit": 5, "offset": 5}).json()) == 2
    assert client.delete("/api/datasets/ds1").status_code == 204
    assert client.get("/api/properties").json()["total"] == 0  # cascade


def test_layers_roundtrip(client):
    fc = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "geometry": SQUARE, "properties": {"nome": "Cohama"}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-44.25, -2.51]}, "properties": None},
            {"type": "Feature", "geometry": None, "properties": {}},  # ignored, like the client importer
        ],
    }
    r = client.post("/api/layers", json={"id": "l1", "name": "Bairros", "data": fc})
    assert r.status_code == 201 and r.json()["features"] == 2
    gj = client.get("/api/layers/l1/geojson").json()
    assert gj["features"][0]["properties"] == {"nome": "Cohama"} and gj["features"][1]["geometry"]["type"] == "Point"
    assert client.patch("/api/layers/l1", json={"visible": False, "color": "#ff0000"}).json()["visible"] is False
    bad = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[[0, 0]]]}}]}
    assert client.post("/api/layers", json={"id": "l2", "name": "x", "data": bad}).status_code == 422
    assert client.post("/api/layers", json={"id": "l3", "name": "x", "data": {"type": "Nope"}}).status_code == 422
    assert client.delete("/api/layers/l1").status_code == 204
    assert client.get("/api/layers").json() == []


def test_workspace_settings_merge(client):
    client.put("/api/workspace/settings", json={"layerOrder": ["zones", "ds1"]})
    client.put("/api/workspace/settings", json={"homeView": {"center": [-44.2, -2.5], "zoom": 13}})
    ws = client.get("/api/workspace").json()
    assert ws["settings"] == {"layerOrder": ["zones", "ds1"], "homeView": {"center": [-44.2, -2.5], "zoom": 13}}
    assert ws["zones"] == [] and ws["datasets"] == [] and ws["layers"] == []


# ---------------------------------------------------------------- external read-only PostgreSQL


@pytest.fixture()
def external(client, monkeypatch):
    from app import external as ext
    from app.config import settings
    from app.db import engine
    from tests.conftest import TEST_URL

    with engine.begin() as c:
        c.execute(text("CREATE SCHEMA IF NOT EXISTS comercial"))
        c.execute(text("CREATE OR REPLACE VIEW comercial.vw_imoveis AS SELECT '123'::text AS matricula, -2.51 AS latitude, -44.25 AS longitude, 'COMERCIAL' AS categoria, now()::date AS atualizado"))
    monkeypatch.setattr(settings, "external_database_url", TEST_URL)
    monkeypatch.setattr(ext, "_engine", None)
    yield ext
    if ext._engine:
        ext._engine.dispose()
    monkeypatch.setattr(ext, "_engine", None)


def test_external_not_configured(client):
    assert client.get("/api/external/status").json() == {"configured": False, "ok": False}
    assert client.get("/api/external/relations").status_code == 404


def test_external_read_only_rows(client, external):
    st = client.get("/api/external/status").json()
    assert st == {"configured": True, "ok": True, "readOnly": True}
    assert "postgresql" not in str(st) and "ybygis:" not in str(st)  # credentials never leave the server
    rels = client.get("/api/external/relations").json()
    assert {"schema": "comercial", "name": "vw_imoveis", "kind": "VIEW"} in rels
    r = client.get("/api/external/relations/comercial/vw_imoveis/rows").json()
    assert r["headers"][:3] == ["matricula", "latitude", "longitude"] and r["rows"][0]["matricula"] == "123"
    assert r["truncated"] is False
    assert client.get('/api/external/relations/comercial/vw_imoveis";drop table zones;--/rows').status_code == 404
    with external.engine().connect() as c, pytest.raises(Exception, match="read-only"):
        c.execute(text("CREATE TABLE comercial.nope (x int)"))


def test_tile_display_modes(client):
    # 300 points within a few metres: one cluster when grouped, a handful of 2 px dots when individual
    make_dataset(client, [rec(str(i), lon=-44.25 + i * 1e-7, lat=-2.51 + (i % 7) * 1e-7) for i in range(300)])
    grouped = client.get(tile_url(11)).content
    dots = client.get(tile_url(11), params={"display": "pontos"}).content
    single = client.get(tile_url(15), params={"display": "pontos"}).content
    assert b"point_count" in grouped and b"point_count" not in dots
    assert len(dots) < 200 < len(single)  # thinned below z13, every point from z15
    assert client.get(tile_url(11), params={"display": "x"}).status_code == 422
