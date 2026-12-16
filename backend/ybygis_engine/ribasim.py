"""Adapter of Ribasim (Deltares, MIT): one storage basin advanced one exchange at a time by its library (BMI functions).

The library starts a Julia runtime (about 6 s and 800 MB), so each run has it in a process of its own: the memory goes back
when the run ends, and a crash there is an error of that run. Ribasim's allocation layer is marked experimental ("do not use
in production") in this version and stays off: who may take how much is decided in source.py.

The program is not distributed with this one: YBY_RIBASIM_HOME names the folder where the official package was extracted.
"""

import ctypes
import multiprocessing
import os
import sqlite3
import sys
import tempfile
from ctypes import byref, c_char_p, c_double, c_int, c_void_p
from datetime import datetime, timedelta
from pathlib import Path

from .contract import Source, issue

VERSION = "2026.2.0"  # the one this adapter was verified with
DAY = 86400
OPEN_TIMEOUT_S, STEP_TIMEOUT_S = 180, 60
# level band (m) in which Ribasim fades a withdrawal as the level nears its minimum, and depth at which a basin counts as dry
BAND_M, DRY_M = 0.001, 0.01
SPILL_HEAD_M = 0.001  # everything above the capacity leaves through a crest this thin: no spillway curve is assumed
SETTINGS = {"level_difference_threshold_m": BAND_M, "depth_threshold_m": DRY_M, "spill_head_m": SPILL_HEAD_M, "allocation": "off (experimental in Ribasim)"}
BASIN, OUT, INFLOW, SUPPLY, OTHER, SPILL = 1, 2, 3, 4, 5, 6  # node ids; OUT only collects what leaves


def library() -> Path | None:
    home = os.environ.get("YBY_RIBASIM_HOME")
    if not home:
        return None
    p = Path(home) / ("bin/libribasim.dll" if sys.platform == "win32" else "lib/libribasim.so")
    return p if p.is_file() else None


class RibasimError(Exception):
    pass


def profile(s: Source) -> list[tuple[float, float]]:
    """(level, area in m2). The area of each stretch of the curve is its slope, as in the rest of the product. From levels and
    volumes alone Ribasim would derive an area that varies along the stretch, another one, and refuse curves where it falls.
    Between two stretches the area changes over 1 mm centred on the point, which keeps the volume of every point."""
    c = s.level_volume
    slopes = [(v1 - v0) * 1e6 / (h1 - h0) for (h0, v0), (h1, v1) in zip(c, c[1:])]
    half = min(0.001, *((h1 - h0) / 4 for (h0, _), (h1, _) in zip(c, c[1:]))) / 2
    inner = [(h + side * half, a) for (h, _), a0, a1 in zip(c[1:], slopes, slopes[1:]) for side, a in ((-1, a0), (1, a1))]
    return [(c[0][0], slopes[0]), *inner, (c[-1][0], slopes[-1])]


def write_model(folder: Path, s: Source, start: datetime, duration_s: int) -> None:
    """The basin as a Ribasim model: the official program (`ribasim ribasim.toml`) also runs this folder."""
    (folder / "input").mkdir(parents=True)
    at = lambda t: (start + timedelta(seconds=t)).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S.000")  # noqa: E731
    crest = s.level(s.capacity_hm3)

    def daily(xs, k):  # forward filled; the reader needs at least two rows
        return [(at(DAY * i), v * k) for i, v in enumerate(xs)] + [(at(max(DAY * len(xs), duration_s)), xs[-1] * k)]

    inflow, evaporation = daily(s.inflow_m3s.values, 1), daily(s.evaporation_mm_day.values, 1 / 1000 / DAY)
    peak = max(s.inflow_m3s.values) + max(s.initial_volume_hm3 - s.capacity_hm3, 0) * 1e6 / DAY
    db = sqlite3.connect(folder / "input" / "database.gpkg")
    db.executescript("""
        CREATE TABLE Node (fid INTEGER PRIMARY KEY, node_id INTEGER, node_type TEXT, name TEXT, subnetwork_id INTEGER, route_priority INTEGER, cyclic_time INTEGER);
        CREATE TABLE Link (fid INTEGER PRIMARY KEY, link_id INTEGER, from_node_id INTEGER, to_node_id INTEGER, link_type TEXT, name TEXT);
        CREATE TABLE "Basin / profile" (node_id INTEGER, level REAL, area REAL, storage REAL);
        CREATE TABLE "Basin / state" (node_id INTEGER, level REAL);
        CREATE TABLE "Basin / time" (node_id INTEGER, time TEXT, potential_evaporation REAL, precipitation REAL, drainage REAL, infiltration REAL, surface_runoff REAL);
        CREATE TABLE "FlowBoundary / time" (node_id INTEGER, time TEXT, flow_rate REAL);
        CREATE TABLE "UserDemand / static" (node_id INTEGER, demand REAL, return_factor REAL, min_level REAL, demand_priority INTEGER);
        CREATE TABLE "TabulatedRatingCurve / static" (node_id INTEGER, level REAL, flow_rate REAL);""")
    db.executemany("INSERT INTO Node (fid, node_id, node_type, name, cyclic_time) VALUES (?1, ?1, ?2, ?3, 0)", [
        (BASIN, "Basin", "source"), (OUT, "Basin", "out"), (INFLOW, "FlowBoundary", "inflow"), (SUPPLY, "UserDemand", "supply"), (OTHER, "UserDemand", "other"), (SPILL, "TabulatedRatingCurve", "spill")])
    db.executemany("INSERT INTO Link VALUES (?1, ?1, ?2, ?3, 'flow', NULL)", [
        (i, a, b) for i, (a, b) in enumerate([(INFLOW, BASIN), (BASIN, SUPPLY), (SUPPLY, OUT), (BASIN, OTHER), (OTHER, OUT), (BASIN, SPILL), (SPILL, OUT)], 1)])
    # the second basin is so wide and so low that it never acts on the first: its storage counts the spilled volume
    db.executemany('INSERT INTO "Basin / profile" VALUES (?,?,?,NULL)', [(BASIN, h, a) for h, a in profile(s)] + [(OUT, -1000, 1e9), (OUT, -999, 1e9)])
    db.executemany('INSERT INTO "Basin / state" VALUES (?,?)', [(BASIN, s.level(s.initial_volume_hm3)), (OUT, -999.5)])
    db.executemany('INSERT INTO "Basin / time" VALUES (?,?,?,0,0,0,0)', [(BASIN, t, v) for t, v in evaporation] + [(OUT, t, 0) for t in (at(0), at(duration_s))])
    db.executemany('INSERT INTO "FlowBoundary / time" VALUES (?,?,?)', [(INFLOW, t, v) for t, v in inflow])
    db.executemany('INSERT INTO "UserDemand / static" VALUES (?,0,0,?,1)', [
        (SUPPLY, s.level(s.min_operable_volume_hm3)), (OTHER, s.level(s.other_use.min_volume_hm3 if s.other_use else 0))])
    db.executemany('INSERT INTO "TabulatedRatingCurve / static" VALUES (?,?,?)', [(SPILL, crest, 0), (SPILL, crest + SPILL_HEAD_M, 2 * peak + 1)])
    db.commit()
    db.close()
    (folder / "ribasim.toml").write_text("\n".join([
        f"starttime = {at(0)[:19]}", f"endtime = {at(duration_s)[:19]}", 'crs = "EPSG:4326"', 'input_dir = "input"', 'results_dir = "results"', f'ribasim_version = "{VERSION}"',
        "[solver]", f"level_difference_threshold = {BAND_M}", f"depth_threshold = {DRY_M}", "[logging]", "progress = false", 'verbosity = "warn"', ""]), encoding="utf-8")


def _serve(pipe, lib_path: str, toml: str) -> None:
    """Child process: opens the model, then answers one message for each exchange."""
    os.dup2(os.open(os.devnull, os.O_WRONLY), 1)  # the library prints a banner; stdout belongs to the command line
    try:
        os.environ["PATH"] = os.path.dirname(lib_path) + os.pathsep + os.environ.get("PATH", "")  # Julia finds its own libraries there
        lib = ctypes.CDLL(lib_path, winmode=8) if sys.platform == "win32" else ctypes.CDLL(lib_path)
        lib.update_until.argtypes = [c_double]

        def call(fn, *args):
            if getattr(lib, fn)(*args):
                b = ctypes.create_string_buffer(1 << 20)
                lib.get_last_bmi_error(b)
                raise RibasimError(b.value.decode("utf-8", "replace")[:2000] or f"{fn} não convergiu.")

        def var(name: bytes):
            n, p = c_int(), c_void_p()
            call("get_var_shape", c_char_p(name), byref(n))
            call("get_value_ptr", c_char_p(name), byref(p))
            return ctypes.cast(p, ctypes.POINTER(c_double * n.value)).contents

        def state():
            storage, used = var(b"basin.storage"), var(b"user_demand.cumulative_inflow")
            return {"storage": storage[0], "level": var(b"basin.level")[0], "out": storage[1], "supply": used[0], "other": used[1], "inflow": var(b"flow_boundary.cumulative_flow")[0]}

        b = ctypes.create_string_buffer(256)
        call("get_version", b)
        if b.value.decode() != VERSION:
            raise RibasimError(f"Ribasim {b.value.decode()} instalado; este adaptador foi verificado com a {VERSION}.")
        call("initialize", c_char_p(toml.encode()))
        pipe.send(("ok", state()))
        while True:
            t, supply, other = pipe.recv()
            demand = var(b"user_demand.demand")
            demand[0], demand[1] = supply, other
            call("update_until", float(t))
            pipe.send(("ok", state()))
    except EOFError:
        pass  # the run ended
    except Exception as e:
        pipe.send(("error", str(e)))


class Basin:
    """Context manager. `state` has storage (m3 above the bottom of the curve), level (m) and volumes (m3) accumulated since the start."""

    def __init__(self, s: Source, start: datetime, duration_s: int):
        lib = library()
        if not lib:
            raise RibasimError("Ribasim não encontrado.")
        self.dir = tempfile.TemporaryDirectory(prefix="yby-ribasim-", ignore_cleanup_errors=True)
        folder = Path(self.dir.name) / "m"
        write_model(folder, s, start, duration_s)
        ctx = multiprocessing.get_context("spawn")
        self.pipe, end = ctx.Pipe()
        self.process = ctx.Process(target=_serve, args=(end, str(lib), str(folder / "ribasim.toml")), daemon=True)
        self.process.start()
        end.close()  # so that the end of the child is noticed here

    def __enter__(self):
        try:
            self.state = self._answer(OPEN_TIMEOUT_S)
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        self.pipe.close()
        self.process.join(5)  # the child leaves when the pipe closes
        if self.process.is_alive():
            self.process.terminate()
            self.process.join()
        self.dir.cleanup()

    def advance(self, t: int, supply_m3s: float, other_m3s: float) -> dict:
        """Up to `t` seconds from the start with these two withdrawals."""
        try:
            self.pipe.send((t, supply_m3s, other_m3s))
        except OSError:
            pass  # the child is gone; what it said before, or that it ended, comes in the answer
        self.state = self._answer(STEP_TIMEOUT_S)
        return self.state

    def _answer(self, timeout: float) -> dict:
        try:
            if not self.pipe.poll(timeout):
                raise RibasimError(f"O Ribasim não respondeu em {timeout:g} s.")
            kind, x = self.pipe.recv()
        except (EOFError, OSError):
            raise RibasimError("O processo do Ribasim terminou durante o cálculo.") from None
        if kind == "error":
            raise RibasimError(x)
        return x


def missing() -> list[dict]:
    return [] if library() else [issue("error", "ribasim_missing", f"O balanço do manancial precisa do Ribasim {VERSION}: defina YBY_RIBASIM_HOME com a pasta do pacote oficial.", field="sources")]
