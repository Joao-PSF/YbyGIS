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


class Daily(Strict):
    """One value for each day from the start of the run, or a single constant one."""

    values: list[NonNeg] = Field(min_length=1, max_length=3660)
    kind: Kind

    def at(self, t: int) -> float:
        return self.values[min(t // 86400, len(self.values) - 1)]


class Period(Strict):
    """Calendar days, in the time zone of the start of the run; both ends included."""

    since: date
    until: date | None = None

    @model_validator(mode="after")
    def _order(self):
        if self.until and self.until < self.since:
            raise ValueError("o fim do período vem antes do início")
        return self


class StorageLimit(Strict):
    below_hm3: Pos
    max_ls: NonNeg


class OtherUse(Strict):
    """A use that competes with the supply for the same source."""

    name: Annotated[str, Field(min_length=1, max_length=120)]
    demand_m3s: Daily
    min_volume_hm3: NonNeg = 0  # stops below this volume
    priority: Literal["before_supply", "after_supply"]


class ExtraLoss(Strict):
    """Loss other than evaporation (seepage, for instance). It has to say what it is based on."""

    m3s: Daily
    reason: Annotated[str, Field(min_length=1, max_length=300)]


class Source(Strict):
    """Storage with a balance by day. With `node_id` it stands behind a fixed-level node of the network, coupled to its intake (without
    the source that node never runs out); with `id` it is outside the network and only takes part in transfers and in its own uses."""

    node_id: Id | None = None  # fixed-level node (reservoir) of the model; it is also the id of the source
    intake_link: Id | None = None  # flow control valve (FCV) of the intake: its setting is the nominal capacity
    id: Id | None = None
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    level_volume: list[tuple[Num, NonNeg]] = Field(min_length=2, max_length=1000)  # (m, hm3), both increasing
    capacity_hm3: Pos  # above it the source spills
    initial_volume_hm3: NonNeg
    dead_volume_hm3: NonNeg = 0  # nobody draws below it; evaporation goes on
    min_operable_volume_hm3: NonNeg = 0  # the intake draws nothing below it
    inflow_m3s: Daily
    evaporation_mm_day: Daily  # if it is already net of the rain on the lake, leave that rain out of `rain_mm_day` and of the inflow
    rain_mm_day: Daily | None = None  # on the surface of the lake only: the rain over the basin is not turned into inflow here
    extra_loss: ExtraLoss | None = None
    release_m3s: Daily | None = None  # left to the river downstream, before every use
    license_ls: NonNeg | None = None  # granted to the intake
    intake_periods: list[Period] = Field(default=[], max_length=400)  # when the intake operates; empty: always
    limits: list[StorageLimit] = Field(default=[], max_length=50)  # operating rule: the lowest limit in force applies
    other_use: OtherUse | None = None
    head_follows_level: bool = False  # the level of the node follows the source, when both have the same datum
    curve_reference: Provenance | None = None  # survey of the curve: one source, one date
    initial_reference: Provenance | None = None  # reading or estimate of the initial volume

    @property
    def key(self) -> str:
        return self.node_id or self.id

    @model_validator(mode="after")
    def _curve(self):
        if (self.node_id is None) == (self.id is None) or (self.node_id is None) != (self.intake_link is None):
            raise ValueError("informe node_id e intake_link (manancial ligado à rede) ou só id (fora da rede)")
        if self.node_id is None and (self.limits or self.intake_periods or self.license_ls is not None or self.head_follows_level):
            raise ValueError("limites, outorga, períodos e nível da captação só valem para manancial ligado à rede")
        c = self.level_volume
        if any(b[0] <= a[0] or b[1] <= a[1] for a, b in zip(c, c[1:])):
            raise ValueError("a curva cota-volume deve ter cota e volume crescentes")
        for name, v in (("capacity_hm3", self.capacity_hm3), ("initial_volume_hm3", self.initial_volume_hm3), ("dead_volume_hm3", max(self.dead_volume_hm3, c[0][1]))):
            if not c[0][1] <= v <= c[-1][1]:
                raise ValueError(f"{name} fora da curva cota-volume")
        if self.initial_volume_hm3 > self.capacity_hm3:
            raise ValueError("initial_volume_hm3 acima da capacidade")
        return self

    def level(self, volume_hm3: float) -> float:
        c = self.level_volume
        for (h0, v0), (h1, v1) in zip(c, c[1:]):
            if volume_hm3 <= v1:
                return h0 + (h1 - h0) * max(volume_hm3 - v0, 0) / (v1 - v0)
        return c[-1][0]


class Transfer(Strict):
    """Raw water carried from one source to another, in one direction."""

    id: Id
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    from_source: Id  # node_id or id of the source
    to_source: Id
    capacity_ls: Pos  # of the pipeline or channel
    pump_capacity_ls: Pos | None = None  # of the pumping station, when there is one: the lower of the two applies
    hours_per_day: Annotated[float, Field(gt=0, le=24)] = 24
    stage: Literal["existing", "planned"] = "existing"
    periods: list[Period] = Field(default=[], max_length=400)  # when it operates; empty: always if it exists, never if only planned
    from_min_volume_hm3: NonNeg = 0  # stops below this volume at the origin
    to_below_hm3: Pos | None = None  # operates only while the destination is below this volume
    loss_pct: Annotated[float, Field(ge=0, lt=100)] = 0
    loss_kind: Kind | None = None
    travel_days: Annotated[int, Field(ge=0, le=60)] = 0
    priority: Literal["before_supply", "after_supply"] = "after_supply"  # against the intake of the origin

    @model_validator(mode="after")
    def _loss(self):
        if self.loss_pct and not self.loss_kind:
            raise ValueError("perda sem origem declarada: informe loss_kind")
        if self.from_source == self.to_source:
            raise ValueError("origem e destino são o mesmo manancial")
        return self

    def capacity(self, day: date) -> float:
        """L/s, as the mean of the day; zero while it is not available."""
        if not (operates(self.periods, day) if self.periods else self.stage == "existing"):
            return 0.0
        return min(self.capacity_ls, self.pump_capacity_ls or self.capacity_ls) * self.hours_per_day / 24


def operates(periods: list[Period], day: date) -> bool:
    return not periods or any(p.since <= day and (p.until is None or day <= p.until) for p in periods)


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
    sources: Annotated[list[Source], Field(max_length=100)] = []
    transfers: Annotated[list[Transfer], Field(max_length=200)] = []


def canonical(req: RunRequest) -> str:
    x = req.model_dump(mode="json")
    # fields added after the first version stay out while unused: the hash of an input already saved must not change
    for at, k in ((x, "water_uses"), (x, "sectors"), (x, "sources"), (x, "transfers"), (x["simulation"], "pump_efficiency_pct"),
                  *((s, k) for s in x["sources"] for k in ("id", "name", "dead_volume_hm3", "rain_mm_day", "extra_loss", "release_m3s", "intake_periods", "curve_reference", "initial_reference"))):
        if not at[k]:
            del at[k]
    for s in x.get("sources", []):
        if s["license_ls"] is None:  # zero is a licence that allows nothing
            del s["license_ls"]
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def input_hash(req: RunRequest) -> str:
    return hashlib.sha256(canonical(req).encode()).hexdigest()


def issue(severity: str, code: str, message: str, element_kind=None, element_id=None, field=None, expected_unit=None) -> dict:
    return {"severity": severity, "code": code, "element_kind": element_kind, "element_id": element_id, "field": field,
            "expected_unit": expected_unit, "message": message}


UNITS = {"_hm3": "hm³", "_m3s": "m³/s", "_mm": "mm", "_mca": "mca", "_ls": "L/s", "_m": "m", "_s": "s", "_pct": "%"}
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
        out.append(issue("error", x["type"], x["msg"].removeprefix("Value error, "), kind, eid, ".".join(map(str, loc)), next((u for s, u in UNITS.items() if name.endswith(s)), None)))
    return out
