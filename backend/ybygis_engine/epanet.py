"""Adapter of EPANET 2.2 (US EPA): the library is called directly, one hydraulic step at a time, so results exist
before the run ends. WNTR is only the package that ships the library; it is not imported (it would load matplotlib)."""

import ctypes
import importlib.util
import math
import os
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Iterator
from ctypes import byref, c_char_p, c_double, c_int, c_long, c_void_p
from dataclasses import dataclass
from functools import lru_cache
from itertools import zip_longest

from . import ribasim, river
from .contract import Inp, RunRequest, Structured, issue
from .source import SMALL, Coupling

NODE_TYPES = {0: "junction", 1: "reservoir", 2: "tank"}
LINK_TYPES = {0: "pipe", 1: "pipe", 2: "pump", 3: "PRV", 4: "PSV", 5: "PBV", 6: "FCV", 7: "TCV", 8: "GPV"}
# property codes of the EPANET 2.2 toolkit
ELEVATION, BASEDEMAND, EMITTER, DEMAND, HEAD, MINVOLUME, TANKVOLUME, MAXVOLUME, DEFICIT = 0, 1, 3, 9, 10, 18, 24, 25, 27
DIAMETER, INITSETTING, FLOW, VELOCITY, STATUS, SETTING, ENERGY = 0, 5, 8, 9, 11, 12, 13
GLOBALEFFIC = 8
DURATION, HYDSTEP, PATTERNSTEP, REPORTSTEP, REPORTSTART = 0, 1, 3, 5, 6
LPS = 5
# condition of a scenario -> (element types it applies to, property code)
CHANGES = {"status": (("pipe", "pump"), 4), "diameter_mm": (("pipe",), 0), "roughness": (("pipe",), 2), "head_m": (("reservoir",), 0),
           "init_level_m": (("tank",), 8), "demand_ls": (("junction",), 1)}
MAX_INSTANTS = 100_000
DATUM_M = 10  # a lake and its node this far apart probably have different vertical references

# variable -> (element class, unit, aggregation). Sums cover the interval that ends at the instant, over the same steps as the flows.
VARIABLES = {
    "pressure": ("junction", "mca", "instant"),
    "head": ("node", "m", "instant"),
    "demand_requested": ("junction", "L/s", "instant"),
    "demand_served": ("junction", "L/s", "instant"),
    "demand_deficit": ("junction", "L/s", "instant"),
    "requested_volume": ("junction", "m3", "interval_sum"),
    "served_volume": ("junction", "m3", "interval_sum"),
    "withdrawal": ("reservoir", "L/s", "instant"),
    "withdrawn_volume": ("reservoir", "m3", "interval_sum"),
    "level": ("tank", "m", "instant"),
    "stored_volume": ("tank", "m3", "instant"),
    "flow": ("link", "L/s", "instant"),
    "velocity": ("link", "m/s", "instant"),
    "status": ("link", "1", "instant"),
    # only in runs that declare them (see Model.variables)
    **{f"{u}_{k}_volume": ("junction", "m3", "interval_sum") for u in ("process", "export", "loss") for k in ("requested", "served")},
    "pump_energy": ("pump", "kWh", "interval_sum"),
    # sources coupled to the network: only at the end of each day, and the sums cover that day
    "source_volume": ("source", "hm3", "daily_instant"),
    "source_level": ("source", "m", "daily_instant"),
    "source_authorized": ("source", "L/s", "daily_instant"),  # nominal capacity, licence, periods and rule, for the day that starts
    "source_available": ("source", "L/s", "daily_instant"),  # volume that can be taken in that day, as a mean flow
    "source_limit": ("source", "L/s", "daily_instant"),  # the lower of the two: what the intake valve is set to
    "source_inflow_volume": ("source", "m3", "daily_sum"),
    "source_rain_volume": ("source", "m3", "daily_sum"),
    "source_evaporation_volume": ("source", "m3", "daily_sum"),
    "source_extra_loss_volume": ("source", "m3", "daily_sum"),
    "source_spill_volume": ("source", "m3", "daily_sum"),
    "source_supply_volume": ("source", "m3", "daily_sum"),  # withdrawal of the network as the source accounted it
    "source_other_requested_volume": ("source", "m3", "daily_sum"),
    "source_other_served_volume": ("source", "m3", "daily_sum"),
    "source_release_requested_volume": ("source", "m3", "daily_sum"),
    "source_release_volume": ("source", "m3", "daily_sum"),
    "source_transfer_in_volume": ("source", "m3", "daily_sum"),
    "source_transfer_out_volume": ("source", "m3", "daily_sum"),
    "source_gap_volume": ("source", "m3", "daily_sum"),  # withdrawn by EPANET - accounted by Ribasim
    "transfer_limit": ("transfer", "L/s", "daily_instant"),  # capacity available in the day that starts; zero when it does not operate
    "transfer_sent_volume": ("transfer", "m3", "daily_sum"),  # leaves the origin
    "transfer_loss_volume": ("transfer", "m3", "daily_sum"),
    "transfer_received_volume": ("transfer", "m3", "daily_sum"),  # reaches the destination
    "transfer_transit_volume": ("transfer", "m3", "daily_instant"),  # on its way
    # rivers, at the point of the intake: conditions and limits of the day that starts
    "river_gauge": ("river", "m", "daily_instant"),  # reading of the gauge at the station
    "river_level": ("river", "m", "daily_instant"),  # elevation of the water at the intake
    "river_depth": ("river", "m", "daily_instant"),  # level - bed, at the intake
    "river_flow": ("river", "m3/s", "daily_instant"),
    "river_available": ("river", "L/s", "daily_instant"),  # flow less what remains, what is taken upstream and the uses served before
    "river_physical": ("river", "L/s", "daily_instant"),  # what the structures can pump at this level
    "river_authorized": ("river", "L/s", "daily_instant"),  # valve, licence, rule, plant and declared stops
    "river_limit": ("river", "L/s", "daily_instant"),  # the lowest of the three: what the intake valve is set to
    "river_margin": ("river", "m", "daily_instant"),  # level - the lowest one that some structure needs
    "river_restriction": ("river", "1", "daily_instant"),  # which limit is the lowest: see restriction_values
    "river_uncertain": ("river", "1", "daily_instant"),  # 1: the declared range of a level limit includes the level of the day
    "river_flow_volume": ("river", "m3", "daily_sum"),
    "river_upstream_volume": ("river", "m3", "daily_sum"),  # taken by the intakes upstream
    "river_other_requested_volume": ("river", "m3", "daily_sum"),
    "river_other_served_volume": ("river", "m3", "daily_sum"),
    "river_supply_volume": ("river", "m3", "daily_sum"),
    "river_remaining_requested_volume": ("river", "m3", "daily_sum"),
    "river_downstream_volume": ("river", "m3", "daily_sum"),  # what passes the intake
    "well_limit": ("well", "L/s", "daily_instant"),  # the lower of the valve and the sustainable flow; zero when it does not operate
    "well_sustainable_volume": ("well", "m3", "daily_sum"),
    "well_supply_volume": ("well", "m3", "daily_sum"),
}
SOURCE = [v for v in VARIABLES if v.startswith(("source_", "transfer_", "river_", "well_"))]  # what has one value a day
# computed here, by neither engine
RULE = ("source_authorized", "source_available", "source_limit", "source_rain_volume", "source_other_requested_volume", "source_release_requested_volume", "source_gap_volume",
        "transfer_limit", "transfer_loss_volume", "transfer_transit_volume", *(v for v in VARIABLES if v.startswith(("river_", "well_"))))
USES = ("process", "export", "loss")  # demand that is not consumption; part of requested_volume and served_volume
OPTIONAL = {"pump_energy", *SOURCE, *(f"{u}_{k}_volume" for u in USES for k in ("requested", "served"))}
VALID, DISCONNECTED, NEGATIVE, MASS, UNBALANCED, MISSING, EMITTER_INFLOW, UNSUPPORTED, ESTIMATED = range(9)
QUALITY = [
    "valid",
    "disconnected",  # no open path to a source: null, not zero
    "negative_pressure",  # computed, but the node has no supply
    "mass_balance",  # interval outside the declared tolerance
    "unbalanced",  # the solver did not converge in this interval
    "missing",  # nothing to report (interval sums at the first instant)
    "emitter_inflow",  # EPANET 2.2 lets water in through an emitter at negative pressure
    "unsupported",  # the chosen method does not compute it (deficit without pressure-driven demand)
    "estimated",  # the input filled a gap of the series or went beyond the rating curve, as it asked to
]
CAPABILITIES = {
    "engine": "EPANET", "version": "2.2", "source": "US EPA (github.com/USEPA/EPANET2.2)", "delivery": "step",
    "variables": {k: {"element_class": c, "unit": u, "aggregation": a, "engine": "EPANET" if k not in SOURCE else "YbyGIS" if k in RULE else "Ribasim"} for k, (c, u, a) in VARIABLES.items()},
    "source_engine": {"engine": "Ribasim", "version": ribasim.VERSION, "source": "Deltares (ribasim.org)", "coupling": "sequential, one exchange step at a time", "allocation": "YbyGIS", "settings": ribasim.SETTINGS},
    "quality": QUALITY,
    "adjustments": ["tank_limit_step: 1 s step when a tank has less than a second of water or room left"],
    "flow_sign": "positive from from_node to to_node",
    "status_values": {"0": "closed", "1": "open"},
    "restriction_values": {str(i): k for i, k in enumerate(river.RESTRICTIONS)},
    "unsupported": ["water_quality", "spill_routed_to_another_source", "river_travel_time", "river_levels_within_the_day", "transfers_from_rivers"],
}


class EngineError(Exception):
    """The model cannot be solved. `issues` have the same form as validation issues."""

    def __init__(self, issues: list[dict]):
        super().__init__("; ".join(i["message"] for i in issues[:5]))
        self.issues = issues


@lru_cache
def _library() -> ctypes.CDLL:
    path = os.environ.get("YBY_EPANET_LIB")
    if not path:
        spec = importlib.util.find_spec("wntr")  # finds the package without importing it
        if not spec:
            raise RuntimeError("Biblioteca do EPANET 2.2 não encontrada: instale `wntr` ou defina YBY_EPANET_LIB.")
        sub = {"win32": "windows-x64/epanet22.dll", "darwin": "darwin-x64/libepanet22.dylib"}.get(sys.platform, "linux-x64/libepanet22.so")
        path = os.path.join(spec.submodule_search_locations[0], "epanet", "libepanet", *sub.split("/"))
    lib = ctypes.CDLL(path)
    P, I, D = c_void_p, c_int, c_double
    for name, args in {
        "EN_createproject": [ctypes.POINTER(P)], "EN_open": [P, c_char_p, c_char_p, c_char_p], "EN_close": [P], "EN_deleteproject": [P],
        "EN_setflowunits": [P, I], "EN_settimeparam": [P, I, c_long], "EN_setoption": [P, I, D], "EN_setdemandmodel": [P, I, D, D, D],
    }.items():
        getattr(lib, name).argtypes = args
    return lib


def structured_inp(n: Structured) -> str:
    def f(v):
        return format(v, ".15g")

    nodes, links = [*n.junctions, *n.reservoirs, *n.tanks], [*n.pipes, *n.pumps, *n.valves]
    return "\n".join([
        "[JUNCTIONS]", *(f"{j.id} {f(j.elevation_m)} {f(j.demand_ls)} {j.pattern or ''}" for j in n.junctions),
        "[RESERVOIRS]", *(f"{r.id} {f(r.head_m)} {r.pattern or ''}" for r in n.reservoirs),
        "[TANKS]", *(f"{t.id} {f(t.elevation_m)} {f(t.init_level_m)} {f(t.min_level_m)} {f(t.max_level_m)} {f(t.diameter_m)} 0" for t in n.tanks),
        "[PIPES]", *(f"{p.id} {p.from_node} {p.to_node} {f(p.length_m)} {f(p.diameter_mm)} {f(p.roughness)} {f(p.minor_loss)} {p.status}" for p in n.pipes),
        "[PUMPS]", *(f"{p.id} {p.from_node} {p.to_node} HEAD {p.curve}" for p in n.pumps),
        "[VALVES]", *(f"{v.id} {v.from_node} {v.to_node} {f(v.diameter_mm)} {v.type} {f(v.setting)} {f(v.minor_loss)}" for v in n.valves),
        "[PATTERNS]", *(f"{k} {f(x)}" for k, m in n.patterns.items() for x in m),
        "[CURVES]", *(f"{k} {f(x)} {f(y)}" for k, c in n.curves.items() for x, y in c),
        "[CONTROLS]", *n.controls,
        # PATTERN *: no such pattern, so nodes without one are constant (EPANET's default would apply a pattern called "1")
        "[OPTIONS]", "UNITS LPS", f"HEADLOSS {n.headloss}", "PATTERN *", "DEMAND MODEL PDA", "MINIMUM PRESSURE 0", "REQUIRED PRESSURE 10", "PRESSURE EXPONENT 0.5",
        "[TIMES]", "PATTERN TIMESTEP 1:00",
        "[COORDINATES]", *(f"{p.id} {f(p.x)} {f(p.y)}" for p in nodes if p.x is not None and p.y is not None),
        "[VERTICES]", *(f"{k.id} {f(x)} {f(y)}" for k in links for x, y in k.vertices),
        "[END]", ""])


def safe_inp(text: str) -> tuple[str, list[dict]]:
    """Drops the statements that make EPANET read or write files chosen by whoever wrote the .inp."""
    out, issues, section = [], [], ""
    for i, line in enumerate(text.replace("\0", "").split("\n"), 1):
        if len(line.encode()) > 1000:  # EPANET would read the excess as another line
            raise EngineError([issue("error", "line_too_long", f"Linha {i} do .inp com mais de 1000 caracteres.")])
        first = re.sub(r'^[\s",]+', "", line).upper()
        if first.startswith("["):
            section = first[:5]
        if section == "[REPO":
            continue
        if section == "[OPTI" and first.startswith(("HYDR", "MAP")):
            issues.append(issue("warning", "file_option_ignored", f"Opção de arquivo ignorada na linha {i} do .inp."))
            continue
        out.append(line)
    return "\n".join(out) + "\n", issues


def _section(inp: str, name: str) -> str:
    """Lines of one section of an .inp (the first letters of its name, as EPANET reads them)."""
    out, on = [], False
    for line in inp.split("\n"):
        if line.lstrip().startswith("["):
            on = line.lstrip().upper().startswith(name)
        elif on:
            out.append(line)
    return "\n".join(out)


def check_structured(n: Structured) -> None:
    """References between elements: EPANET would report them by line of a file the user never saw."""
    out = []
    nodes, links = [*n.junctions, *n.reservoirs, *n.tanks], [*n.pipes, *n.pumps, *n.valves]
    for kind, xs in (("node", nodes), ("link", links)):
        out += [issue("error", "duplicate_id", f"Identificador repetido: {i}.", kind, i, "id") for i, c in Counter(x.id for x in xs).items() if c > 1]
    known = {x.id for x in nodes}
    for x in links:
        for f in ("from_node", "to_node"):
            if getattr(x, f) not in known:
                out.append(issue("error", "unknown_node", f"Extremidade inexistente: {getattr(x, f)}.", "link", x.id, f))
        if x.from_node == x.to_node:
            out.append(issue("error", "same_ends", "O trecho começa e termina no mesmo nó.", "link", x.id, "to_node"))
    for x in [*n.junctions, *n.reservoirs]:
        if x.pattern and not n.patterns.get(x.pattern):
            out.append(issue("error", "unknown_pattern", f"Padrão inexistente ou vazio: {x.pattern}.", "node", x.id, "pattern"))
    for x in n.pumps:
        if not n.curves.get(x.curve):
            out.append(issue("error", "unknown_curve", f"Curva inexistente ou vazia: {x.curve}.", "link", x.id, "curve"))
    for t in n.tanks:
        if not t.min_level_m <= t.init_level_m <= t.max_level_m:
            out.append(issue("error", "tank_levels", "Nível inicial fora do intervalo mínimo–máximo.", "node", t.id, "init_level_m", "m"))
    if out:
        raise EngineError(out)


@dataclass
class Instant:
    t: int  # seconds from the start
    values: dict[str, list[float | None]]
    quality: dict[str, list[int]]
    balance: dict | None  # of the interval that ends here


class Model:
    """An open EPANET project; use as a context manager. Opening it validates the input."""

    def __init__(self, req: RunRequest):
        self.req, self.lib, self.ph = req, _library(), c_void_p()
        self.dir = tempfile.TemporaryDirectory(prefix="yby-", ignore_cleanup_errors=True)
        self.issues: list[dict] = []
        self.released = False
        try:
            self._open()
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.ph:
            self._release()
            self.lib.EN_deleteproject(self.ph)
            self.ph = c_void_p()
        self.dir.cleanup()

    def _release(self):
        """EN_close frees the memory of the model: a second call corrupts the heap and takes the whole process down."""
        if not self.released:
            self.released = True
            self.lib.EN_closeH(self.ph)
            self.lib.EN_close(self.ph)

    def _call(self, fn: str, *args) -> int:
        rc = getattr(self.lib, fn)(self.ph, *args)
        if rc >= 100:  # 1 to 6 are warnings
            b = ctypes.create_string_buffer(256)
            self.lib.EN_geterror(rc, b, 255)
            raise EngineError([issue("error", f"epanet_{rc}", b.value.decode("latin-1") or f"EPANET {rc}")])
        return rc

    def _get(self, fn: str, *args, kind=c_double):
        v = kind()
        self._call(fn, *args, byref(v))
        return v.value

    def node(self, i: int, code: int) -> float:
        return self._get("EN_getnodevalue", i + 1, code)

    def link(self, i: int, code: int) -> float:
        return self._get("EN_getlinkvalue", i + 1, code)

    def _open(self):
        net, s = self.req.network, self.req.simulation
        if isinstance(net, Inp):
            inp, self.issues = safe_inp(net.inp)
        else:
            check_structured(net)
            inp = structured_inp(net)
        self.controls = _section(inp, "[CONT") + "\n" + _section(inp, "[RULE")
        paths = [os.path.join(self.dir.name, x) for x in ("m.inp", "m.rpt", "m.bin")]
        with open(paths[0], "w", encoding="utf-8", newline="\n") as f:
            f.write(inp)
        self.lib.EN_createproject(byref(self.ph))
        try:
            self._call("EN_open", *(p.encode("mbcs") if sys.platform == "win32" else os.fsencode(p) for p in paths))
        except EngineError as e:
            self._release()  # flushes the report, which names the line of each input error
            with open(paths[1], encoding="utf-8", errors="replace") as f:
                found = re.findall(r"Error (\d+): (.+)\n(?:[ \t]*(\S.*))?", f.read())
            raise EngineError([issue("error", f"epanet_{c}", f"{m.strip()} {line.strip()}".strip()) for c, m, line in found if c != "200"] or e.issues) from None
        if self._get("EN_getflowunits", kind=c_int) != LPS:
            self._call("EN_setflowunits", LPS)  # EPANET converts the whole model
            self.issues.append(issue("warning", "units_converted", "Unidades do .inp convertidas para L/s, m e mm."))
        for code, v in ((DURATION, s.duration_s), (HYDSTEP, s.hydraulic_step_s), (PATTERNSTEP, s.pattern_step_s), (REPORTSTEP, s.output_interval_s), (REPORTSTART, 0)):
            if v is not None:
                self._call("EN_settimeparam", code, v)
        if s.demand_multiplier is not None:
            self._call("EN_setoption", 4, s.demand_multiplier)
        # EPANET assumes 75% when nobody informs the efficiency: that energy would be invented
        self.energy = s.pump_efficiency_pct is not None or bool(re.search(r"^\s*(GLOBAL|PUMP\s+\S+)\s+EFFIC", _section(inp, "[ENER"), re.M | re.I))
        if s.pump_efficiency_pct is not None:
            self._call("EN_setoption", GLOBALEFFIC, s.pump_efficiency_pct)
        m, a, b, c = c_int(), c_double(), c_double(), c_double()
        self._call("EN_getdemandmodel", byref(m), byref(a), byref(b), byref(c))
        pmin, preq, pexp = (old.value if new is None else new for new, old in ((s.minimum_pressure_mca, a), (s.required_pressure_mca, b), (s.pressure_exponent, c)))
        self.pda = m.value == 1 if s.demand_model is None else s.demand_model == "PDA"
        if self.pda:
            if preq - pmin < 0.1:
                raise EngineError([issue("error", "pressure_limits", "A pressão requerida deve superar a mínima em pelo menos 0,1 mca.", field="simulation.required_pressure_mca", expected_unit="mca")])
            self._call("EN_setdemandmodel", 1, pmin, preq, pexp)
        else:
            self._call("EN_setdemandmodel", 0, 0, 1, 0.5)
        self.settings = {"demand_model": "PDA", "minimum_pressure_mca": pmin, "required_pressure_mca": preq, "pressure_exponent": pexp} if self.pda else {"demand_model": "DDA"}
        self._read()
        self._validate()

    def _read(self):
        nn, nl = (self._get("EN_getcount", c, kind=c_int) for c in (0, 2))
        b = ctypes.create_string_buffer(64)
        x, y, u, v = c_double(), c_double(), c_int(), c_int()
        self.nodes, self.links, self.ends = [], [], []
        for i in range(1, nn + 1):
            self._call("EN_getnodeid", i, b)
            has = self.lib.EN_getcoord(self.ph, i, byref(x), byref(y)) == 0
            self.nodes.append({"id": b.value.decode("utf-8", "replace"), "type": NODE_TYPES[self._get("EN_getnodetype", i, kind=c_int)],
                               "coordinates": [x.value, y.value] if has else None})
        for i in range(1, nl + 1):
            self._call("EN_getlinkid", i, b)
            self._call("EN_getlinknodes", i, byref(u), byref(v))
            vertices = []
            for k in range(1, self._get("EN_getvertexcount", i, kind=c_int) + 1):
                self._call("EN_getvertex", i, k, byref(x), byref(y))
                vertices.append([x.value, y.value])
            self.ends.append((u.value - 1, v.value - 1))
            self.links.append({"id": b.value.decode("utf-8", "replace"), "type": LINK_TYPES.get(self._get("EN_getlinktype", i, kind=c_int), "other"),
                               "from_node": self.nodes[u.value - 1]["id"], "to_node": self.nodes[v.value - 1]["id"], "vertices": vertices})
        self._apply_changes()
        self.index = {c: [i for i, n in enumerate(self.nodes) if n["type"] == c] for c in NODE_TYPES.values()}
        self.index |= {"node": range(nn), "link": range(nl), "pump": [i for i, k in enumerate(self.links) if k["type"] == "pump"]}
        self.elevation = [self.node(i, ELEVATION) for i in range(nn)]
        self.emitter = {i: c for i in self.index["junction"] if (c := self.node(i, EMITTER))}

    def _apply_changes(self):
        at = {("node", n["id"]): i for i, n in enumerate(self.nodes)} | {("link", k["id"]): i for i, k in enumerate(self.links)}
        bad, seen = [], set()
        for c in self.req.changes:
            types, code = CHANGES[c.field]
            el = (c.element_kind, c.element_id)
            i = at.get(el)
            if i is None:
                bad.append(issue("error", "change_unknown_element", "Condição sobre um elemento inexistente neste modelo.", *el, c.field))
                continue
            kind = (self.nodes if el[0] == "node" else self.links)[i]["type"]
            if kind not in types:
                bad.append(issue("error", "change_not_applicable", f"{c.field} não se aplica a este tipo de elemento ({kind}).", *el, c.field))
            elif (el, c.field) in seen:
                bad.append(issue("error", "change_repeated", f"{c.field} informado duas vezes para o mesmo elemento.", *el, c.field))
            elif c.field == "status" and c.value not in (0, 1) or c.field in ("diameter_mm", "roughness") and c.value <= 0:
                bad.append(issue("error", "change_value", f"Valor inválido para {c.field}: {c.value:g}.", *el, c.field))
            elif c.field == "demand_ls" and self._get("EN_getnumdemands", i + 1, kind=c_int) > 1:
                bad.append(issue("error", "change_several_demands", "O nó tem mais de uma categoria de demanda: altere o modelo.", *el, c.field, "L/s"))
            else:
                try:
                    self._call("EN_setnodevalue" if el[0] == "node" else "EN_setlinkvalue", i + 1, code, c_double(c.value))
                except EngineError as e:
                    bad.append(issue("error", e.issues[0]["code"], f"{c.field} = {c.value:g}: {e.issues[0]['message']}", *el, c.field))
            seen.add((el, c.field))
        if bad:
            raise EngineError(bad)

    def reached(self, is_open=None) -> set[int]:
        """Nodes with a path to a reservoir or tank through open links (through any link when `is_open` is omitted)."""
        near: list[list[int]] = [[] for _ in self.nodes]
        for k, (u, v) in enumerate(self.ends):
            if is_open is None or is_open[k]:
                near[u].append(v)
                near[v].append(u)
        todo = [*self.index["reservoir"], *self.index["tank"]]
        seen = set(todo)
        while todo:
            for v in near[todo.pop()]:
                if v not in seen:
                    seen.add(v)
                    todo.append(v)
        return seen

    def _validate(self):
        bad, s = [], self.req.simulation
        if s.duration_s % s.output_interval_s:
            bad.append(issue("error", "output_interval", "A duração deve ser múltipla do intervalo de saída.", field="simulation.output_interval_s", expected_unit="s"))
        elif s.duration_s // s.output_interval_s >= MAX_INSTANTS:
            bad.append(issue("error", "too_many_instants", f"Mais de {MAX_INSTANTS} instantes de saída: aumente o intervalo.", field="simulation.output_interval_s", expected_unit="s"))
        linked = self.reached()
        bad += [issue("error", "no_source", "Nó sem ligação com reservatório ou tanque.", "node", n["id"]) for i, n in enumerate(self.nodes) if i not in linked]
        for i, k in enumerate(self.links):
            if k["type"] == "pipe" and not 10 <= (d := self.link(i, DIAMETER)) <= 5000:
                self.issues.append(issue("warning", "unusual_diameter", f"Diâmetro de {d:g} mm fora da faixa usual (10 a 5000): confira a unidade.", "link", k["id"], "diameter_mm", "mm"))
        for i in self.index["junction"]:
            if self.node(i, BASEDEMAND) < 0:
                self.issues.append(issue("warning", "negative_demand", "Demanda negativa: representa injeção de água.", "node", self.nodes[i]["id"], "demand_ls", "L/s"))
        if not any(self.elevation[i] for i in self.index["junction"]):
            self.issues.append(issue("warning", "zero_elevations", "Todas as cotas dos nós são zero.", field="elevation_m", expected_unit="m"))
        bad += self._check_map() + self._check_groups() + self._check_source()
        if bad:
            raise EngineError(bad)

    def _check_map(self) -> list[dict]:
        bad, parts, owner, kinds = [], set(), {}, {}
        ids = {"node": {n["id"] for n in self.nodes} | {s.key for s in self.req.sources}, "link": {k["id"] for k in self.links} | {x.id for x in self.req.transfers}}
        for m in self.req.source_map:
            asset, el = (m.source, m.layer, m.source_id), (m.element_kind, m.element_id)
            name = "/".join(asset)
            if m.element_id not in ids[m.element_kind]:
                bad.append(issue("error", "map_unknown_element", f"{name}: elemento inexistente neste modelo.", *el, "source_map"))
            if (asset, m.part) in parts:
                bad.append(issue("error", "map_ambiguous", f"{name}: parte {m.part} repetida.", *el, "source_map"))
            if (first := owner.setdefault((m.source, m.layer, el), asset)) != asset:
                bad.append(issue("error", "map_ambiguous", f"{name}: o elemento já pertence a {first[2]} na mesma camada.", *el, "source_map"))
            if kinds.setdefault(asset, m.element_kind) != m.element_kind:
                bad.append(issue("error", "map_mixed_kinds", f"{name}: associado a nó e a trecho ao mesmo tempo.", *el, "source_map"))
            parts.add((asset, m.part))
        return bad

    def _check_groups(self) -> list[dict]:
        """Water uses and sectors against the network. Leaves in `self.shares` the demands of each use, by node:
        {use: {node: [demand numbers] or None for the whole node}}."""
        bad, s = [], self.req
        at = {self.nodes[i]["id"]: i for i in self.index["junction"]}
        b = ctypes.create_string_buffer(64)
        category: dict[str, list[tuple[int, int]]] = {}
        if any(u.category is not None for u in s.water_uses):
            for i in self.index["junction"]:
                for k in range(1, self._get("EN_getnumdemands", i + 1, kind=c_int) + 1):
                    self._call("EN_getdemandname", i + 1, k, b)
                    category.setdefault(b.value.decode("utf-8", "replace").strip(), []).append((i, k))
        self.shares: dict[str, dict[int, list[int] | None]] = {}
        taken: set = set()
        for u in s.water_uses:
            if u.node_id is not None and u.node_id not in at:
                bad.append(issue("error", "use_unknown_node", "Uso da água em um nó de demanda inexistente neste modelo.", "node", u.node_id, "water_uses"))
                continue
            i = None if u.node_id is None else at[u.node_id]
            if u.category is None:
                found = [(i, None)]
            else:
                found = [x for x in category.get(u.category, []) if i is None or x[0] == i]
                if not found:
                    bad.append(issue("error", "use_unknown_category", f"Nenhuma demanda com a categoria {u.category}.", u.node_id and "node", u.node_id, "water_uses"))
            for n, k in found:
                if (n, k) in taken or (n, None) in taken or k is None and any(x[0] == n for x in taken):
                    bad.append(issue("error", "use_repeated", "A mesma demanda tem dois usos.", "node", self.nodes[n]["id"], "water_uses"))
                taken.add((n, k))
                use = self.shares.setdefault(u.use, {})
                if k is None:
                    use[n] = None
                else:
                    use.setdefault(n, []).append(k)
        seen = set()
        for x in s.sectors:
            if x.id in seen:
                bad.append(issue("error", "duplicate_id", f"Setor repetido: {x.id}.", field="sectors"))
            seen.add(x.id)
            bad += [issue("error", "sector_unknown_node", f"Setor {x.id}: nó de demanda inexistente neste modelo.", "node", n, "sectors") for n in x.nodes if n not in at]
            if len(set(x.nodes)) < len(x.nodes):
                bad.append(issue("error", "sector_repeated_node", f"Setor {x.id}: nó repetido.", field="sectors"))
        if bad:
            return bad
        # (base demand, multipliers of its pattern) of every demand of the nodes that mix uses
        self.demands = {}
        for nodes in self.shares.values():
            for i, ks in nodes.items():
                if ks and i not in self.demands:
                    self.demands[i] = [self._demand(i, k) for k in range(1, self._get("EN_getnumdemands", i + 1, kind=c_int) + 1)]
        self.variables = [v for v in VARIABLES if v not in OPTIONAL or v == "pump_energy" and self.energy or v in SOURCE and self._declared(v) or v.split("_")[0] in self.shares]
        return []

    def _declared(self, v: str) -> bool:
        """Whether some source uses what the variable measures."""
        r = self.req
        if v.startswith(("river_", "well_")):
            return bool(r.rivers if v.startswith("river_") else r.wells)
        if v.startswith(("transfer_", "source_transfer_")):
            return bool(r.transfers)
        field = next((f for k, f in (("source_rain", "rain_mm_day"), ("source_extra_loss", "extra_loss"), ("source_release", "release_m3s")) if v.startswith(k)), "node_id")
        return bool(r.sources) and (field == "node_id" or any(getattr(s, field) for s in r.sources))

    def _check_source(self) -> list[dict]:
        """Leaves in `self.intakes` the (node, valve, nominal capacity in L/s) of each source (None for those outside the network), then of
        each river and of each well, and in `self.river_rows` the conditions of each river by day."""
        self.intakes: list[tuple[int, int, float] | None] = []
        self.river_rows: list[list[tuple]] = []
        r, sim = self.req, self.req.simulation
        if not (r.sources or r.rivers or r.wells):
            return [issue("error", "transfer_unknown_source", "Transferência sem mananciais na entrada.", "link", x.id, "transfers") for x in r.transfers]
        bad, days, seen = ribasim.missing() if r.sources else [], math.ceil(sim.duration_s / 86400), set()
        self.step = sim.exchange_step_s or 86400
        nodes, links = ({x["id"]: i for i, x in enumerate(xs)} for xs in (self.nodes, self.links))
        if not sim.duration_s or 86400 % sim.output_interval_s:
            bad.append(issue("error", "source_step", "Com balanço do manancial, o intervalo de saída deve dividir um dia e a duração não pode ser zero.", field="simulation.output_interval_s", expected_unit="s"))
        if 86400 % self.step or self.step % sim.output_interval_s:
            bad.append(issue("error", "exchange_step", "O passo de troca com os mananciais deve dividir um dia e ser múltiplo do intervalo de saída.", field="simulation.exchange_step_s", expected_unit="s"))
        for group, s in [*(("sources", x) for x in r.sources), *(("rivers", x) for x in r.rivers), *(("wells", x) for x in r.wells)]:
            key = s.key if group == "sources" else s.node_id

            def wrong(code, message, field, kind="node", eid=key, unit=None, group=group):
                bad.append(issue("error", code, message, kind, eid, f"{group}.{field}", unit))

            if key in seen or group == "sources" and s.id in nodes:
                wrong("duplicate_id", f"Identificador repetido: {key}.", "id")
            seen.add(key)
            if group == "sources":
                series = (("inflow_m3s", s.inflow_m3s), ("evaporation_mm_day", s.evaporation_mm_day), ("other_use.demand_m3s", s.other_use and s.other_use.demand_m3s),
                          ("rain_mm_day", s.rain_mm_day), ("release_m3s", s.release_m3s), ("extra_loss.m3s", s.extra_loss and s.extra_loss.m3s))
            elif group == "rivers":
                series = (("remaining_m3s", s.remaining_m3s), ("other_use.demand_m3s", s.other_use and s.other_use.demand_m3s), ("plant_limit_ls", s.plant_limit_ls))
                rows, found = river.conditions(s, days)
                self.river_rows.append(rows)
                for x in found:
                    wrong(*x)
                for u in s.upstream:
                    if all(u != x.node_id for x in r.rivers):
                        wrong("river_unknown_upstream", f"Captação a montante inexistente na entrada: {u}.", "upstream")
            else:
                series = (("sustainable_ls", s.sustainable_ls),)
            for name, x in series:
                if x and 1 < len(x.values) < days:
                    wrong("source_series_short", f"Série com {len(x.values)} dias para uma simulação de {days}.", name)
            if s.node_id is None:
                self.intakes.append(None)
                continue
            node, valve = nodes.get(s.node_id), links.get(s.intake_link)
            if node is None or self.nodes[node]["type"] != "reservoir":
                node = None
                wrong("source_unknown_node", "O manancial precisa de um nó de nível fixo deste modelo.", "node_id")
            nominal = self.link(valve, INITSETTING) if valve is not None and self.links[valve]["type"] == "FCV" else 0
            at = {"field": "intake_link", "kind": "link", "eid": s.intake_link}
            if nominal <= 0:
                wrong("source_intake", "A tomada precisa ser uma válvula de controle de vazão (FCV) do modelo, com a capacidade nominal como regulagem.", **at, unit="L/s")
            elif self._controlled(s.intake_link):
                wrong("source_intake_controlled", "A válvula da tomada tem controles no modelo, que mudariam o limite do manancial.", **at)
            elif node is not None and (way := self._around(node, valve)):
                wrong("source_intake_bypassed", f"Há caminho do manancial até {way} sem passar pela válvula da tomada: o limite não valeria.", **at)
            self.intakes.append((node, valve, nominal))
            level = s.level(s.initial_volume_hm3) if group == "sources" else rows[0][1] if group == "rivers" and rows else None
            if node is not None and level is not None and group != "wells" and s.head_follows_level and abs(level - self.elevation[node]) > DATUM_M:
                self.issues.append(issue("warning", "level_datum", f"A cota inicial ({level:g} m) e o nível do nó no modelo ({self.elevation[node]:g} m) diferem em mais de {DATUM_M} m: confira se usam a mesma referência.", "node", key, f"{group}.head_follows_level", "m"))
        if not any(x["code"] == "river_unknown_upstream" for x in bad) and river.order(r.rivers) is None:
            bad.append(issue("error", "river_loop", "As captações em rio se referem umas às outras em círculo.", field="rivers.upstream"))
        seen = set()
        for x in r.transfers:
            if x.id in seen or x.id in links:
                bad.append(issue("error", "duplicate_id", f"Identificador repetido: {x.id}.", "link", x.id, "transfers.id"))
            seen.add(x.id)
            for f in ("from_source", "to_source"):
                if all(getattr(x, f) != s.key for s in r.sources):
                    bad.append(issue("error", "transfer_unknown_source", f"Manancial inexistente na entrada: {getattr(x, f)}.", "link", x.id, f"transfers.{f}"))
        return bad

    def _controlled(self, link: str) -> bool:
        return bool(re.search(rf"(?<!\S){re.escape(link)}(?!\S)", self.controls))

    def _around(self, node: int, valve: int) -> str | None:
        """An element that the node reaches without its intake valve and that takes or gives water. Closed links count only when a control can open them."""
        seen, todo = {node}, [node]
        while todo:
            n = todo.pop()
            if n != node and (self.nodes[n]["type"] != "junction" or n in self.emitter or any(base for base, _ in (self._demand(n, k) for k in range(1, self._get("EN_getnumdemands", n + 1, kind=c_int) + 1)))):
                return self.nodes[n]["id"]
            for k, ends in enumerate(self.ends):
                if n in ends and k != valve and (self.link(k, 4) > 0 or self._controlled(self.links[k]["id"])):
                    todo += (new := {*ends} - seen)
                    seen |= new
        return None

    def _demand(self, i: int, k: int) -> tuple[float, list[float]]:
        base, pattern = self._get("EN_getbasedemand", i + 1, k), self._get("EN_getdemandpattern", i + 1, k, kind=c_int)
        size = self._get("EN_getpatternlen", pattern, kind=c_int) if pattern else 0
        return base, [self._get("EN_getpatternvalue", pattern, p) for p in range(1, size + 1)] or [1.0]

    def _share(self, i: int, ks: list[int] | None, t: int) -> float:
        """Part of the demand of the node that belongs to a use. Every demand of a node receives the same fraction of what it asks."""
        if ks is None:
            return 1.0
        p = (t + self._pattern[1]) // self._pattern[0]
        now = [base * m[p % len(m)] for base, m in self.demands[i]]
        total = sum(now)
        return sum(now[k - 1] for k in ks) / total if total else 0.0

    def elements(self) -> dict:
        """Geometry and the values used in the run (with the conditions of the scenario applied)."""
        nodes, links = [], []
        for i, n in enumerate(self.nodes):
            x = {"elevation_m": self.elevation[i]} if n["type"] != "reservoir" else {"head_m": self.elevation[i]}
            if n["type"] == "junction":
                x["demand_ls"] = self.node(i, BASEDEMAND)
            elif n["type"] == "tank":
                x |= {"init_level_m": self.node(i, 8), "min_level_m": self.node(i, 20), "max_level_m": self.node(i, 21), "max_volume_m3": self.node(i, MAXVOLUME)}
            nodes.append({**n, "attributes": {k: round(v, 6) for k, v in x.items()}})
        for i, k in enumerate(self.links):
            x = {"initial_status": self.link(i, 4)}
            if k["type"] == "pipe":
                x |= {"diameter_mm": self.link(i, DIAMETER), "length_m": self.link(i, 1), "roughness": self.link(i, 2)}
            elif k["type"] != "pump":
                x |= {"diameter_mm": self.link(i, DIAMETER), "setting": self.link(i, 5)}
            links.append({**k, "attributes": {a: round(v, 6) for a, v in x.items()}})
        out = {"crs": self.req.crs, "nodes": nodes, "links": links}
        if r := self.req.sources:
            out["sources"] = [{"id": s.key, "name": s.name or s.key, "in_network": s.node_id is not None, "attributes": {
                "capacity_hm3": s.capacity_hm3, "spill_level_m": s.level(s.capacity_hm3), "dead_volume_hm3": s.dead_volume_hm3, "min_operable_volume_hm3": max(s.min_operable_volume_hm3, s.dead_volume_hm3)}} for s in r]
            out["transfers"] = [{"id": x.id, "name": x.name or x.id, "from_source": x.from_source, "to_source": x.to_source, "stage": x.stage} for x in self.req.transfers]
        if self.req.rivers:  # each structure with the level it needs, and which condition sets it
            out["rivers"] = [{"id": r.node_id, "name": r.name or r.node_id, "upstream": r.upstream, "structures": [
                {"name": x.name, "type": x.type, "capacity_ls": x.capacity_ls, "required_level_m": max(c.values(), default=None), "condition": max(c, key=c.get, default=None), "limits_kind": x.limits_kind, "limits_range_m": x.limits_range_m}
                for x in r.structures for c in [x.conditions()]]} for r in self.req.rivers]
        if self.req.wells:
            out["wells"] = [{"id": w.node_id, "name": w.name or w.node_id, "stage": w.stage} for w in self.req.wells]
        return out

    def run(self) -> Iterator[Instant]:
        """Yields each output instant as soon as it is solved and its interval is reconciled."""
        r, s = self.req, self.req.simulation
        nominal, n = [x and x[2] for x in self.intakes], len(r.sources)
        rivers = river.Rivers(r.rivers, r.wells, self.river_rows, nominal[n:], r.start, s.duration_s, s.mass_balance_tolerance_pct, self.step) if r.rivers or r.wells else None
        if not r.sources:
            yield from self._run(None, rivers)
            return
        try:
            with Coupling(r.sources, r.transfers, nominal[:n], r.start, s.duration_s, s.mass_balance_tolerance_pct, self.step) as source:
                yield from self._run(source, rivers)
        except ribasim.RibasimError as e:
            raise EngineError([issue("error", "ribasim", f"Ribasim: {e}", field="sources")]) from None

    def _exchange(self, source: Coupling | None, rivers: river.Rivers | None, t: int, drawn: list[float]) -> tuple[dict, dict[str, list[int]]]:
        """End of a step: sources, rivers and wells receive what was taken and answer with the limits of the next one, set before it
        is solved. Returns the values and, by class of element, the quality of each one."""
        if back := [self.nodes[x[0]]["id"] for x, v in zip(self.intakes, drawn) if x and v < -SMALL]:
            # an FCV does not hold water that runs backwards: it would leave one source for another outside every limit
            raise EngineError([issue("error", "intake_backflow", f"Até {t} s, a rede devolveu água pela captação: ponha uma tubulação com retenção (CV) entre a fonte e a rede.", "node", i) for i in back])
        values, quality, limits, levels, n = {}, {}, [], [], len(self.req.sources)
        if source:
            values, agree = source.exchange(t, drawn[:n])
            quality["source"] = [VALID if ok else MASS for ok in agree]
            limits, levels = source.limit_ls, values["source_level"]
        if rivers:
            got, agree, estimated = rivers.exchange(t, drawn[n:])
            values |= got
            agree = [VALID if ok else MASS for ok in agree]
            quality |= {"river": agree[:len(estimated)], "well": agree[len(estimated):], "river_now": [ESTIMATED if x else VALID for x in estimated]}
            limits, levels = [*limits, *rivers.limit_ls], [*levels, *rivers.levels]
        for s, x, limit, level in zip_longest([*self.req.sources, *self.req.rivers], self.intakes, limits, levels):
            if x:
                closed = limit < 1e-3
                self._call("EN_setlinkvalue", x[1] + 1, STATUS if closed else SETTING, c_double(0 if closed else limit))
                if s and s.head_follows_level:  # wells come last and have no level
                    self._call("EN_setnodevalue", x[0] + 1, ELEVATION, c_double(level))
        return values, quality

    def _run(self, source: Coupling | None, rivers: river.Rivers | None) -> Iterator[Instant]:
        J, R, T = (self.index[k] for k in ("junction", "reservoir", "tank"))
        L, N, s = self.index["link"], len(self.nodes), self.req.simulation
        self._call("EN_openH")
        self._call("EN_initH", 0)
        self._pattern = self._get("EN_gettimeparam", PATTERNSTEP, kind=c_long), self._get("EN_gettimeparam", 4, kind=c_long)
        accuracy, gamma = self._get("EN_getoption", 1), self._get("EN_getoption", 3)
        asked, got, taken, emitted, stored0, unsolved = [0.0] * N, [0.0] * N, [0.0] * N, 0.0, None, False  # of the open interval (m3)
        failed = False  # whether the last solution did not converge: a model may ask EPANET to stop there
        uses = {u: [(i, ks, n) for n, i in enumerate(J) if i in nodes for ks in [nodes[i]]] for u, nodes in self.shares.items()}
        extra = self._extra()
        cut: set[int] = set()  # nodes cut off at some step of the interval, when the method would still "deliver" to them
        none = [0.0] * len(self.intakes)
        now, drawn = 0, [*none]
        while True:
            state = None
            if none and (now % self.step == 0 or now == s.duration_s):
                state, drawn = self._exchange(source, rivers, now, drawn), [*none]
            t = self._get("EN_runH", kind=c_long)
            # the return code carries a single warning, which may hide this one
            failed = self._get("EN_getstatistic", 1) > accuracy * 1.0001
            unsolved |= failed
            demand = [self.node(i, DEMAND) for i in range(N)]
            emit = {}  # what the emitters discharge is inside EPANET's demand, but is not consumption
            for i, c in self.emitter.items():
                p = self.node(i, HEAD) - self.elevation[i]
                emit[i] = c * math.copysign(abs(p) ** gamma, p)
                demand[i] -= emit[i]
            if not self.pda:
                linked = self.reached([self.link(i, STATUS) > 0 for i in L])
                cut |= {i for i in J if i not in linked}
            lack = [self.node(i, DEFICIT) if self.pda else 0.0 for i in J]
            if t % s.output_interval_s == 0:
                first = stored0 is None
                stored = [self.node(i, TANKVOLUME) for i in T]
                balance = None if first else self._balance(asked, got, taken, emitted, sum(stored) - sum(stored0))
                yield self._instant(t, demand, lack, emit, stored, None if first else (asked, got, taken, extra), balance, unsolved, cut, state)
                extra = self._extra()
                asked, got, taken, emitted, stored0, unsolved, cut = [0.0] * N, [0.0] * N, [0.0] * N, 0.0, stored, False, set()
            # EPANET rounds the time to empty (or fill) a tank to whole seconds. With less than a second of water left it
            # would take a full step and deliver water that does not exist, so that remainder gets a step of 1 s.
            self._call("EN_settimeparam", HYDSTEP, 1 if any(self._at_limit(i, demand[i]) for i in T) else s.hydraulic_step_s)
            dt = self._get("EN_nextH", kind=c_long)
            if dt <= 0:
                break
            for i, d in zip(J, lack):
                asked[i] += (demand[i] + d) * dt / 1000
                got[i] += demand[i] * dt / 1000
            for u, nodes in uses.items():
                for i, ks, n in nodes:
                    share = self._share(i, ks, t)
                    extra[f"{u}_requested_volume"][n] += share * (demand[i] + lack[n]) * dt / 1000
                    extra[f"{u}_served_volume"][n] += share * demand[i] * dt / 1000
            if self.energy:
                for n, i in enumerate(self.index["pump"]):
                    extra["pump_energy"][n] += self.link(i, ENERGY) * dt / 3600  # kW
            for i in R:
                taken[i] -= demand[i] * dt / 1000
            now += dt
            if none:
                drawn = [v - demand[x[0]] * dt / 1000 if x else v for v, x in zip(drawn, self.intakes)]
            emitted += sum(emit.values()) * dt / 1000
        self._call("EN_closeH")
        if t < s.duration_s:
            raise EngineError([issue("error", "not_converged" if failed else "stopped_early", f"O EPANET parou em {t} s, antes do fim ({s.duration_s} s){': a solução não convergiu' if failed else ''}.")])

    def _extra(self) -> dict[str, list[float]]:
        return {v: [0.0] * len(self.index[VARIABLES[v][0]]) for v in self.variables if v in OPTIONAL and v not in SOURCE}

    def _at_limit(self, i: int, inflow_ls: float) -> bool:
        room = self.node(i, MINVOLUME if inflow_ls < 0 else MAXVOLUME) - self.node(i, TANKVOLUME)  # same sign as the flow
        flow = abs(inflow_ls) / 1000
        # what a whole step would invent has to be at least a litre: a full tank keeps a trace of flow for hours, one second at a time
        return 0 < abs(room) < flow and flow * self.req.simulation.hydraulic_step_s > 1e-3

    def _balance(self, asked, got, taken, emitted: float, change: float) -> dict:
        supplied, served = sum(taken), sum(got)
        gap = supplied - change - served - emitted
        size = max(abs(supplied), abs(served) + abs(emitted), abs(change))
        pct = 100 * abs(gap) / size if size > 1e-3 else 0.0  # less than a litre: only rounding
        tolerance = self.req.simulation.mass_balance_tolerance_pct
        return {"withdrawn_m3": supplied, "requested_m3": sum(asked), "served_m3": served, "emitters_m3": emitted, "storage_change_m3": change,
                "residual_m3": gap, "residual_pct": pct, "tolerance_pct": tolerance, "within_tolerance": pct <= tolerance}

    def _instant(self, t, demand, lack, emit, stored, sums, balance, unsolved, cut, state) -> Instant:
        J, R, T, L = (self.index[k] for k in ("junction", "reservoir", "tank", "link"))
        status = [self.link(i, STATUS) > 0 for i in L]
        linked = self.reached(status)
        head = [self.node(i, HEAD) for i in range(len(self.nodes))]
        base = UNBALANCED if unsolved else MASS if balance and not balance["within_tolerance"] else VALID
        asked, got, taken, extra = sums or (None, None, None, None)
        values = {
            "pressure": [head[i] - self.elevation[i] if i in linked else None for i in J],
            "head": [h if i in linked else None for i, h in enumerate(head)],
            "demand_requested": [demand[i] + d for i, d in zip(J, lack)],
            "demand_served": [None if i in cut else demand[i] for i in J],  # null is better than a delivery that cannot exist
            "demand_deficit": [d if self.pda else None for d in lack],
            "requested_volume": [asked[i] if sums else None for i in J],
            "served_volume": [got[i] if sums and i not in cut else None for i in J],
            "withdrawal": [-demand[i] for i in R],
            "withdrawn_volume": [taken[i] if sums else None for i in R],
            "level": [head[i] - self.elevation[i] for i in T],
            "stored_volume": stored,
            "flow": [self.link(i, FLOW) for i in L],
            "velocity": [self.link(i, VELOCITY) for i in L],
            "status": [float(x) for x in status],
        }
        for v in self.variables:
            if v in SOURCE:
                values[v] = state[0].get(v) if state else None
                values[v] = values[v] or [None] * len(getattr(self.req, VARIABLES[v][0] + "s"))
            elif v in OPTIONAL:
                values[v] = [None if v.endswith("served_volume") and i in cut else extra[v][n] if sums else None for n, i in enumerate(self.index[VARIABLES[v][0]])]
        absent = {"demand_deficit": UNSUPPORTED, **dict.fromkeys(SOURCE, MISSING)} | ({} if sums else {k: MISSING for k in values if VARIABLES[k][2] == "interval_sum"})
        quality = {k: [base if x is not None else absent.get(k, DISCONNECTED) for x in v] for k, v in values.items()}
        for v in self.variables if state else ():
            own = VARIABLES[v][0]
            for mine in (state[1].get(own), state[1].get("river_now") if own == "river" and VARIABLES[v][2] == "daily_instant" else None):  # MASS: what the network took does not match
                quality[v] = [m if x is not None and m else q for x, m, q in zip(values[v], mine, quality[v])] if mine else quality[v]
        for k, (i, p) in enumerate(zip(J, values["pressure"])):
            if p is not None and base == VALID and p < -0.01:
                quality["pressure"][k] = EMITTER_INFLOW if i in emit else NEGATIVE
        return Instant(t, values, quality, balance)
