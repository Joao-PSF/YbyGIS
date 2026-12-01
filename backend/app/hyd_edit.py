"""Manual editing of the EPANET elements of a hydraulic model (Ativos › cadastro manual).

Every change loads the stored model, applies it, re-validates the topology and runs EPANET once; nothing is saved when
the model would become invalid. The model revision goes up, so hydraulic scenarios run on the old network are shown
as out of date. Bulk import of .inp/CSV stays in Dados (hydraulics.py); this is one element at a time.
Business entities (captação, ETA, matrícula) are not EPANET elements: an element only points to them (`asset`, `sector`).
"""

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session
from wntr.network.base import LinkStatus
from wntr.network.controls import Control, ControlAction, SimTimeCondition, ValueCondition

from .db import get_db
from .hydraulic_demo import LEAK_PATTERN, dist_m
from .hydraulics import EDITED, element_props, load_wn, now, run, validate, write_inp

router = APIRouter(prefix="/api/hydraulic/models", tags=["Simulação hidráulica (EPANET)"])
Db = Annotated[Session, Depends(get_db)]
ETYPES = ("Junction", "Reservoir", "Tank", "Pipe", "Pump", "Valve")


class ControlIn(BaseModel):
    kind: Literal["nivel", "horario"]
    tank: str | None = None
    op: Literal["<", ">"] = "<"
    value: float = 0  # tank level (m) or hour of the run
    status: Literal["OPEN", "CLOSED"] = "OPEN"


class ElementIn(BaseModel):
    etype: Literal["Junction", "Reservoir", "Tank", "Pipe", "Pump", "Valve"]
    id: str = Field(min_length=1, max_length=31, pattern=r"^[A-Za-z0-9_\-.]+$")  # EPANET ids: up to 31 chars, no spaces
    coordinates: tuple[float, float] | None = None
    start: str | None = None
    end: str | None = None
    vertices: list[tuple[float, float]] = Field(default_factory=list, max_length=500)
    props: dict[str, Any] = Field(default_factory=dict)
    controls: list[ControlIn] = Field(default_factory=list, max_length=10)
    asset: str | None = None
    sector: str | None = None
    base_rev: int | None = None
    # a new node joins the network through a new pipe (an isolated node is refused by the validation)
    connect_to: str | None = None
    connect_diameter_mm: float = Field(150, ge=10, le=5000)


class ElementPatch(BaseModel):
    coordinates: tuple[float, float] | None = None
    vertices: list[tuple[float, float]] | None = None
    props: dict[str, Any] = Field(default_factory=dict)
    controls: list[ControlIn] | None = None
    asset: str | None = None
    sector: str | None = None
    base_rev: int | None = None


def num(props, k, lo=None, hi=None, default=None):
    v = props.get(k, default)
    if v is None or v == "":
        return default
    try:
        v = float(str(v).replace(",", "."))
    except ValueError:
        raise HTTPException(422, f"{k}: número esperado.")
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise HTTPException(422, f"{k}: fora do intervalo {lo}–{hi}.")
    return v


def load(db: Session, mid: str, base_rev: int | None):
    r = db.execute(text("SELECT inp, map, rev FROM hyd_models WHERE id = :id"), {"id": mid}).first()
    if not r:
        raise HTTPException(404, "Modelo hidráulico não encontrado.")
    if base_rev is not None and base_rev != r[2]:
        raise HTTPException(409, "O modelo mudou desde que foi aberto: recarregue antes de editar.")
    return load_wn(r[0]), dict(r[1] or {}), r[2]


def check_and_save(db: Session, mid: str, wn, emap: dict, rev: int, what: str):
    v = validate(wn)
    if not v["ok"]:
        raise HTTPException(422, {"message": f"{what}: o modelo ficaria inconsistente; nada foi gravado.", "errors": v["errors"]})
    try:
        r = run(wn)
    except HTTPException as e:
        raise HTTPException(422, {"message": f"{what}: o EPANET não resolve o modelo alterado; nada foi gravado.", "detail": e.detail})
    db.execute(text(f"UPDATE hyd_models SET inp = :inp, map = CAST(:m AS jsonb), rev = rev + 1, updated_at = :t, {EDITED} WHERE id = :id AND rev = :rev"),
               {"inp": write_inp(wn), "m": json.dumps(emap), "t": now(), "id": mid, "rev": rev})
    db.commit()
    return {"ok": True, "rev": rev + 1, "validation": v, "testRun": {"valid": r["run"]["valid"], "seriousWarnings": r["run"]["seriousWarnings"][:5]}}


def set_controls(wn, link, controls: list[ControlIn]):
    for c in list(wn.control_name_list):
        if c.startswith(f"{link.name}-CTL"):
            wn.remove_control(c)
    for i, c in enumerate(controls):
        st = LinkStatus.Open if c.status == "OPEN" else LinkStatus.Closed
        if c.kind == "nivel":
            if c.tank not in wn.tank_name_list:
                raise HTTPException(422, f"Controle: tanque {c.tank} inexistente.")
            cond = ValueCondition(wn.get_node(c.tank), "level", c.op, c.value)
        else:
            cond = SimTimeCondition(wn, "=", int(c.value * 3600))
        wn.add_control(f"{link.name}-CTL{i}", Control(cond, ControlAction(link, "status", st)))


def apply_props(wn, etype: str, name: str, p: dict, creating: bool):
    if etype == "Junction":
        n = wn.get_node(name)
        if "elevation" in p:
            n.elevation = num(p, "elevation", -100, 3000)
        if "base_demand_ls" in p:
            q = num(p, "base_demand_ls", 0, 5000) / 1000
            cons = [d for d in n.demand_timeseries_list if d.pattern_name != LEAK_PATTERN]
            if cons:
                cons[0].base_value = q
            elif q:
                n.add_demand(q, p.get("pattern") or ("residencial" if "residencial" in wn.pattern_name_list else None))
        if p.get("pattern"):
            if p["pattern"] not in wn.pattern_name_list:
                raise HTTPException(422, f"Padrão {p['pattern']} inexistente no modelo.")
            for d in n.demand_timeseries_list:
                if d.pattern_name != LEAK_PATTERN:
                    d.pattern_name = p["pattern"]
    elif etype == "Reservoir":
        if "head" in p:
            wn.get_node(name).base_head = num(p, "head", -100, 3000)
    elif etype == "Tank":
        t = wn.get_node(name)
        for k, attr, lo, hi in (("elevation", "elevation", -100, 3000), ("init_level", "init_level", 0, 100), ("min_level", "min_level", 0, 100),
                                ("max_level", "max_level", 0, 100), ("diameter_m", "diameter", 0.5, 500)):
            if k in p:
                setattr(t, attr, num(p, k, lo, hi))
        if not t.min_level <= t.init_level <= t.max_level:
            raise HTTPException(422, "Tanque: o nível inicial precisa estar entre o mínimo e o máximo.")
    elif etype == "Pipe":
        lk = wn.get_link(name)
        for k, attr, lo, hi, f in (("length_m", "length", 1, 1e5, 1), ("diameter_mm", "diameter", 10, 5000, 1e-3), ("roughness", "roughness", 1, 200, 1)):
            if k in p:
                setattr(lk, attr, num(p, k, lo, hi) * f)
    elif etype == "Pump":
        lk = wn.get_link(name)
        if p.get("curve"):
            pts = [(float(q) / 1000, float(h)) for q, h in p["curve"]]
            if len(pts) not in (1, 3) or any(q < 0 or h <= 0 for q, h in pts) or (len(pts) == 3 and not (pts[0][1] > pts[1][1] > pts[2][1] and pts[0][0] < pts[1][0] < pts[2][0])):
                raise HTTPException(422, "Curva da bomba: 1 ponto (projeto) ou 3 pontos com vazão crescente e altura decrescente (L/s, m).")
            cname = f"CURVA-{name}"
            if cname in wn.curve_name_list:
                wn.get_curve(cname).points = pts
            else:
                wn.add_curve(cname, "HEAD", pts)
            lk.pump_curve_name = cname
        if "speed" in p:
            lk.base_speed = num(p, "speed", 0.5, 1.3)
    elif etype == "Valve":
        lk = wn.get_link(name)
        if "setting" in p:
            s = num(p, "setting", 0, 1e5)
            lk.initial_setting = s / 1000 if lk.valve_type == "FCV" else s
        if "diameter_mm" in p:
            lk.diameter = num(p, "diameter_mm", 10, 5000) / 1000
    if etype in ("Pipe", "Pump", "Valve") and p.get("status"):
        if p["status"] not in ("OPEN", "CLOSED"):
            raise HTTPException(422, "Estado: OPEN ou CLOSED.")
        wn.get_link(name).initial_status = LinkStatus.Open if p["status"] == "OPEN" else LinkStatus.Closed


def tags(emap, name, asset, sector, db: Session):
    if asset is None and sector is None:
        return
    m = dict(emap.get(name) or {})
    for k, v in (("asset", asset), ("sector", sector)):
        if v is None:
            continue
        if v == "":
            m.pop(k, None)
        elif not db.execute(text("SELECT 1 FROM ops_assets WHERE id = :id"), {"id": v}).first():
            raise HTTPException(422, f"Ativo {v} não cadastrado.")
        else:
            m[k] = v
    emap[name] = m


@router.post("/{mid}/elements", status_code=201)
def create_element(mid: str, body: ElementIn, db: Db):
    wn, emap, rev = load(db, mid, body.base_rev)
    if body.id in wn.node_name_list or body.id in wn.link_name_list:
        raise HTTPException(409, f"Já existe um elemento {body.id} no modelo.")
    p = body.props
    if body.etype in ("Junction", "Reservoir", "Tank"):
        if not body.coordinates:
            raise HTTPException(422, "Informe a localização do nó.")
        xy = tuple(body.coordinates)
        if body.etype == "Junction":
            wn.add_junction(body.id, base_demand=0.0, elevation=num(p, "elevation", -100, 3000, 0), coordinates=xy)
        elif body.etype == "Reservoir":
            wn.add_reservoir(body.id, base_head=num(p, "head", -100, 3000, 0), coordinates=xy)
        else:
            lv = (num(p, "init_level", 0, 100, 2), num(p, "min_level", 0, 100, 0.3), num(p, "max_level", 0, 100, 5))
            if not lv[1] <= lv[0] <= lv[2]:
                raise HTTPException(422, "Tanque: o nível inicial precisa estar entre o mínimo e o máximo.")
            wn.add_tank(body.id, elevation=num(p, "elevation", -100, 3000, 0), init_level=num(p, "init_level", 0, 100, 2), min_level=num(p, "min_level", 0, 100, 0.3),
                        max_level=num(p, "max_level", 0, 100, 5), diameter=num(p, "diameter_m", 0.5, 500, 20), coordinates=xy)
        if body.connect_to:
            if body.connect_to not in wn.node_name_list or body.connect_to == body.id:
                raise HTTPException(422, f"Nó de ligação {body.connect_to} inexistente.")
            pid = f"P-{body.id}"[:31]
            wn.add_pipe(pid, body.connect_to, body.id, length=max(round(dist_m(wn.get_node(body.connect_to).coordinates, xy), 1), 1),
                        diameter=body.connect_diameter_mm / 1000, roughness=110)
    else:
        for n in (body.start, body.end):
            if n not in wn.node_name_list:
                raise HTTPException(422, f"Nó {n} inexistente: escolha o nó inicial e o final.")
        if body.start == body.end:
            raise HTTPException(422, "Nó inicial e final iguais.")
        a, b = wn.get_node(body.start).coordinates, wn.get_node(body.end).coordinates
        pts = [a, *body.vertices, b]
        geo_len = sum(dist_m(u, v) for u, v in zip(pts, pts[1:]))
        if body.etype == "Pipe":
            wn.add_pipe(body.id, body.start, body.end, length=num(p, "length_m", 1, 1e5, max(round(geo_len, 1), 1)), diameter=num(p, "diameter_mm", 10, 5000, 150) / 1000,
                        roughness=num(p, "roughness", 1, 200, 110))
        elif body.etype == "Pump":
            if not p.get("curve"):
                raise HTTPException(422, "Bomba: informe a curva (1 ou 3 pontos vazão L/s × altura m), compatível com o EPANET.")
            wn.add_curve(f"CURVA-{body.id}", "HEAD", [(float(q) / 1000, float(h)) for q, h in p["curve"]])
            wn.add_pump(body.id, body.start, body.end, "HEAD", f"CURVA-{body.id}")
        else:
            vt = p.get("valve_type") or "FCV"
            if vt not in ("PRV", "PSV", "PBV", "FCV", "TCV"):
                raise HTTPException(422, "Tipo de válvula: PRV, PSV, PBV, FCV ou TCV.")
            s = num(p, "setting", 0, 1e5, 0)
            wn.add_valve(body.id, body.start, body.end, num(p, "diameter_mm", 10, 5000, 150) / 1000, vt, 0, s / 1000 if vt == "FCV" else s)
        if body.vertices:
            wn.get_link(body.id).vertices = [tuple(v) for v in body.vertices]
    apply_props(wn, body.etype, body.id, {k: v for k, v in p.items() if k != "curve" or body.etype == "Pump"}, True)
    if body.controls and body.etype in ("Pump", "Pipe", "Valve"):
        set_controls(wn, wn.get_link(body.id), body.controls)
    tags(emap, body.id, body.asset, body.sector, db)
    out = check_and_save(db, mid, wn, emap, rev, f"Novo elemento {body.id}")
    return {**out, "element": {"id": body.id, "etype": body.etype, **element_props(wn, body.id, "node" if body.etype in ("Junction", "Reservoir", "Tank") else "link")}}


@router.patch("/{mid}/elements/{eid}")
def edit_element(mid: str, eid: str, body: ElementPatch, db: Db):
    wn, emap, rev = load(db, mid, body.base_rev)
    if eid in wn.node_name_list:
        etype = wn.get_node(eid).node_type
        if body.coordinates:
            wn.get_node(eid).coordinates = tuple(body.coordinates)
    elif eid in wn.link_name_list:
        etype = wn.get_link(eid).link_type
        if body.vertices is not None:
            wn.get_link(eid).vertices = [tuple(v) for v in body.vertices]
        if body.controls is not None:
            set_controls(wn, wn.get_link(eid), body.controls)
    else:
        raise HTTPException(404, f"Elemento {eid} não existe no modelo.")
    apply_props(wn, etype, eid, body.props, False)
    tags(emap, eid, body.asset, body.sector, db)
    out = check_and_save(db, mid, wn, emap, rev, f"Edição de {eid}")
    return {**out, "element": {"id": eid, "etype": etype, **element_props(wn, eid, "node" if eid in wn.node_name_list else "link")}}


@router.get("/{mid}/elements/{eid}/dependencies")
def dependencies(mid: str, eid: str, db: Db):
    wn, emap, _ = load(db, mid, None)
    links = [l for l, lk in wn.links() if eid in (lk.start_node_name, lk.end_node_name)] if eid in wn.node_name_list else []
    ctl = [c for c in wn.control_name_list if any(getattr(x, "name", None) == eid for x in wn.get_control(c).requires())]
    scen = db.execute(text("""SELECT name FROM sim_scenarios WHERE params->>'method' = 'hidraulica' AND (params::text LIKE :q)"""), {"q": f'%"{eid}"%'}).scalars().all()
    return {"links": links, "controls": ctl, "scenarios": list(scen), "asset": (emap.get(eid) or {}).get("asset")}


@router.delete("/{mid}/elements/{eid}")
def delete_element(mid: str, eid: str, db: Db, base_rev: int | None = None):
    wn, emap, rev = load(db, mid, base_rev)
    dep = dependencies(mid, eid, db)
    if dep["links"]:
        raise HTTPException(409, {"message": f"{eid} ainda está ligado a {', '.join(dep['links'])}: exclua ou religue esses trechos antes.", **dep})
    for c in dep["controls"]:
        wn.remove_control(c)
    if eid in wn.node_name_list:
        wn.remove_node(eid)
    elif eid in wn.link_name_list:
        wn.remove_link(eid)
    else:
        raise HTTPException(404, f"Elemento {eid} não existe no modelo.")
    emap.pop(eid, None)
    out = check_and_save(db, mid, wn, emap, rev, f"Exclusão de {eid}")
    return {**out, "removedControls": dep["controls"], "scenariosUsing": dep["scenarios"]}


# ---------------------------------------------------------------- statistical demand projection (Simulações › Projeções)

stat_router = APIRouter(prefix="/api/hydraulic/projection", tags=["Simulação hidráulica (EPANET)"])


@stat_router.get("/statistical")
def statistical(db: Db, system: str = "italuis", months: int = 12):
    """Monthly consumption of the study's properties (all bases inside the system sectors, by competência). Never river
    discharge. With < 36 months it says so instead of forecasting."""
    from .hyd_scenario import statistical_projection
    from .system import superseded
    rows = db.execute(text("""SELECT p.comp_key, sum(p.consumo) FROM properties p JOIN ops_assets a ON a.kind = 'setor' AND a.attrs->>'system' = :s
        AND ST_Intersects(a.geom, p.geom) WHERE p.comp_key IS NOT NULL AND p.consumo IS NOT NULL AND p.dataset_id <> ALL(:sup) GROUP BY 1 ORDER BY 1"""),
                      {"s": system, "sup": superseded(db)}).all()
    return statistical_projection([(str(k), float(v)) for k, v in rows], months)
