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
    exchange_step_s: Annotated[int, Field(ge=1, le=86400)] | None = None  # how often sources, rivers and wells exchange with the network; None: once a day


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


class Fidelity(Strict):
    """What the network is, said by whoever made it. Results carry it along; nothing is deduced when it is missing."""

    representation: Literal["network", "skeleton", "sectors"]  # pipes as registered; only the main ones; one node by sector, whose streets are not simulated
    calibration: Literal["none", "partial", "calibrated"]
    reference: Provenance | None = None  # the measurements behind the calibration
    hypotheses: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(default=[], max_length=50)

    @model_validator(mode="after")
    def _measured(self):
        if self.calibration != "none" and not self.reference:
            raise ValueError("calibração sem referência: informe as medições usadas (reference)")
        return self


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
        if not available(self, day):
            return 0.0
        return min(self.capacity_ls, self.pump_capacity_ls or self.capacity_ls) * self.hours_per_day / 24


class Readings(Strict):
    """Daily values of a station, or of a projection, from the start of the run (or a single constant one). A gap is null: it is refused
    unless the input says how to fill it, and the days filled are marked in the results."""

    values: list[Num | None] = Field(min_length=1, max_length=3660)
    kind: Kind
    gaps: Literal["refuse", "hold", "interpolate"] = "refuse"
    reference: Provenance | None = None


class Rating(Strict):
    """Stage-discharge curve of the station. Between points, a straight line; outside them, only if the input asks for it."""

    points: list[tuple[Num, NonNeg]] = Field(min_length=2, max_length=1000)  # (reading of the gauge in m, m3/s), both increasing
    outside: Literal["refuse", "extrapolate"] = "refuse"  # extrapolate: the line of the last stretch, never below zero
    reference: Provenance | None = None

    @model_validator(mode="after")
    def _increasing(self):
        if any(b[0] <= a[0] or b[1] <= a[1] for a, b in zip(self.points, self.points[1:])):
            raise ValueError("a curva-chave deve ter leitura e vazão crescentes")
        return self


class ToIntake(Strict):
    """From a station somewhere else to the point of the intake. What is not informed stays unknown there."""

    flow_factor: Pos | None = None  # flow at the intake / flow at the station
    level_offset_m: Num | None = None  # level at the intake - level at the station
    kind: Kind
    reason: Annotated[str, Field(min_length=1, max_length=300)]  # method and uncertainty


class Structure(Strict):
    """Pumps that draw from the river and the levels they need at that point. Structures that operate on the same day add up; a raft moved
    to another place, or a new pump, is another structure with its own periods."""

    name: Annotated[str, Field(min_length=1, max_length=120)]
    type: Literal["fixed", "floating"]
    capacity_ls: Pos
    stage: Literal["existing", "planned"] = "existing"
    periods: list[Period] = Field(default=[], max_length=400)  # empty: always if it exists, never if only planned
    min_level_m: Num | None = None  # level below which the operator does not draw
    mouth_m: Num | None = None  # fixed: elevation of the mouth, with the water it needs above it
    min_submergence_m: NonNeg | None = None
    pump_axis_m: Num | None = None  # fixed: elevation of the pump, with the highest lift of its suction
    max_suction_lift_m: Pos | None = None
    bed_m: Num | None = None  # floating: elevation of the bed under the raft, with the depth it needs to float and draw
    min_depth_m: Pos | None = None
    limits_kind: Kind | None = None  # what the levels above are based on
    limits_range_m: NonNeg | None = None  # they may be off by this much, up or down
    restart_margin_m: NonNeg = 0  # after stopping for lack of level, returns only this much above it
    capacity_by_level: list[tuple[Num, NonNeg]] = Field(default=[], max_length=200)  # (level in m, L/s): pumps that deliver less as the river falls

    @model_validator(mode="after")
    def _levels(self):
        for names, a, b in (("cota da boca e submergência", "mouth_m", "min_submergence_m"), ("cota do eixo e altura de sucção", "pump_axis_m", "max_suction_lift_m"), ("cota do fundo e profundidade", "bed_m", "min_depth_m")):
            if (getattr(self, a) is None) != (getattr(self, b) is None):
                raise ValueError(f"{names}: informe os dois ou nenhum ({a}, {b})")
        if self.type == "floating" and (self.mouth_m is not None or self.pump_axis_m is not None) or self.type == "fixed" and self.bed_m is not None:
            raise ValueError("boca e sucção são de captação fixa; fundo e profundidade, de captação flutuante")
        if (self.conditions() or self.capacity_by_level) and not self.limits_kind:
            raise ValueError("limite de nível sem origem declarada (limits_kind)")
        if self.conditions() and self.limits_kind == "hipotese" and self.limits_range_m is None:
            raise ValueError("limite de nível por hipótese: informe a incerteza (limits_range_m)")
        c = self.capacity_by_level
        if len(c) == 1 or any(b[0] <= a[0] or b[1] < a[1] for a, b in zip(c, c[1:])):
            raise ValueError("a capacidade por nível (capacity_by_level) precisa de dois pontos ou mais, com nível crescente e vazão que não diminui")
        return self

    def conditions(self) -> dict[str, float]:
        """Lowest level of the river (m) that meets each condition."""
        return {k: v for k, v in (("min_level", self.min_level_m), ("submergence", None if self.mouth_m is None else self.mouth_m + self.min_submergence_m),
                                  ("suction", None if self.pump_axis_m is None else self.pump_axis_m - self.max_suction_lift_m),
                                  ("grounding", None if self.bed_m is None else self.bed_m + self.min_depth_m)) if v is not None}


class Stop(Strict):
    """Declared stop, or reduction, of an intake. Nothing here is deduced from the river."""

    cause: Literal["maintenance", "energy", "quality", "other"]
    periods: list[Period] = Field(min_length=1, max_length=400)
    max_ls: NonNeg = 0
    note: Annotated[str, Field(max_length=300)] | None = None


class FlowLimit(Strict):
    below_m3s: Pos
    max_ls: NonNeg


class RiverUse(Strict):
    """A use that takes water at the same point of the river."""

    name: Annotated[str, Field(min_length=1, max_length=120)]
    demand_m3s: Daily
    priority: Literal["before_supply", "after_supply"]


class River(Strict):
    """A river at the point of one intake: daily flow and level, with no storage. The flow comes from `flow_m3s` or from the gauge through the
    rating curve, and the level the other way round. Level = reading of the gauge + elevation of its zero (+ the offset to the intake)."""

    node_id: Id  # fixed-level node (reservoir) of the model
    intake_link: Id  # flow control valve (FCV): its setting is the nominal capacity
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    station: Annotated[str, Field(max_length=120)] | None = None
    at_intake: bool  # whether the station is at the intake
    to_intake: ToIntake | None = None  # when it is not
    flow_m3s: Readings | None = None
    gauge_m: Readings | None = None
    gauge_zero_m: Num | None = None  # elevation of the zero of the gauge, in the datum of the structures
    datum: Annotated[str, Field(max_length=120)] | None = None
    rating: Rating | None = None
    bed_m: Num | None = None  # at the intake: gives the local depth
    remaining_m3s: Daily  # has to stay in the river; if nobody knows it, zero has to be written
    max_share_pct: Annotated[float, Field(gt=0, le=100)] | None = None  # of the flow of the day, for the supply
    upstream: list[Id] = Field(default=[], max_length=100)  # intakes upstream whose withdrawals the flow here does not discount yet
    other_use: RiverUse | None = None
    license_ls: NonNeg | None = None
    plant_limit_ls: Daily | None = None  # what the treatment plant accepts
    limits: list[FlowLimit] = Field(default=[], max_length=50)  # operating rule: the lowest limit in force applies
    stops: list[Stop] = Field(default=[], max_length=100)
    structures: list[Structure] = Field(default=[], max_length=50)  # empty: the valve is the only limit of the pumping
    head_follows_level: bool = False

    @model_validator(mode="after")
    def _known(self):
        if self.flow_m3s is None and (self.gauge_m is None or self.rating is None):
            raise ValueError("informe a vazão, ou a leitura da régua com a curva-chave")
        if self.flow_m3s and any(v is not None and v < 0 for v in self.flow_m3s.values):
            raise ValueError("vazão com valor negativo (flow_m3s)")
        if self.at_intake and self.to_intake:
            raise ValueError("a relação com a estação (to_intake) só vale para estação fora do ponto de captação")
        if not self.at_intake and not (self.to_intake and self.to_intake.flow_factor):
            raise ValueError("estação fora do ponto de captação: informe a relação da vazão, com a origem (to_intake)")
        known = self.gauge_zero_m is not None and (self.gauge_m or self.rating) and (self.at_intake or self.to_intake.level_offset_m is not None)
        if not known and (self.head_follows_level or any(x.conditions() or x.capacity_by_level for x in self.structures)):
            raise ValueError("limite de nível sem o nível no ponto da captação: informe régua ou curva-chave, cota do zero da régua e, se a estação for em outro ponto, a diferença de nível (level_offset_m)")
        return self


class Well(Strict):
    """A well, or a battery of them, behind one fixed-level node. The setting of the valve is the installed capacity; what the aquifer
    sustains is another number."""

    node_id: Id
    intake_link: Id
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    sustainable_ls: Daily  # of the whole battery, as the mean of the day
    stage: Literal["existing", "planned"] = "existing"
    periods: list[Period] = Field(default=[], max_length=400)  # empty: always if it exists, never if only planned
    reference: Provenance | None = None


def available(x, day: date) -> bool:
    """Transfers, structures and wells: without periods, always if it exists and never if it is only planned."""
    return operates(x.periods, day) if x.periods else x.stage == "existing"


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
    fidelity: Fidelity | None = None
    source_map: list[SourceLink] = []
    water_uses: Annotated[list[WaterUse], Field(max_length=100_000)] = []
    sectors: Annotated[list[Sector], Field(max_length=2000)] = []
    sources: Annotated[list[Source], Field(max_length=100)] = []
    transfers: Annotated[list[Transfer], Field(max_length=200)] = []
    rivers: Annotated[list[River], Field(max_length=100)] = []
    wells: Annotated[list[Well], Field(max_length=200)] = []


def canonical(req: RunRequest) -> str:
    x = req.model_dump(mode="json")
    # fields added after the first version stay out while unused: the hash of an input already saved must not change
    for at, k in ((x, "water_uses"), (x, "sectors"), (x, "sources"), (x, "transfers"), (x, "rivers"), (x, "wells"), (x, "fidelity"), (x["simulation"], "pump_efficiency_pct"), (x["simulation"], "exchange_step_s"),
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
