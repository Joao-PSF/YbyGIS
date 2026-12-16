"""Loads a result GeoPackage with time, style and automatic refresh, and exports register layers. No GUI needed."""

import os
import sqlite3
from datetime import datetime

from qgis.core import (Qgis, QgsCoordinateTransformContext, QgsDateTimeRange, QgsExpression, QgsLineSymbol, QgsMarkerLineSymbolLayer, QgsMarkerSymbol, QgsPalLayerSettings, QgsProject,
                       QgsProperty, QgsRuleBasedRenderer, QgsSymbolLayer, QgsUnitTypes, QgsVectorFileWriter, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtCore import QDateTime, Qt

REFRESH_MS = 2000
# pressure in mca: limits of the scale, not a diagnosis
PRESSURE = [("sem valor", '"pressure_mca" IS NULL', "#9ca3af"), ("< 0", '"pressure_mca" < 0', "#7f1d1d"), ("0 a 10", '"pressure_mca" >= 0 AND "pressure_mca" < 10', "#ef4444"),
            ("10 a 25", '"pressure_mca" >= 10 AND "pressure_mca" < 25', "#f59e0b"), ("25 a 50", '"pressure_mca" >= 25 AND "pressure_mca" < 50', "#22c55e"), ("≥ 50", '"pressure_mca" >= 50', "#2563eb")]


def info(path: str) -> dict:
    c = sqlite3.connect(path)
    try:
        return dict(c.execute("SELECT key, value FROM ybygis_info"))
    except sqlite3.DatabaseError:
        raise ValueError(f"{path} não é um arquivo de resultados do YbyGIS.") from None
    finally:
        c.close()


def instants(path: str) -> tuple:
    """(first, last, seconds between them) of the instants already saved."""
    c = sqlite3.connect(path)
    try:
        table = c.execute("SELECT table_name FROM gpkg_contents WHERE table_name LIKE '%\\_resultado' ESCAPE '\\' LIMIT 1").fetchone()[0].replace('"', '""')
        ts = [t for t, in c.execute(f'SELECT DISTINCT simulated_at FROM "{table}" ORDER BY 1')]
    finally:
        c.close()
    read = lambda t: datetime.fromisoformat(t.replace("Z", "+00:00"))  # noqa: E731
    return ts[0], ts[-1], (read(ts[1]) - read(ts[0])).total_seconds() if len(ts) > 1 else 900


def utc(text: str) -> QDateTime:
    return QDateTime.fromString(text, Qt.DateFormat.ISODateWithMs)


def frame(start: QDateTime, seconds: float) -> QgsDateTimeRange:
    return QgsDateTimeRange(start, start.addSecs(int(seconds)), True, False)


def label(layer, expression: str) -> None:
    s = QgsPalLayerSettings()
    s.fieldName, s.isExpression = expression, True
    if layer.geometryType() == Qgis.GeometryType.Line:
        s.placement = Qgis.LabelPlacement.Line
    else:
        s.dist = 2
    layer.setLabeling(QgsVectorLayerSimpleLabeling(s))
    layer.setLabelsEnabled(True)


def style(layer) -> None:
    have = set(layer.fields().names())
    if "flow_ls" in have:
        symbol = QgsLineSymbol.createSimple({"line_color": "#0369a1", "line_width": "0.7"})
        arrow = QgsMarkerSymbol.createSimple({"name": "filled_arrowhead", "color": "#0369a1", "size": "4", "outline_style": "no"})
        # positive flow follows the drawing of the asset; negative turns the arrow; no flow hides it
        arrow.setDataDefinedAngle(QgsProperty.fromExpression('if("flow_ls" < 0, 180, 0)'))
        line = QgsMarkerLineSymbolLayer(True)
        line.setSubSymbol(arrow)
        line.setPlacements(Qgis.MarkerLinePlacement.CentralPoint)
        line.setDataDefinedProperty(QgsSymbolLayer.Property.PropertyLayerEnabled, QgsProperty.fromExpression('coalesce(abs("flow_ls"), 0) > 0.001'))
        symbol.appendSymbolLayer(line)
        layer.renderer().setSymbol(symbol)
        label(layer, "round(\"flow_ls\", 1) || ' L/s'")
    elif "pressure_mca" in have:
        root = QgsRuleBasedRenderer.Rule(None)
        for text, rule, color in PRESSURE:
            root.appendChild(QgsRuleBasedRenderer.Rule(QgsMarkerSymbol.createSimple({"color": color, "size": "3.5", "outline_color": "#1f2937"}), 0, 0, rule, f"{text} mca" if text != "sem valor" else text))
        layer.setRenderer(QgsRuleBasedRenderer(root))
        label(layer, "coalesce(round(\"pressure_mca\", 1) || ' mca', 'sem valor')")
    elif "level_m" in have:
        layer.renderer().setSymbol(QgsMarkerSymbol.createSimple({"name": "square", "color": "#38bdf8", "size": "5", "outline_color": "#0c4a6e"}))
        label(layer, "if(\"level_m\" IS NULL, '', round(\"level_m\", 2) || ' m')")


def load(path: str, project=None) -> list:
    """Adds every result layer to the project. The instants come from the temporal controller; nothing is calculated."""
    project = project or QgsProject.instance()
    about = info(path)
    c = sqlite3.connect(path)
    names = [n for n, in c.execute("SELECT table_name FROM gpkg_contents WHERE data_type='features' AND table_name LIKE '%\\_tempo' ESCAPE '\\'")]
    c.close()
    first, last, step = instants(path)
    group = project.layerTreeRoot().insertGroup(0, f"YbyGIS {about['run_id']}")
    out = []
    for name in names:
        layer = QgsVectorLayer(f"{path}|layername={name}", name[: -len("_tempo")], "ogr")
        if not layer.isValid():
            raise ValueError(f"O QGIS não abriu a camada {name}.")
        t = layer.temporalProperties()
        t.setMode(Qgis.VectorTemporalMode.FeatureDateTimeInstantFromField)
        t.setStartField("simulated_at")
        t.setLimitMode(Qgis.VectorTemporalLimitMode.IncludeBeginExcludeEnd)
        t.setIsActive(True)
        style(layer)
        if about["state"] == "running":
            layer.setAutoRefreshInterval(REFRESH_MS)
            layer.setAutoRefreshMode(Qgis.AutoRefreshMode.ReloadData)
        layer.setCustomProperty("ybygis/run_id", about["run_id"])
        project.addMapLayer(layer, False)
        group.addLayer(layer)
        out.append(layer)
    ts = project.timeSettings()
    ts.setTemporalRange(QgsDateTimeRange(utc(first), utc(last).addSecs(int(step))))  # a frame excludes its end
    ts.setTimeStepUnit(QgsUnitTypes.TemporalUnit.TemporalSeconds)
    ts.setTimeStep(step)
    return out


def at(layer, start: QDateTime, seconds: float) -> dict:
    """The rows QGIS shows in one frame, by key of the register."""
    from qgis.core import QgsFeatureRequest, QgsVectorLayerTemporalContext

    context = QgsVectorLayerTemporalContext()
    context.setLayer(layer)
    rule = layer.temporalProperties().createFilterString(context, frame(start, seconds))
    if QgsExpression(rule).hasParserError():
        raise ValueError(rule)
    return {f["source_id"]: f for f in layer.getFeatures(QgsFeatureRequest().setFilterExpression(rule))}


def export_register(layers, path: str) -> None:
    """Copies register layers (PostGIS, shapefile, file geodatabase…) to the GeoPackage the connector reads. The source is not changed."""
    if os.path.exists(path):
        raise ValueError(f"{path} já existe: escolha outro arquivo.")
    for i, layer in enumerate(layers):
        o = QgsVectorFileWriter.SaveVectorOptions()
        o.driverName, o.layerName = "GPKG", layer.name()
        o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer if i else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
        code, message, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, QgsCoordinateTransformContext(), o)
        if code != QgsVectorFileWriter.WriterError.NoError:
            raise ValueError(f"{layer.name()}: {message}")
