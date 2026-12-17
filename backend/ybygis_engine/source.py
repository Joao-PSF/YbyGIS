"""Coupling of the sources (Ribasim) with the network (EPANET), one day at a time and always forward:

  1. what may be taken from each source in the day that starts: the rules in force, and the volume above each minimum;
  2. EPANET runs the day with those limits on the intake valves and takes what the network really asks, up to them;
  3. what EPANET took goes back to the sources as the withdrawal of that day, and Ribasim closes the balance of the day.

So a limit is never a withdrawal, and water the network did not take stays in the source. The allocation rule (1) belongs to
this file, not to Ribasim. In each source the order is: release to the river; uses and transfers declared before the supply;
the supply; those declared after it. Among equals, the other use comes first and the transfers follow in the order of the input.
Water that arrives by transfer can be used from the next day on. Units: m3, m, s; L/s only where the name says it.
"""

from bisect import bisect_right
from datetime import timedelta

from .contract import Source, Transfer, operates
from .ribasim import BAND_M, DAY, DRAWS, DRY_M, OTHER, RELEASE, SUPPLY, Basins, RibasimError

SMALL = 1.0  # m3 in a day: below it a difference between the two engines is only rounding


class Coupling:
    def __init__(self, sources: list[Source], transfers: list[Transfer], nominal_ls: list[float | None], start, duration_s: int, tolerance_pct: float):
        self.sources, self.transfers, self.nominal, self.start, self.duration, self.tolerance = sources, transfers, nominal_ls, start, duration_s, tolerance_pct
        index = {s.key: i for i, s in enumerate(sources)}
        self.ends = [(index[x.from_source], index[x.to_source]) for x in transfers]
        self.base = [s.level_volume[0][1] * 1e6 for s in sources]
        self.basins = Basins(sources, transfers, start, duration_s)
        n = len(DRAWS)
        # every draw, as in the basins: (source, minimum volume in hm3); then the draws in their order of priority
        self.draws = [(i, max(m, s.dead_volume_hm3)) for i, s in enumerate(sources) for m in (s.min_operable_volume_hm3, s.other_use.min_volume_hm3 if s.other_use else 0, 0)]
        self.draws += [(a, max(x.from_min_volume_hm3, sources[a].dead_volume_hm3)) for x, (a, _) in zip(transfers, self.ends)]
        uses = [(n * i + OTHER, s.other_use.priority) for i, s in enumerate(sources) if s.other_use] + [(n * len(sources) + j, x.priority) for j, x in enumerate(transfers)]
        self.before = [n * i + RELEASE for i in range(len(sources))] + [k for k, p in uses if p == "before_supply"]
        self.after = [k for k, p in uses if p == "after_supply"]
        self.sent: list[list[float]] = [[] for _ in transfers]  # m3/s that left on each day, net of the loss
        self.transit = [0.0] * len(transfers)  # shortcut: no water on its way at the start, add it to the input when a run has to continue another with travel time
        self.t = 0

    def __enter__(self):
        self.basins.__enter__()
        return self

    def __exit__(self, *a):
        self.basins.__exit__(*a)

    def _area(self, i: int, volume: float) -> float:
        """m2 = dV/dh of the stretch of the curve where the volume is."""
        c = self.sources[i].level_volume
        k = min(max(bisect_right([v for _, v in c], volume / 1e6), 1), len(c) - 1)
        return (c[k][1] - c[k - 1][1]) * 1e6 / (c[k][0] - c[k - 1][0])

    def _free(self, k: int) -> float:
        """Volume that draw `k` may still take in the day."""
        i, minimum = self.draws[k]
        # Ribasim fades a withdrawal in the last BAND_M above its minimum (and near the bottom): that water is not promised
        spare = self.volume[i] - max(minimum * 1e6, self.base[i] + self.area[i] * DRY_M) - 2 * BAND_M * self.area[i]
        return max(spare + self.gain[i] - self.used[i], 0.0) if spare > 0 else 0.0  # below the minimum the day's inflow only refills

    def _take(self, draws: list[int]) -> None:
        for k in draws:
            self.got[k] = min(self.asked[k], self._free(k))
            self.used[self.draws[k][0]] += self.got[k]

    def _allow(self) -> dict:
        """Limits of the day that starts now, from the state at its start."""
        t, n, seconds = self.t, len(self.sources), min(self.duration - self.t, DAY) or DAY
        day = (self.start + timedelta(seconds=t)).date()
        self.volume = [v + b for v, b in zip(self.basins.state["storage"], self.base)]
        self.area = [self._area(i, v) for i, v in enumerate(self.volume)]
        self.used, self.got, self.asked = [0.0] * n, [0.0] * len(self.draws), [0.0] * len(self.draws)
        # rain on the lake: over the area of the start of the day (Ribasim would apply it to the largest area of the curve)
        self.rain = [s.rain_mm_day.at(t) / 1000 * a / DAY if s.rain_mm_day else 0.0 for s, a in zip(self.sources, self.area)]  # m3/s
        self.arriving = [x[t // DAY - d.travel_days] if d.travel_days and t // DAY >= d.travel_days else 0.0 for x, d in zip(self.sent, self.transfers)]
        self.credit = [r + sum(q for q, (_, b) in zip(self.arriving, self.ends) if b == i) for i, r in enumerate(self.rain)]
        self.gain = [(s.inflow_m3s.at(t) + c - s.evaporation_mm_day.at(t) / 1000 * a / DAY - (s.extra_loss.m3s.at(t) if s.extra_loss else 0)) * seconds
                     for s, c, a in zip(self.sources, self.credit, self.area)]
        for i, s in enumerate(self.sources):
            self.asked[len(DRAWS) * i + OTHER] = s.other_use.demand_m3s.at(t) * seconds if s.other_use else 0.0
            self.asked[len(DRAWS) * i + RELEASE] = s.release_m3s.at(t) * seconds if s.release_m3s else 0.0
        limit = []
        for j, (x, (_, b)) in enumerate(zip(self.transfers, self.ends)):
            limit.append(0.0 if x.to_below_hm3 is not None and self.volume[b] >= x.to_below_hm3 * 1e6 else x.capacity(day))
            self.asked[len(DRAWS) * n + j] = limit[j] / 1000 * seconds
        self._take(self.before)
        authorized, available, self.limit_ls = [], [], []
        for i, s in enumerate(self.sources):
            if self.nominal[i] is None:  # outside the network: no intake
                authorized.append(None), available.append(None), self.limit_ls.append(None)
                continue
            rules = [self.nominal[i], *(x.max_ls for x in s.limits if self.volume[i] < x.below_hm3 * 1e6), *([s.license_ls] if s.license_ls is not None else [])]
            authorized.append(min(rules) if operates(s.intake_periods, day) else 0.0)
            available.append(self._free(len(DRAWS) * i + SUPPLY) / seconds * 1000)
            self.limit_ls.append(min(authorized[i], available[i]))
        return {"source_authorized": authorized, "source_available": available, "source_limit": self.limit_ls, "transfer_limit": limit}

    def exchange(self, t: int, drawn_m3: list[float]) -> tuple[dict, list[bool]]:
        """Values at `t`, by source or by transfer (sums cover the day that ends there), and whether the two engines agree in each source.
        Leaves in `limit_ls` the limits of the next day."""
        n, sums, agree = len(self.sources), {}, [True] * len(self.sources)
        if t > self.t:
            seconds, old = t - self.t, self.basins.state
            if min(drawn_m3) < -SMALL:
                raise RibasimError("A rede devolveu água ao manancial: o acoplamento só aceita retirada.")
            for i, v in enumerate(drawn_m3):
                self.got[len(DRAWS) * i + SUPPLY] = max(v, 0.0)
                self.used[i] += max(v, 0.0)
            self._take(self.after)  # these get what the supply really left, not what it was allowed to take
            new = self.basins.advance(t, self.credit, [v / seconds for v in self.got])
            d = {k: [b - a for a, b in zip(old[k], new[k])] for k in new}
            by = lambda k: d["drawn"][k:len(DRAWS) * n:len(DRAWS)]  # noqa: E731
            sent = d["drawn"][len(DRAWS) * n:]
            lost = [v * x.loss_pct / 100 for v, x in zip(sent, self.transfers)]
            received = [q * seconds if x.travel_days else v - w for q, v, w, x in zip(self.arriving, sent, lost, self.transfers)]
            self.transit = [a + v - w - r for a, v, w, r in zip(self.transit, sent, lost, received)]
            for q, v, w in zip(self.sent, sent, lost):
                q.append((v - w) / seconds)
            total = lambda xs, end, i: sum(v for v, e in zip(xs, self.ends) if e[end] == i)  # noqa: E731
            out, into = [total(sent, 0, i) for i in range(n)], [total(received, 1, i) for i in range(n)]
            direct = [total([0.0 if x.travel_days else r for r, x in zip(received, self.transfers)], 1, i) for i in range(n)]  # inside Ribasim, from basin to basin
            # the library does not expose the evaporated volume: it is what closes the balance of Ribasim, whose own check
            # (water_balance_abstol and reltol) stops the run when its flows and storages disagree
            evaporated = [d["inflow"][i] + d["credit"][i] + direct[i] - d["seepage"][i] - sum(d["drawn"][len(DRAWS) * i:len(DRAWS) * (i + 1)]) - out[i] - d["spill"][i] - d["storage"][i] for i in range(n)]
            gap = [max(v, 0.0) - s for v, s in zip(drawn_m3, by(SUPPLY))]
            agree = [abs(g) <= max(SMALL, self.tolerance / 100 * v) for g, v in zip(gap, drawn_m3)]
            sums = {"source_inflow_volume": d["inflow"], "source_rain_volume": [r * seconds for r in self.rain], "source_evaporation_volume": evaporated, "source_extra_loss_volume": d["seepage"],
                    "source_spill_volume": d["spill"], "source_supply_volume": by(SUPPLY), "source_gap_volume": gap,
                    "source_other_requested_volume": self.asked[OTHER:len(DRAWS) * n:len(DRAWS)], "source_other_served_volume": by(OTHER),
                    "source_release_requested_volume": self.asked[RELEASE:len(DRAWS) * n:len(DRAWS)], "source_release_volume": by(RELEASE),
                    "source_transfer_in_volume": into, "source_transfer_out_volume": out,
                    "transfer_sent_volume": sent, "transfer_loss_volume": lost, "transfer_received_volume": received}
            self.t = t
        now = self.basins.state
        return {"source_volume": [(v + b) / 1e6 for v, b in zip(now["storage"], self.base)], "source_level": now["level"], "transfer_transit_volume": self.transit, **sums, **self._allow()}, agree
