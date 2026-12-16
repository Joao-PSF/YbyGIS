"""Checks the adapter inside the real QGIS, without opening its window. Run with the Python of QGIS:

  python-qgis-ltr.bat homologar.py --url http://127.0.0.1:8010 --saida pasta

Needs the API running. Creates the synthetic register, starts one run and follows it; writes a JSON report and two maps.
"""

import argparse
import json
import os
import platform
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, ".."), os.path.join(HERE, "..", "examples")]

import cadastro_sintetico  # noqa: E402
import ybygis_link as Y  # noqa: E402
from qgis.core import Qgis, QgsApplication, QgsMapRendererParallelJob, QgsMapSettings, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QT_VERSION_STR, QSize  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402
from ybygis import layers as L  # noqa: E402


def draw(shown, when, step, path):
    s = QgsMapSettings()
    s.setLayers(shown)
    s.setDestinationCrs(shown[0].crs())
    s.setBackgroundColor(QColor("white"))
    s.setOutputSize(QSize(900, 600))
    box = shown[0].extent()
    for x in shown:
        box.combineExtentWith(x.extent())
    box.scale(1.35)
    s.setExtent(box)
    s.setIsTemporal(True)
    s.setTemporalRange(L.frame(when, step))
    job = QgsMapRendererParallelJob(s)
    job.start()
    job.waitForFinished()
    job.renderedImage().save(path)
    return job.renderedImage()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8010")
    p.add_argument("--saida", required=True)
    p.add_argument("--dias", type=int, default=365)
    a = p.parse_args()
    os.makedirs(a.saida, exist_ok=True)
    out = lambda n: os.path.join(a.saida, n)  # noqa: E731
    for n in ("cadastro.gpkg", "resultados.gpkg", "exportado.gpkg"):
        if os.path.exists(out(n)):
            os.remove(out(n))
    cadastro_sintetico.create(out("cadastro.gpkg"))
    cfg = {**Y.load_config(os.path.join(HERE, "..", "examples", "config.json")), "register": out("cadastro.gpkg")}
    with open(os.path.join(HERE, "..", "..", "backend", "examples", "rede_sintetica.json"), encoding="utf-8") as f:
        req = json.load(f)
    req["simulation"]["duration_s"] = a.dias * 86400
    qgs = QgsApplication([], False)  # before the run starts: it takes longer to open than a short run to finish
    qgs.initQgis()
    api = Y.Client(a.url, cfg["project_id"])
    runs_before = len(api.json("/runs?limit=500"))
    rid = api.json("/runs", req)["run_id"]
    report, started, saved = {}, threading.Event(), []

    def follow():
        r = Y.Results(out("resultados.gpkg"), cfg, Y.Register(cfg["register"]), api, rid)

        def tick(_):
            saved.append(time.time())
            if len(saved) == 5:
                started.set()

        report.update(r.follow(tick, 0.05))
        r.c.close()

    t = threading.Thread(target=follow)
    t.start()
    started.wait(60)
    shown = {x.name(): x for x in L.load(out("resultados.gpkg"))}
    state = api.json(f"/runs/{rid}")["state"]
    count = lambda: sum(1 for _ in shown["nos"].getFeatures())  # featureCount() is not reliable for large views  # noqa: E731
    counts = [count()]
    while t.is_alive():
        time.sleep(0.2)
        shown["nos"].reload()  # what the automatic refresh does
        counts.append(count())
    t.join()
    shown["nos"].reload()
    first, last, step = L.instants(out("resultados.gpkg"))
    night, peak = L.utc(first).addSecs(3600), L.utc(first).addSecs(19 * 3600)  # 01:00 and 19:00 of the first day, local time
    a1, b1, a2 = ({n: L.at(x, w, step) for n, x in shown.items()} for w in (night, peak, night))
    same = all(a1[n][k].attributes() == a2[n][k].attributes() for n in a1 for k in a1[n])
    order = [shown[n] for n in ("nos", "reservatorios", "trechos")]
    img = [draw(order, w, step, out(f)) for w, f in ((night, "mapa_01h.png"), (peak, "mapa_19h.png"), (night, "mapa_01h_de_novo.png"))]

    def api_at(variable, element, hour):
        return api.json(f"/runs/{rid}/series?variable={variable}&element_id={element}&since=2027-01-01T{hour}:00:00-03:00")["points"][0]["value"]

    L.export_register([QgsVectorLayer(f"{out('cadastro.gpkg')}|layername=nos", "nos", "ogr")], out("exportado.gpkg"))
    QgsProject.instance().write(out("resultados.qgz"))
    checks = {
        "o QGIS abriu as camadas durante o cálculo": state == "running",
        "a camada cresceu ao ser atualizada": counts[-1] > counts[0],
        "cada instante tem um registro por ativo": all(len(d["nos"]) == 4 and len(d["trechos"]) == 5 and len(d["reservatorios"]) == 2 for d in (a1, b1)),
        "a pressão do nó 0017 é a da API nos dois instantes": all(d["nos"]["0017"]["pressure_mca"] == api_at("pressure", "n17", h) for d, h in ((a1, "01"), (b1, "19"))),
        "a pressão muda entre os instantes": a1["nos"]["0017"]["pressure_mca"] != b1["nos"]["0017"]["pressure_mca"],
        "o trecho 2 inverte o sentido": a1["trechos"]["2"]["flow_ls"] > 0 > b1["trechos"]["2"]["flow_ls"],
        "o nível do reservatório muda": a1["reservatorios"]["R-2"]["level_m"] != b1["reservatorios"]["R-2"]["level_m"],
        "0017 e 17 são trechos diferentes": a1["trechos"]["0017"]["flow_ls"] != a1["trechos"]["17"]["flow_ls"],
        "voltar ao horário anterior mostra os mesmos valores e o mesmo mapa": same and img[0] == img[2] and img[0] != img[1],
        "navegar não criou outra execução": len(api.json("/runs?limit=500")) == min(runs_before + 1, 500),
        "a exportação do cadastro manteve os zeros": {k for k, _, _ in Y.Register(out("exportado.gpkg")).rows("nos", "codigo")} == {"0001", "0017", "0018", "0019"},
    }
    result = {"qgis": Qgis.QGIS_VERSION, "qt": QT_VERSION_STR, "python": platform.python_version(), "formato": "GeoPackage (WAL), camadas por visão SQL", "intervalo_de_atualizacao_ms": L.REFRESH_MS,
              "estado_ao_abrir": state, "registros_vistos_durante_a_gravacao": [counts[0], counts[-1]], **report, "verificacoes": checks}
    with open(out("homologacao.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # QGIS may crash while closing without a window
