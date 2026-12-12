"""Internal physical-consistency tests of the El Niño 2027 engine (not public scenarios).

    .venv\\Scripts\\python -m app.elnino_checks            # writes data/elnino2027/checks.json and prints the table

Each case runs the same EPANET model and daily balance used by the scenarios. Expected behaviour: less water available
gives less water delivered, and with no source and no stored water the delivery is zero.
"""

import json
import os
import sys
from datetime import date

from . import elnino as E
from . import reservoir as R

DAYS = [date(2027, 10, k) for k in range(1, 8)]  # a dry-season week (peak months)
TANKS = {"T-ETA-QX": 2.5, "R-QXD": 3.0}
FULL, EMPTY = {"T-ETA-QX": 3.9, "R-QXD": 5.5}, {"T-ETA-QX": 0.31, "R-QXD": 0.31}


def week(raw_ls, heads=None, tanks=TANKS, cons=1.0, off=()):
    raw_ls = raw_ls if isinstance(raw_ls, list) else [raw_ls] * len(DAYS)
    heads = heads or [R.cota_of(40.0)] * len(DAYS)
    r = E.run_month(DAYS, [q * (1 - E.ETA_LOSS) for q in raw_ls], heads, [(cons, 1.0)] * len(DAYS), tanks, off)
    req = sum(float(s["req"].sum()) for s in r["sectors"].values())
    dlv = sum(float(s["dlv"].sum()) for s in r["sectors"].values())
    ih = sum(float(s["intH"].sum()) for s in r["sectors"].values()) / len(r["sectors"])
    return {"servedPct": round(100 * dlv / req, 2), "deficitM3": round(req - dlv), "noWaterHPerSector": round(ih, 1),
            "capturedLs": round(sum(r["rawM3"]) / (1 - E.ETA_LOSS) / (86.4 * len(DAYS)), 1), "massGapPct": r["massGapPct"],
            "numericalFailure": r["warnings"], "disconnectedReports": r["disconnectedReports"], "dailyCapturedLs": [round(x / (1 - E.ETA_LOSS) / 86.4, 1) for x in r["rawM3"]]}


def run() -> list[dict]:
    o = E.outflow_fit()
    out = []

    def add(n, name, expect, res):
        out.append({"n": n, "case": name, "expected": expect, **res})
        print(n, name, {k: res[k] for k in res if k != "dailyCapturedLs"}, flush=True)

    for n, q in ((1, 140), (2, 100), (3, 60), (4, 20), (5, 0)):
        add(n, f"Captação de {q} L/s (água bruta), 7 dias", "atendimento cai com a captação; 0 L/s → só a água dos reservatórios urbanos", week(q))
    add(6, "Reservatórios urbanos cheios e captação desligada", "abastece enquanto houver água reservada (~1 600 m³), depois zero", week(0, tanks=FULL))
    add(7, "Reservatórios urbanos vazios e captação desligada", "atendimento zero", week(0, tanks=EMPTY))
    zero = E.simulate("B", climate_override=[0.0] * 12)
    add(8, "Afluência zero durante 365 dias (cenário sem mitigação)", "açude cai mais que no cenário B; atendimento depende do volume operável",
        {"servedPct": zero["indicators"]["supply"]["servedPct"], "finalHm3": zero["indicators"]["water"]["finalHm3"], "minHm3": zero["indicators"]["water"]["minHm3"],
         "firstSeca": zero["indicators"]["water"]["firstSeca"], "firstSecaSevera": zero["indicators"]["water"]["firstSecaSevera"],
         "interruptionHours": zero["indicators"]["supply"]["interruptionHours"], "invalidMonths": zero["indicators"]["supply"]["invalidMonths"]})
    add(9, "Demanda 60% acima da referência (acima da capacidade de produção)", "déficit; nunca mais água que a captação", week(140, cons=1.6))
    add(10, "ETA fora de operação (FCV-ETA fechada)", "abastece só com o que está nos reservatórios, depois zero", week(140, off=("FCV-ETA",)))
    vols = [40, 25, 15, 11, 8, 5, 3]
    heads = [R.cota_of(v) for v in vols]
    allowed = [round(min(140 * E.operable(v), E.Q_CAP_LS), 2) for v in vols]
    r11 = week(140, heads=heads)
    r11["cotas"] = [round(h, 2) for h in heads]
    r11["note"] = "cota variável transferida ao EPANET (RES-PB), captação autorizada fixa em 140 L/s: mede só o efeito hidráulico da cota"
    add(11, "Redução progressiva da cota do açude (40 → 3 hm³ em 7 dias)", "a curva da bomba decide se a vazão cai com a cota", r11)
    r12 = week(allowed, heads=heads)
    r12["allowedLs"] = allowed
    r12["note"] = f"mesma descida de cota com a hipótese de volume operável {E.OPERABLE}"
    add(12, "Volume abaixo do limite operacional de captação (mesma descida, com volume operável)", "captação e atendimento caem abaixo de 11 hm³; zero em 3 hm³", r12)
    json.dump({"generatedFor": "testes internos de consistência", "operable": E.OPERABLE, "etaLoss": E.ETA_LOSS, "apparentShare": E.APPARENT_SHARE,
               "fallbackNote": "semana de outubro/2027, tanques urbanos a meio nível salvo indicação", "cases": out},
              open(os.path.join(E.OUT, "checks.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return out




def sensitivity() -> list[dict]:
    """Scenario without mitigation under alternative hypotheses (none of them is a public scenario)."""
    inf = E.derived_inflows()
    cases = [
        ("Base (análogo 2016, hipóteses de referência)", {}, None, None),
        ("Clima: quadra chuvosa mais seca do registro (análogo 2021, 8,66 hm³)", {"climate_override": [round(x or 0.0, 3) for x in inf[2021]] + [0.0] * 6}, None, None),
        ("Afluência zero + captação/tratamento degradados desde 30 hm³ (condição de 2017)", {"climate_override": [0.0] * 12, "op": {"vFullHm3": 30.0, "vZeroHm3": 3.0}}, None, None),
        ("Água de processo da ETA em 5%", {}, ("ETA_LOSS", 0.05), None),
    ]
    out = []
    for name, kw, patch, _ in cases:
        old = getattr(E, patch[0]) if patch else None
        if patch:
            setattr(E, patch[0], patch[1])
        try:
            r = E.simulate("B", **kw)
        finally:
            if patch:
                setattr(E, patch[0], old)
        i = r["indicators"]
        row = {"case": name, "finalHm3": i["water"]["finalHm3"], "minHm3": i["water"]["minHm3"], "inflowHm3": i["water"]["inflowHm3"],
               "firstSeca": i["water"]["firstSeca"], "firstSecaSevera": i["water"]["firstSecaSevera"], "servedPct": i["supply"]["servedPct"],
               "deficitM3": i["supply"]["deficitM3"], "interruptionHours": i["supply"]["interruptionHours"], "longestNoWaterH": i["supply"]["longestNoWaterH"],
               "worstMonth": i["supply"]["worstMonth"], "invalidMonths": i["supply"]["invalidMonths"]}
        out.append(row)
        print(row, flush=True)
    json.dump(out, open(os.path.join(E.OUT, "sensitivity.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sensitivity() if "sens" in sys.argv else run()
