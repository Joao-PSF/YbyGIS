"""The ArcGIS toolbox against a stand-in for arcpy that knows only the documented calls it uses. It proves the keys,
values and instants, not that ArcGIS Pro accepts the calls: that needs the checks of docs/CONECTORES.md."""

import importlib.machinery
import importlib.util
import os
import sqlite3
import sys
from datetime import datetime
from types import SimpleNamespace

import pytest

from .test_connector import CONNECTORS, BASE, Y, ctx, follow, url  # noqa: F401


class Fake:
    """Feature classes in memory: path -> (fields, rows). GeoPackage tables are read from the real file."""

    def __init__(self):
        self.fc = {}
        self.management = SimpleNamespace(AddField=self.add, CreateFeatureclass=lambda gdb, name, kind, spatial_reference: self.fc.update({os.path.join(gdb, name): (["SHAPE@"], [])}))
        self.conversion = SimpleNamespace(ExportFeatures=lambda a, b: self.fc.update({b: self.read(a)}))
        self.da = SimpleNamespace(SearchCursor=self.cursor, UpdateCursor=self.cursor, InsertCursor=self.cursor)

    def read(self, path):
        if path in self.fc:
            return self.fc[path]
        file, table = os.path.split(path)
        c = sqlite3.connect(file)
        rows = [list(r) for r in c.execute(f"SELECT geom, source_id FROM {table}")]  # main.<layer>
        c.close()
        return ["SHAPE@", "source_id"], rows

    def add(self, fc, name, kind, field_length=None):
        assert name not in self.fc[fc][0]
        self.fc[fc][0].append(name)
        for r in self.fc[fc][1]:
            r.append(None)

    def Exists(self, fc):
        return fc in self.fc

    def ListFields(self, fc):
        return [SimpleNamespace(name=n) for n in self.fc[fc][0]]

    def Describe(self, _):
        return SimpleNamespace(shapeType="Point", spatialReference=4326)

    def cursor(self, path, fields):
        have, rows = self.read(path)
        at = [have.index(f) for f in fields]

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def __iter__(self):
                for self.row in rows:
                    yield [self.row[i] for i in at]

            def updateRow(self, values):
                for i, v in zip(at, values):
                    self.row[i] = v

            def insertRow(self, values):
                row = [None] * len(have)
                for i, v in zip(at, values):
                    row[i] = v
                rows.append(row)

        return Cursor()


@pytest.fixture()
def box(monkeypatch):
    fake = Fake()
    monkeypatch.setitem(sys.modules, "arcpy", fake)
    loader = importlib.machinery.SourceFileLoader("ybygis_pyt", os.path.join(CONNECTORS, "arcgis", "YbyGIS.pyt"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("ybygis_pyt", loader))
    loader.exec_module(m)
    return m, fake


def test_updates_by_key_and_goes_back_in_time(ctx, box):  # noqa: F811
    m, fake = box
    rid = ctx.api.json("/runs", BASE)["run_id"]
    follow(ctx, rid)
    gpkg, gdb = str(ctx.dir / "r.gpkg"), "res.gdb"
    assert m.result_layers(gpkg) == ["nos", "reservatorios", "trechos"] and len(m.instants(gpkg, "nos")) == 97
    api = lambda v, e, h: ctx.api.json(f"/runs/{rid}/series?variable={v}&element_id={e}&since=2027-01-01T{h}:00:00-03:00")["points"][0]["value"]  # noqa: E731

    def shown(layer, col):
        have, rows = fake.fc[os.path.join(gdb, layer + "_atual")]
        return {r[have.index("source_id")]: r[have.index(col)] for r in rows}

    seen = []
    for h in ("01", "19", "01"):
        for layer, n in (("nos", 4), ("trechos", 5), ("reservatorios", 2)):
            assert m.update_instant(gpkg, layer, f"2027-01-01T{h}:00:00-03:00", gdb) == (n, 0)
        assert shown("nos", "pressure_mca")["0017"] == api("pressure", "n17", h)
        assert shown("trechos", "flow_ls")["0017"] == api("flow", "t03", h) and shown("trechos", "flow_ls")["17"] == -api("flow", "t05", h)
        assert shown("reservatorios", "level_m")["R-2"] == api("level", "r02", h)
        assert set(shown("nos", "hora_local").values()) == {datetime(2027, 1, 1, int(h))}
        seen.append((shown("nos", "pressure_mca"), shown("trechos", "flow_ls")))
    assert seen[0] == seen[2] != seen[1]
    assert seen[0][1]["2"] > 0 > seen[1][1]["2"]
    with pytest.raises(ValueError, match="inexistente"):
        m.update_instant(gpkg, "nos", "2027-01-01T01:07:00-03:00", gdb)


def test_temporal_layer_repeats_the_geometry_of_each_key(ctx, box):  # noqa: F811
    m, fake = box
    follow(ctx, ctx.api.json("/runs", BASE)["run_id"])
    gpkg = str(ctx.dir / "r.gpkg")
    fc, n = m.temporal(gpkg, "nos", "2027-01-01T00:00:00-03:00", "2027-01-01T01:00:00-03:00", "res.gdb")
    have, rows = fake.fc[fc]
    assert n == len(rows) == 5 * 4
    geometry = {k: g for g, k in fake.read(os.path.join(gpkg, "main.nos"))[1]}
    assert all(r[0] == geometry[r[have.index("source_id")]] for r in rows)
    with pytest.raises(ValueError, match="não é de resultados"):
        m.result_layers(ctx.cfg["register"])
