"""Runs, events and results in one SQLite file (standard library), shared by the command line and the API.

An instant is written in one transaction, together with the events that announce it: nothing is announced before it can
be read. Consumers read by cursor, at their own pace, so none of them can hold the calculation.
"""

import json
import math
import sqlite3
import threading
import uuid
from array import array
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from . import __version__
from .contract import SCHEMA_VERSION, RunRequest, canonical, input_hash
from .river import RESTRICTIONS
from .epanet import MASS, OPTIONAL, QUALITY, SOURCE, UNBALANCED, USES, VARIABLES, Instant

LINK_CLASSES = ("link", "pump", "transfer")
DAILY = ("source_volume", "river_supply_volume", "well_supply_volume")  # they carry the mark of a day in which the network and its source disagree
BATCH = 5000  # values per results event
INTERRUPTED = 0.05  # a node is interrupted in an interval when it receives less than this fraction of what it asked
# indicator -> unit, unit of the difference, nature. Null means that the run does not support it, never zero.
INDICATORS = {
    # water
    "stored_volume": ("m3", "m3", "simulado"),  # tanks, at the end of the period
    "withdrawn_volume": ("m3", "m3", "simulado"),  # raw water taken from the sources
    "process_volume": ("m3", "m3", "simulado"),
    "treated_volume": ("m3", "m3", "derivado"),  # withdrawn - process water
    "export_volume": ("m3", "m3", "simulado"), "loss_volume": ("m3", "m3", "simulado"),
    "requested_volume": ("m3", "m3", "simulado"), "served_volume": ("m3", "m3", "simulado"),  # consumption only
    "deficit_volume": ("m3", "m3", "derivado"), "service": ("%", "p.p.", "derivado"),
    # sum of the sources coupled to the network, where the period starts and ends with one of its days
    "source_volume": ("hm3", "hm3", "simulado"),  # at the end of the period
    "source_inflow_volume": ("m3", "m3", "simulado"), "source_evaporation_volume": ("m3", "m3", "simulado"), "source_spill_volume": ("m3", "m3", "simulado"),
    "source_other_served_volume": ("m3", "m3", "simulado"), "source_other_deficit_volume": ("m3", "m3", "derivado"),
    "source_transferred_volume": ("m3", "m3", "simulado"),  # received through transfers between sources
    "river_supply_volume": ("m3", "m3", "simulado"), "river_downstream_volume": ("m3", "m3", "derivado"),  # taken by the intakes; what passes the last intakes of the rivers
    "river_below_remaining": ("d", "d", "derivado"),  # days in which the flow that passes some intake is below what was declared to remain
    "well_supply_volume": ("m3", "m3", "simulado"),
    # energy of the pumps
    "pump_energy": ("kWh", "kWh", "simulado"),
    # continuity
    "minimum_pressure": ("mca", "mca", "simulado"),
    "interruption": ("h", "h", "derivado"),  # hours of interruption per node, weighted by the volume it asked
    "longest_interruption": ("h", "h", "derivado"),  # the longest uninterrupted one, of a single node
    "full_interruption": ("h", "h", "derivado"),  # hours with every demand node of the system (or sector) interrupted at once
}
SYSTEM_ONLY = ("stored_volume", "withdrawn_volume", "process_volume", "treated_volume", "pump_energy", *(k for k in INDICATORS if k.startswith(("source_", "river_", "well_"))))  # not attributable to a sector
FIRST_VARIABLES = [v for v in VARIABLES if v not in OPTIONAL]  # results saved before the optional ones existed
OPEN, CLOSED = ("queued", "running"), ("completed", "cancelled", "failed")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, system_id TEXT NOT NULL, model_revision TEXT NOT NULL, scenario_id TEXT NOT NULL,
  idempotency_key TEXT, input_hash TEXT NOT NULL, input TEXT NOT NULL, start TEXT NOT NULL, duration_s INTEGER NOT NULL, interval_s INTEGER NOT NULL,
  state TEXT NOT NULL, cancel INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT,
  last_t INTEGER, last_valid_t INTEGER, elements TEXT, engine TEXT, warnings TEXT, errors TEXT, totals TEXT,
  UNIQUE (project_id, idempotency_key));
CREATE TABLE IF NOT EXISTS projects (project_id TEXT PRIMARY KEY, name TEXT NOT NULL, input TEXT, input_hash TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  run_id TEXT NOT NULL, sequence INTEGER NOT NULL, event TEXT NOT NULL, t INTEGER, first INTEGER, last INTEGER, body TEXT NOT NULL,
  published_at TEXT NOT NULL, PRIMARY KEY (run_id, sequence)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS results (
  run_id TEXT NOT NULL, t INTEGER NOT NULL, variable TEXT NOT NULL, data BLOB NOT NULL, quality BLOB NOT NULL, PRIMARY KEY (run_id, variable, t));
"""


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class CursorAhead(Exception):
    def __init__(self, last: int):
        super().__init__("O cursor está à frente do último evento confirmado.")
        self.last = last


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _pack(xs) -> bytes:
    return array("d", [math.nan if x is None else x for x in xs]).tobytes()


def _unpack(b: bytes) -> list[float | None]:
    return [None if math.isnan(x) else x for x in array("d", b)]


class Store:
    def __init__(self, path: str):
        self.path, self._local = path, threading.local()
        with self.db as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
        self.layout = lru_cache(64)(self._layout)
        self._summary = lru_cache(256)(self._summarise)

    @property
    def db(self) -> sqlite3.Connection:
        """One connection per thread. `with store.db` is a transaction."""
        c = getattr(self._local, "c", None)
        if c is None:
            c = self._local.c = sqlite3.connect(self.path, timeout=30)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA synchronous=NORMAL")
        return c

    # ------------------------------------------------------------ projects

    def projects(self) -> list[dict]:
        """Saved projects, and those that only exist because some client ran something in them."""
        return [dict(r) for r in self.db.execute("""
            SELECT k.project_id, coalesce(p.name, k.project_id) name, coalesce(p.input, '') <> '' has_model, n.runs, n.last_run_at FROM
            (SELECT project_id FROM projects UNION SELECT project_id FROM runs) k LEFT JOIN projects p USING (project_id)
            LEFT JOIN (SELECT project_id, count(*) runs, max(created_at) last_run_at FROM runs GROUP BY 1) n USING (project_id)
            ORDER BY max(coalesce(p.updated_at, ''), coalesce(n.last_run_at, '')) DESC""")]

    def project(self, project: str) -> dict:
        """The project with its working input: the saved one or, without it, the input of the last run."""
        p = self.db.execute("SELECT * FROM projects WHERE project_id=?", (project,)).fetchone()
        last = self.db.execute("SELECT input, input_hash FROM runs WHERE project_id=? ORDER BY created_at DESC LIMIT 1", (project,)).fetchone()
        if not p and not last:
            raise NotFound(project)
        x = p if p and p["input"] else last
        return {"project_id": project, "name": p["name"] if p else project, "input": json.loads(x["input"]) if x else None, "input_hash": x["input_hash"] if x else None}

    def save_project(self, project: str, name: str, req: RunRequest | None, new: bool = False) -> dict:
        """`req` None keeps the input already saved. `new` refuses an id in use."""
        if new and any(x["project_id"] == project for x in self.projects()):
            raise Conflict("Já existe um projeto com este identificador.")
        with self.db as c:
            c.execute("INSERT INTO projects VALUES (?,?,?,?,?,?) ON CONFLICT (project_id) DO UPDATE SET name=excluded.name, input=coalesce(excluded.input, input),"
                      " input_hash=coalesce(excluded.input_hash, input_hash), updated_at=excluded.updated_at",
                      (project, name, canonical(req) if req else None, input_hash(req) if req else None, utc(), utc()))
        return self.project(project)

    # ------------------------------------------------------------ runs

    def create(self, req: RunRequest, key: str | None = None) -> tuple[dict, bool]:
        """Queues a run; the same key with the same input returns the run that already exists."""
        h, run_id = input_hash(req), f"run-{uuid.uuid4().hex[:12]}"
        with self.db as c:
            n = c.execute(
                "INSERT INTO runs (run_id, project_id, system_id, model_revision, scenario_id, idempotency_key, input_hash, input, start, duration_s, interval_s, state, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,'queued',?) ON CONFLICT (project_id, idempotency_key) DO NOTHING",
                (run_id, req.project_id, req.system_id, req.model_revision, req.scenario_id, key, h, canonical(req), req.start.isoformat(),
                 req.simulation.duration_s, req.simulation.output_interval_s, utc())).rowcount
        if n:
            return self.get(req.project_id, run_id), True
        r = self.db.execute("SELECT run_id, input_hash FROM runs WHERE project_id=? AND idempotency_key=?", (req.project_id, key)).fetchone()
        if r["input_hash"] != h:
            raise Conflict("Esta chave de idempotência já foi usada com outra entrada.")
        return self.get(req.project_id, r["run_id"]), False

    def _row(self, project: str, run_id: str, cols="*") -> sqlite3.Row:
        r = self.db.execute(f"SELECT {cols} FROM runs WHERE run_id=? AND project_id=?", (run_id, project)).fetchone()
        if not r:
            raise NotFound(run_id)
        return r

    def get(self, project: str, run_id: str) -> dict:
        r = self._row(project, run_id)
        out = self._out(r)
        if out["provenance"] is None:  # waiting to run, or saved before the provenance was copied to the result
            out["provenance"] = json.loads(r["input"]).get("provenance", [])
        return out

    def runs(self, project: str, limit: int = 100) -> list[dict]:
        return [self._out(r) for r in self.db.execute("SELECT * FROM runs WHERE project_id=? ORDER BY created_at DESC LIMIT ?", (project, limit))]

    def _out(self, r: sqlite3.Row) -> dict:
        at = lambda t: None if t is None else self.at(r["start"], t)  # noqa: E731
        engine = json.loads(r["engine"]) if r["engine"] else None
        result = engine.pop("result", {}) if engine else {}
        return {"schema_version": SCHEMA_VERSION, **{k: r[k] for k in ("run_id", "project_id", "system_id", "model_revision", "scenario_id", "input_hash", "state",
                "created_at", "started_at", "finished_at", "start", "duration_s", "interval_s")},
                # a cancelled or failed run keeps what was confirmed, marked as partial
                "partial": r["state"] != "completed" and r["last_t"] is not None,
                "last_confirmed_at": at(r["last_t"]), "last_valid_at": at(r["last_valid_t"]),
                "engine": engine, "variables": result.get("variables", FIRST_VARIABLES) if engine else None, "provenance": result.get("provenance"), "fidelity": result.get("fidelity"),
                "water_uses": result.get("water_uses", {}), "sectors": result.get("sectors", []),
                **{k: json.loads(r[k]) if r[k] else None for k in ("warnings", "errors", "totals")}}

    def input(self, project: str, run_id: str) -> dict:
        return json.loads(self._row(project, run_id, "input")["input"])

    def map(self, project: str, run_id: str) -> dict:
        """Geometry and correspondence with the source register: fixed for the run, read once."""
        r = self._row(project, run_id, "elements, model_revision, project_id, system_id")
        x = self.input(project, run_id)
        return {"schema_version": SCHEMA_VERSION, "project_id": project, "system_id": r["system_id"], "model_revision": r["model_revision"],
                **(json.loads(r["elements"]) if r["elements"] else {"crs": None, "nodes": [], "links": []}), "source_map": x["source_map"],
                "water_uses": x.get("water_uses", []), "sectors": x.get("sectors", [])}

    def cancel(self, project: str, run_id: str) -> dict:
        self._row(project, run_id, "run_id")
        with self.db as c:
            c.execute("UPDATE runs SET cancel=1 WHERE run_id=? AND state IN ('queued','running')", (run_id,))
            if c.execute("UPDATE runs SET state='cancelled', finished_at=? WHERE run_id=? AND state='queued'", (utc(), run_id)).rowcount:
                self._event(c, run_id, "run.cancelled", body={"last_valid_at": None, "partial": False})
        return self.get(project, run_id)

    def pending(self) -> int:
        return self.db.execute("SELECT count(*) FROM runs WHERE state='queued'").fetchone()[0]

    def recover(self) -> list[tuple[str, str]]:
        """After a restart: runs cut short become failed (partial); the queued ones are returned to be started again.
        shortcut: assumes one server process per file; with several, add an owner and a heartbeat to each run."""
        for r in self.db.execute("SELECT run_id FROM runs WHERE state='running'").fetchall():
            self.finish(r["run_id"], "failed", errors=[{"severity": "error", "code": "interrupted", "message": "O servidor parou durante o cálculo."}])
        return [(r["project_id"], r["run_id"]) for r in self.db.execute("SELECT project_id, run_id FROM runs WHERE state='queued' ORDER BY created_at")]

    # ------------------------------------------------------------ written by the engine

    def begin(self, run_id: str, elements: dict, engine: dict, warnings: list[dict]) -> bool:
        with self.db as c:
            ok = c.execute("UPDATE runs SET state='running', started_at=?, elements=?, engine=?, warnings=? WHERE run_id=? AND state='queued'",
                           (utc(), json.dumps(elements, ensure_ascii=False), json.dumps({**engine, "ybygis_engine": __version__}), json.dumps(warnings, ensure_ascii=False), run_id)).rowcount
            if ok:
                self._event(c, run_id, "run.started", body={"warnings": len(warnings)})
        return bool(ok)

    def write(self, run_id: str, x: Instant, progress: float | None = None) -> bool:
        """Saves one instant and announces it; returns whether the run was asked to stop."""
        valid = x.balance is None or x.balance["within_tolerance"]
        valid = valid and not any(UNBALANCED in q for q in x.quality.values()) and not any(MASS in x.quality.get(k, ()) for k in DAILY)
        total = sum(map(len, x.values.values()))
        pages = [(a, min(a + BATCH, total)) for a in range(0, total, BATCH)]
        with self.db as c:
            c.executemany("INSERT INTO results VALUES (?,?,?,?,?)", [(run_id, x.t, k, _pack(v), bytes(x.quality[k])) for k, v in x.values.items()])
            for i, (a, b) in enumerate(pages, 1):
                self._event(c, run_id, "results.available", x.t, a, b, {"batch": {"index": i, "count": len(pages), "completes_instant": i == len(pages)},
                                                                        "interval_valid": valid, **({"balance": x.balance} if i == 1 else {})})
            c.execute("UPDATE runs SET last_t=?, last_valid_t=CASE WHEN ? THEN ? ELSE last_valid_t END WHERE run_id=?", (x.t, valid, x.t, run_id))
            if progress is not None:
                self._event(c, run_id, "run.progress", x.t, body={"progress_pct": progress})
            return bool(c.execute("SELECT cancel FROM runs WHERE run_id=?", (run_id,)).fetchone()[0])

    def finish(self, run_id: str, state: str, errors: list[dict] | None = None, totals: dict | None = None) -> None:
        with self.db as c:
            r = c.execute("SELECT start, last_t, last_valid_t FROM runs WHERE run_id=?", (run_id,)).fetchone()
            c.execute("UPDATE runs SET state=?, finished_at=?, errors=?, totals=? WHERE run_id=?",
                      (state, utc(), json.dumps(errors, ensure_ascii=False) if errors else None, json.dumps(totals) if totals else None, run_id))
            self._event(c, run_id, f"run.{state}", body={
                "partial": state != "completed" and r["last_t"] is not None, "errors": errors or [], "totals": totals,
                "last_valid_at": None if r["last_valid_t"] is None else self.at(r["start"], r["last_valid_t"])})

    def _event(self, c, run_id: str, event: str, t=None, first=None, last=None, body=None):
        c.execute("INSERT INTO events SELECT ?, coalesce(max(sequence),0)+1, ?,?,?,?,?,? FROM events WHERE run_id=?",
                  (run_id, event, t, first, last, json.dumps(body or {}, ensure_ascii=False), utc(), run_id))

    # ------------------------------------------------------------ reading

    @staticmethod
    def at(start: str, t: int) -> str:
        return (datetime.fromisoformat(start) + timedelta(seconds=t)).isoformat()

    @staticmethod
    def seconds(start: str, when: datetime) -> float:
        return (when - datetime.fromisoformat(start)).total_seconds()

    def _layout(self, run_id: str) -> list[tuple[str, int, list[tuple[str, str]]]]:
        """(variable, offset in the instant, elements). Fixed order: a batch is a slice of it."""
        r = self.db.execute("SELECT elements, engine FROM runs WHERE run_id=?", (run_id,)).fetchone()
        e, own = json.loads(r["elements"]), json.loads(r["engine"]).get("result", {}).get("variables", FIRST_VARIABLES)
        out, at = [], 0
        for k, (cls, _, _) in VARIABLES.items():
            if k not in own:
                continue
            if cls == "transfer":
                els = [("link", x["id"]) for x in e["transfers"]]
            elif cls in ("river", "well") or cls == "source" and "sources" in e:
                els = [("node", x["id"]) for x in e[cls + "s"]]
            elif cls in LINK_CLASSES:
                els = [("link", x["id"]) for x in e["links"] if cls in ("link", x["type"])]
            else:  # results saved before there could be several sources have one column for each fixed-level node
                els = [("node", x["id"]) for x in e["nodes"] if cls in ("node", x["type"]) or cls == "source" and x["type"] == "reservoir"]
            out.append((k, at, els))
            at += len(els)
        return out

    def _values(self, run_id: str, t: int, first: int, last: int, variables=None) -> list[dict]:
        out = []
        for k, at, els in self.layout(run_id):
            a, b = max(first - at, 0), min(last - at, len(els))
            if a >= b or (variables and k not in variables):
                continue
            r = self.db.execute("SELECT data, quality FROM results WHERE run_id=? AND variable=? AND t=?", (run_id, k, t)).fetchone()
            _, unit, how = VARIABLES[k]
            for (kind, eid), v, q in zip(els[a:b], _unpack(r["data"][8 * a:8 * b]), r["quality"][a:b]):
                out.append({"element_kind": kind, "element_id": eid, "variable": k, "value": v, "unit": unit, "aggregation": how, "quality": QUALITY[q]})
        return out

    def events(self, project: str, run_id: str, after: int = 0, limit: int = 100, values: bool = True, variables=None) -> tuple[list[dict], str]:
        """Events after the cursor, in order, and the state of the run read before them (a closed run has no events left to come)."""
        r = self._row(project, run_id)
        last = self.db.execute("SELECT coalesce(max(sequence),0) FROM events WHERE run_id=?", (run_id,)).fetchone()[0]
        if after > last:
            raise CursorAhead(last)
        out = []
        for e in self.db.execute("SELECT * FROM events WHERE run_id=? AND sequence>? ORDER BY sequence LIMIT ?", (run_id, after, limit)).fetchall():
            x = {"schema_version": SCHEMA_VERSION, **{k: r[k] for k in ("project_id", "system_id", "model_revision", "scenario_id", "run_id")},
                 "event": e["event"], "sequence": e["sequence"], "simulated_at": None if e["t"] is None else self.at(r["start"], e["t"]),
                 "published_at": e["published_at"], **json.loads(e["body"])}
            if e["event"] == "results.available":
                x["interval_seconds"] = r["interval_s"]
                if values:
                    x["values"] = self._values(run_id, e["t"], e["first"], e["last"], variables)
            out.append(x)
        return out, r["state"]

    def instant(self, project: str, run_id: str, when: datetime | None = None, variables=None, offset: int = 0, limit: int = BATCH) -> dict:
        """One complete instant (the last confirmed one by default), in pages."""
        r = self._row(project, run_id)
        t = r["last_t"] if when is None else self.seconds(r["start"], when)
        if t is None or not self.db.execute("SELECT 1 FROM results WHERE run_id=? AND t=? LIMIT 1", (run_id, t)).fetchone():
            raise NotFound("instante")
        values, at = [], 0  # offset and limit count only the chosen variables
        for k, start, els in self.layout(run_id):
            if variables and k not in variables:
                continue
            a, b = max(offset - at, 0), min(offset + limit - at, len(els))
            if a < b:
                values += self._values(run_id, t, start + a, start + b)
            at += len(els)
        return {"run_id": run_id, "simulated_at": self.at(r["start"], int(t)), "last_confirmed_at": self.at(r["start"], r["last_t"]), "state": r["state"],
                "total": at, "offset": offset, "next_offset": offset + limit if offset + limit < at else None, "values": values}

    def series(self, project: str, run_id: str, variable: str, element_id: str, since: datetime | None = None, until: datetime | None = None) -> dict:
        r = self._row(project, run_id)
        kind = "link" if VARIABLES[variable][0] in LINK_CLASSES else "node"
        if not r["elements"]:
            raise NotFound(element_id)
        els = next((e for k, _, e in self.layout(run_id) if k == variable), None)
        if els is None:
            raise NotFound(f"{variable} (esta execução não calculou esta variável)")
        try:
            i = els.index((kind, element_id))
        except ValueError:
            raise NotFound(element_id) from None
        a = 0 if since is None else self.seconds(r["start"], since)
        b = r["duration_s"] if until is None else self.seconds(r["start"], until)
        rows = self.db.execute("SELECT t, substr(data,?,8), substr(quality,?,1) FROM results WHERE run_id=? AND variable=? AND t BETWEEN ? AND ? ORDER BY t",
                               (8 * i + 1, i + 1, run_id, variable, a, b))
        _, unit, how = VARIABLES[variable]
        return {"run_id": run_id, "element_kind": kind, "element_id": element_id, "variable": variable, "unit": unit, "aggregation": how, "interval_seconds": r["interval_s"],
                "state": r["state"], "points": [{"simulated_at": self.at(r["start"], t), "value": _unpack(v)[0], "quality": QUALITY[q[0]]} for t, v, q in rows]}

    def csv(self, project: str, run_id: str, variables=None, since: datetime | None = None, until: datetime | None = None) -> Iterator[str]:
        """Long table, one line per value. `repr` keeps the exact number."""
        r = self._row(project, run_id)
        a = 0 if since is None else self.seconds(r["start"], since)
        b = r["duration_s"] if until is None else self.seconds(r["start"], until)
        yield "run_id,simulated_at,element_kind,element_id,variable,value,unit,aggregation,quality\n"
        last = sum(len(e) for _, _, e in self.layout(run_id)) if r["elements"] else 0
        for (t,) in self.db.execute("SELECT DISTINCT t FROM results WHERE run_id=? AND t BETWEEN ? AND ? ORDER BY t", (run_id, a, b)).fetchall():
            when = self.at(r["start"], t)
            yield "".join(f"{run_id},{when},{x['element_kind']},{x['element_id']},{x['variable']},{'' if x['value'] is None else repr(x['value'])},{x['unit']},{x['aggregation']},{x['quality']}\n"
                          for x in self._values(run_id, t, 0, last, variables))

    def compare(self, project: str, base: str, alternative: str, variable: str, element_id: str) -> dict:
        """Base | alternative | difference (alternative − base) of one series, the inputs that differ and what limits the comparison."""
        warnings, differences = self._pair(project, base, alternative)
        sa, sb = self.series(project, base, variable, element_id), self.series(project, alternative, variable, element_id)
        # instants, not text: the same moment may be written with another offset
        other = {datetime.fromisoformat(p["simulated_at"]): p for p in sb["points"]}
        points = []
        for p in sa["points"]:
            if q := other.get(datetime.fromisoformat(p["simulated_at"])):
                both = p["value"] is not None and q["value"] is not None
                points.append({"simulated_at": p["simulated_at"], "base": p["value"], "alternative": q["value"], "difference": q["value"] - p["value"] if both else None,
                               "base_quality": p["quality"], "alternative_quality": q["quality"]})
        return {"base": base, "alternative": alternative, "warnings": warnings, "input_differences": differences,
                **{k: sa[k] for k in ("element_kind", "element_id", "variable", "unit", "aggregation")}, "points": points}

    def _pair(self, project: str, base: str, alternative: str) -> tuple[list[str], list[dict]]:
        """What limits the comparison of two runs, and the inputs that differ."""
        a, b = self._row(project, base), self._row(project, alternative)
        return [w for bad, w in (
            (a["start"] != b["start"] or a["duration_s"] != b["duration_s"], "different_period"), (a["interval_s"] != b["interval_s"], "different_interval"),
            (a["system_id"] != b["system_id"], "different_system"), (a["model_revision"] != b["model_revision"], "different_model_revision"),
            (a["state"] != "completed" or b["state"] != "completed", "incomplete_series"),
            (any(json.loads(x["totals"] or "{}").get("intervals_outside_tolerance") for x in (a, b)), "mass_balance")) if bad], _diff(json.loads(a["input"]), json.loads(b["input"]))

    # ------------------------------------------------------------ indicators

    def summary(self, project: str, run_id: str, period: str = "total", sector: str | None = None) -> dict:
        """Indicators of the system, or of one sector, by period (total, day, week from Monday, month), in the time zone of the start."""
        r = self._row(project, run_id)
        nodes = None
        if sector is not None:
            nodes = next((tuple(x["nodes"]) for x in json.loads(r["input"]).get("sectors", []) if x["id"] == sector), None)
            if nodes is None:
                raise NotFound(f"setor {sector}")
        return {"run_id": run_id, "state": r["state"], "period": period, "sector": sector, "indicators": INDICATORS, "interruption_fraction": INTERRUPTED,
                "resolution_s": r["interval_s"],  # an interruption shorter than this only lowers the delivery of its interval
                "rows": self._summary(run_id, period, r["last_t"], nodes) if r["last_t"] is not None else []}

    def _summarise(self, run_id: str, period: str, last_t: int, nodes: tuple | None) -> list[dict]:  # cached by the last instant, so a run in progress is read again
        import numpy as np  # only here: the engine runs without it

        r = self.db.execute("SELECT start, interval_s, engine FROM runs WHERE run_id=?", (run_id,)).fetchone()
        start, dt = datetime.fromisoformat(r["start"]), r["interval_s"]
        layout = {k: e for k, _, e in self.layout(run_id)}
        names = [e for _, e in layout["pressure"]]
        pick = slice(None) if nodes is None else np.array([i for i, n in enumerate(names) if n in set(nodes)])
        names = names if nodes is None else [names[i] for i in pick]
        uses = [u for u in USES if f"{u}_served_volume" in layout]
        energy = "pump_energy" in layout and nodes is None

        def read(variable: str, part=slice(None)):
            for (d,) in self.db.execute("SELECT data FROM results WHERE run_id=? AND variable=? AND t<=? ORDER BY t", (run_id, variable, last_t)):
                yield np.frombuffer(d, dtype="d")[part]

        times = [t for (t,) in self.db.execute("SELECT t FROM results WHERE run_id=? AND variable='pressure' AND t<=? ORDER BY t", (run_id, last_t))]
        balances = (json.loads(b)["balance"] for (b,) in self.db.execute("SELECT body FROM events WHERE run_id=? AND event='results.available' AND first=0 AND t<=? ORDER BY sequence", (run_id, last_t)))
        others = zip(*[read(f"{u}_{k}_volume", pick) for u in uses for k in ("requested", "served")]) if uses else iter(lambda: (), None)
        pumps = read("pump_energy") if energy else iter(lambda: None, 0)

        def bucket(s: int):
            d = (start + timedelta(seconds=s)).date()
            return {"day": d, "week": d - timedelta(days=d.weekday()), "month": d.replace(day=1)}.get(period)

        def following(key) -> int:
            """Seconds from the start to the first instant of the period after `key`."""
            nxt = key + timedelta(days={"day": 1, "week": 7}[period]) if period != "month" else (key.replace(day=28) + timedelta(days=4)).replace(day=1)
            return int((datetime.combine(nxt, datetime.min.time(), start.tzinfo) - start).total_seconds())

        def pieces(t: int) -> list[tuple]:
            """The interval that ends at t, cut at the civil boundaries of the period: (period, since, until)."""
            a, out = max(t - dt, 0), []
            while period != "total" and a < t and (b := following(bucket(a))) < t:
                out.append((bucket(a), a, b))
                a = b
            return out + [(bucket(a), a, t)]

        zero = np.zeros(len(names))
        rows: dict = {}
        for t, asked, got, taken, stored, p, other, power, bal in zip(
                times, read("requested_volume", pick), read("served_volume", pick), read("withdrawn_volume"), read("stored_volume"), read("pressure", pick), others, pumps, balances):
            if t > 0:
                for n, u in enumerate(uses):
                    asked, got = asked - other[2 * n], got - other[2 * n + 1]
                # a negative demand is an injection: it stays in the physical balance, not in what consumers asked or received
                inject = asked < 0
                asked, got = np.where(asked > 1e-9, asked, 0), np.where(inject, 0, got)
                wants = asked > 0
                out = wants & ~(got >= INTERRUPTED * asked)
            # shortcut: a sum cut at midnight is shared by time, exact only while the flows are constant inside the output interval; to be exact, align the output interval to the day
            for key, a, b in pieces(t):
                f = (b - a) / dt if t > 0 else 0.0
                x = rows.setdefault(key, {"a": a, "asked": zero.copy(), "out_s": zero.copy(), "now": zero.copy(), "longest": zero.copy(), "full": 0.0, "got": 0.0, "taken": 0.0,
                                          "energy": 0.0, "uses": dict.fromkeys(uses, 0.0), "pmin": None, "steps": 0, "balances": [], "stored": None})
                x["b"] = b
                if t == 0:  # initial state: no interval behind it
                    x["stored"] = float(stored.sum()) if len(stored) else None
                    continue
                x["steps"] += 1
                x["balances"].append({k: v * f if k.endswith("_m3") and isinstance(v, (int, float)) else v for k, v in bal.items()})
                for n, u in enumerate(uses):
                    x["uses"][u] += f * float(other[2 * n + 1].sum())
                x["asked"] += f * asked
                x["got"] += f * float(got.sum())  # NaN (a delivery that cannot be computed) makes the sum unknown instead of smaller
                x["taken"] += f * float(taken.sum())
                x["energy"] += f * float(power.sum()) if energy else 0
                x["out_s"] += np.where(out, b - a, 0)
                x["now"] = np.where(out, x["now"] + (b - a), np.where(wants, 0, x["now"]))  # an interval without demand neither adds nor ends an interruption
                x["longest"] = np.maximum(x["longest"], x["now"])
                x["full"] += (b - a) if wants.any() and out.sum() == wants.sum() else 0
            # instants (storage, pressure) belong to the period that holds the end of the interval
            x["stored"] = float(stored.sum()) if len(stored) else None
            if len(p) and not np.isnan(p).all():
                i = int(np.nanargmin(p))
                if x["pmin"] is None or p[i] < x["pmin"][0]:
                    x["pmin"] = (float(p[i]), names[i], self.at(r["start"], t))
        source = self._source(run_id, last_t) if nodes is None and not layout.keys().isdisjoint(DAILY) else {}
        elements = json.loads(self.db.execute("SELECT elements FROM runs WHERE run_id=?", (run_id,)).fetchone()[0]) if source else {}
        known = lambda v: None if v is None or math.isnan(v) else v  # noqa: E731
        pda = json.loads(r["engine"])["settings"]["demand_model"] == "PDA"
        result = []
        for x in rows.values():
            asked, demand = float(x["asked"].sum()), x["asked"] > 0
            got = known(x["got"])
            some = x["steps"] > 0
            measured = some and got is not None and pda  # demand-driven runs deliver everything by construction: no service to measure
            use = {u: known(x["uses"][u]) if u in uses and some else None for u in USES}
            longest = int(x["longest"].argmax()) if measured and demand.any() and x["longest"].max() > 0 else None
            row = {
                "since": self.at(r["start"], x["a"]), "until": self.at(r["start"], x["b"]), "hours": (x["b"] - x["a"]) / 3600,
                "stored_volume": x["stored"], "withdrawn_volume": x["taken"] if some else None,
                "process_volume": use["process"], "treated_volume": x["taken"] - use["process"] if use["process"] is not None else None,
                "export_volume": use["export"], "loss_volume": use["loss"],
                "requested_volume": asked if some else None, "served_volume": got if some else None,
                "deficit_volume": max(asked - got, 0.0) if measured else None, "service": 100 * min(got / asked, 1.0) if measured and asked > 0 else None,
                "pump_energy": x["energy"] if energy and some else None,
                "minimum_pressure": x["pmin"][0] if x["pmin"] else None, "minimum_pressure_at": {"element_id": x["pmin"][1], "simulated_at": x["pmin"][2]} if x["pmin"] else None,
                "interruption": float((x["out_s"] * x["asked"]).sum()) / asked / 3600 if measured and asked > 0 else None,
                "longest_interruption": float(x["longest"].max()) / 3600 if measured and demand.any() else None, "longest_interruption_at": None if longest is None else names[longest],
                "full_interruption": x["full"] / 3600 if measured and demand.any() else None,
                "interrupted_nodes": int((x["out_s"][demand] > 0).sum()) if measured else None, "demand_nodes": int(demand.sum()),
                "balance": _period_balance(x["balances"]) if some and nodes is None else None,
                **(_period_source(source, x["a"], x["b"], elements) | _period_river(source, x["a"], x["b"], elements) if nodes is None else {})}
            row = {**dict.fromkeys(INDICATORS), "source_balance": None, **{k: [] for k in PARTS}, **row}
            row["system_balance"] = _period_system(row)
            result.append(row if nodes is None else {**row, **dict.fromkeys(SYSTEM_ONLY)})
        return result

    def _source(self, run_id: str, last_t: int) -> dict[int, dict[str, list[float]]]:
        """Values of the coupled sources and transfers at the instants where one of their days ends."""
        out: dict[int, dict] = {}
        for t, k, d in self.db.execute(f"SELECT t, variable, data FROM results WHERE run_id=? AND t<=? AND variable IN ({','.join('?' * len(SOURCE))}) ORDER BY t", (run_id, last_t, *SOURCE)):
            v = _unpack(d)
            if any(x is not None for x in v):
                out.setdefault(t, {})[k] = v
        return out

    def compare_summary(self, project: str, base: str, alternative: str, period: str = "total", sector: str | None = None) -> dict:
        """The same indicators for two runs, with the difference (alternative − base) where both periods coincide."""
        warnings, differences = self._pair(project, base, alternative)
        a, b = self.summary(project, base, period, sector)["rows"], self.summary(project, alternative, period, sector)["rows"]
        instant = lambda x, k: datetime.fromisoformat(x[k]) if x else None  # noqa: E731
        other = {instant(x, "since"): x for x in b}
        rows = []
        for x in a:
            y = other.get(instant(x, "since"))
            aligned = y is not None and instant(x, "until") == instant(y, "until")
            rows.append({"since": x["since"], "until": x["until"], "aligned": aligned, "values": {
                k: {"base": x[k], "alternative": y[k] if aligned else None, "difference": y[k] - x[k] if aligned and x[k] is not None and y[k] is not None else None} for k in INDICATORS},
                "balance": {"base": x["balance"], "alternative": y["balance"] if aligned else None},
                **{k: {"base": x[k], "alternative": y[k] if aligned else None} for k in ("source_balance", "system_balance", *PARTS)}})
        return {"base": base, "alternative": alternative, "period": period, "sector": sector, "indicators": INDICATORS, "interruption_fraction": INTERRUPTED, "warnings": warnings,
                "input_differences": differences, "rows": rows}


PARTS = ("sources", "transfers", "rivers", "wells")  # balances by element in each row of the summary
TERMS = {"inflow_m3": "source_inflow_volume", "rain_m3": "source_rain_volume", "transfer_in_m3": "source_transfer_in_volume", "evaporation_m3": "source_evaporation_volume",
         "extra_loss_m3": "source_extra_loss_volume", "spill_m3": "source_spill_volume", "supply_m3": "source_supply_volume", "release_m3": "source_release_volume",
         "other_m3": "source_other_served_volume", "transfer_out_m3": "source_transfer_out_volume"}


def _period_river(days: dict[int, dict], a: int, b: int, elements: dict) -> dict:
    """Rivers and wells over a period made of whole days. flow - taken upstream - other use - supply = downstream, in each river."""
    if b <= a or a not in days or b not in days:
        return {}
    times = sorted(t for t in days if a <= t <= b)
    ends, starts, size = [days[t] for t in times[1:]], [days[t] for t in times[:-1]], [(v - u) / 86400 for u, v in zip(times, times[1:])]  # size: of each exchange step, in days
    total = lambda k, i: math.fsum(x[k][i] for x in ends)  # noqa: E731
    out: dict = {}
    if rivers := elements.get("rivers"):
        above = {u for e in rivers for u in e["upstream"]}
        out["rivers"], low = [], set()
        for i, e in enumerate(rivers):
            low |= {n for n, x in enumerate(ends) if x["river_downstream_volume"][i] < x["river_remaining_requested_volume"][i] - 1}
            codes = [RESTRICTIONS[int(x["river_restriction"][i])] for x in starts]
            margins = [x["river_margin"][i] for x in starts if x.get("river_margin", {i: None})[i] is not None]  # not kept in a day without any
            out["rivers"].append({"id": e["id"], "name": e["name"], **{f"{k}_m3": total(f"river_{k}_volume", i) for k in ("flow", "upstream", "other_requested", "other_served", "supply", "remaining_requested", "downstream")},
                                  "restriction_days": {k: sum(n for c, n in zip(codes, size) if c == k) for k in RESTRICTIONS if k in codes}, "uncertain_days": sum(n for x, n in zip(starts, size) if x["river_uncertain"][i] == 1), "minimum_margin_m": min(margins, default=None)})
        out |= {"river_supply_volume": math.fsum(x["supply_m3"] for x in out["rivers"]), "river_downstream_volume": math.fsum(x["downstream_m3"] for x in out["rivers"] if x["id"] not in above), "river_below_remaining": sum(size[n] for n in low)}
    if wells := elements.get("wells"):
        out["wells"] = [{"id": e["id"], "name": e["name"], "sustainable_m3": total("well_sustainable_volume", i), "supply_m3": total("well_supply_volume", i),
                         "stopped_days": sum(n for x, n in zip(starts, size) if x["well_limit"][i] == 0)} for i, e in enumerate(wells)]
        out["well_supply_volume"] = math.fsum(x["supply_m3"] for x in out["wells"])
    return out


def _period_source(days: dict[int, dict], a: int, b: int, elements: dict) -> dict:
    """Balance of the sources over a period made of whole days of them; nothing otherwise (a calendar day can cut one in two).
    initial + inflow + rain + transfers in - every other term = final, in each source and in their sum."""
    if b <= a or a not in days or b not in days or "source_volume" not in days[b]:
        return {}
    inside = [x for t, x in days.items() if a < t <= b]
    add = lambda k: [math.fsum(v or 0.0 for v in xs) for xs in zip(*(x[k] for x in inside if k in x))]  # noqa: E731
    size, sums = len(days[b]["source_volume"]), {k: add(k) for k in SOURCE if k.startswith(("source_", "transfer_")) and k.endswith("_volume") and k not in ("source_volume", "transfer_transit_volume")}
    at = lambda k, i: sums[k][i] if sums[k] else 0.0  # noqa: E731
    sources = []
    for i in range(size):
        if days[b]["source_volume"][i] is None:  # fixed-level node without balance, in older results
            continue
        x = {"initial_m3": days[a]["source_volume"][i] * 1e6, **{name: at(k, i) for name, k in TERMS.items()}, "final_m3": days[b]["source_volume"][i] * 1e6, "gap_m3": at("source_gap_volume", i),
             "withdrawn_m3": at("source_supply_volume", i) + at("source_gap_volume", i),  # what EPANET took; gap: that - what Ribasim accounted as taken
             "other_requested_m3": at("source_other_requested_volume", i), "release_requested_m3": at("source_release_requested_volume", i)}
        if "sources" in elements:
            e = elements["sources"][i]
            # total, useful (above the dead volume) and operable (above the minimum of the intake) volumes are different things
            x = {"id": e["id"], "name": e["name"], **x, "useful_m3": max(x["final_m3"] - e["attributes"]["dead_volume_hm3"] * 1e6, 0.0), "operable_m3": max(x["final_m3"] - e["attributes"]["min_operable_volume_hm3"] * 1e6, 0.0) if e["in_network"] else None}
        sources.append(x)
    total = {k: math.fsum(x[k] or 0.0 for x in sources) for k in sources[0] if k not in ("id", "name")}
    # sent - lost - received = change of the water on its way
    transfers = [{"id": e["id"], "name": e["name"], "sent_m3": at("transfer_sent_volume", j), "loss_m3": at("transfer_loss_volume", j), "received_m3": at("transfer_received_volume", j),
                  "transit_initial_m3": days[a]["transfer_transit_volume"][j], "transit_final_m3": days[b]["transfer_transit_volume"][j]} for j, e in enumerate(elements.get("transfers", []))]
    return {"source_volume": total["final_m3"] / 1e6, "source_inflow_volume": total["inflow_m3"], "source_evaporation_volume": total["evaporation_m3"], "source_spill_volume": total["spill_m3"],
            "source_other_served_volume": total["other_m3"], "source_other_deficit_volume": max(total["other_requested_m3"] - total["other_m3"], 0.0),
            "source_transferred_volume": math.fsum(x["received_m3"] for x in transfers) if transfers else None,
            "source_balance": total, "sources": sources, "transfers": transfers}


def _period_system(row: dict) -> dict | None:
    """Everything that enters and leaves the system as a whole. What the network takes from a lake is internal, so a difference between the
    engines, in any of them, ends up in the residual. inputs - outputs - change of every storage = residual."""
    net, s, rivers, wells = row["balance"], row["source_balance"], row["rivers"], row["wells"]
    if not net or not (s or rivers or wells):
        return None
    s = s or {}
    g = lambda k: s.get(k) or 0.0  # noqa: E731
    river, well = (math.fsum(x["supply_m3"] for x in xs) for xs in (rivers, wells))
    x = {"inflow_m3": g("inflow_m3"), "rain_m3": g("rain_m3"), "river_m3": river, "well_m3": well, "fixed_level_m3": net["withdrawn_m3"] - g("withdrawn_m3") - river - well,  # from nodes without any limit
         "evaporation_m3": g("evaporation_m3"), "extra_loss_m3": g("extra_loss_m3"), "spill_m3": g("spill_m3"), "release_m3": g("release_m3"), "other_m3": g("other_m3"),
         "transfer_loss_m3": math.fsum(t["loss_m3"] for t in row["transfers"]), "delivered_m3": net["delivered_m3"], "emitters_m3": net["emitters_m3"],
         "source_change_m3": g("final_m3") - g("initial_m3"), "transit_change_m3": math.fsum(t["transit_final_m3"] - t["transit_initial_m3"] for t in row["transfers"]), "tank_change_m3": net["storage_change_m3"]}
    signs = [1] * 5 + [-1] * (len(x) - 5)
    x["residual_m3"] = math.fsum(k * v for k, v in zip(signs, x.values()))
    # against what the network moved: next to the evaporation of a lake any error would look small
    x["residual_pct"] = 100 * abs(x["residual_m3"]) / net["withdrawn_m3"] if net["withdrawn_m3"] > 1 else None
    return x


def _period_balance(xs: list[dict]) -> dict:
    """withdrawn = delivered (every use) + emitters + change of the tanks + residual, over the intervals of the period."""
    tot = {k: math.fsum(x[k] for x in xs) for k in ("withdrawn_m3", "served_m3", "emitters_m3", "storage_change_m3", "residual_m3")}
    size = max(abs(tot["withdrawn_m3"]), abs(tot["served_m3"]) + abs(tot["emitters_m3"]), abs(tot["storage_change_m3"]))
    return {"withdrawn_m3": tot["withdrawn_m3"], "delivered_m3": tot["served_m3"], "emitters_m3": tot["emitters_m3"], "storage_change_m3": tot["storage_change_m3"],
            "residual_m3": tot["residual_m3"], "residual_pct": 100 * abs(tot["residual_m3"]) / size if size > 1e-3 else 0.0,
            "intervals": len(xs), "intervals_outside_tolerance": sum(not x["within_tolerance"] for x in xs), "tolerance_pct": xs[0]["tolerance_pct"]}


def _diff(a, b, path: str = "") -> list[dict]:
    """Inputs that differ; lists of elements are matched by id."""
    if path == "changes":
        a, b = ({f"{x['element_kind']}:{x['element_id']}.{x['field']}": x["value"] for x in xs or []} for xs in (a, b))
    if path in ("sources", "rivers", "wells"):
        a, b = ({x.get("node_id") or x["id"]: x for x in xs or []} for xs in (a, b))
    if a == b:
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in sorted({*a, *b}) for x in _diff(a.get(k), b.get(k), f"{path}.{k}" if path else k)]
    if isinstance(a, list) and isinstance(b, list) and all(isinstance(x, dict) and "id" in x for x in [*a, *b]):
        return _diff({x["id"]: x for x in a}, {x["id"]: x for x in b}, path)
    short = lambda v: v[:80] + "…" if isinstance(v, str) and len(v) > 80 else v  # noqa: E731
    return [{"field": path, "base": short(a), "alternative": short(b)}]
