"""Shared conventions of the demonstrative EPANET networks: demand patterns, real losses as a demand category and the
pressure-dependent demand (PDD) limits.

Real losses are a constant demand category ("perdas_reais") that follows the PDD like consumption, so below 10 mca
leakage falls with pressure and at 0 mca it stops. EPANET emitters are not used: in EPANET 2.2 an emitter at negative
pressure injects water into the network (backflow), which would invent supply when a reservoir runs dry.
"""

import math

# hourly demand factors (mean 1.0): demonstrative residential profile, morning and evening peaks
PATTERNS = {
    "residencial": [0.55, 0.5, 0.48, 0.48, 0.55, 0.75, 1.05, 1.35, 1.4, 1.3, 1.2, 1.15, 1.2, 1.15, 1.05, 1.0, 1.05, 1.2, 1.4, 1.45, 1.3, 1.05, 0.8, 0.65],
    "plano": [1.0] * 24,
    "pico_acentuado": [0.45, 0.4, 0.38, 0.38, 0.45, 0.7, 1.1, 1.5, 1.6, 1.4, 1.2, 1.1, 1.15, 1.1, 1.0, 0.95, 1.0, 1.25, 1.6, 1.7, 1.45, 1.05, 0.75, 0.55],
}
LEAK_PATTERN, LEAK_CATEGORY = "perdas", "perdas_reais"  # real losses: a demand category, constant in time
PMIN, PREQ, PEXP = 0.0, 10.0, 0.5  # PDD: no delivery at 0 mca, full demand from 10 mca (NBR 12218 minimum dynamic pressure)


def dist_m(a, b):
    """Great-circle distance between two lon/lat points (m)."""
    (x1, y1), (x2, y2) = a, b
    p1, p2 = math.radians(y1), math.radians(y2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(x2 - x1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(h))
