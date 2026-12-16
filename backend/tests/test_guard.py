"""Write protection for local use and for a future public demo (app/guard.py)."""
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from test_sync import zone


@pytest.fixture()
def remote():
    """A client from another machine (not loopback)."""
    with TestClient(app, client=("203.0.113.7", 50000)) as c:
        yield c


def test_local_mode_reads_for_all_writes_only_from_this_machine(client, remote):
    assert client.put("/api/zones/z1", json=zone()).status_code == 200
    assert remote.get("/api/zones").status_code == 200
    r = remote.put("/api/zones/z2", json=zone())
    assert r.status_code == 403 and "deste computador" in r.json()["detail"]
    assert remote.delete("/api/zones/z1").status_code == 403
    assert client.get("/api/health").json()["writable"] is True
    assert remote.get("/api/health").json()["writable"] is False


def test_public_mode_is_read_only_except_with_token(client, monkeypatch):
    monkeypatch.setattr(settings, "mode", "publico")
    monkeypatch.setattr(settings, "write_token", "segredo-de-teste")
    r = client.put("/api/zones/z1", json=zone())
    assert r.status_code == 403 and "somente leitura" in r.json()["detail"]
    assert client.get("/api/health").json() | {"postgis": None} == {"status": "ok", "database": True, "postgis": None, "mode": "publico", "writable": False}
    assert client.put("/api/zones/z1", json=zone(), headers={"X-YbyGIS-Token": "errado"}).status_code == 403
    assert client.put("/api/zones/z1", json=zone(), headers={"X-YbyGIS-Token": "segredo-de-teste"}).status_code == 200
    assert client.get("/api/zones").status_code == 200


def test_public_mode_allows_only_compute_posts(client, monkeypatch):
    monkeypatch.setattr(settings, "mode", "publico")
    monkeypatch.setattr(settings, "write_token", "")
    assert client.post("/api/analysis/scenario", json={}).status_code != 403
    assert client.post("/api/scenarios?system=sintetico", json={}).status_code == 403  # saved scenarios stay private
    assert client.post("/api/scenarios/x/run").status_code == 403
    assert client.delete("/api/system/assets/x").status_code == 403


def test_public_mode_without_token_configured_accepts_no_token(client, monkeypatch):
    monkeypatch.setattr(settings, "mode", "publico")
    monkeypatch.setattr(settings, "write_token", "")
    assert client.put("/api/zones/z1", json=zone(), headers={"X-YbyGIS-Token": ""}).status_code == 403


def test_oversized_request_and_zone_limits(client, monkeypatch):
    monkeypatch.setattr(settings, "max_body_mb", 1)
    big = "x" * (2 * 2**20)
    assert client.post("/api/layers", content=big, headers={"content-type": "application/json"}).status_code == 413
    ring = [[-44.0 + i * 1e-5, -2.5] for i in range(20_001)] + [[-44.0, -2.4], [-44.0, -2.5]]
    monkeypatch.setattr(settings, "max_body_mb", 60)
    assert client.put("/api/zones/z1", json=zone(geometry={"type": "Polygon", "coordinates": [ring]})).status_code == 422


def test_errors_do_not_leak_sql(client):
    bad = {"type": "Polygon", "coordinates": [[[-44.26, -2.52], [-44.24, -2.5], [-44.26, -2.5], [-44.24, -2.52], [-44.26, -2.52]]]}
    r = client.put("/api/zones/z1", json=zone(geometry=bad))  # self-intersecting: accepted or refused, never SQL text
    assert "SELECT" not in r.text and "INSERT" not in r.text
