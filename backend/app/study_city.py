"""Street-based geometry of the Italuís demonstration: where the synthetic properties (matrículas) and the demonstrative
pipes go. Reference: the OpenStreetMap street network of the study area (backend/data/osm_italuis.json, ODbL,
© OpenStreetMap contributors), fetched once (0.6 MB). It is an APPROXIMATION of where houses and mains could be:
there is no lot register, the utility's real network is unknown, and nothing here is an official location.

  - properties: both sides of residential/local streets, 9-13 m from the axis, never at corners, on another street,
    near a stream or inside water, nor closer than 6 m to another property; deterministic (same positions every run);
  - demand nodes: the street intersections nearest to the regular grid of each sector;
  - pipes: shortest street path between their nodes, inside the sector (a pipe never runs through another sector);
    the hydraulic length is the routed length (the straight length is kept for reference).
"""

import json
import math
import os
import random
from functools import lru_cache

import networkx as nx

DATA = os.path.join(os.path.dirname(__file__), "..", "data", "osm_italuis.json")
LAT0 = -2.507
KX, KY = 111320.0 * math.cos(math.radians(LAT0)), 110574.0  # metres per degree (local equirectangular, < 0.1% error here)
HOUSE_ROADS = {"residential": 10.5, "living_street": 9.0, "unclassified": 10.5, "tertiary": 12.0, "secondary": 13.5}  # offset from the axis (m)
PIPE_ROADS = HOUSE_ROADS.keys() | {"primary", "tertiary_link", "secondary_link", "primary_link"}
MIN_GAP = 6.0  # m between two properties
CORNER = 16.0  # m: no property this close to an intersection


def to_m(lon, lat):
    return ((lon + 44.25) * KX, (lat - LAT0) * KY)


def to_ll(x, y):
    return (round(x / KX - 44.25, 6), round(y / KY + LAT0, 6))


def seg_dist(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - ax - t * dx, p[1] - ay - t * dy)


class Grid:
    """Spatial hash of points/segments (metres) for neighbour queries."""

    def __init__(self, cell=25.0):
        self.cell, self.d = cell, {}

    def key(self, x, y):
        return (int(x // self.cell), int(y // self.cell))

    def add(self, item, x0, y0, x1=None, y1=None):
        x1, y1 = (x0 if x1 is None else x1), (y0 if y1 is None else y1)
        for i in range(int(min(x0, x1) // self.cell), int(max(x0, x1) // self.cell) + 1):
            for j in range(int(min(y0, y1) // self.cell), int(max(y0, y1) // self.cell) + 1):
                self.d.setdefault((i, j), []).append(item)

    def near(self, x, y, r=1):
        i, j = self.key(x, y)
        for a in range(i - r, i + r + 1):
            for b in range(j - r, j + r + 1):
                yield from self.d.get((a, b), ())


@lru_cache(maxsize=4)
def city(data: str = DATA):
    """Street graph of one study (its own OSM extract: osm_italuis.json, osm_quixada.json)."""
    raw = json.load(open(data, encoding="utf-8"))
    G = nx.Graph()
    segs, water_lines, water_polys = Grid(), Grid(), []
    for w in raw["ways"]:
        pts = [to_m(*c) for c in w["g"]]
        if w["k"] == "highway":
            ids = w.get("nodes") or [f"{w['id']}:{i}" for i in range(len(pts))]
            for i in range(len(pts) - 1):
                a, b = pts[i], pts[i + 1]
                G.add_node(ids[i], xy=a)
                G.add_node(ids[i + 1], xy=b)
                G.add_edge(ids[i], ids[i + 1], w=math.hypot(b[0] - a[0], b[1] - a[1]), road=w["v"], name=w.get("name"), way=w["id"])
                segs.add((a, b), a[0], a[1], b[0], b[1])
        elif w["k"] == "waterway":
            for a, b in zip(pts, pts[1:]):
                water_lines.add((a, b), a[0], a[1], b[0], b[1])
        elif len(pts) > 3:
            water_polys.append(pts)
    return {"G": G, "segs": segs, "water": water_lines, "water_polys": water_polys, "source": raw["source"], "attribution": raw["attribution"],
            "places": [p for p in raw.get("places", []) if p.get("name")]}


def in_poly(p, poly):
    x, y, inside = p[0], p[1], False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def box_m(box):
    x0, y0 = to_m(box[0], box[1])
    x1, y1 = to_m(box[2], box[3])
    return x0, y0, x1, y1


def inside(p, b):
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def sector_graph(box, roads=PIPE_ROADS, data: str = DATA):
    """Street graph clipped to a sector (both ends inside); largest connected part."""
    c, b = city(data), box_m(box)
    G = c["G"]
    H = nx.Graph()
    for u, v, d in G.edges(data=True):
        if d["road"] in roads and inside(G.nodes[u]["xy"], b) and inside(G.nodes[v]["xy"], b):
            H.add_node(u, xy=G.nodes[u]["xy"])
            H.add_node(v, xy=G.nodes[v]["xy"])
            H.add_edge(u, v, **d)
    if not H.number_of_nodes():
        return H
    return H.subgraph(max(nx.connected_components(H), key=len)).copy()


def snap(H, targets: dict[str, tuple], junctions_only=True) -> dict[str, str]:
    """Each target (lon/lat) -> the nearest street intersection of H, one intersection per target."""
    cand = [n for n in H.nodes if H.degree(n) >= 3] if junctions_only else list(H.nodes)
    used, out = set(), {}
    for tid, ll in targets.items():
        p = to_m(*ll)
        best = min((n for n in cand if n not in used), key=lambda n: math.dist(H.nodes[n]["xy"], p))
        used.add(best)
        out[tid] = best
    return out


def route(H, a, b, used: dict) -> tuple[list, float]:
    """Shortest street path a->b; edges already carrying a pipe cost 3x so pipes spread over parallel streets."""
    path = nx.shortest_path(H, a, b, weight=lambda u, v, d: d["w"] * (3.0 if used.get(frozenset((u, v))) else 1.0))
    length = 0.0
    for u, v in zip(path, path[1:]):
        used[frozenset((u, v))] = True
        length += H.edges[u, v]["w"]
    return [to_ll(*H.nodes[n]["xy"]) for n in path], length


def candidates(box, seed: int, step=7.0, data: str = DATA):
    """Every plausible property position along the streets of a sector (metres), before sampling."""
    c, b = city(data), box_m(box)
    G, rng = c["G"], random.Random(seed)
    corners = Grid()
    for n in G.nodes:
        if G.degree(n) >= 3 or G.degree(n) == 1:
            x, y = G.nodes[n]["xy"]
            corners.add((x, y), x, y)
    out = []
    for u, v, d in sorted(G.edges(data=True), key=lambda e: (str(e[0]), str(e[1]))):
        off = HOUSE_ROADS.get(d["road"])
        if off is None:
            continue
        a, bb = G.nodes[u]["xy"], G.nodes[v]["xy"]
        L = d["w"]
        if L < 1:
            continue
        ux, uy = (bb[0] - a[0]) / L, (bb[1] - a[1]) / L
        t = rng.uniform(0, step)
        while t < L:
            for side in (1, -1):
                o = off + rng.uniform(-1.5, 1.5)
                p = (a[0] + ux * t - side * uy * o, a[1] + uy * t + side * ux * o)
                if not inside(p, (b[0] + 3, b[1] + 3, b[2] - 3, b[3] - 3)):  # 3 m off the sector edge: one sector per property
                    continue
                if any(math.dist(p, q) < CORNER for q in corners.near(*p)):
                    continue
                if min((seg_dist(p, s0, s1) for s0, s1 in c["segs"].near(*p)), default=99) < off - 2.5:
                    continue  # closer to another street than to its own: on a road or in a corner lot already used
                if min((seg_dist(p, s0, s1) for s0, s1 in c["water"].near(*p)), default=99) < 12 or any(in_poly(p, w) for w in c["water_polys"]):
                    continue
                out.append((p, u if t < L / 2 else v, d.get("name")))
            t += step + rng.uniform(-1.5, 1.5)
    return out


def place_properties(box, n: int, seed: int, data: str = DATA):
    """n positions sampled from the candidates (seeded), at least MIN_GAP apart. Returns [(lon, lat, street node, street)]."""
    rng = random.Random(seed + 1)
    cand = candidates(box, seed, data=data)
    rng.shuffle(cand)
    taken, out = Grid(10.0), []
    for p, node, name in cand:
        if any(math.dist(p, q) < MIN_GAP for q in taken.near(*p)):
            continue
        taken.add(p, *p)
        out.append((*to_ll(*p), node, name))
        if len(out) >= n:
            break
    return out, len(cand)


def nearest_by_network(H, sources: dict[str, str]):
    """Street node -> (demand node, path metres) along the streets of the sector."""
    dist, paths = nx.multi_source_dijkstra(H, set(sources.values()), weight="w")
    back = {v: k for k, v in sources.items()}
    return {n: (back[paths[n][0]], dist[n]) for n in dist}
