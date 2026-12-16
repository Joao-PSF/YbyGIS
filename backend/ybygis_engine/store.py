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
from .epanet import QUALITY, UNBALANCED, VARIABLES, Instant

BATCH = 5000  # values per results event
INTERRUPTED = 0.05  # a node is interrupted in an interval when it receives less than this fraction of what it asked
# indicator of the system -> unit, unit of the difference
INDICATORS = {
    "stored_volume": ("m3", "m3"),  # tanks, at the end of the period
    "withdrawn_volume": ("m3", "m3"), "requested_volume": ("m3", "m3"), "served_volume": ("m3", "m3"), "deficit_volume": ("m3", "m3"), "service": ("%", "p.p."),
    "minimum_pressure": ("mca", "mca"),
    "interruption": ("h", "h"),  # hours of interruption per node, weighted by the volume it asked
}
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
        return self._out(self._row(project, run_id))

    def runs(self, project: str, limit: int = 100) -> list[dict]:
        return [self._out(r) for r in self.db.execute("SELECT * FROM runs WHERE project_id=? ORDER BY created_at DESC LIMIT ?", (project, limit))]

    def _out(self, r: sqlite3.Row) -> dict:
        at = lambda t: None if t is None else self.at(r["start"], t)  # noqa: E731
        return {"schema_version": SCHEMA_VERSION, **{k: r[k] for k in ("run_id", "project_id", "system_id", "model_revision", "scenario_id", "input_hash", "state",
                "created_at", "started_at", "finished_at", "start", "duration_s", "interval_s")},
                # a cancelled or failed run keeps what was confirmed, marked as partial
                "partial": r["state"] != "completed" and r["last_t"] is not None,
                "last_confirmed_at": at(r["last_t"]), "last_valid_at": at(r["last_valid_t"]),
                **{k: json.loads(r[k]) if r[k] else None for k in ("engine", "warnings", "errors", "totals")}}

    def input(self, project: str, run_id: str) -> dict:
        return json.loads(self._row(project, run_id, "input")["input"])

    def map(self, project: str, run_id: str) -> dict:
        """Geometry and correspondence with the source register: fixed for the run, read once."""
        r = self._row(project, run_id, "elements, model_revision, project_id, system_id")
        return {"schema_version": SCHEMA_VERSION, "project_id": project, "system_id": r["system_id"], "model_revision": r["model_revision"],
                **(json.loads(r["elements"]) if r["elements"] else {"crs": None, "nodes": [], "links": []}), "source_map": self.input(project, run_id)["source_map"]}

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
        valid = valid and not any(UNBALANCED in q for q in x.quality.values())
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
        e = json.loads(self.db.execute("SELECT elements FROM runs WHERE run_id=?", (run_id,)).fetchone()[0])
        out, at = [], 0
        for k, (cls, _, _) in VARIABLES.items():
            els = [("link", x["id"]) for x in e["links"]] if cls == "link" else [("node", x["id"]) for x in e["nodes"] if cls in ("node", x["type"])]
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

    def events(self, project: str, run_id: str, after: int = 0, limit: int = 100, values: bool = True) -> tuple[list[dict], str]:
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
                    x["values"] = self._values(run_id, e["t"], e["first"], e["last"])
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
        kind = "link" if VARIABLES[variable][0] == "link" else "node"
        if not r["elements"]:
            raise NotFound(element_id)
        els = next(e for k, _, e in self.layout(run_id) if k == variable)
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
            (a["state"] != "completed" or b["state"] != "completed", "incomplete_series")) if bad], _diff(json.loads(a["input"]), json.loads(b["input"]))

    # ------------------------------------------------------------ indicators

    def summary(self, project: str, run_id: str, period: str = "total") -> dict:
        """Indicators of the whole system by period (total, day, week from Monday, month), in the time zone of the start."""
        r = self._row(project, run_id)
        return {"run_id": run_id, "state": r["state"], "period": period, "indicators": INDICATORS, "interruption_fraction": INTERRUPTED,
                "rows": self._summary(run_id, period, r["last_t"]) if r["last_t"] is not None else []}

    def _summarise(self, run_id: str, period: str, last_t: int) -> list[dict]:  # cached by the last instant, so a run in progress is read again
        import numpy as np  # only here: the engine runs without it

        r = self.db.execute("SELECT start, interval_s, duration_s FROM runs WHERE run_id=?", (run_id,)).fetchone()
        start, dt = datetime.fromisoformat(r["start"]), r["interval_s"]
        layout = {k: e for k, _, e in self.layout(run_id)}
        names = [e for _, e in layout["pressure"]]

        def read(variable: str):
            for t, d in self.db.execute("SELECT t, data FROM results WHERE run_id=? AND variable=? AND t<=? ORDER BY t", (run_id, variable, last_t)):
                yield t, np.frombuffer(d, dtype="d")

        def bucket(t: int):
            d = (start + timedelta(seconds=max(t - dt, 0))).date()  # a sum belongs to the interval that ends at t
            return {"day": d, "week": d - timedelta(days=d.weekday()), "month": d.replace(day=1)}.get(period)

        rows: dict = {}
        for (t, asked), (_, got), (_, taken), (_, stored), (_, p) in zip(*map(read, ("requested_volume", "served_volume", "withdrawn_volume", "stored_volume", "pressure"))):
            x = rows.setdefault(bucket(t), {"a": max(t - dt, 0), "asked": np.zeros(len(names)), "out_s": np.zeros(len(names)), "got": 0.0, "taken": 0.0, "pmin": None, "steps": 0})
            x["b"], x["stored"] = t, float(stored.sum()) if len(stored) else None
            if len(p) and not np.isnan(p).all():
                i = int(np.nanargmin(p))
                if x["pmin"] is None or p[i] < x["pmin"][0]:
                    x["pmin"] = (float(p[i]), names[i], self.at(r["start"], t))
            if t == 0:  # initial state: no interval behind it
                continue
            x["steps"] += 1
            x["asked"] += asked
            x["got"] += float(got.sum())  # NaN (a delivery that cannot be computed) makes the sum unknown instead of smaller
            x["taken"] += float(taken.sum())
            x["out_s"] += np.where((asked > 0) & ~(got >= INTERRUPTED * asked), dt, 0)
        known = lambda v: None if v is None or math.isnan(v) else v  # noqa: E731
        pda = json.loads(self.db.execute("SELECT engine FROM runs WHERE run_id=?", (run_id,)).fetchone()[0])["settings"]["demand_model"] == "PDA"
        out = []
        for x in rows.values():
            asked, demand = float(x["asked"].sum()), x["asked"] > 0
            got = known(x["got"])
            some = x["steps"] > 0
            measured = some and got is not None and pda  # demand-driven runs deliver everything by construction: no service to measure
            out.append({
                "since": self.at(r["start"], x["a"]), "until": self.at(r["start"], x["b"]), "hours": (x["b"] - x["a"]) / 3600,
                "stored_volume": x["stored"], "withdrawn_volume": x["taken"] if some else None, "requested_volume": asked if some else None, "served_volume": got if some else None,
                "deficit_volume": max(asked - got, 0.0) if measured else None, "service": 100 * min(got / asked, 1.0) if measured and asked > 0 else None,
                "minimum_pressure": x["pmin"][0] if x["pmin"] else None, "minimum_pressure_at": {"element_id": x["pmin"][1], "simulated_at": x["pmin"][2]} if x["pmin"] else None,
                "interruption": float((x["out_s"] * x["asked"]).sum()) / asked / 3600 if measured and asked > 0 else None,
                "interrupted_nodes": int((x["out_s"][demand] > 0).sum()) if measured else None, "demand_nodes": int(demand.sum())})
        return out

    def compare_summary(self, project: str, base: str, alternative: str, period: str = "total") -> dict:
        """The same indicators for two runs, with the difference (alternative − base) where both periods coincide."""
        warnings, differences = self._pair(project, base, alternative)
        a, b = self.summary(project, base, period)["rows"], self.summary(project, alternative, period)["rows"]
        instant = lambda x, k: datetime.fromisoformat(x[k]) if x else None  # noqa: E731
        other = {instant(x, "since"): x for x in b}
        rows = []
        for x in a:
            y = other.get(instant(x, "since"))
            aligned = y is not None and instant(x, "until") == instant(y, "until")
            rows.append({"since": x["since"], "until": x["until"], "aligned": aligned, "values": {
                k: {"base": x[k], "alternative": y[k] if aligned else None, "difference": y[k] - x[k] if aligned and x[k] is not None and y[k] is not None else None} for k in INDICATORS}})
        return {"base": base, "alternative": alternative, "period": period, "indicators": INDICATORS, "interruption_fraction": INTERRUPTED, "warnings": warnings,
                "input_differences": differences, "rows": rows}


def _diff(a, b, path: str = "") -> list[dict]:
    """Inputs that differ; lists of elements are matched by id."""
    if path == "changes":
        a, b = ({f"{x['element_kind']}:{x['element_id']}.{x['field']}": x["value"] for x in xs or []} for xs in (a, b))
    if a == b:
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        return [x for k in sorted({*a, *b}) for x in _diff(a.get(k), b.get(k), f"{path}.{k}" if path else k)]
    if isinstance(a, list) and isinstance(b, list) and all(isinstance(x, dict) and "id" in x for x in [*a, *b]):
        return _diff({x["id"]: x for x in a}, {x["id"]: x for x in b}, path)
    short = lambda v: v[:80] + "…" if isinstance(v, str) and len(v) > 80 else v  # noqa: E731
    return [{"field": path, "base": short(a), "alternative": short(b)}]
