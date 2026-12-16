"""Creates the synthetic register of the tests (GeoPackage), as a company would keep it: own field names and units,
equal ids in different layers (0017), ids that differ only by leading zeros (0017 and 17), a pipe that the model splits
(20), one drawn against the direction of the model (17) and an asset outside the model (99).

  python cadastro_sintetico.py cadastro.gpkg
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from ybygis_link import add_layer, blob, new_gpkg  # noqa: E402

XY = {"R-1": (-39.0210, -4.9700), "R-2": (-39.0180, -4.9670), "0001": (-39.0180, -4.9700), "0017": (-39.0150, -4.9700), "0018": (-39.0120, -4.9700), "0019": (-39.0150, -4.9730)}
NODES = [("0001", 20, 0), ("0017", 15, 21.6), ("0018", 12, 14.4), ("0019", 22, 18)]  # cota (m), consumo (m3/h)
PIPES = [("1", "R-1", "0001", 1200, 150), ("2", "0001", "R-2", 400, 200), ("0017", "0001", "0017", 350, 150), ("17", "0019", "0017", 330, 100),
         ("20", "0017", "0019", 800, 100, "0018"), ("99", "0018", "0019", 470, 75)]


def create(path: str) -> None:
    c = new_gpkg(path)
    point, line = ("POINT", 4326, 0, 0), ("LINESTRING", 4326, 0, 0)
    with c:
        add_layer(c, "nos", "fid INTEGER PRIMARY KEY, geom POINT, codigo TEXT, cota REAL, consumo_m3h REAL", point)
        c.executemany("INSERT INTO nos (geom, codigo, cota, consumo_m3h) VALUES (?,?,?,?)", [(blob([XY[k]], 4326), k, z, q) for k, z, q in NODES])
        add_layer(c, "reservatorios", "fid INTEGER PRIMARY KEY, geom POINT, codigo TEXT, cota REAL", point)
        c.executemany("INSERT INTO reservatorios (geom, codigo, cota) VALUES (?,?,?)", [(blob([XY[k]], 4326), k, z) for k, z in (("R-1", 60), ("R-2", 42))])
        add_layer(c, "trechos", "fid INTEGER PRIMARY KEY, geom LINESTRING, codigo TEXT, no_ini TEXT, no_fim TEXT, extensao REAL, dn_mm REAL, material TEXT", line)
        c.executemany("INSERT INTO trechos (geom, codigo, no_ini, no_fim, extensao, dn_mm, material) VALUES (?,?,?,?,?,?,'PVC')",
                      [(blob([XY[a], *(XY[v] for v in via), XY[b]], 4326), k, a, b, length, dn) for k, a, b, length, dn, *via in PIPES])
    c.close()


if __name__ == "__main__":
    create(sys.argv[1])
