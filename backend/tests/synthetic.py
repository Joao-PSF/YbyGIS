"""A synthetic supply system for the tests (never distributed with the product): one reservoir with a constant area of
4 km² (volume = 4 hm³ per metre, so the balance can be done by hand), one intake, one plant, one tank and four sectors of
3 × 3 demand nodes. Every value is invented; the place is open sea."""

import json
import math

import wntr
from sqlalchemy import text
from wntr.network.base import LinkStatus
from wntr.network.controls import AndCondition, Control, ControlAction, Rule, ValueCondition

from app.hyd_common import LEAK_CATEGORY, LEAK_PATTERN, PATTERNS, PEXP, PMIN, PREQ, dist_m

SYSTEM, MODEL_ID, DATASET = "sintetico", "sintetico-rede", "sintetico-imoveis"
X, Y = -30.0, -8.0  # open sea
LIMIT, CONSUMPTION, LEAKS = 160.0, 85.0, 45.0  # L/s
L = lambda ls: ls / 1000.0  # noqa: E731
SECTORS = {
    "SN": ("sx-setor-norte", "Setor Norte", (X, Y, X + 0.027, Y + 0.029), (185.0, 200.0)),
    "SO": ("sx-setor-oeste", "Setor Oeste", (X - 0.020, Y, X, Y + 0.029), (180.0, 195.0)),
    "SS": ("sx-setor-sul", "Setor Sul", (X - 0.020, Y - 0.020, X + 0.010, Y), (178.0, 190.0)),
    "SE": ("sx-setor-leste", "Setor Leste", (X + 0.010, Y - 0.020, X + 0.032, Y), (180.0, 192.0)),
}
CURVE = "110:0; 120:40"  # 4 km²
INTAKE, ETA, TANK = (X + 0.10, Y - 0.14), (X, Y - 0.09), (X + 0.014, Y + 0.012)


def build():
    wn = wntr.network.WaterNetworkModel()
    op = wn.options
    op.hydraulic.inpfile_units, op.hydraulic.headloss, op.hydraulic.demand_model = "LPS", "H-W", "PDD"
    op.hydraulic.minimum_pressure, op.hydraulic.required_pressure, op.hydraulic.pressure_exponent = PMIN, PREQ, PEXP
    op.time.duration, op.time.hydraulic_timestep, op.time.report_timestep, op.time.pattern_timestep = 86400, 900, 3600, 3600
    for k, v in PATTERNS.items():
        wn.add_pattern(k, v)
    wn.add_pattern(LEAK_PATTERN, [1.0])
    m, pos = {}, {}

    def node(kind, nid, xy, **kw):
        pos[nid] = xy
        getattr(wn, f"add_{kind}")(nid, coordinates=xy, **kw)

    def pipe(pid, a, b, dn, c=120, length=None, **tags):
        wn.add_pipe(pid, a, b, length=max(length or dist_m(pos[a], pos[b]), 5.0), diameter=dn / 1000, roughness=c)
        m[pid] = tags

    node("reservoir", "LAGO", (INTAKE[0] + 0.002, INTAKE[1]), base_head=115.0)
    m["LAGO"] = {"asset": "sx-manancial"}
    node("junction", "J-CAP-1", INTAKE, elevation=116.0)
    node("junction", "J-CAP-2", (INTAKE[0] - 0.0008, INTAKE[1]), elevation=116.0)
    wn.add_curve("CURVA-EB", "HEAD", [(L(0), 95.0), (L(170), 68.0), (L(260), 30.0)])
    wn.add_pump("EB", "LAGO", "J-CAP-1", "HEAD", "CURVA-EB")
    wn.add_valve("FCV-CAP", "J-CAP-1", "J-CAP-2", 0.4, "FCV", 0, L(LIMIT))
    for x in ("EB", "FCV-CAP", "J-CAP-1", "J-CAP-2"):
        m[x] = {"asset": "sx-captacao"}
    node("junction", "J-ETA-IN", (ETA[0] + 0.0015, ETA[1]), elevation=140.0)
    pipe("ADU-AB", "J-CAP-2", "J-ETA-IN", 450, length=9000, asset="sx-adutora-ab", role="adutora")
    node("junction", "J-ETA-FCV", (ETA[0] + 0.0008, ETA[1]), elevation=140.0)
    wn.add_valve("FCV-ETA", "J-ETA-IN", "J-ETA-FCV", 0.45, "FCV", 0, L(LIMIT))
    node("tank", "T-ETA", ETA, elevation=138.0, init_level=2.5, min_level=0.3, max_level=4.0, diameter=14.0)
    pipe("ETA-ENTRADA", "J-ETA-FCV", "T-ETA", 450, length=20)
    for x in ("FCV-ETA", "J-ETA-IN", "J-ETA-FCV", "T-ETA", "ETA-ENTRADA"):
        m[x] = {"asset": "sx-eta"}
    node("junction", "J-EEAT", (ETA[0], ETA[1] + 0.0008), elevation=138.0)
    wn.add_curve("CURVA-EEAT", "HEAD", [(L(0), 120.0), (L(170), 92.0), (L(260), 50.0)])
    wn.add_pump("EEAT", "T-ETA", "J-EEAT", "HEAD", "CURVA-EEAT")
    m["EEAT"] = m["J-EEAT"] = {"asset": "sx-eta"}
    node("tank", "R-1", TANK, elevation=212.0, init_level=3.0, min_level=0.3, max_level=5.6, diameter=16.0)
    m["R-1"] = {"asset": "sx-reservatorio"}
    pipe("ADU-AT", "J-EEAT", "R-1", 450, asset="sx-adutora-at", role="adutora")
    eb, eeat, well, tank = wn.get_link("EB"), wn.get_link("EEAT"), wn.get_node("T-ETA"), wn.get_node("R-1")
    for name, lk, nd, opx, lv, st in (("EB-PARA", eb, well, ">", 3.7, LinkStatus.Closed), ("EB-LIGA", eb, well, "<", 2.0, LinkStatus.Open),
                                      ("EEAT-PARA", eeat, tank, ">", 5.3, LinkStatus.Closed), ("EEAT-SECO", eeat, well, "<", 0.8, LinkStatus.Closed)):
        wn.add_control(name, Control(ValueCondition(nd, "level", opx, lv), ControlAction(lk, "status", st)))
    wn.add_control("EEAT-LIGA", Rule(AndCondition(ValueCondition(tank, "level", "<", 3.0), ValueCondition(well, "level", ">", 1.5)),
                                     [ControlAction(eeat, "status", LinkStatus.Open)], name="EEAT-LIGA"))
    node("junction", "J-DIST", (TANK[0], TANK[1] - 0.0005), elevation=190.0)
    pipe("SAIDA-R1", "R-1", "J-DIST", 450, length=60)
    m["SAIDA-R1"] = m["J-DIST"] = {"asset": "sx-reservatorio"}
    for s, (asset, _, (x0, y0, x1, y1), (z0, z1)) in SECTORS.items():
        dx, dy = (x1 - x0) / 3, (y1 - y0) / 3
        for r in range(3):
            for c in range(3):
                nid = f"{s}-{r}{c}"
                node("junction", nid, (x0 + dx * (c + 0.5), y0 + dy * (r + 0.5)), elevation=round(z0 + (z1 - z0) * (r + 0.5) / 3, 1), base_demand=L(CONSUMPTION) / 36, demand_pattern="residencial")
                wn.get_node(nid).add_demand(L(LEAKS) / 36, LEAK_PATTERN, LEAK_CATEGORY)
                m[nid] = {"sector": asset}
        for r in range(3):
            for c in range(3):
                if c < 2:
                    pipe(f"{s}-T{r}{c}", f"{s}-{r}{c}", f"{s}-{r}{c + 1}", 200 if r == 1 else 150, c=110, sector=asset, role="distribuicao")
                if r < 2:
                    pipe(f"{s}-L{r}{c}", f"{s}-{r}{c}", f"{s}-{r + 1}{c}", 200 if c == 1 else 150, c=110, sector=asset, role="distribuicao")
        pipe(f"TR-{s}", "J-DIST", f"{s}-11", 300, role="adutora", sector=asset)
    return wn, m


def assets() -> list[dict]:
    pt = lambda xy: {"type": "Point", "coordinates": list(xy)}  # noqa: E731
    line = lambda a, b: {"type": "LineString", "coordinates": [list(a), list(b)]}  # noqa: E731
    box = lambda x0, y0, x1, y1: {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}  # noqa: E731
    on = {"situacao": "em operação"}
    out = [
        {"id": "sx-manancial", "kind": "manancial", "name": "Reservatório sintético", "geom": box(INTAKE[0], INTAKE[1] - 0.01, INTAKE[0] + 0.02, INTAKE[1] + 0.01),
         "attrs": {"capacidade_hm3": 40.0, "curva_cota_volume": CURVE, "volume_hm3": 20.0, "data_volume": "2027-01-01", "evaporacao_mm_dia": 5.0, "outras_saidas_hm3_dia": 0.01, **on}},
        {"id": "sx-captacao", "kind": "captacao", "name": "Captação sintética", "geom": pt(INTAKE), "attrs": {"capacidade_nominal_ls": LIMIT, **on}},
        {"id": "sx-eta", "kind": "eta", "name": "ETA sintética", "geom": pt(ETA), "attrs": {"capacidade_nominal_ls": LIMIT, **on}},
        {"id": "sx-reservatorio", "kind": "reservatorio", "name": "Reservatório R-1", "geom": pt(TANK), "attrs": {"volume_m3": 1065, "capacidade_transferencia_ls": 200, **on}},
        {"id": "sx-adutora-ab", "kind": "adutora", "name": "Adutora de água bruta", "geom": line(INTAKE, ETA), "attrs": {"diametro_mm": 450, "capacidade_ls": 200, **on}},
        {"id": "sx-adutora-at", "kind": "adutora", "name": "Adutora de água tratada", "geom": line(ETA, TANK), "attrs": {"diametro_mm": 450, "capacidade_ls": 200, **on}},
    ]
    for aid, name, bb, _ in SECTORS.values():
        out.append({"id": aid, "kind": "setor", "name": name, "geom": box(*bb),
                    "attrs": {"consumo_ls": CONSUMPTION / 4, "perdas_reais_pct": round(100 * LEAKS / (CONSUMPTION + LEAKS), 1), **on}})
    return [{**a, "synthetic": True} for a in out]


LINKS = [("sx-l1", "sx-manancial", "sx-captacao", "aducao_bruta", 200), ("sx-l2", "sx-captacao", "sx-eta", "aducao_bruta", 200),
         ("sx-l3", "sx-eta", "sx-reservatorio", "aducao_tratada", 200)] + \
        [(f"sx-l4{s}", "sx-reservatorio", v[0], "distribuicao", 120) for s, v in SECTORS.items()]


def create() -> None:
    """Stores the system in the test database: assets, connections, EPANET model and 10 properties beside each demand node."""
    from app.data import RecordIn, write_records
    from app.db import SessionLocal
    from app.hydraulics import now, write_inp
    from app.models import Dataset

    wn, emap = build()
    with SessionLocal() as db:
        for a in assets():
            db.execute(text("""INSERT INTO ops_assets (id, kind, name, attrs, synthetic, source, geom)
                VALUES (:id, :k, :n, CAST(:a AS jsonb), true, 'teste', ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))"""),
                       {"id": a["id"], "k": a["kind"], "n": a["name"], "a": json.dumps({**a["attrs"], "system": SYSTEM}), "g": json.dumps(a["geom"])})
        for lid, s, t, k, cap in LINKS:
            db.execute(text("""INSERT INTO ops_links (id, source_id, target_id, kind, capacity_ls, system, attrs, synthetic, source)
                VALUES (:id, :s, :t, :k, :c, :sys, '{}'::jsonb, true, 'teste')"""), {"id": lid, "s": s, "t": t, "k": k, "c": cap, "sys": SYSTEM})
        db.execute(text("""INSERT INTO hyd_models (id, system, name, inp, map, synthetic, source, rev, created_at, updated_at)
            VALUES (:id, :sys, 'Rede sintética', :inp, CAST(:m AS jsonb), true, 'teste', 1, :t, :t)"""),
                   {"id": MODEL_ID, "sys": SYSTEM, "inp": write_inp(wn), "m": json.dumps(emap), "t": now()})
        db.add(Dataset(id=DATASET, name="Imóveis sintéticos", source="exemplo", origin="teste", display="agrupar", rev=1))
        db.flush()
        recs = []
        for n, tags in emap.items():
            if "sector" in tags and n in wn.junction_name_list:
                x, y = wn.get_node(n).coordinates
                recs += [RecordIn(matricula=f"{n}-{i}", lat=y + 2e-4 * math.sin(i), lon=x + 2e-4 * math.cos(i), cat="RESIDENCIAL", categoria="RESIDENCIAL", economias=1,
                                  situacao="ATIVA", consumo=15, competencia="2027", extra={"sistema": SYSTEM, "setor_id": tags["sector"], "no_hidraulico": n}) for i in range(10)]
        write_records(db, DATASET, recs, "merge")
        db.commit()
