"""Defects found by the external review of 17/12/2026 (motor-modular-p4, d871fc3)."""
import pytest

from ybygis_engine.store import Store

from .test_consistency import P, closed, run, two


def test_injection_does_not_reduce_what_consumers_asked(tmp_path):
    store = Store(str(tmp_path / "r.sqlite"))
    rid = run(store, two(-5, 10, closed("PB", 1, 4)), hours=6)
    row = store.summary(P, rid)["rows"][0]
    # A injects 5 L/s; B asks 10 L/s for 6 h and receives it for 3 h
    assert row["service"] == pytest.approx(50, abs=0.01)
    assert row["requested_volume"] == pytest.approx(216, abs=0.01)
    assert row["served_volume"] == pytest.approx(108, abs=0.01)
    assert row["interruption"] == pytest.approx(3, abs=0.01)


def test_day_split_at_midnight(tmp_path):
    store = Store(str(tmp_path / "r.sqlite"))
    rid = run(store, two(), start="2027-01-01T23:30:00-03:00", hours=3, out=3600)
    rows = store.summary(P, rid, period="day")["rows"]
    # 40 L/s asked all the time; the hourly output interval crosses midnight
    assert [x["hours"] for x in rows] == pytest.approx([0.5, 2.5])
    assert [x["requested_volume"] for x in rows] == pytest.approx([72, 360])
    assert rows[0]["until"] == rows[1]["since"]
