# -*- coding: utf-8 -*-
"""Python toolbox for ArcGIS Pro. NOT YET CHECKED IN ARCGIS PRO: tested only against a stand-in for arcpy; the steps to
check it are in docs/CONECTORES.md.

It reads the GeoPackage written by ybygis_link.py and writes to a file geodatabase of results. The register is only read.
"""

import os
import sqlite3
from datetime import datetime

import arcpy

KEY = "source_id"


def q(name):
    return '"' + name.replace('"', '""') + '"'


def result_layers(gpkg):
    c = sqlite3.connect(gpkg)
    try:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='ybygis_info'").fetchone():
            raise ValueError("O arquivo não é de resultados do YbyGIS.")
        return [n[: -len("_tempo")] for n, in c.execute("SELECT table_name FROM gpkg_contents WHERE data_type='features' AND table_name LIKE '%\\_tempo' ESCAPE '\\' ORDER BY 1")]
    finally:
        c.close()


def instants(gpkg, layer):
    c = sqlite3.connect(gpkg)
    try:
        return [t for t, in c.execute(f"SELECT DISTINCT local_time FROM {q(layer + '_resultado')} ORDER BY simulated_at")]
    finally:
        c.close()


def results(gpkg, layer, first, last):
    """(columns, rows) between two instants, both included. Local time of the simulation: a date field has no time zone."""
    c = sqlite3.connect(gpkg)
    try:
        table = q(layer + "_resultado")
        columns = [r[1] for r in c.execute(f"PRAGMA table_info({table})")][5:]  # after fid, source_id, simulated_at, local_time, quality
        rows = c.execute(f"SELECT source_id, local_time, quality, {', '.join(map(q, columns))} FROM {table} WHERE simulated_at BETWEEN (SELECT simulated_at FROM {table} WHERE local_time=? LIMIT 1) "
                         f"AND (SELECT simulated_at FROM {table} WHERE local_time=? LIMIT 1) ORDER BY simulated_at, source_id", (first, last))
        return columns, [(k, datetime.fromisoformat(t).replace(tzinfo=None), *rest) for k, t, *rest in rows]
    finally:
        c.close()


def add_fields(fc, columns):
    have = {f.name for f in arcpy.ListFields(fc)}
    for name, kind in [("hora_local", "DATE"), ("quality", "TEXT"), *((x, "DOUBLE") for x in columns)]:
        if name not in have:
            arcpy.management.AddField(fc, name, kind, **({"field_length": 1000} if kind == "TEXT" else {}))
    return ["hora_local", "quality", *columns]


def update_instant(gpkg, layer, when, gdb):
    """Feature class <layer>_atual: geometry copied once, attributes replaced by key. Returns (updated, without result)."""
    fc = os.path.join(gdb, layer + "_atual")
    if not arcpy.Exists(fc):
        arcpy.conversion.ExportFeatures(os.path.join(gpkg, "main." + layer), fc)
    columns, rows = results(gpkg, layer, when, when)
    if not rows:
        raise ValueError(f"Instante inexistente: {when}")
    fields, by_key, missing, updated = add_fields(fc, columns), {r[0]: r[1:] for r in rows}, 0, 0
    with arcpy.da.UpdateCursor(fc, [KEY, *fields]) as cursor:
        for row in cursor:
            new = by_key.get(row[0])
            missing, updated = missing + (new is None), updated + (new is not None)
            cursor.updateRow([row[0], *(new or [None] * len(fields))])  # never keeps the value of another instant
    return updated, missing


def temporal(gpkg, layer, first, last, gdb):
    """Feature class <layer>_tempo with one feature per asset and instant, for the time slider. Returns (path, features)."""
    fc, source = os.path.join(gdb, layer + "_tempo"), os.path.join(gpkg, "main." + layer)
    if arcpy.Exists(fc):
        raise ValueError(f"{fc} já existe: escolha outra geodatabase.")
    columns, rows = results(gpkg, layer, first, last)
    d = arcpy.Describe(source)
    arcpy.management.CreateFeatureclass(gdb, layer + "_tempo", d.shapeType, spatial_reference=d.spatialReference)
    arcpy.management.AddField(fc, KEY, "TEXT", field_length=255)
    fields = add_fields(fc, columns)
    with arcpy.da.SearchCursor(source, [KEY, "SHAPE@"]) as cursor:
        shapes = dict(cursor)
    with arcpy.da.InsertCursor(fc, ["SHAPE@", KEY, *fields]) as cursor:
        for r in rows:
            cursor.insertRow([shapes[r[0]], *r])
    return fc, len(rows)


def export_register(layers, gpkg):
    if os.path.exists(gpkg):
        raise ValueError(f"{gpkg} já existe: escolha outro arquivo.")
    arcpy.management.CreateSQLiteDatabase(gpkg, "GEOPACKAGE")
    for x in layers:
        arcpy.conversion.ExportFeatures(x, os.path.join(gpkg, os.path.splitext(os.path.basename(x))[0]))


def param(label, name, kind, direction="Input", **more):
    p = arcpy.Parameter(displayName=label, name=name, datatype=kind, parameterType="Required", direction=direction, **more)
    return p


class Toolbox:
    def __init__(self):
        self.label, self.alias = "YbyGIS", "ybygis"
        self.tools = [ExportarCadastro, AtualizarInstante, CamadaTemporal]


class Base:
    canRunInBackground = False

    def getParameterInfo(self):
        gpkg = param("Resultados (GeoPackage)", "resultados", "DEFile")
        gpkg.filter.list = ["gpkg"]
        return [gpkg, param("Camada", "camada", "GPString"), *self.times(), param("Geodatabase de resultados", "gdb", "DEWorkspace")]

    def updateParameters(self, ps):
        if ps[0].valueAsText and os.path.exists(ps[0].valueAsText):
            try:
                ps[1].filter.list = result_layers(ps[0].valueAsText)
                if ps[1].valueAsText:
                    for p in ps[2:-1]:
                        p.filter.list = instants(ps[0].valueAsText, ps[1].valueAsText)
            except (ValueError, sqlite3.DatabaseError):
                ps[0].setErrorMessage("O arquivo não é de resultados do YbyGIS.")


class AtualizarInstante(Base):
    def __init__(self):
        self.label, self.description = "Atualizar camada em um instante", "Troca os atributos pela chave; a geometria é gravada uma única vez."

    def times(self):
        return [param("Instante", "instante", "GPString")]

    def execute(self, ps, messages):
        updated, missing = update_instant(*(p.valueAsText for p in ps))
        messages.addMessage(f"{updated} feições atualizadas; {missing} sem resultado.")


class CamadaTemporal(Base):
    def __init__(self):
        self.label, self.description = "Criar camada temporal", "Uma feição por ativo e instante, para o controle de tempo do mapa."

    def times(self):
        return [param("Primeiro instante", "inicio", "GPString"), param("Último instante", "fim", "GPString")]

    def execute(self, ps, messages):
        fc, n = temporal(*(p.valueAsText for p in ps))
        shown = arcpy.mp.ArcGISProject("CURRENT").activeMap.addDataFromPath(fc)
        if shown.supports("TIME"):
            shown.enableTime("hora_local")
        messages.addMessage(f"{n} feições gravadas em {fc}.")


class ExportarCadastro:
    def __init__(self):
        self.label, self.description = "Exportar cadastro", "Copia camadas para o GeoPackage que o conector lê. A origem não é alterada."

    def getParameterInfo(self):
        out = param("GeoPackage", "cadastro", "DEFile", "Output")
        out.filter.list = ["gpkg"]
        return [param("Camadas do cadastro", "camadas", "DEFeatureClass", multiValue=True), out]

    def execute(self, ps, messages):
        export_register([str(v) for v in ps[0].values], ps[1].valueAsText)
