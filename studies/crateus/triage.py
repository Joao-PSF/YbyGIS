"""Simple daily balance of the two reservoirs that supply Crateús, from the files of fetch.py. Not the engine: a first check of limits.

    python studies/crateus/triage.py

Volume lost in a day = evaporation × area of the curve + approved withdrawal. Inflow is zero: a stress test, not a forecast.
The evaporation is what the readings of Aug–Nov 2025 leave after the approved withdrawal; Jul–Dec 2026 is then computed without adjusting anything.
"""
import datetime as dt
import json
from bisect import bisect_right
from pathlib import Path

RAW = Path(__file__).parent / "raw"
LS = 86.4e-6  # L/s -> hm³/day
# Resolutions 01/2025 and 01/2026 of the committee, L/s
USE = {"carnaubal": (163, 105), "batalhao": (5, 50)}


def rows(name: str) -> list[dict]:
    return json.loads((RAW / name).read_text(encoding="utf-8"))["data"]["list"]


class Reservoir:
    def __init__(self, name: str):
        self.curve = sorted((x["cota"], x["volume"] / 1e6, x["area"]) for x in rows(f"{name}-cav.json"))
        self.read = {x["data"]: x["volume"] for x in rows(f"{name}-serie.json") if x["volume"] is not None}

    def area(self, volume: float) -> float:
        vs = [v for _, v, _ in self.curve]
        i = min(max(bisect_right(vs, volume), 1), len(vs) - 1)
        (_, v0, a0), (_, v1, a1) = self.curve[i - 1], self.curve[i]
        return a0 + (a1 - a0) * (volume - v0) / (v1 - v0)

    def run(self, start: str, volume: float, mm: float, ls: float, end: str) -> dict[str, float]:
        day, out = dt.date.fromisoformat(start), {start: volume}
        while day < dt.date.fromisoformat(end) and volume > 0:
            day += dt.timedelta(1)
            volume = max(0.0, volume - mm / 1000 * self.area(volume) - ls * LS)
            out[day.isoformat()] = volume
        return out

    def evaporation(self, start: str, end: str, ls: float) -> float:
        """mm/day that take the first reading to the last one, with the approved withdrawal."""
        lo, hi = 0.0, 30.0
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if self.run(start, self.read[start], mid, ls, end).get(end, 0) > self.read[end] else (lo, mid)
        return mid


def main() -> None:
    last = "2026-12-17"
    for name, (before, now) in USE.items():
        r = Reservoir(name)
        mm = r.evaporation("2025-08-01", "2025-12-01", before)
        print(f"\n{name}: evaporação ajustada em ago–nov/2025 = {mm:.1f} mm/dia")
        sim = r.run("2026-06-29", r.read["2026-06-29"], mm, now, last)
        days = [d for d in sim if d in r.read]
        err = [sim[d] - r.read[d] for d in days]
        print(f"  teste 29/06 a 17/12/2026 ({len(days)} leituras): MAE {sum(map(abs, err)) / len(err):.3f} hm³, viés {sum(err) / len(err):+.3f}, fim calculado {sim[last]:.2f} × lido {r.read[last]:.2f}")
        for ls in dict.fromkeys((now, {"carnaubal": 163, "batalhao": 5}[name], 0)):
            ends = []
            for e in (mm - 2, mm, mm + 2):
                p = r.run(last, r.read[last], e, ls, "2028-12-31")
                cap = r.curve[-1][1]
                hit = [next((d for d, v in p.items() if v <= x), None) for x in (0.5, 0.1)]
                ends.append(f"{e:.1f} mm/dia: 31/01 {p.get('2027-01-31', 0):.2f} hm³, 0,5 hm³ em {hit[0]}, 0,1 hm³ em {hit[1]}")
            print(f"  sem afluência, {ls} L/s — " + " | ".join(ends))
        gains = []
        for y in range(1999, 2027):
            v = sorted((d, x) for d, x in r.read.items() if f"{y - 1}-12-15" <= d <= f"{y}-07-01")
            if len(v) >= 150:
                low = min(v, key=lambda t: t[1])
                gains.append((round(max(x for d, x in v if d >= low[0]) - low[1], 2), y))
        gains.sort()
        print(f"  ganho na estação chuvosa, anos com ao menos 150 leituras ({len(gains)}): {gains}")
    c = Reservoir("carnaubal").read
    f = Reservoir("flor-do-campo").read
    print("\ntransferência de 2013 (Flor do Campo → Carnaubal), volumes lidos:")
    for d in ("2013-07-28", "2013-08-09", "2013-08-31", "2013-09-30", "2013-10-31", "2013-11-30"):
        print(" ", d, "Flor do Campo", f.get(d), "Carnaubal", c.get(d))


if __name__ == "__main__":
    main()
