"""Demonstrative EPANET network of the Italuís study (DEMONSTRATIVO: topology, elevations, pumps, pipes and demands are
hypothetical, laid over the study assets; not the utility's real network).

Elements and what they stand for (EPANET element types are not the same thing as the physical assets):
  - RIO-ITAPECURU   Reservoir (fixed head) = river water level at the intake; it has no flow limit of its own.
  - PB-CAP + FCV-CAP  raw-water pump and a flow control valve whose setting is the operational capacity of the intake
                    (the production limit; the river discharge itself is NOT an EPANET input).
  - FCV-ETA + T-ETA treatment capacity (FCV) and the clear well of the ETA (Tank); treatment itself is not modelled.
  - T-COHAMA        distribution reservoir (Tank, 10 000 m3).
  - AQ-P1/AQ-P2     Reservoir at the registered dynamic water level of each well; PB-P1/PB-P2 the submersible pumps;
                    FCV-P1/FCV-P2 the operational limit (nominal, or maximum in intensive regime). Drawdown is not modelled.
  - C-xx / V-xx     demand junctions of the Cohama and Vinhais sectors. Each has two demand categories: consumption
                    (hourly pattern) and real losses (constant "perdas_reais", the registered real-loss rate). Both follow
                    the pressure-dependent demand (PDD), so below 10 mca leakage falls with pressure and at 0 mca it stops.
                    EPANET emitters are not used: in EPANET 2.2 an emitter at negative pressure injects water into the
                    network (backflow), which would invent supply when a reservoir runs dry.
  - VR-INTERLIG     normally closed interconnection between the sectors (mitigation can open it).
Layout (version 3): demand junctions sit on street intersections of the OpenStreetMap network and every pipe of the
sectors follows the streets (study_city.py); the hydraulic length is the routed street length. The regional raw and
treated mains (ADU-BRUTA, ADU-TRATADA) stay schematic straight lines: their real route is unknown.
Design change in version 3: the routed pipes are 10-40% longer than the old straight ones, so the north-south feeders
of the grid went from DN 250/150 to DN 300/200 to keep the normal-operation scenario above 10 mca (design of a
hypothetical network, not a visual adjustment; roughness unchanged).
Units in the .inp: LPS, metres, millimetres, Hazen-Williams.
"""

import math

import wntr
from wntr.network.controls import AndCondition, Control, ControlAction, OrCondition, Rule, ValueCondition
from wntr.network.base import LinkStatus

SECTORS = {  # id: (asset id, box x0, y0, x1, y1, ground elevation at the south and north edges)
    "C": ("demo-setor-4", -44.269, -2.510, -44.235, -2.493, 24.0, 34.0),
    "V": ("ita-setor-vinhais", -44.269, -2.522, -44.235, -2.510, 12.0, 24.0),
    # version 4: territorial expansion (OSM places: Maranhão Novo -2.530/-44.254, Bequimão -2.529/-44.246, Angelim -2.530/-44.235,
    # Turu -2.520/-44.225). Demonstrative supply links: not a statement that the Italuís system serves these neighbourhoods.
    "MN": ("ita-setor-maranhao-novo", -44.262, -2.538, -44.250, -2.522, 8.0, 14.0),
    "BQ": ("ita-setor-bequimao", -44.250, -2.538, -44.240, -2.522, 10.0, 16.0),
    "AN": ("ita-setor-angelim", -44.240, -2.538, -44.226, -2.522, 12.0, 20.0),
    "TU": ("ita-setor-turu", -44.235, -2.522, -44.215, -2.497, 18.0, 28.0),
}
GRID = {"C": (4, 3), "V": (4, 3), "MN": (3, 3), "BQ": (3, 3), "AN": (3, 3), "TU": (3, 3)}  # columns, rows of demand junctions
# synthetic matrículas per sector (consumers.TARGET); C and V keep the 8 000 of version 3
MATRICULAS = {"C": 4200, "V": 3800, "MN": 3000, "BQ": 2600, "AN": 3200, "TU": 3200}
CONSUMO_TOTAL = 285.0  # L/s: the registered consumption of the system before the expansion (Cohama 150 + Vinhais 135)
RATE0 = CONSUMO_TOTAL / 8000  # L/s per matrícula in version 3 (285 L/s over 8 000 matrículas)
# Two readings of the expansion (DOCUMENTED, never mixed):
#  - "cadastral" (model default): more matrículas REPRESENT the same aggregate consumption -> 285 L/s split by matrículas;
#  - "efetiva" (scenario demand_basis="efetiva"): the new neighbourhoods are new population -> every sector at RATE0 per
#    matrícula (C 150, V 135 as before, +427.5 L/s in the new sectors). Stored per junction as emap["demEfetivaLs"].
_TOT = sum(MATRICULAS.values())
CONSUMO = {s: CONSUMO_TOTAL * n / _TOT for s, n in MATRICULAS.items()}
CONSUMO_EFETIVO = {s: RATE0 * n for s, n in MATRICULAS.items()}
REAL_LOSS = {s: 0.25 for s in SECTORS}  # registered real-loss rate (share of the water supplied)
COLS, ROWS = 4, 3
# hourly demand factors (mean 1.0): demonstrative residential profile, morning and evening peaks
PATTERNS = {
    "residencial": [0.55, 0.5, 0.48, 0.48, 0.55, 0.75, 1.05, 1.35, 1.4, 1.3, 1.2, 1.15, 1.2, 1.15, 1.05, 1.0, 1.05, 1.2, 1.4, 1.45, 1.3, 1.05, 0.8, 0.65],
    "plano": [1.0] * 24,
    "pico_acentuado": [0.45, 0.4, 0.38, 0.38, 0.45, 0.7, 1.1, 1.5, 1.6, 1.4, 1.2, 1.1, 1.15, 1.1, 1.0, 0.95, 1.0, 1.25, 1.6, 1.7, 1.45, 1.05, 0.75, 0.55],
}
DEMO_VERSION = 4  # bump when the demonstrative network changes (replaces the stored copy only if never edited)
LEAK_PATTERN, LEAK_CATEGORY = "perdas", "perdas_reais"  # real losses: a demand category, constant in time
PMIN, PREQ, PEXP = 0.0, 10.0, 0.5  # PDD: no delivery at 0 mca, full demand from 10 mca (NBR 12218 minimum dynamic pressure)


def dist_m(a, b):
    """Great-circle distance between two lon/lat points (m)."""
    (x1, y1), (x2, y2) = a, b
    p1, p2 = math.radians(y1), math.radians(y2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(x2 - x1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(h))


def build() -> tuple[wntr.network.WaterNetworkModel, dict]:
    """Return the model and the stable element -> YbyGIS map ({element: {asset, link, sector}})."""
    wn = wntr.network.WaterNetworkModel()
    o = wn.options
    o.hydraulic.inpfile_units = "LPS"
    o.hydraulic.headloss = "H-W"
    o.hydraulic.demand_model = "PDD"
    o.hydraulic.minimum_pressure, o.hydraulic.required_pressure, o.hydraulic.pressure_exponent = PMIN, PREQ, PEXP
    o.time.duration = 24 * 3600
    o.time.hydraulic_timestep = 15 * 60
    o.time.report_timestep = 3600
    o.time.pattern_timestep = 3600
    for k, v in PATTERNS.items():
        wn.add_pattern(k, v)
    wn.add_pattern(LEAK_PATTERN, [1.0])
    m: dict[str, dict] = {}
    L = lambda ls: ls / 1000.0  # noqa: E731  L/s -> m3/s (WNTR works in SI)
    pos: dict[str, tuple] = {}
    street: dict[str, tuple] = {}

    def node(kind, nid, xy, **kw):
        pos[nid] = xy
        getattr(wn, f"add_{kind}")(nid, coordinates=xy, **kw)

    def pipe(pid, a, b, dn_mm, c=120, length=None, status="OPEN", path=None, **tags):
        straight = max(dist_m(pos[a], pos[b]), 5.0)
        if path:  # routed along the streets: hydraulic length = street length; the straight length is kept for reference
            pts, length = path
            tags = {**tags, "route": "ruas (OSM)", "straightM": round(straight, 1), "routedM": round(length, 1)}
        wn.add_pipe(pid, a, b, length=max(length or straight, 5.0), diameter=dn_mm / 1000, roughness=c, initial_status=status)
        if path:
            ends = [pos[a], pos[b]]
            wn.get_link(pid).vertices = [p for p in pts if p not in ends]
        if tags:
            m[pid] = tags

    # production: river -> raw pump -> intake limit -> raw main -> ETA limit -> clear well
    cap, eta, res = (-44.247, -2.94), (-44.21, -2.80), (-44.247, -2.512)
    node("reservoir", "RIO-ITAPECURU", (cap[0] - 0.002, cap[1]), base_head=5.0)
    node("junction", "J-CAP-1", (cap[0] - 0.001, cap[1]), elevation=5.0)
    node("junction", "J-CAP-2", cap, elevation=5.0)
    node("junction", "J-ETA-IN", (eta[0] - 0.002, eta[1] - 0.001), elevation=70.0)
    node("tank", "T-ETA", eta, elevation=70.0, init_level=3.0, min_level=0.3, max_level=5.0, diameter=35.0)
    wn.add_curve("CURVA-PB-CAP", "HEAD", [(L(0), 110.0), (L(430), 85.0), (L(600), 50.0)])
    wn.add_pump("PB-CAP", "RIO-ITAPECURU", "J-CAP-1", "HEAD", "CURVA-PB-CAP")
    wn.add_valve("FCV-CAP", "J-CAP-1", "J-CAP-2", 0.9, "FCV", 0, L(420))
    pipe("ADU-BRUTA", "J-CAP-2", "J-ETA-IN", 900, link="ita-l1", asset="demo-adutora-2", role="adutora", route="esquemático (traçado real desconhecido)")
    node("junction", "J-ETA-FCV", (eta[0] - 0.001, eta[1] - 0.0005), elevation=70.0)
    wn.add_valve("FCV-ETA", "J-ETA-IN", "J-ETA-FCV", 0.9, "FCV", 0, L(400))
    pipe("ETA-ENTRADA", "J-ETA-FCV", "T-ETA", 900, length=20)
    for x in ("RIO-ITAPECURU", "PB-CAP", "FCV-CAP", "J-CAP-1", "J-CAP-2"):
        m[x] = {"asset": "demo-captacao-0"}
    for x in ("FCV-ETA", "T-ETA", "J-ETA-IN", "J-ETA-FCV", "ETA-ENTRADA"):
        m[x] = {"asset": "demo-eta-1"}
    # treated main by gravity to the distribution reservoir (elevated, bottom at 55 m)
    node("tank", "T-COHAMA", res, elevation=55.0, init_level=3.0, min_level=0.3, max_level=6.0, diameter=46.0)
    m["T-COHAMA"] = {"asset": "demo-reservatorio-3"}
    pipe("ADU-TRATADA", "T-ETA", "T-COHAMA", 1000, link="ita-l2", asset="demo-adutora-2", role="adutora", route="esquemático (traçado real desconhecido)")
    # the clear well never overflows: the raw pump stops when it is nearly full and restarts below 3.5 m
    pump, well = wn.get_link("PB-CAP"), wn.get_node("T-ETA")
    for name, status, op, level in (("PB-CAP-PARA", LinkStatus.Closed, ">", 4.8), ("PB-CAP-LIGA", LinkStatus.Open, "<", 3.5)):
        wn.add_control(name, Control(ValueCondition(well, "level", op, level), ControlAction(pump, "status", status)))
    # treated-water transfer: altitude valve at the reservoir (never overflows) and a minimum level in the clear well
    # (when production is short the transfer becomes intermittent instead of draining the clear well dry)
    main, resv = wn.get_link("ADU-TRATADA"), wn.get_node("T-COHAMA")
    wn.add_control("ADU-TRATADA-FECHA", Rule(OrCondition(ValueCondition(resv, "level", ">", 5.8), ValueCondition(well, "level", "<", 0.6)),
                                             [ControlAction(main, "status", LinkStatus.Closed)], name="ADU-TRATADA-FECHA"))
    wn.add_control("ADU-TRATADA-ABRE", Rule(AndCondition(ValueCondition(resv, "level", "<", 5.2), ValueCondition(well, "level", ">", 1.5)),
                                            [ControlAction(main, "status", LinkStatus.Open)], name="ADU-TRATADA-ABRE"))

    # distribution grids: junctions on the street intersections nearest to a regular grid, pipes along the streets
    from . import study_city as sc
    full = sc.sector_graph((-44.271, -2.524, -44.233, -2.491))
    for s, (asset, x0, y0, x1, y1, z_s, z_n) in SECTORS.items():
        COLS, ROWS = GRID[s]
        dx, dy = (x1 - x0) / COLS, (y1 - y0) / ROWS
        H, used = sc.sector_graph((x0, y0, x1, y1)), {}
        snapped = sc.snap(H, {f"{s}-{r}{c}": (x0 + dx * (c + 0.5), y0 + dy * (r + 0.5)) for r in range(ROWS) for c in range(COLS)})
        street[s] = (H, snapped)
        base = L(CONSUMO[s]) / (COLS * ROWS)
        leak = L(CONSUMO[s] * REAL_LOSS[s] / (1 - REAL_LOSS[s])) / (COLS * ROWS)  # registered real-loss rate, full pressure
        for r in range(ROWS):
            for c in range(COLS):
                nid = f"{s}-{r}{c}"
                xy = sc.to_ll(*H.nodes[snapped[nid]]["xy"])
                z = z_s + (z_n - z_s) * (r + 0.5) / ROWS + (c % 2) * 1.5  # hypothetical terrain by grid row (as in version 2)
                node("junction", nid, xy, elevation=round(z, 1), base_demand=base, demand_pattern="residencial")
                wn.get_node(nid).add_demand(leak, LEAK_PATTERN, LEAK_CATEGORY)
                m[nid] = {"sector": asset, "street": snapped[nid], "demEfetivaLs": round(CONSUMO_EFETIVO[s] / (COLS * ROWS), 4)}
        for r in range(ROWS):
            for c in range(COLS):
                if c + 1 < COLS:
                    pipe(f"{s}-T{r}{c}", f"{s}-{r}{c}", f"{s}-{r}{c + 1}", 300 if r == (0 if s == "C" else ROWS - 1) else 200 if len(s) == 1 else 150, c=110, sector=asset,
                         role="distribuicao", path=sc.route(H, snapped[f"{s}-{r}{c}"], snapped[f"{s}-{r}{c + 1}"], used))
                if r + 1 < ROWS:
                    pipe(f"{s}-L{r}{c}", f"{s}-{r}{c}", f"{s}-{r + 1}{c}", (300 if c in (1, 2) else 200) if len(s) == 1 else (250 if c == 1 else 150), c=110, sector=asset,
                         role="distribuicao", path=sc.route(H, snapped[f"{s}-{r}{c}"], snapped[f"{s}-{r + 1}{c}"], used))
    # mains from the reservoir to each sector (reservoir sits on the boundary between them)
    jres = sc.snap(full, {"J-RES": (res[0], res[1] + 0.0004)}, junctions_only=False)["J-RES"]
    node("junction", "J-RES", sc.to_ll(*full.nodes[jres]["xy"]), elevation=30.0)
    pipe("SAIDA-RES", "T-COHAMA", "J-RES", 600)
    m["SAIDA-RES"] = m["J-RES"] = {"asset": "demo-reservatorio-3"}
    used = {}
    pipe("MAIN-COHAMA", "J-RES", "C-01", 500, link="ita-l3", role="adutora", path=sc.route(full, jres, street["C"][1]["C-01"], used))
    pipe("MAIN-VINHAIS", "J-RES", "V-21", 450, link="ita-l4", role="adutora", path=sc.route(full, jres, street["V"][1]["V-21"], used))
    # normally closed interconnection between the sectors (registro de manobra)
    pipe("VR-INTERLIG", "C-03", "V-23", 250, status="CLOSED", note="interligação normalmente fechada", role="interligacao",
         path=sc.route(full, street["C"][1]["C-03"], street["V"][1]["V-23"], used))
    # version 4 mains to the new sectors (routed on the wider street graph; the routes above stay as in version 3)
    wide, u2 = sc.sector_graph((-44.2725, -2.5415, -44.2115, -2.4905)), {}
    jres2 = sc.snap(wide, {"J-RES": wn.get_node("J-RES").coordinates}, junctions_only=False)["J-RES"]
    pipe("MAIN-SUL", "J-RES", "BQ-21", 450, link="ita-l7", role="adutora", path=sc.route(wide, jres2, street["BQ"][1]["BQ-21"], u2))
    pipe("MAIN-LESTE", "J-RES", "TU-10", 400, link="ita-l8", role="adutora", path=sc.route(wide, jres2, street["TU"][1]["TU-10"], u2))
    pipe("LIG-MN-BQ", "BQ-20", "MN-22", 250, role="interligacao", note="ligação entre setores (aberta)", path=sc.route(wide, street["BQ"][1]["BQ-20"], street["MN"][1]["MN-22"], u2))
    pipe("LIG-BQ-AN", "BQ-22", "AN-20", 250, role="interligacao", note="ligação entre setores (aberta)", path=sc.route(wide, street["BQ"][1]["BQ-22"], street["AN"][1]["AN-20"], u2))

    # wells: aquifer at the registered dynamic level, submersible pump, operational limit
    for w, asset, xy, zg, nd, nom, target, link in (("P1", "ita-poco-cohama", (-44.2445, -2.4995), 32.0, 61.0, 40.0, "C-22", "ita-l5"),
                                                     ("P2", "ita-poco-vinhais", (-44.2585, -2.5165), 18.0, 54.0, 30.0, "V-11", "ita-l6"),
                                                     # planned demonstrative well battery (registered "desligado": used by the reinforcement scenario)
                                                     ("P3", "ita-poco-turu", (-44.2225, -2.5065), 26.0, 55.0, 80.0, "TU-12", "ita-l9")):
        node("reservoir", f"AQ-{w}", (xy[0] - 0.0006, xy[1]), base_head=zg - nd)
        node("junction", f"J-{w}", xy, elevation=zg)
        h_need = nd + 35.0  # lift from the dynamic level plus the delivery pressure
        wn.add_curve(f"CURVA-PB-{w}", "HEAD", [(L(0), h_need * 1.35), (L(nom * 1.1), h_need * 1.05), (L(nom * 1.7), h_need * 0.6)])
        wn.add_pump(f"PB-{w}", f"AQ-{w}", f"J-{w}", "HEAD", f"CURVA-PB-{w}")
        node("junction", f"J-{w}-FCV", (xy[0] + 0.0004, xy[1]), elevation=zg)
        wn.add_valve(f"FCV-{w}", f"J-{w}", f"J-{w}-FCV", 0.3 if nom > 50 else 0.2, "FCV", 0, L(nom))
        H, snapped = street[target.split("-")[0]]
        start = sc.snap(H, {"w": xy}, junctions_only=False)["w"]
        pts, length = sc.route(H, start, snapped[target], {})
        pipe(f"REC-{w}", f"J-{w}-FCV", target, 300 if nom > 50 else 200, link=link, asset=asset, role="adutora", path=(pts, length + dist_m(pos[f"J-{w}-FCV"], pts[0])))
        for x in (f"AQ-{w}", f"J-{w}", f"PB-{w}", f"FCV-{w}", f"J-{w}-FCV"):
            m[x] = {"asset": asset}
    return wn, m


def demo_inp() -> str:
    """The demonstrative network as EPANET .inp text (one copy, kept in the database)."""
    import os
    import tempfile

    wn, _ = build()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "italuis.inp")
        wntr.network.write_inpfile(wn, p, units="LPS", version=2.2)
        with open(p, encoding="utf-8") as f:
            return f.read()
