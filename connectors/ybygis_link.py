"""YbyGIS Connector: links a company's register (GeoPackage) to the YbyGIS Engine API. Standard library only, Python 3.9+,
so it also runs inside the Python of QGIS and of ArcGIS Pro.

  python ybygis_link.py pedido  config.json --saida pedido.json     # register -> input of the engine
  python ybygis_link.py seguir  config.json RUN_ID --saida r.gpkg   # results -> GeoPackage, while the run is calculated

The register is opened read-only. Results go to another file: each layer's geometry once, one row per asset and instant,
and a view (<layer>_tempo) that joins them by key. Configuration and limits: docs/CONECTORES.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import struct
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

UNITS = {  # unit of the contract -> accepted local unit -> factor
    "m": {"m": 1, "cm": 0.01, "mm": 0.001, "ft": 0.3048},
    "mm": {"mm": 1, "cm": 10, "m": 1000, "pol": 25.4},
    "L/s": {"L/s": 1, "m3/h": 1 / 3.6, "m3/dia": 1000 / 86400, "m3/s": 1000},
}
SUFFIX = {"_mm": "mm", "_ls": "L/s", "_m": "m"}
ROLES = {  # list of the contract -> (kind, prefix of the element ids)
    "junctions": ("node", "J"), "reservoirs": ("node", "R"), "tanks": ("node", "T"),
    "pipes": ("link", "P"), "pumps": ("link", "B"), "valves": ("link", "V"),
}
# one asset, several elements: how each variable becomes one value. What is not listed is refused, not guessed.
RULES = {
    "pressure": "min", "demand_requested": "sum", "demand_served": "sum", "demand_deficit": "sum", "requested_volume": "sum", "served_volume": "sum",
    **{f"{u}_{k}_volume": "sum" for u in ("process", "export", "loss") for k in ("requested", "served")}, "pump_energy": "sum",
    "withdrawal": "sum", "withdrawn_volume": "sum", "stored_volume": "sum",
    "flow": "first",  # what enters the asset at its start (part 1)
    "velocity": "max", "status": "min",  # a closed part closes the asset
}
COLUMN = {"mca": "mca", "m": "m", "L/s": "ls", "m3": "m3", "m/s": "m_s", "m3/s": "m3_s", "kWh": "kwh"}
ENDED = ("completed", "cancelled", "failed")


class LinkError(Exception):
    """The register and the model cannot be linked. `issues`: layer, source_id, field and message of each problem."""

    def __init__(self, issues: list[dict]):
        super().__init__("; ".join(f"{i['layer']}/{i['source_id']}: {i['message']}" for i in issues[:5]))
        self.issues = issues


def issue(layer, source_id, field, message) -> dict:
    return {"layer": layer, "source_id": source_id, "field": field, "message": message}


# ---------------------------------------------------------------- API

class Client:
    def __init__(self, base: str, project: str, token: str = ""):
        self.api = f"{base.rstrip('/')}/api/v1"
        self.root, self.headers = f"{self.api}/projects/{project}", {"Authorization": f"Bearer {token}"} if token else {}

    def open(self, path: str, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        h = {**self.headers, **({"Content-Type": "application/json"} if data else {}), **headers}
        url = path if path.startswith("http") else self.root + path
        return urllib.request.urlopen(urllib.request.Request(url, data, h, method="POST" if data else "GET"), timeout=60)

    def json(self, path: str, body=None, **headers):
        with self.open(path, body, **headers) as r:
            return json.load(r)

    def listen(self, run_id: str, after: int = 0):
        """Events by SSE, from the cursor on."""
        with self.open(f"/runs/{run_id}/stream", **({"Last-Event-ID": str(after)} if after else {})) as r:
            for line in r:
                if line.startswith(b"data: "):
                    yield json.loads(line[6:])

    def poll(self, run_id: str, after: int = 0, wait: float = 0.1):
        """The same events by repeated requests."""
        while True:
            page = self.json(f"/runs/{run_id}/events?after={after}&limit=200")
            yield from page["events"]
            after = page["next_cursor"]
            if page["done"]:
                return
            if not page["events"]:
                time.sleep(wait)


# ---------------------------------------------------------------- GeoPackage

def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def points(blob: bytes) -> list[tuple[float, float]]:
    """Coordinates of a GeoPackage point or line (Z and M are skipped)."""
    skip = 8 + (0, 32, 48, 48, 64)[blob[3] >> 1 & 7]

    def read(at):
        e = "<" if blob[at] else ">"
        kind = struct.unpack_from(e + "I", blob, at + 1)[0]
        dims = 2 + (kind // 1000 in (1, 2)) + 2 * (kind // 1000 == 3)
        at, kind = at + 5, kind % 1000
        if kind not in (1, 2, 5):
            raise ValueError("geometria que não é ponto nem linha")
        n = 1
        if kind != 1:
            n, at = struct.unpack_from(e + "I", blob, at)[0], at + 4
        out = []
        for _ in range(n):
            if kind == 5:
                part, at = read(at)
                if out and part[0] != out[-1]:
                    raise ValueError("linha com partes separadas")
                out += part[1:] if out else part
            else:
                out.append(struct.unpack_from(e + "2d", blob, at))
                at += 8 * dims
        return out, at

    return read(skip)[0]


def blob(pts, srs: int) -> bytes:
    """A GeoPackage point (one pair) or line."""
    head = b"GP\0\1" + struct.pack("<i", srs)
    if len(pts) == 1:
        return head + struct.pack("<BI2d", 1, 1, *pts[0])
    return head + struct.pack("<BII", 1, 2, len(pts)) + b"".join(struct.pack("<2d", *p) for p in pts)


def new_gpkg(path: str) -> sqlite3.Connection:
    c = sqlite3.connect(path, timeout=30)
    c.executescript("""
PRAGMA application_id=0x47504B47; PRAGMA user_version=10300;
CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY, organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL, definition TEXT NOT NULL, description TEXT);
CREATE TABLE gpkg_contents (table_name TEXT PRIMARY KEY, data_type TEXT NOT NULL, identifier TEXT UNIQUE, description TEXT DEFAULT '', last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER REFERENCES gpkg_spatial_ref_sys(srs_id));
CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL UNIQUE REFERENCES gpkg_contents(table_name), column_name TEXT NOT NULL, geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL, PRIMARY KEY (table_name, column_name));
""")
    wgs = 'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563]],PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433],AUTHORITY["EPSG","4326"]]'
    c.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,NULL)", [
        ("Undefined cartesian", -1, "NONE", -1, "undefined"), ("Undefined geographic", 0, "NONE", 0, "undefined"), ("WGS 84", 4326, "EPSG", 4326, wgs)])
    c.commit()
    return c


def add_layer(c: sqlite3.Connection, name: str, columns: str, geometry=None, box=(None,) * 4) -> None:
    """Creates and registers a table; `geometry` = (type, srs_id, z, m) makes it a feature layer."""
    c.execute(f"CREATE TABLE {q(name)} ({columns})")
    contents(c, name, geometry, box)


def contents(c, name, geometry, box=(None,) * 4) -> None:
    c.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, min_x, min_y, max_x, max_y, srs_id) VALUES (?,?,?,?,?,?,?,?)",
              (name, "features" if geometry else "attributes", name, *box, geometry[1] if geometry else None))
    if geometry:
        c.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?,?,?,?)", (name, *geometry))


class Register:
    """The company's GeoPackage, read-only. Keys are text: 17 and 0017 are different assets."""

    def __init__(self, path: str):
        if not os.path.exists(path):
            raise LinkError([issue("", "", "cadastro", f"Arquivo não encontrado: {path}")])
        self.c = sqlite3.connect(f"file:{urllib.request.pathname2url(os.path.abspath(path))}?mode=ro", uri=True)

    def geometry(self, layer: str) -> tuple:
        r = self.c.execute("SELECT column_name, geometry_type_name, srs_id, z, m FROM gpkg_geometry_columns WHERE lower(table_name)=lower(?)", (layer,)).fetchone()
        if not r:
            raise LinkError([issue(layer, "", "", "Camada inexistente no cadastro.")])
        return r

    def rows(self, layer: str, key: str, fields=()) -> list[tuple]:
        """(key, geometry, values of the fields); refuses repeated, empty and fractional keys."""
        geom = self.geometry(layer)[0]
        have = {r[1].lower() for r in self.c.execute(f"PRAGMA table_info({q(layer)})")}
        if bad := [issue(layer, "", f, "Campo inexistente na camada.") for f in (key, *fields) if f.lower() not in have]:
            raise LinkError(bad)
        out, seen, bad = [], set(), []
        for k, g, *values in self.c.execute(f"SELECT {', '.join(map(q, (key, geom, *fields)))} FROM {q(layer)}"):
            if k is None or isinstance(k, float) or not str(k).strip():
                bad.append(issue(layer, k, key, "Identificador vazio ou numérico com decimais: use um campo de texto ou inteiro."))
                continue
            k = str(k)
            if k in seen:
                bad.append(issue(layer, k, key, "Identificador repetido: o vínculo seria ambíguo."))
            seen.add(k)
            out.append((k, g, dict(zip(fields, values))))
        if bad:
            raise LinkError(bad)
        return out


# ---------------------------------------------------------------- register -> engine

def element_id(prefix: str, source_id: str) -> str:
    """Readable when the engine accepts it; otherwise a stable code of the key."""
    plain = f"{prefix}-{source_id}"
    return plain if len(plain) <= 31 and re.fullmatch(r"[A-Za-z0-9_\-.]+", plain) else f"{prefix}-{hashlib.sha1(source_id.encode()).hexdigest()[:16]}"


def build_request(cfg: dict, register: Register) -> dict:
    """The engine's input, from the field mapping. Nothing is invented: a missing value is an issue of its asset."""
    net = {"format": "structured", **cfg.get("network", {})}
    links, bad, where, crs = [], [], {}, set()
    layers = [x for x in cfg["layers"] if "role" in x]
    for x in sorted(layers, key=lambda x: ROLES[x["role"]][0], reverse=True):  # nodes first
        name, (kind, prefix) = x["layer"], ROLES[x["role"]]
        ends = x.get("ends", {})
        used = {t: m for t, m in x.get("fields", {}).items()}
        cols = [m["field"] for m in used.values() if "field" in m] + ([ends["from"], ends["to"]] if kind == "link" else [])
        crs.add(register.geometry(name)[2])
        for sid, geom, v in register.rows(name, x["id"], list(dict.fromkeys(cols))):
            el = {"id": element_id(prefix, sid)}
            for target, m in used.items():
                value = v[m["field"]] if "field" in m else m["value"]
                unit = next((u for s, u in SUFFIX.items() if target.endswith(s)), None)
                if value is None:
                    if not m.get("optional"):
                        bad.append(issue(name, sid, m["field"], f"Sem valor para {target}{f' ({unit})' if unit else ''}."))
                    continue
                if unit and (local := m.get("unit", unit)) != unit:
                    if local not in UNITS[unit]:
                        raise LinkError([issue(name, "", m.get("field"), f"Unidade {local} sem conversão para {unit}.")])
                    value *= UNITS[unit][local]
                el[target] = value
            try:
                pts = points(geom) if geom else []
            except (ValueError, struct.error, IndexError) as e:
                bad.append(issue(name, sid, "geom", str(e)))
                continue
            if kind == "node":
                if pts:
                    el["x"], el["y"] = pts[0]
                where.setdefault(sid, {})[name] = el["id"]
            else:
                # connection comes from the register's attributes: lines that cross or touch on the map are not a joint
                for end, target in (("from", "from_node"), ("to", "to_node")):
                    ref = str(v[ends[end]])
                    found = [e for layer, e in where.get(ref, {}).items() if layer in ends.get("layers", [layer])]
                    if len(found) != 1:
                        bad.append(issue(name, sid, ends[end], f"Nó {ref} {'existe em mais de uma camada: informe ends.layers' if found else 'não existe no cadastro'}."))
                    else:
                        el[target] = found[0]
                el["vertices"] = pts[1:-1]
            net.setdefault(x["role"], []).append(el)
            links.append({"source": cfg["source"], "layer": name, "source_id": sid, "element_kind": kind, "element_id": el["id"]})
    if len(crs) > 1:
        bad.append(issue("", "", "geom", "As camadas usam sistemas de coordenadas diferentes."))
    if bad:
        raise LinkError(bad)
    srs = crs.pop() if crs else 0
    return {"schema_version": "1.0", **{k: cfg[k] for k in ("project_id", "system_id", "model_revision")}, "scenario_id": cfg.get("scenario_id", "base"), "start": cfg["start"],
            "crs": f"EPSG:{srs}" if srs > 0 else None, "network": net, "simulation": cfg["simulation"], "provenance": cfg.get("provenance", []), "source_map": links}


# ---------------------------------------------------------------- engine -> register

class Layer:
    """Association of one register layer with the elements of a run, by key."""

    def __init__(self, cfg: dict, conf: dict, register: Register, run_map: dict, variables: dict):
        self.name, self.rules = conf["layer"], {**RULES, **conf.get("rules", {})}
        kinds = {("node", n["id"]): n["type"] for n in run_map["nodes"]} | {("link", k["id"]): "link" for k in run_map["links"]}
        kinds |= {("link", x["id"]): "transfer" for x in run_map.get("transfers", [])} | {("node", x["id"]): "source" for x in run_map.get("sources", []) if not x["in_network"]}
        # a fixed-level node and, at the same time, a source, a river or a well
        coupled = {("node", x["id"]): cls for cls in ("source", "river", "well") for x in run_map.get(cls + "s", []) if x.get("in_network", True)}
        self.parts: dict[str, list] = {}
        for m in run_map["source_map"]:
            if (m["source"], m["layer"]) == (cfg["source"], self.name):
                self.parts.setdefault(m["source_id"], []).append((m["part"], m["element_kind"], m["element_id"], -1 if m.get("reversed") else 1))
        for p in self.parts.values():
            p.sort()
        self.geometry, rows = register.geometry(self.name), register.rows(self.name, conf["id"])
        self.features = {k: g for k, g, _ in rows if k in self.parts}
        self.errors = [issue(self.name, k, conf["id"], "Vinculado no modelo, mas inexistente no cadastro.") for k in self.parts if k not in self.features]
        self.without_model = sum(k not in self.parts for k, _, _ in rows)
        split = any(len(p) > 1 for p in self.parts.values())
        classes = {kinds[e[1], e[2]] for p in self.parts.values() for e in p} | {coupled[e[1:3]] for p in self.parts.values() for e in p if e[1:3] in coupled}
        self.variables = [v for v, d in variables.items() if (d["element_class"] in classes or (d["element_class"] == "node" and classes - {"link", "transfer", "source", "river", "well"})) and (not split or v in self.rules)]
        self.columns = {v: f"{v}_{COLUMN[variables[v]['unit']]}" if variables[v]["unit"] in COLUMN else v for v in self.variables}

    def row(self, values: dict, source_id: str) -> tuple[list, str]:
        """One value per variable, and the quality: `valid` or the list of variables with a problem."""
        out, notes = [], []
        for v in self.variables:
            got = [(values[kind, e, v], sign) for _, kind, e, sign in self.parts[source_id] if (kind, e, v) in values]
            if not got:
                out.append(None)
                continue
            if v == "flow":
                got = [((None if x is None else x * sign, quality), sign) for (x, quality), sign in got]
            rule = self.rules.get(v)
            xs = [x for (x, _), _ in (got[:1] if rule == "first" else got)]
            if len(got) == 1:
                out.append(xs[0])
            else:
                out.append(None if None in xs else {"min": min, "max": max, "sum": sum, "first": lambda a: a[0]}[rule](xs))
            worst = next((quality for (_, quality), _ in got if quality != "valid"), None)
            if worst:
                notes.append(f"{v}={worst}")
        return out, ";".join(notes) or "valid"


class Results:
    """The GeoPackage that the GIS reads. Follows a run and resumes from the last instant saved."""

    def __init__(self, path: str, cfg: dict, register: Register, client: Client, run_id: str):
        self.client, self.run_id = client, run_id
        run = client.json(f"/runs/{run_id}")
        while run["state"] == "queued":
            time.sleep(0.2)
            run = client.json(f"/runs/{run_id}")
        if run["model_revision"] != cfg["model_revision"]:
            raise LinkError([issue("", "", "model_revision", f"A execução usa a revisão {run['model_revision']} e o cadastro configurado é {cfg['model_revision']}: reconcilie os identificadores antes de associar.")])
        run_map, engine = client.json(f"/runs/{run_id}/map"), client.json(client.api + "/engine")
        self.layers = [x for x in (Layer(cfg, conf, register, run_map, engine["variables"]) for conf in cfg["layers"]) if x.parts]
        if not self.layers:
            raise LinkError([issue("", "", "source_map", f"A execução não tem vínculo com a fonte {cfg['source']}.")])
        self.c = self._resume(path) or self._create(path, register)
        self.c.execute("PRAGMA journal_mode=WAL")  # the GIS reads while this writes
        self.c.execute("PRAGMA synchronous=NORMAL")
        self.cursor = int(self.info("cursor"))

    def _resume(self, path: str):
        if not os.path.exists(path):
            return None
        self.c = sqlite3.connect(path, timeout=30)
        if self.c.execute("SELECT 1 FROM sqlite_master WHERE name='ybygis_info'").fetchone() and self.info("run_id") == self.run_id:
            return self.c
        self.c.close()
        raise LinkError([issue("", "", "saida", f"{path} já existe e não é desta execução: escolha outro arquivo.")])

    def info(self, key: str) -> str:
        return self.c.execute("SELECT value FROM ybygis_info WHERE key=?", (key,)).fetchone()[0]

    def set(self, **values) -> None:
        self.c.executemany("INSERT INTO ybygis_info VALUES (?,?) ON CONFLICT (key) DO UPDATE SET value=excluded.value", [(k, str(v)) for k, v in values.items()])

    def _create(self, path: str, register: Register) -> sqlite3.Connection:
        c = self.c = new_gpkg(path)
        with c:
            add_layer(c, "ybygis_info", "key TEXT PRIMARY KEY, value TEXT")
            for x in self.layers:
                _, kind, srs, z, m = x.geometry
                c.execute("INSERT OR REPLACE INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)", register.c.execute(
                    "SELECT srs_name, srs_id, organization, organization_coordsys_id, definition, description FROM gpkg_spatial_ref_sys WHERE srs_id=?", (srs,)).fetchone())
                xy = [p for g in x.features.values() if g for p in points(g)]
                box = (min(p[0] for p in xy), min(p[1] for p in xy), max(p[0] for p in xy), max(p[1] for p in xy)) if xy else (None,) * 4
                geometry = (kind, srs, z, m)
                add_layer(c, x.name, f"fid INTEGER PRIMARY KEY AUTOINCREMENT, geom {kind}, source_id TEXT NOT NULL UNIQUE", geometry, box)
                c.executemany(f"INSERT INTO {q(x.name)} (geom, source_id) VALUES (?,?)", [(g, k) for k, g in x.features.items()])
                table, view = f"{x.name}_resultado", f"{x.name}_tempo"
                cols = [q(n) for n in x.columns.values()]
                add_layer(c, table, "fid INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT NOT NULL, simulated_at DATETIME NOT NULL, local_time TEXT NOT NULL, quality TEXT NOT NULL, " + ", ".join(f"{n} REAL" for n in cols) + ", UNIQUE (simulated_at, source_id)")
                c.execute(f"CREATE VIEW {q(view)} AS SELECT r.fid AS OGC_FID, g.geom, r.source_id, r.simulated_at, r.local_time, r.quality, {', '.join('r.' + n for n in cols)} FROM {q(table)} r JOIN {q(x.name)} g ON g.source_id = r.source_id")
                contents(c, view, geometry, box)
            self.set(run_id=self.run_id, cursor=0, state="running", last_instant="")
        return c

    def follow(self, on_instant=None, pause: float = 0.2) -> dict:
        """Saves each complete instant together with the cursor, so a restart neither loses nor repeats one."""
        values: dict = {}
        for e in self.client.poll(self.run_id, self.cursor, pause):
            if e["event"] == "results.available":
                values.update({(v["element_kind"], v["element_id"], v["variable"]): (v["value"], v["quality"]) for v in e["values"]})
                if not e["batch"]["completes_instant"]:
                    continue
                when = datetime.fromisoformat(e["simulated_at"])
                utc = when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                with self.c:
                    for x in self.layers:
                        rows = [(k, utc, e["simulated_at"], quality, *got) for k in x.features for got, quality in [x.row(values, k)]]
                        self.c.executemany(f"INSERT INTO {q(x.name + '_resultado')} (source_id, simulated_at, local_time, quality, {', '.join(map(q, x.columns.values()))}) VALUES ({','.join('?' * (4 + len(x.columns)))})", rows)
                    self.set(cursor=e["sequence"], last_instant=e["simulated_at"])
                values = {}
                if on_instant:
                    on_instant(e["simulated_at"])
            elif e["event"][4:] in ENDED:
                with self.c:
                    self.set(state=e["event"][4:], cursor=e["sequence"])
        return self.report()

    def report(self) -> dict:
        n = self.c.execute(f"SELECT count(DISTINCT simulated_at) FROM {q(self.layers[0].name + '_resultado')}").fetchone()[0]
        return {"run_id": self.run_id, "state": self.info("state"), "instants": n, "last_instant": self.info("last_instant"),
                "layers": [{"layer": x.name, "associated": len(x.features), "without_model": x.without_model, "errors": x.errors} for x in self.layers]}

    def close(self) -> None:
        try:
            self.c.execute("PRAGMA journal_mode=DELETE")  # a single file, when no GIS has it open
        except sqlite3.OperationalError:
            pass
        self.c.close()


def load_config(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg["register"] = os.path.join(os.path.dirname(os.path.abspath(path)), cfg["register"])
    return cfg


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="ybygis_link", description="Conector entre o cadastro (GeoPackage) e o YbyGIS Engine.")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("pedido", help="monta a entrada do motor a partir do cadastro")
    b = sub.add_parser("seguir", help="grava os resultados de uma execução em um GeoPackage")
    for x in (a, b):
        x.add_argument("config")
    b.add_argument("run_id")
    for x in (a, b):
        x.add_argument("--saida", required=True)
    b.add_argument("--url", default="http://127.0.0.1:8010")
    b.add_argument("--intervalo", type=float, default=1.0, help="segundos entre consultas quando não há novidade")
    o = p.parse_args(argv)
    try:
        cfg = load_config(o.config)
        register = Register(cfg["register"])
        if o.cmd == "pedido":
            with open(o.saida, "w", encoding="utf-8") as f:
                json.dump(build_request(cfg, register), f, ensure_ascii=False, indent=1)
            out = {"ok": True, "saida": o.saida}
        else:
            # the token stays out of the command line and of the configuration file
            r = Results(o.saida, cfg, register, Client(o.url, cfg["project_id"], os.environ.get("YBYGIS_TOKEN", "")), o.run_id)
            out = r.follow(pause=o.intervalo)
            r.close()
    except LinkError as e:
        print(json.dumps({"ok": False, "issues": e.issues[:200], "total": len(e.issues)}, ensure_ascii=False, indent=1))
        return 2
    except urllib.error.HTTPError as e:
        print(json.dumps({"ok": False, "status": e.code, "detail": e.read().decode("utf-8", "replace")[:2000]}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
