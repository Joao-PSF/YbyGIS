"""Revision rules the browser sync relies on (src/lib/sync.ts)."""
from test_data import SQUARE, make_dataset, rec


def zone(name="Z", **kw):
    return {"name": name, "color": "#3b82f6", "geometry": SQUARE, **kw}


def test_zone_revisions_and_conflicts(client):
    r = client.put("/api/zones/z1", json=zone(baseRev=None))
    assert r.status_code == 200 and r.json()["rev"] == 1
    assert client.put("/api/zones/z1", json=zone("B", baseRev=1)).json()["rev"] == 2
    # a write over an old revision is refused and returns the server copy
    r = client.put("/api/zones/z1", json=zone("C", baseRev=1))
    assert r.status_code == 409
    assert r.json()["detail"]["reason"] == "changed" and r.json()["detail"]["zone"]["name"] == "B"
    # creating over an existing id is a conflict too, unless it is the same content (a retried write)
    assert client.put("/api/zones/z1", json=zone("X", baseRev=None)).status_code == 409
    assert client.put("/api/zones/z1", json=zone("B", baseRev=1)).json()["rev"] == 2
    # without baseRev the write is unconditional (plain API use)
    assert client.put("/api/zones/z1", json=zone("D")).json()["rev"] == 3


def test_zone_delete_tombstone_and_conditional_delete(client):
    client.put("/api/zones/z1", json=zone(baseRev=None))
    client.put("/api/zones/z1", json=zone("B", baseRev=1))
    # deleting an older revision keeps the zone that changed meanwhile
    r = client.delete("/api/zones/z1?baseRev=1")
    assert r.status_code == 409 and r.json()["detail"]["zone"]["rev"] == 2
    assert client.delete("/api/zones/z1?baseRev=2").status_code == 204
    assert client.delete("/api/zones/z1?baseRev=2").status_code == 204  # idempotent
    assert client.get("/api/zones/z1").status_code == 404
    assert client.get("/api/zones").json() == []
    # a stale copy cannot re-create it...
    r = client.put("/api/zones/z1", json=zone(baseRev=None))
    assert r.status_code == 409 and r.json()["detail"]["reason"] == "deleted"
    assert client.put("/api/zones/z1", json=zone(baseRev=2)).status_code == 409
    # ...but an explicit unconditional write can
    revived = client.put("/api/zones/z1", json=zone()).json()
    assert revived["rev"] == 4  # continues after the tombstone (rev 3), so old revisions stay stale
    assert client.put("/api/zones/z1", json=zone("again", baseRev=4)).status_code == 200


def test_deleted_zone_leaves_stats(client):
    make_dataset(client, [rec("1")])
    client.put("/api/zones/z1", json=zone(baseRev=None))
    assert client.get("/api/zones/stats").json()["z1"]["total"] == 1
    client.delete("/api/zones/z1")
    assert client.get("/api/zones/stats").json() == {}


def test_dataset_fingerprint_and_base_rev(client):
    ds = make_dataset(client, [rec("1")], fingerprint="abc123")
    assert ds["fingerprint"] == "abc123"
    rev = ds["remote"]["rev"]
    ok = client.post("/api/datasets/ds1/records", json={"mode": "merge", "records": [rec("2")], "baseRev": rev})
    assert ok.status_code == 200
    stale = client.post("/api/datasets/ds1/records", json={"mode": "replace", "records": [], "baseRev": rev})
    assert stale.status_code == 409 and stale.json()["detail"]["dataset"]["remote"]["count"] == 2
    # the fingerprint describes the first upload and is not changed by later imports
    assert client.get("/api/datasets").json()[0]["fingerprint"] == "abc123"
