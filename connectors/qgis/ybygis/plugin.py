from qgis.core import Qgis, QgsInterval, QgsProject
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtWidgets import QFileDialog

from . import layers

MENU = "YbyGIS"


class Plugin:
    def __init__(self, iface):
        self.iface, self.actions = iface, []

    def initGui(self):
        for text, fn in (("Abrir resultados…", self.open), ("Exportar camadas selecionadas como cadastro…", self.export)):
            a = QAction(text, self.iface.mainWindow())
            a.triggered.connect(lambda _=False, fn=fn: self.guard(fn))
            self.iface.addPluginToMenu(MENU, a)
            self.actions.append(a)

    def unload(self):
        for a in self.actions:
            self.iface.removePluginMenu(MENU, a)

    def guard(self, fn):
        try:
            fn()
        except (ValueError, OSError, IndexError) as e:
            self.iface.messageBar().pushMessage(MENU, str(e) or "Nenhum instante gravado ainda.", Qgis.MessageLevel.Warning)

    def open(self):
        path, _ = QFileDialog.getOpenFileName(self.iface.mainWindow(), "Resultados do YbyGIS", "", "GeoPackage (*.gpkg)")
        if path:
            self.show(path)

    def show(self, path):
        layers.load(path)
        ts = QgsProject.instance().timeSettings()
        c = self.iface.mapCanvas().temporalController()
        c.setTemporalExtents(ts.temporalRange())
        c.setFrameDuration(QgsInterval(ts.timeStep(), ts.timeStepUnit()))
        c.setNavigationMode(Qgis.TemporalNavigationMode.Animated)
        c.rewindToStart()

    def export(self):
        chosen = [x for x in self.iface.layerTreeView().selectedLayers() if x.type() == Qgis.LayerType.Vector]
        if not chosen:
            raise ValueError("Selecione no painel de camadas as camadas do cadastro.")
        path, _ = QFileDialog.getSaveFileName(self.iface.mainWindow(), "Cadastro para o YbyGIS", "cadastro.gpkg", "GeoPackage (*.gpkg)")
        if path:
            layers.export_register(chosen, path)
            self.iface.messageBar().pushMessage(MENU, f"Cadastro gravado em {path}", Qgis.MessageLevel.Success)
