"""Versioned input contract. Units are fixed and written in the field names; converting local units is the connector's job."""

import hashlib
import json
from datetime import date
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

SCHEMA_VERSION = "1.0"
Key = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_\-.]+$")]
Id = Annotated[str, Field(min_length=1, max_length=31, pattern=r"^[A-Za-z0-9_\-.]+$")]  # EPANET ids: 31 chars, no spaces
Num = Annotated[float, Field(allow_inf_nan=False)]
Pos = Annotated[float, Field(gt=0, allow_inf_nan=False)]
NonNeg = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt field or unit is an error, never silently ignored


class Node(Strict):
    id: Id
    x: Num | None = None
    y: Num | None = None


class Junction(Node):
    elevation_m: Num
    demand_ls: Num = 0
    pattern: Id | None = None


class Reservoir(Node):
    head_m: Num
    pattern: Id | None = None


class Tank(Node):
    elevation_m: Num
    init_level_m: NonNeg
    min_level_m: NonNeg
    max_level_m: Pos
    diameter_m: Pos


class Link(Strict):
    id: Id
    from_node: Id
    to_node: Id
    vertices: list[tuple[Num, Num]] = []


class Pipe(Link):
    length_m: Pos
    diameter_mm: Pos
    roughness: Pos  # H-W: C; D-W: mm; C-M: n
    minor_loss: NonNeg = 0
    status: Literal["OPEN", "CLOSED", "CV"] = "OPEN"


class Pump(Link):
    curve: Id


class Valve(Link):
    type: Literal["PRV", "PSV", "PBV", "FCV", "TCV"]
    diameter_mm: Pos
    setting: NonNeg  # mca (PRV, PSV, PBV), L/s (FCV) or loss coefficient (TCV)
    minor_loss: NonNeg = 0


class Structured(Strict):
    format: Literal["structured"]
    headloss: Literal["H-W", "D-W", "C-M"] = "H-W"
    junctions: list[Junction] = Field(min_length=1)
    reservoirs: list[Reservoir] = []
    tanks: list[Tank] = []
    pipes: list[Pipe] = []
    pumps: list[Pump] = []
    valves: list[Valve] = []
    patterns: dict[Id, list[NonNeg]] = {}
    curves: dict[Id, list[tuple[NonNeg, NonNeg]]] = {}  # pump curve: (L/s, m)
    controls: list[Annotated[str, Field(max_length=200, pattern=r"^LINK [^\r\n\[\];]+$")]] = []  # EPANET [CONTROLS] lines


class Inp(Strict):
    format: Literal["epanet-inp"]
    inp: Annotated[str, Field(min_length=1, max_length=50_000_000)]


class Simulation(Strict):
    duration_s: Annotated[int, Field(ge=0, le=10 * 366 * 86400)]
    hydraulic_step_s: Annotated[int, Field(ge=1, le=86400)] = 900
    output_interval_s: Annotated[int, Field(ge=1)] = 900
    # None keeps the value of the .inp; structured input starts from 3600 s, PDA and 0/10 mca
    pattern_step_s: Annotated[int, Field(ge=1)] | None = None
    demand_multiplier: NonNeg | None = None
    demand_model: Literal["DDA", "PDA"] | None = None
    minimum_pressure_mca: NonNeg | None = None
    required_pressure_mca: Pos | None = None
    pressure_exponent: Pos | None = None
    mass_balance_tolerance_pct: Pos = 1.0
    pump_efficiency_pct: Annotated[float, Field(gt=0, le=100)] | None = None  # without it (or an efficiency in the .inp) there is no energy


class Change(Strict):
    """One condition of the scenario, applied over the network (both formats) when the model opens. The network itself stays as registered."""

    element_kind: Literal["node", "link"]
    element_id: str
    field: Literal["status", "diameter_mm", "roughness", "head_m", "init_level_m", "demand_ls"]
    value: Num  # status: 0 closed, 1 open (initial: the controls of the model may change it later)


Kind = Literal["observado", "declarado", "derivado", "hipotese", "simulado", "sintetico"]


class Provenance(Strict):
    dataset: str
    origin: str
    kind: Kind
    reference_date: date | None = None


class SourceLink(Strict):
    """One asset of the company's register ↔ one engine element. A split asset has several parts, numbered from its start."""

    source: str
    layer: str
    source_id: str  # text: leading zeros are kept
    element_kind: Literal["node", "link"]
    element_id: str
    part: Annotated[int, Field(ge=1)] = 1
    reversed: bool = False  # the element runs against the direction of the asset: its flow changes sign


class WaterUse(Strict):
    """Demand of the model that is not consumption: the process water of the plant, water exported to another system or real
    losses. By node, by demand category of the .inp, or both. What is not listed is consumption."""

    use: Literal["process", "export", "loss"]
    kind: Kind  # a split of losses that nobody measured is "hipotese"
    node_id: str | None = None
    category: str | None = None

    @model_validator(mode="after")
    def _some(self):
        if self.node_id is None and self.category is None:
            raise ValueError("informe node_id, category ou os dois")
        return self


class Sector(Strict):
    id: Key
    name: str | None = None
    nodes: list[str] = Field(min_length=1)


class RunRequest(Strict):
    schema_version: Literal["1.0"]
    project_id: Key
    system_id: Key
    model_revision: Key
    scenario_id: Key
    start: AwareDatetime  # the first pattern multiplier applies at this instant
    crs: str | None = None  # of the coordinates, e.g. "EPSG:4326"
    network: Annotated[Structured | Inp, Field(discriminator="format")]
    simulation: Simulation
    changes: Annotated[list[Change], Field(max_length=10_000)] = []
    provenance: list[Provenance] = []
    source_map: list[SourceLink] = []
    water_uses: Annotated[list[WaterUse], Field(max_length=100_000)] = []
    sectors: Annotated[list[Sector], Field(max_length=2000)] = []


def canonical(req: RunRequest) -> str:
    x = req.model_dump(mode="json")
    # fields added after the first version stay out while unused: the hash of an input already saved must not change
    for at, k in ((x, "water_uses"), (x, "sectors"), (x["simulation"], "pump_efficiency_pct")):
        if not at[k]:
            del at[k]
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def input_hash(req: RunRequest) -> str:
    return hashlib.sha256(canonical(req).encode()).hexdigest()


def issue(severity: str, code: str, message: str, element_kind=None, element_id=None, field=None, expected_unit=None) -> dict:
    return {"severity": severity, "code": code, "element_kind": element_kind, "element_id": element_id, "field": field,
            "expected_unit": expected_unit, "message": message}


UNITS = {"_mm": "mm", "_mca": "mca", "_ls": "L/s", "_m": "m", "_s": "s", "_pct": "%"}
NODES, LINKS = ("junctions", "reservoirs", "tanks"), ("pipes", "pumps", "valves")


def issues_of(e: ValidationError, raw) -> list[dict]:
    """Pydantic's errors, each with the element it belongs to."""
    out = []
    for x in e.errors(include_url=False, include_context=False, include_input=False):
        loc = [p for p in x["loc"] if p not in ("structured", "epanet-inp")]
        kind = eid = None
        if len(loc) > 2 and loc[0] == "network" and loc[1] in NODES + LINKS and isinstance(loc[2], int):
            kind = "node" if loc[1] in NODES else "link"
            try:
                eid = str(raw["network"][loc[1]][loc[2]]["id"])
            except (KeyError, IndexError, TypeError):
                eid = f"#{loc[2]}"
        name = str(loc[-1]) if loc else ""
        out.append(issue("error", x["type"], x["msg"], kind, eid, ".".join(map(str, loc)), next((u for s, u in UNITS.items() if name.endswith(s)), None)))
    return out
