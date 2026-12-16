"""Coupling of the source (Ribasim) with the network (EPANET), one day at a time and always forward:

  1. what may be taken in the day that starts: the rule in force, and the volume above the minimum operable one;
  2. EPANET runs the day with that limit on the intake valve and takes what the network really asks, up to it;
  3. what EPANET took goes back to the basin as the withdrawal of that day, and Ribasim closes the balance of the day.

So a limit is never a withdrawal, and water the network did not take stays in the source. The allocation rule (1) belongs to
this file, not to Ribasim. Units: m3, m, s; L/s only where the name says it.
"""

from bisect import bisect_right

from .contract import Source
from .ribasim import BAND_M, DAY, DRY_M, Basin, RibasimError

SMALL = 1.0  # m3 in a day: below it a difference between the two engines is only rounding


class Coupling:
    def __init__(self, s: Source, nominal_ls: float, start, duration_s: int, tolerance_pct: float):
        self.s, self.nominal, self.duration, self.tolerance = s, nominal_ls, duration_s, tolerance_pct
        self.base = s.level_volume[0][1] * 1e6
        self.basin = Basin(s, start, duration_s)
        self.t = 0

    def __enter__(self):
        self.basin.__enter__()
        return self

    def __exit__(self, *a):
        self.basin.__exit__(*a)

    def _area(self, volume: float) -> float:
        """m2 = dV/dh of the stretch of the curve where the volume is."""
        c = self.s.level_volume
        i = min(max(bisect_right([v for _, v in c], volume / 1e6), 1), len(c) - 1)
        return (c[i][1] - c[i - 1][1]) * 1e6 / (c[i][0] - c[i - 1][0])

    def _allow(self) -> dict:
        """Limits of the day that starts now, from the state at its start."""
        s, seconds = self.s, min(self.duration - self.t, DAY) or DAY
        v, area = self.basin.state["storage"] + self.base, self._area(self.basin.state["storage"] + self.base)
        gain = s.inflow_m3s.at(self.t) * seconds - s.evaporation_mm_day.at(self.t) / 1000 * area * seconds / DAY

        def free(minimum_hm3: float) -> float:
            # Ribasim fades a withdrawal in the last BAND_M above its minimum (and near the bottom): that water is not promised
            spare = v - max(minimum_hm3 * 1e6, self.base + area * DRY_M) - 2 * BAND_M * area
            return max(spare + gain, 0.0) if spare > 0 else 0.0  # below the minimum the day's inflow only refills

        self.other_free = free(s.other_use.min_volume_hm3) if s.other_use else 0.0
        self.other_asked = s.other_use.demand_m3s.at(self.t) * seconds if s.other_use else 0.0
        first = s.other_use is not None and s.other_use.priority == "before_supply"
        self.reserved = min(self.other_asked, self.other_free) if first else 0.0
        authorized = min([self.nominal, *(x.max_ls for x in s.limits if v < x.below_hm3 * 1e6)])
        available = max(free(s.min_operable_volume_hm3) - self.reserved, 0.0) / seconds * 1000
        self.limit_ls = min(authorized, available)
        return {"source_authorized": authorized, "source_available": available, "source_limit": self.limit_ls}

    def exchange(self, t: int, drawn_m3: float) -> tuple[dict, bool]:
        """Values at `t` (sums cover the day that ends there) and whether the two engines agree. Leaves in `limit_ls` the limit of the next day."""
        sums, agree = {}, True
        if t > self.t:
            seconds, old = t - self.t, self.basin.state
            if drawn_m3 < -SMALL:
                raise RibasimError("A rede devolveu água ao manancial: o acoplamento só aceita retirada.")
            drawn = max(drawn_m3, 0.0)
            # a use after the supply gets what the supply really left, not what it was allowed to take
            other = self.reserved or (min(self.other_asked, max(self.other_free - drawn, 0.0)) if self.s.other_use else 0.0)
            new = self.basin.advance(t, drawn / seconds, other / seconds)
            d = {k: new[k] - old[k] for k in new}
            # the library does not expose the evaporated volume: it is what closes the balance of Ribasim, whose own check
            # (water_balance_abstol and reltol) stops the run when its flows and storages disagree
            evaporated = d["inflow"] - d["supply"] - d["other"] - d["out"] - d["storage"]
            gap = drawn - d["supply"]
            agree = abs(gap) <= max(SMALL, self.tolerance / 100 * drawn)
            sums = {"source_inflow_volume": d["inflow"], "source_evaporation_volume": evaporated, "source_spill_volume": d["out"], "source_supply_volume": d["supply"],
                    "source_other_requested_volume": self.other_asked, "source_other_served_volume": d["other"], "source_gap_volume": gap}
            self.t = t
        now = self.basin.state
        return {"source_volume": (now["storage"] + self.base) / 1e6, "source_level": now["level"], **sums, **self._allow()}, agree
