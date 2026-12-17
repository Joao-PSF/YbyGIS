"""Rivers and wells: how much their intakes may take on each day. Neither has storage, so no other engine takes part.

In a river, different reasons to draw less are kept apart, each as a limit in L/s:
  - available: the flow of the day, less what has to remain, what is taken upstream and the uses served before the supply;
  - physical: what the structures can pump at the level of the river in that point;
  - authorized: valve, licence, operating rule, treatment plant and declared stops.
The intake valve gets the lowest, and `river_restriction` names it, without saying why the river is low. What EPANET took is then
discounted from the river. There is no travel time along the river, and water set aside for an intake upstream is not offered
downstream on the same step (a day, unless the input asks for less), even if it ends up not being taken.
"""

from bisect import bisect_right
from datetime import timedelta

from .contract import Readings, River, Structure, Well, available

DAY = 86400
RESTRICTIONS = ("none", "flow", "level", "pumping", "no_structure", "maintenance", "energy", "quality", "other", "licence", "rule", "plant", "several")


def fill(x: Readings) -> tuple[list[float | None], set[int]]:
    """Values with the gaps filled as the input says, and the days that were filled. What cannot be filled stays null."""
    out, known = list(x.values), [i for i, v in enumerate(x.values) if v is not None]
    filled = set()
    for i, v in enumerate(x.values):
        k = bisect_right(known, i)
        if v is not None or x.gaps == "refuse" or not k:
            continue
        a, b = known[k - 1], known[k] if k < len(known) else None
        if x.gaps == "hold":
            out[i] = x.values[a]
        elif b is not None:
            out[i] = x.values[a] + (x.values[b] - x.values[a]) * (i - a) / (b - a)
        if out[i] is not None:
            filled.add(i)
    return out, filled


def along(points, x: float, extend: bool = False) -> float:
    """Straight line between points; outside them the end value, or the line of the last stretch."""
    k = min(max(bisect_right([p[0] for p in points], x), 1), len(points) - 1)
    (x0, y0), (x1, y1) = points[k - 1], points[k]
    return y0 + (y1 - y0) * ((x if extend else min(max(x, points[0][0]), points[-1][0])) - x0) / (x1 - x0)


def conditions(r: River, days: int) -> tuple[list[tuple], list[tuple[str, str, str]]]:
    """(gauge, level, flow, estimated) at the intake on each day (one entry when constant), and what is wrong: (code, message, field)."""
    wrong, size, series = [], 1, {}
    for name in ("flow_m3s", "gauge_m"):
        if x := getattr(r, name):
            values, filled = fill(x)
            if 1 < len(values) < days:
                wrong.append(("source_series_short", f"Série com {len(values)} dias para uma simulação de {days}.", name))
            if gaps := [i + 1 for i, v in enumerate(values[:days]) if v is None]:
                wrong.append(("river_gap", f"{_days(gaps)} sem valor: complete a série ou escolha como preencher (gaps).", name))
            size, series[name] = max(size, len(values)), (values, filled)
    if wrong:
        return [], wrong
    rows, outside = [], []
    move = r.to_intake
    for i in range(min(size, days)):
        got, estimated = {}, False
        for name, (values, filled) in series.items():
            k = min(i, len(values) - 1)
            got[name] = values[k]
            estimated |= k in filled
        flow, gauge = got.get("flow_m3s"), got.get("gauge_m")
        if r.rating and (flow is None or gauge is None):
            curve = r.rating.points if flow is None else [(q, h) for h, q in r.rating.points]
            x = gauge if flow is None else flow
            if not curve[0][0] <= x <= curve[-1][0]:
                outside.append(i + 1)
                estimated = True
            y = along(curve, x, extend=True)
            flow, gauge = (max(y, 0.0), gauge) if flow is None else (flow, y)
        level = None if gauge is None or r.gauge_zero_m is None or move and move.level_offset_m is None else gauge + r.gauge_zero_m + (move.level_offset_m if move else 0)
        rows.append((gauge, level, flow * (move.flow_factor if move else 1), estimated))
    if outside and r.rating.outside == "refuse":
        wrong.append(("river_rating_outside", f"{_days(outside)} fora da curva-chave ({r.rating.points[0][0]:g} a {r.rating.points[-1][0]:g} m): amplie a curva ou aceite prolongar o último trecho (outside).", "rating"))
    return rows, wrong


def _days(xs: list[int]) -> str:
    return f"{'Dia' if len(xs) == 1 else 'Dias'} {', '.join(map(str, xs[:8]))}{f' e mais {len(xs) - 8}' if len(xs) > 8 else ''}"


def order(rivers: list[River]) -> list[tuple[int, set[int]]] | None:
    """(river, every intake upstream of it), upstream first; None when the references form a loop."""
    index, above, out = {r.node_id: i for i, r in enumerate(rivers)}, {}, []
    while len(above) < len(rivers):
        ready = [i for i, r in enumerate(rivers) if i not in above and all(index[u] in above for u in r.upstream)]
        if not ready:
            return None
        for i in ready:
            near = {index[u] for u in rivers[i].upstream}
            above[i] = near.union(*(above[u] for u in near))
            out.append((i, above[i]))
    return out


class Rivers:
    def __init__(self, rivers: list[River], wells: list[Well], rows: list[list[tuple]], nominal_ls: list[float], start, duration_s: int, tolerance_pct: float, step_s: int = DAY):
        """`rows`: the result of `conditions` for each river; `nominal_ls`: rivers, then wells."""
        self.rivers, self.wells, self.rows, self.nominal, self.start, self.duration, self.tolerance = rivers, wells, rows, nominal_ls, start, duration_s, tolerance_pct
        self.step, self.order = step_s, order(rivers)
        self.stopped: dict[tuple[int, int], bool] = {}  # (river, structure): waiting for the level to return
        self.t = 0

    def _physical(self, i: int, level: float | None, day) -> dict:
        """What the structures of the river can pump at this level."""
        r = self.rivers[i]
        if not r.structures:
            return {"physical": None, "installed": None, "margin": None, "uncertain": 0.0}
        physical, installed, margins, uncertain, some = 0.0, 0.0, [], False, False
        for k, x in enumerate(r.structures):
            on, required = self._on((i, k), x, level)  # followed even while the structure is out of its periods
            if not available(x, day):
                continue
            some = True
            installed += x.capacity_ls
            if on:
                physical += min(x.capacity_ls, along(x.capacity_by_level, level)) if x.capacity_by_level else x.capacity_ls
            if required is not None:
                margins.append(level - required)
                uncertain |= bool(x.limits_range_m) and abs(level - required) <= x.limits_range_m
        return {"physical": physical, "installed": installed if some else None, "margin": max(margins, default=None), "uncertain": float(uncertain)}

    def _on(self, key, x: Structure, level: float | None) -> tuple[bool, float | None]:
        need = max(x.conditions().values(), default=None)
        if need is None:
            return True, None
        self.stopped[key] = level < need + (x.restart_margin_m if self.stopped.get(key) else 0)
        return not self.stopped[key], need

    def _allow(self) -> dict:
        """Limits of the day that starts now."""
        t, n = self.t, len(self.rivers)
        self.seconds = min(self.duration - t, self.step) or self.step
        day = (self.start + timedelta(seconds=t)).date()
        self.now = [x[min(t // DAY, len(x) - 1)] for x in self.rows]
        out = {k: [None] * n for k in ("gauge", "level", "depth", "flow", "available", "physical", "authorized", "limit", "margin", "restriction", "uncertain")}
        self.reserved, self.before = [0.0] * n, [0.0] * n  # L/s
        for i, above in self.order:
            r, (gauge, level, flow, _) = self.rivers[i], self.now[i]
            room = max((flow - r.remaining_m3s.at(t)) * 1000 - sum(self.reserved[u] for u in above), 0.0)
            other = r.other_use.demand_m3s.at(t) * 1000 if r.other_use else 0.0
            self.before[i] = min(other, room) if r.other_use and r.other_use.priority == "before_supply" else 0.0
            free = min(room - self.before[i], flow * 10 * r.max_share_pct if r.max_share_pct else room)
            p = self._physical(i, level, day)
            rules = [("none", self.nominal[i]), *((c, v) for c, v in (("licence", r.license_ls), ("plant", r.plant_limit_ls and r.plant_limit_ls.at(t))) if v is not None),
                     *(("rule", x.max_ls) for x in r.limits if flow < x.below_m3s), *((x.cause, x.max_ls) for x in r.stops if any(k.since <= day and (k.until is None or day <= k.until) for k in x.periods))]
            limits = [*rules, ("flow", free)]
            if r.structures:
                limits.append(("no_structure", 0.0) if p["installed"] is None else ("level", p["physical"]) if p["physical"] < p["installed"] else ("pumping", p["physical"]))
            low = min(v for _, v in limits)
            names = {c for c, v in limits if v <= low + 1e-9}
            name = "none" if "none" in names else names.pop() if len(names) == 1 else "several"
            self.reserved[i] = min(room, self.before[i] + low + (other if r.other_use and r.other_use.priority == "after_supply" else 0.0))
            for k, v in (("gauge", gauge), ("level", level), ("depth", None if level is None or r.bed_m is None else max(level - r.bed_m, 0.0)), ("flow", flow), ("available", free), ("physical", p["physical"]),
                         ("authorized", min(v for _, v in rules)), ("limit", low), ("margin", p["margin"]), ("restriction", float(RESTRICTIONS.index(name))), ("uncertain", p["uncertain"])):
                out[k][i] = v
        self.limit_ls = [*out["limit"], *(min(v, w.sustainable_ls.at(t)) if available(w, day) else 0.0 for v, w in zip(self.nominal[n:], self.wells))]
        self.levels = out["level"]
        return {**{f"river_{k}": v for k, v in out.items()}, "well_limit": self.limit_ls[n:]}

    def exchange(self, t: int, drawn_m3: list[float]) -> tuple[dict, list[bool], list[bool]]:
        """Values at `t` (sums cover the day that ends there), whether each intake respected its limit and which rivers have an estimated
        value in the day that starts. Leaves in `limit_ls` the limits of that day."""
        n, sums, agree = len(self.rivers), {}, [True] * len(drawn_m3)
        if t > self.t:
            seconds = t - self.t
            agree = [v <= lim * seconds / 1000 + max(1.0, self.tolerance / 100 * v) for v, lim in zip(drawn_m3, self.limit_ls)]
            k = ("flow", "upstream", "other_requested", "other_served", "supply", "remaining_requested", "downstream")
            d = {x: [0.0] * n for x in k}
            for i, above in self.order:
                r = self.rivers[i]
                d["flow"][i] = self.now[i][2] * seconds
                d["upstream"][i] = sum(d["supply"][u] + d["other_served"][u] for u in above)
                d["supply"][i] = max(drawn_m3[i], 0.0)
                d["remaining_requested"][i] = r.remaining_m3s.at(self.t) * seconds
                left = d["flow"][i] - d["upstream"][i] - d["supply"][i]
                if r.other_use:
                    d["other_requested"][i] = r.other_use.demand_m3s.at(self.t) * seconds
                    d["other_served"][i] = self.before[i] * seconds / 1000 if r.other_use.priority == "before_supply" else max(min(d["other_requested"][i], left - d["remaining_requested"][i]), 0.0)
                d["downstream"][i] = left - d["other_served"][i]
            sums = {f"river_{x}_volume": d[x] for x in k}
            sums |= {"well_sustainable_volume": [w.sustainable_ls.at(self.t) * seconds / 1000 for w in self.wells], "well_supply_volume": [max(v, 0.0) for v in drawn_m3[n:]]}
            self.t = t
        allowed = self._allow()
        return {**sums, **allowed}, agree, [x[3] for x in self.now]
