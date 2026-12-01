"""Quixadá/CE study: SINISA 2024 (declared), Açude Pedras Brancas (ANA SAR, observed), demonstrative EPANET network and
synthetic matrículas along the OpenStreetMap streets of the town. Kept apart from the Italuís study (system "quixada":
own assets, model "quixada-demo", dataset "quixada-ruas", scenarios).

What is official / observed / derived / hypothesis:
  - SINISA 2024 (data/quixada_sinisa.json, extracted from the two spreadsheets supplied, with SHA-256): population served,
    connections, economies, volumes produced/consumed/exported, real losses, network length (221.99 km), raw-water mains
    (9.89 km), useful storage in the network (1 120 m³), the two treatment units (ETA Quixadá 166.7 L/s, ETA Juatama
    22.2 L/s, both "Outro" as raw-water source: the source is NOT declared in SINISA).
  - ANA SAR (data/pedras_brancas_sar.json): daily level and volume of reservoir 12323 PEDRAS BRANCAS, 434.04 hm³.
  - OSM: town streets and neighbourhoods; an unnamed reservoir polygon on the Rio Sitiá (relation 6523348) taken as the
    Pedras Brancas lake BY LOCATION (hypothesis) and a small water polygon named "FLUTUANTE" (way 399926590), taken as
    the probable floating intake (hypothesis).
  - Pedras Brancas -> Quixadá: press reports and the State government (CAGECE adutora of 24 km Pedras Brancas -> sede)
    support the link; it is still represented as a documented hypothesis, not as an operator register.
  - Everything else in the network (diameters, elevations, pumps, sectors, demand split) is a DEMONSTRATIVE hypothesis.
"""

import json
import math
import os

import wntr
from sqlalchemy import text
from sqlalchemy.orm import Session
from wntr.network.base import LinkStatus
from wntr.network.controls import AndCondition, Control, ControlAction, Rule, ValueCondition

from . import study_city as sc
from .hydraulic_demo import LEAK_CATEGORY, LEAK_PATTERN, PATTERNS, PEXP, PMIN, PREQ, dist_m

HERE = os.path.join(os.path.dirname(__file__), "..", "data")
OSM = os.path.join(HERE, "osm_quixada.json")
SYSTEM, MODEL_ID, DATASET = "quixada", "quixada-demo", "quixada-ruas"
QX_VERSION = 4
L = lambda ls: ls / 1000.0  # noqa: E731


def sinisa() -> dict:
    return json.load(open(os.path.join(HERE, "quixada_sinisa.json"), encoding="utf-8"))


def field(rows: list[dict], code: str):
    return next((f["value"] for f in rows if f["code"] == code), None)


def cagece() -> dict:
    """Aggregated reference of the CAGECE sede system (SINISA 2024, declared) and the derived flows (L/s, 365 days)."""
    d = sinisa()
    row = next(r for r in d["prestadores"] if field(r, "CAD0006") == "CAGECE")
    v = {c: field(row, c) for c in ("GTA0019", "GTA0003", "GTA0004", "GTA0008", "GTA0009", "GTA1001", "GTA1203", "GTA1204", "GTA1205", "GTA1206",
                                     "GTA1207", "GTA1208", "GTA1209", "GTA1210", "GTA1211", "GTA1218", "GTA1101", "GTA1102", "GTA3001", "GTA3007", "GTA3003", "GTA3008")}
    ls = lambda k: (v[k] or 0) * 1000 / (365 * 86400) * 1000  # noqa: E731  1 000 m³/year -> L/s (derived, mean of the year)
    bal = v["GTA1211"] + v["GTA1203"] + v["GTA1207"] + v["GTA1218"]
    return {"raw": v, "derived": {
        "consumoLs": round(ls("GTA1211"), 2), "autorizadoNaoFaturadoLs": round(ls("GTA1207"), 2), "exportadoLs": round(ls("GTA1203"), 2),
        "perdasReaisLs": round(ls("GTA1218"), 2), "producaoLs": round(ls("GTA1001"), 2),
        "fechamentoMilM3": round(v["GTA1001"] - bal, 2),  # produced − (consumed + exported + authorized unbilled + real losses)
        "consumoPorHabLd": round(v["GTA1211"] * 1e6 / v["GTA0019"] / 365, 1), "habPorLigacao": round(v["GTA0019"] / v["GTA0003"], 2),
        "economiasPorLigacao": round(v["GTA0008"] / v["GTA0003"], 3), "hidrometracaoPct": round(100 * v["GTA0004"] / v["GTA0003"], 2),
        "perdasPctProducao": round(100 * v["GTA1218"] / v["GTA1001"], 1)},
        "note": "SINISA 2024 (declarado pelo prestador; coleta 2025). Vazões em L/s são médias anuais DERIVADAS (volume anual ÷ 365 dias), não medições atuais."}


# demonstrative sectors of the sede (boxes named after the OSM neighbourhoods inside them)
SECTORS = {
    "QN": ("qx-setor-norte", "Setor Norte (Centro, Baviera, Monólitos)", (-39.022, -4.979, -38.995, -4.950), (185.0, 200.0)),
    "QO": ("qx-setor-oeste", "Setor Oeste (Planalto Universitário, Combate)", (-39.042, -4.979, -39.022, -4.950), (180.0, 195.0)),
    "QS": ("qx-setor-sudoeste", "Setor Sudoeste (Campo Novo, COHAB)", (-39.042, -4.999, -39.012, -4.979), (178.0, 190.0)),
    "QE": ("qx-setor-sudeste", "Setor Sudeste (Nova Jerusalém, Boto)", (-39.012, -4.999, -38.990, -4.979), (180.0, 192.0)),
}
ETA_QX = (-39.0259444, -5.0742222)  # SINISA GTA2104/2105 "ETA QUIXADÁ" as declared (see possible swap note)
ETA_JU = (-39.0440833, -4.9612500)  # SINISA "ETA JUATAMA" as declared
TANK_XY = (-39.0085, -4.9669)  # Alto São Francisco (OSM place): demonstrative high point; elevated reservoir bottom at 212 m (hypothesis)


def osm() -> dict:
    return json.load(open(OSM, encoding="utf-8"))


def counts() -> dict[str, int]:
    """Matrículas per sector = SINISA active connections (21 833) split by plausible street frontage of each box."""
    total = cagece()["raw"]["GTA0003"]
    cand = {s: len(sc.candidates(b[2], 11 + i, data=OSM)) for i, (s, b) in enumerate(SECTORS.items())}
    tot = sum(cand.values())
    n = {s: int(total * c / tot) for s, c in cand.items()}
    n[max(n, key=n.get)] += total - sum(n.values())
    return n


def build() -> tuple[wntr.network.WaterNetworkModel, dict]:
    """Demonstrative network of the Quixadá sede: Pedras Brancas -> floating intake -> raw main -> ETA -> treated main ->
    distribution reservoir (SINISA useful storage 1 120 m³) -> four sectors. Demands from SINISA 2024 (cadastral split)."""
    ref = cagece()["derived"]
    n = counts()
    tot = sum(n.values())
    o = osm()
    wn = wntr.network.WaterNetworkModel()
    op = wn.options
    op.hydraulic.inpfile_units, op.hydraulic.headloss, op.hydraulic.demand_model = "LPS", "H-W", "PDD"
    op.hydraulic.minimum_pressure, op.hydraulic.required_pressure, op.hydraulic.pressure_exponent = PMIN, PREQ, PEXP
    op.time.duration, op.time.hydraulic_timestep, op.time.report_timestep, op.time.pattern_timestep = 86400, 900, 3600, 3600
    for k, v in PATTERNS.items():
        wn.add_pattern(k, v)
    wn.add_pattern(LEAK_PATTERN, [1.0])
    m: dict[str, dict] = {}
    pos = {}

    def node(kind, nid, xy, **kw):
        pos[nid] = xy
        getattr(wn, f"add_{kind}")(nid, coordinates=xy, **kw)

    def pipe(pid, a, b, dn, c=120, length=None, path=None, **tags):
        straight = dist_m(pos[a], pos[b])
        if path:
            pts, length = path
            tags = {**tags, "route": "ruas (OSM)", "straightM": round(straight, 1), "routedM": round(length, 1)}
        wn.add_pipe(pid, a, b, length=max(length or straight, 5.0), diameter=dn / 1000, roughness=c)
        if path:
            wn.get_link(pid).vertices = [p for p in pts if p not in (pos[a], pos[b])]
        m[pid] = {**m.get(pid, {}), **tags, "diameterOrigin": "hipótese demonstrativa", "roughnessOrigin": "hipótese (H-W)"}

    from .reservoir import cota_of, latest
    v0 = latest()
    cap_xy = (o["intake"]["lon"], o["intake"]["lat"])
    node("reservoir", "RES-PB", (cap_xy[0] + 0.002, cap_xy[1]), base_head=round(cota_of(v0["volumeHm3"]), 2))
    m["RES-PB"] = {"asset": "qx-acude-pb", "note": f"nível do açude: cota {v0['cota']} m em {v0['date']} (ANA SAR); varia por cenário"}
    node("junction", "J-CAP-1", cap_xy, elevation=118.0)
    node("junction", "J-CAP-2", (cap_xy[0] - 0.0008, cap_xy[1]), elevation=118.0)
    wn.add_curve("CURVA-EB-PB", "HEAD", [(L(0), 95.0), (L(170), 68.0), (L(260), 30.0)])
    wn.add_pump("EB-PB", "RES-PB", "J-CAP-1", "HEAD", "CURVA-EB-PB")
    wn.add_valve("FCV-CAP", "J-CAP-1", "J-CAP-2", 0.4, "FCV", 0, L(166.7))
    for x in ("EB-PB", "FCV-CAP", "J-CAP-1", "J-CAP-2"):
        m[x] = {"asset": "qx-captacao-pb"}
    node("junction", "J-ETA-IN", (ETA_QX[0] + 0.0015, ETA_QX[1]), elevation=140.0)
    # raw main: SINISA declares 9.89 km of raw-water mains; the straight line intake -> declared ETA is ~13.8 km
    pipe("ADU-AB", "J-CAP-2", "J-ETA-IN", 450, length=9890, asset="qx-adutora-ab", role="adutora",
         lengthOrigin="SINISA GTA1101 (9,89 km de adutoras de água bruta); traçado em linha reta, esquemático")
    node("junction", "J-ETA-FCV", (ETA_QX[0] + 0.0008, ETA_QX[1]), elevation=140.0)
    wn.add_valve("FCV-ETA", "J-ETA-IN", "J-ETA-FCV", 0.45, "FCV", 0, L(166.7))
    node("tank", "T-ETA-QX", ETA_QX, elevation=138.0, init_level=2.5, min_level=0.3, max_level=4.0, diameter=14.0)
    pipe("ETA-ENTRADA", "J-ETA-FCV", "T-ETA-QX", 450, length=20)
    for x in ("FCV-ETA", "J-ETA-IN", "J-ETA-FCV", "T-ETA-QX", "ETA-ENTRADA"):
        m[x] = {**m.get(x, {}), "asset": "qx-eta-quixada"}
    # treated water: booster at the ETA, main to the town, distribution reservoir (SINISA GTA1208 = 1 120 m³ useful)
    node("junction", "J-EEAT", (ETA_QX[0], ETA_QX[1] + 0.0008), elevation=138.0)
    wn.add_curve("CURVA-EEAT", "HEAD", [(L(0), 120.0), (L(170), 92.0), (L(260), 50.0)])
    wn.add_pump("EEAT", "T-ETA-QX", "J-EEAT", "HEAD", "CURVA-EEAT")
    m["EEAT"] = m["J-EEAT"] = {"asset": "qx-eta-quixada"}
    node("tank", "R-QXD", TANK_XY, elevation=212.0, init_level=3.0, min_level=0.3, max_level=5.6, diameter=16.0)  # 1 126 m³ useful
    m["R-QXD"] = {"asset": "qx-reservatorio-r1"}
    pipe("ADU-AT", "J-EEAT", "R-QXD", 450, asset="qx-adutora-at", role="adutora", lengthOrigin="linha reta ETA -> reservatório (esquemático)")
    eb, eeat, well, tank = wn.get_link("EB-PB"), wn.get_link("EEAT"), wn.get_node("T-ETA-QX"), wn.get_node("R-QXD")
    for name, lk, nd, opx, lv, st in (("EB-PB-PARA", eb, well, ">", 3.7, LinkStatus.Closed), ("EB-PB-LIGA", eb, well, "<", 2.0, LinkStatus.Open),
                                      ("EEAT-PARA", eeat, tank, ">", 5.3, LinkStatus.Closed), ("EEAT-SECO", eeat, well, "<", 0.8, LinkStatus.Closed)):
        wn.add_control(name, Control(ValueCondition(nd, "level", opx, lv), ControlAction(lk, "status", st)))
    # version 3: the booster restarts only when the clear well has water. A plain "reservoir low -> open" control fought
    # "clear well empty -> close" when the intake was restricted, and EPANET then reported outflow from an empty tank
    # (artificial water: 82 899 m³ out of T-ETA-QX for a 302 m³ level drop in scenario I).
    wn.add_control("EEAT-LIGA", Rule(AndCondition(ValueCondition(tank, "level", "<", 3.0), ValueCondition(well, "level", ">", 1.5)),
                                     [ControlAction(eeat, "status", LinkStatus.Open)], name="EEAT-LIGA"))
    # exported treated water (SINISA GTA1203) leaves at the ETA
    node("junction", "EXPORTACAO", (ETA_QX[0] - 0.001, ETA_QX[1]), elevation=135.0, base_demand=L(ref["exportadoLs"]), demand_pattern="plano")
    pipe("SAIDA-EXP", "T-ETA-QX", "EXPORTACAO", 150, length=50)  # from the clear well: never cut off when the booster stops
    m["EXPORTACAO"] = {"note": "água tratada exportada (SINISA GTA1203), demanda constante"}
    node("junction", "J-DIST", (TANK_XY[0], TANK_XY[1] - 0.0005), elevation=190.0)
    pipe("SAIDA-R1", "R-QXD", "J-DIST", 450, length=60)
    m["SAIDA-R1"] = m["J-DIST"] = {"asset": "qx-reservatorio-r1"}
    wide = sc.sector_graph((-39.045, -5.0, -38.985, -4.935), data=OSM)
    jd = sc.snap(wide, {"J": pos["J-DIST"]}, junctions_only=False)["J"]
    used = {}
    for s, (asset, _, (x0, y0, x1, y1), (z0, z1)) in SECTORS.items():
        H = sc.sector_graph((x0, y0, x1, y1), data=OSM)
        cols = rows = 3
        dx, dy = (x1 - x0) / cols, (y1 - y0) / rows
        snapped = sc.snap(H, {f"{s}-{r}{c}": (x0 + dx * (c + 0.5), y0 + dy * (r + 0.5)) for r in range(rows) for c in range(cols)})
        share = n[s] / tot
        base, unb = L(ref["consumoLs"]) * share / 9, L(ref["autorizadoNaoFaturadoLs"]) * share / 9
        leak = L(ref["perdasReaisLs"]) * share / 9
        for r in range(rows):
            for c in range(cols):
                nid = f"{s}-{r}{c}"
                xy = sc.to_ll(*H.nodes[snapped[nid]]["xy"])
                node("junction", nid, xy, elevation=round(z0 + (z1 - z0) * (r + 0.5) / rows, 1), base_demand=base + unb, demand_pattern="residencial")
                wn.get_node(nid).add_demand(leak, LEAK_PATTERN, LEAK_CATEGORY)
                m[nid] = {"sector": asset, "street": snapped[nid]}
        u = {}
        for r in range(rows):
            for c in range(cols):
                if c + 1 < cols:
                    pipe(f"{s}-T{r}{c}", f"{s}-{r}{c}", f"{s}-{r}{c + 1}", 200 if r == 1 else 150, c=110, sector=asset, role="distribuicao",
                         path=sc.route(H, snapped[f"{s}-{r}{c}"], snapped[f"{s}-{r}{c + 1}"], u))
                if r + 1 < rows:
                    pipe(f"{s}-L{r}{c}", f"{s}-{r}{c}", f"{s}-{r + 1}{c}", 200 if c == 1 else 150, c=110, sector=asset, role="distribuicao",
                         path=sc.route(H, snapped[f"{s}-{r}{c}"], snapped[f"{s}-{r + 1}{c}"], u))
        entry = f"{s}-11"
        pipe(f"TR-{s}", "J-DIST", entry, 300, role="adutora", sector=asset, path=sc.route(wide, jd, snapped[entry], used))
    return wn, m


ASSETS_NOTE = ("Estudo Quixadá/CE: SINISA 2024 (declarado), Açude Pedras Brancas (ANA SAR, observado) e rede EPANET DEMONSTRATIVA "
               "(traçados, diâmetros, cotas, bombas e setores hipotéticos). O vínculo Pedras Brancas → ETA Quixadá é sustentado por "
               "fontes públicas (adutora de 24 km da CAGECE) mas não consta do SINISA: representado como hipótese documentada.")


def assets() -> list[dict]:
    from .reservoir import latest
    d = cagece()
    raw = d["raw"]
    v0 = latest()
    o = osm()
    pt = lambda x, y: {"type": "Point", "coordinates": [x, y]}  # noqa: E731
    box = lambda x0, y0, x1, y1: {"type": "Polygon", "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}  # noqa: E731
    ring = max(o["reservoir"]["rings"], key=len)
    ring = ring + ([ring[0]] if ring[0] != ring[-1] else [])
    n = counts()
    out = [
        {"id": "qx-acude-pb", "kind": "manancial", "name": "Açude Pedras Brancas", "geom": {"type": "Polygon", "coordinates": [ring]}, "synthetic": False,
         "attrs": {"capacidade_hm3": 434.04, "bacia": "Banabuiú (rio Sitiá)", "codigo_sar": 12323, "volume_hm3": v0["volumeHm3"], "volume_pct": v0["pct"], "data_volume": v0["date"],
                   "fonte": "ANA SAR (capacidade e série diária observada); geometria OSM relation/6523348 identificada por localização (hipótese)", "situacao": "em operação"}},
        {"id": "qx-captacao-pb", "kind": "captacao", "name": "Captação flutuante — Açude Pedras Brancas (provável)", "geom": pt(o["intake"]["lon"], o["intake"]["lat"]), "synthetic": True,
         "attrs": {"manancial": "Açude Pedras Brancas", "tipo_captacao": "flutuante (OSM 'FLUTUANTE', provável)", "capacidade_nominal_ls": 166.7,
                   "capacidade_origem": "não declarada no SINISA: adotada a capacidade nominal da ETA Quixadá (hipótese)", "vazao_outorgada_ls": None, "situacao": "em operação",
                   "planejado": False}},
        {"id": "qx-eta-quixada", "kind": "eta", "name": "ETA Quixadá (CAGECE)", "geom": pt(*ETA_QX), "synthetic": False,
         "attrs": {"codigo_sinisa": "2311306UNTA002", "capacidade_nominal_ls": 166.7, "producao_2024_mil_m3": 4352.55, "producao_atual_ls": round(4352.55e6 / 365 / 86400, 1),
                   "tipo_tratamento": "não declarado", "situacao": "em operação", "fonte": "SINISA 2024 (UTAs)",
                   "alerta_coordenadas": "coordenada declarada a 1,3 km da vila de Juatama (OSM); a ETA Juatama foi declarada a 3,5 km da sede — possível troca; verificar com a CAGECE"}},
        {"id": "qx-eta-juatama", "kind": "eta", "name": "ETA Juatama (CAGECE)", "geom": pt(*ETA_JU), "synthetic": False,
         "attrs": {"codigo_sinisa": "2311306UNTA001", "capacidade_nominal_ls": 22.2, "producao_2024_mil_m3": 110.97, "tipo_tratamento": "não declarado", "situacao": "em operação",
                   "fonte": "SINISA 2024 (UTAs)", "fora_do_modelo": "não somada à ETA Quixadá: o volume da CAGECE (GTA1001 4 354,25 mil m³) já fecha com a ETA Quixadá (4 352,55); "
                                                   "manancial e rede de Juatama não declarados — fora do modelo hidráulico"}},
        {"id": "qx-reservatorio-r1", "kind": "reservatorio", "name": "Reservação da rede (equivalente, 1 120 m³)", "geom": pt(*TANK_XY), "synthetic": True,
         "attrs": {"volume_m3": raw["GTA1208"], "capacidade_transferencia_ls": 200, "situacao": "em operação", "fonte": "SINISA GTA1208 (capacidade útil total); posição e forma hipotéticas"}},
        {"id": "qx-adutora-ab", "kind": "adutora", "name": "Adutora de água bruta (esquemática)", "geom": {"type": "LineString", "coordinates": [[o["intake"]["lon"], o["intake"]["lat"]], list(ETA_QX)]},
         "synthetic": True, "attrs": {"diametro_mm": 450, "capacidade_ls": 200, "situacao": "em operação", "extensao_sinisa_km": raw["GTA1101"]}},
        {"id": "qx-adutora-at", "kind": "adutora", "name": "Adutora de água tratada ETA → sede (esquemática)", "geom": {"type": "LineString", "coordinates": [list(ETA_QX), list(TANK_XY)]},
         "synthetic": True, "attrs": {"diametro_mm": 450, "capacidade_ls": 200, "situacao": "em operação"}},
    ]
    ref = d["derived"]
    tot = sum(n.values())
    for s, (aid, name, bb, _) in SECTORS.items():
        out.append({"id": aid, "kind": "setor", "name": name, "geom": box(*bb), "synthetic": True,
                    "attrs": {"consumo_ls": round(ref["consumoLs"] * n[s] / tot, 2), "perdas_reais_pct": round(ref["perdasReaisLs"] / (ref["consumoLs"] + ref["perdasReaisLs"]) * 100, 1),
                              "ligacoes": n[s], "situacao": "em operação", "origem": "consumo SINISA 2024 repartido pelas ligações (21 833) por frente de rua do setor (derivado)"}})
    return out


LINKS = [("qx-l1", "qx-acude-pb", "qx-captacao-pb", "aducao_bruta", 200), ("qx-l2", "qx-captacao-pb", "qx-eta-quixada", "aducao_bruta", 200),
         ("qx-l3", "qx-eta-quixada", "qx-reservatorio-r1", "aducao_tratada", 200)] + \
        [(f"qx-l4{s}", "qx-reservatorio-r1", v[0], "distribuicao", 120) for s, v in SECTORS.items()]


def ensure(db: Session) -> None:
    """Create (once per QX_VERSION) the assets, links, EPANET model and synthetic matrículas of Quixadá."""
    from .data import RecordIn, write_records
    from .hydraulics import now, write_inp, validate
    from .models import Dataset
    from .consumers import CATS, CONS, nearest_place, pick

    src = f"YbyGIS — estudo Quixadá/CE · versão {QX_VERSION}"
    for a in assets():
        attrs = {**a["attrs"], "system": SYSTEM, "aviso": ASSETS_NOTE, "study_version": QX_VERSION}
        ex = db.execute(text("SELECT attrs FROM ops_assets WHERE id = :id"), {"id": a["id"]}).first()
        if ex:  # values edited by the user are kept: only missing keys are added
            db.execute(text("UPDATE ops_assets SET attrs = CAST(:a AS jsonb) || attrs WHERE id = :id"), {"id": a["id"], "a": json.dumps(attrs)})
        else:
            db.execute(text("""INSERT INTO ops_assets (id, kind, name, attrs, synthetic, source, geom)
                VALUES (:id, :k, :n, CAST(:a AS jsonb), :syn, :s, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))"""),
                       {"id": a["id"], "k": a["kind"], "n": a["name"], "a": json.dumps(attrs), "syn": a["synthetic"], "s": src, "g": json.dumps(a["geom"])})
    for lid, s_, t, k, cap in LINKS:
        db.execute(text("""INSERT INTO ops_links (id, source_id, target_id, kind, capacity_ls, system, attrs, synthetic, source)
            VALUES (:id, :s, :t, :k, :c, :sys, '{}'::jsonb, true, :src) ON CONFLICT (id) DO NOTHING"""), {"id": lid, "s": s_, "t": t, "k": k, "c": cap, "sys": SYSTEM, "src": src})
    row = db.execute(text("SELECT source FROM hyd_models WHERE id = :id"), {"id": MODEL_ID}).first()
    if not row or (row[0] != src and "editado" not in (row[0] or "")):
        wn, emap = build()
        v = validate(wn)
        if not v["ok"]:
            raise RuntimeError(f"Modelo de Quixadá inválido: {v['errors']}")
        p = {"inp": write_inp(wn), "m": json.dumps(emap), "s": src, "t": now(), "id": MODEL_ID}
        if row:
            db.execute(text("UPDATE hyd_models SET inp = :inp, map = CAST(:m AS jsonb), source = :s, rev = rev + 1, updated_at = :t WHERE id = :id"), p)
        else:
            db.execute(text("""INSERT INTO hyd_models (id, system, name, inp, map, synthetic, source, rev, created_at, updated_at)
                VALUES (:id, 'quixada', 'Rede demonstrativa Quixadá (EPANET)', :inp, CAST(:m AS jsonb), true, :s, 1, :t, :t)"""), p)
    db.commit()
    origin = f"Gerado pelo YbyGIS sobre a malha viária OSM de Quixadá — {cagece()['raw']['GTA0003']} ligações SINISA 2024 · v{QX_VERSION}"
    ds = db.get(Dataset, DATASET)
    if ds and ds.origin == origin:
        return
    from .consumers import model_nodes
    nodes = model_nodes(db, MODEL_ID)
    n = counts()
    import random
    recs, weight, rows = [], {}, []
    places = sc.city(OSM).get("places") or []
    for i, (s, (asset, name, bb, _)) in enumerate(SECTORS.items()):
        rng = random.Random(3000 + i)
        H = sc.sector_graph(bb, data=OSM)
        mine = {k: v for k, v in nodes.items() if v["sector"] == asset}
        nn = sc.nearest_by_network(H, {k: v["street"] for k, v in mine.items() if v.get("street") in H})
        pts, _ = sc.place_properties(bb, n[s], seed=11 + i, data=OSM)
        for j, (lon, lat, st, street) in enumerate(pts):
            cat = pick(rng, [("RESIDENCIAL", 0.94), ("COMERCIAL", 0.045), ("PUBLICO", 0.01), ("INDUSTRIAL", 0.005)])  # SINISA: 21 604 of 22 968 economias residential
            node, dd = nn.get(st, (min(mine, key=lambda k: math.dist(mine[k]["xy"], (lon, lat))), 0.0))
            lo, hi = CONS[cat]
            rows.append({"m": f"QX{s}-{j + 1:05d}", "lon": lon, "lat": lat, "cat": cat, "c": round(lo + (hi - lo) * rng.random(), 1), "node": node, "d": dd, "street": street,
                         "asset": asset, "sector": name, "how": "rede viária do mesmo setor" if st in nn else "incerta — linha reta"})
    for r in rows:
        weight[r["node"]] = weight.get(r["node"], 0) + r["c"]
    for r in rows:
        dem = nodes[r["node"]]["demandLs"] * r["c"] / weight[r["node"]] if weight.get(r["node"]) else 0
        recs.append(RecordIn(matricula=r["m"], lat=r["lat"], lon=r["lon"], cat=r["cat"], categoria=r["cat"], economias=1, situacao="ATIVA", consumo=r["c"], competencia="2024",
                             extra={"bairro": nearest_place(places, r["lon"], r["lat"]), "sistema": SYSTEM, "setor_id": r["asset"], "setor": r["sector"], "no_hidraulico": r["node"],
                                    "demanda_ls": f"{dem:.4f}", "associacao": r["how"], "distancia_rede_m": f"{r['d']:.0f}", "rua": r["street"] or "sem nome no OSM",
                                    "cadastro": "demonstrativo YbyGIS (identificador sintético, não é matrícula real)",
                                    "origem": "quantidade = ligações ativas SINISA 2024; posição estimada pela malha viária OSM (sem lotes); demanda = consumo SINISA repartido"}))
    if not ds:
        db.add(Dataset(id=DATASET, name="Imóveis — estudo Quixadá (sintético, junto às ruas)", source="exemplo", origin=origin, display="agrupar", rev=1))
        db.flush()
    else:
        db.execute(text("DELETE FROM properties WHERE dataset_id = :d AND coalesce(extra->>'origem', '') NOT LIKE 'cadastro manual%'"), {"d": DATASET})
        ds.origin = origin
    for i in range(0, len(recs), 2000):
        write_records(db, DATASET, recs[i:i + 2000], "merge")
    db.commit()
