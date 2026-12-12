"""Retrospective validation (backtest) of a statistical streamflow forecast from a station's historical series.

Model: monthly mean discharge; standardized anomaly of log(Q) by calendar month, z_t = (ln Q_t − μ_m) / σ_m, forecast
h months ahead with an AR(1) on z: ẑ_{t+h} = φ^h · z_t. Baselines: monthly climatology (median of past years) and
persistence (last observed month). Every forecast for month t is made with data up to t − h only: μ, σ and φ are
re-estimated on an expanding window, so nothing from the future leaks into a forecast.

Chronological split of the forecast months: training (first 60%, only to show the fit), validation (next 20%, used to
decide whether the AR(1) beats climatology) and test (last 20%, never used to choose anything). This is a backtest of
hydrological predictability from past data, not a weather or climate forecast for the current date.
"""

import math
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_db
from .water.series import best_by_day

router = APIRouter(prefix="/api/analysis", tags=["Previsibilidade hidrológica"])
Db = Annotated[Session, Depends(get_db)]
MIN_DAYS = 20  # a month counts when it has at least 20 valid daily values
MIN_HISTORY = 36  # months of history before the first forecast


def monthly_means(daily: dict[date, float | None]) -> dict[tuple[int, int], float]:
    acc: dict[tuple[int, int], list[float]] = {}
    for d, v in daily.items():
        if v is not None and v > 0:
            acc.setdefault((d.year, d.month), []).append(v)
    return {k: sum(v) / len(v) for k, v in acc.items() if len(v) >= MIN_DAYS}


def months_between(a: tuple[int, int], b: tuple[int, int]) -> int:
    return (b[0] - a[0]) * 12 + b[1] - a[1]


def add_months(k: tuple[int, int], n: int) -> tuple[int, int]:
    i = k[0] * 12 + k[1] - 1 + n
    return (i // 12, i % 12 + 1)


def backtest(q: dict[tuple[int, int], float], h: int = 1) -> list[dict]:
    keys = sorted(q)
    rows = []
    for t in keys:
        origin = add_months(t, -h)
        past = {k: v for k, v in q.items() if months_between(k, origin) >= 0}
        if len(past) < MIN_HISTORY:
            continue
        logs: dict[int, list[float]] = {}
        for (y, m), v in past.items():
            logs.setdefault(m, []).append(math.log(v))
        if len(logs.get(t[1], [])) < 3 or len(logs.get(origin[1], [])) < 3:
            continue
        mu = {m: sum(v) / len(v) for m, v in logs.items()}
        sd = {m: (sum((x - mu[m]) ** 2 for x in v) / (len(v) - 1)) ** 0.5 or 1e-6 for m, v in logs.items() if len(v) > 1}
        z = {k: (math.log(v) - mu[k[1]]) / sd[k[1]] for k, v in past.items() if k[1] in sd}
        pairs = [(z[k], z[add_months(k, 1)]) for k in z if add_months(k, 1) in z]
        phi = sum(a * b for a, b in pairs) / sum(a * a for a, _ in pairs) if pairs and sum(a * a for a, _ in pairs) else 0.0
        phi = max(-0.99, min(0.99, phi))
        clim = sorted(math.exp(x) for x in logs[t[1]])
        clim_med = clim[len(clim) // 2] if len(clim) % 2 else (clim[len(clim) // 2 - 1] + clim[len(clim) // 2]) / 2
        ar = math.exp(mu[t[1]] + (phi ** h) * z[origin] * sd[t[1]]) if origin in z and t[1] in sd else None
        rows.append({"month": f"{t[0]:04d}-{t[1]:02d}", "observed": q[t], "ar1": ar, "climatology": clim_med,
                     "persistence": q.get(origin), "phi": phi, "historyMonths": len(past)})
    return rows


def metrics(obs: list[float], pred: list[float]) -> dict | None:
    pts = [(o, p) for o, p in zip(obs, pred) if o is not None and p is not None]
    if len(pts) < 6:
        return None
    o = [a for a, _ in pts]
    p = [b for _, b in pts]
    mo = sum(o) / len(o)
    sse = sum((a - b) ** 2 for a, b in pts)
    sst = sum((a - mo) ** 2 for a in o)
    return {"n": len(pts), "nse": 1 - sse / sst if sst else None, "rmse": (sse / len(pts)) ** 0.5,
            "mae": sum(abs(a - b) for a, b in pts) / len(pts), "biasPct": 100 * (sum(p) - sum(o)) / sum(o) if sum(o) else None}


@router.get("/forecast")
def forecast(db: Db, station: int = 33680000, variable: str = Query("vazao", pattern="^(vazao|cota)$"), horizon: int = Query(1, ge=1, le=3)):
    obs = db.execute(text("SELECT obs_date, consistency, value FROM water_series WHERE station_code = :s AND variable = :v"),
                     {"s": station, "v": variable}).all()
    if not obs:
        raise HTTPException(404, "A estação não tem série armazenada: consulte a fonte oficial na ficha da estação.")
    st = db.execute(text("SELECT name, river FROM water_stations WHERE code = :s"), {"s": station}).first()
    out = evaluate(monthly_means(best_by_day(obs)), horizon)
    return {"station": station, "stationName": st[0] if st else None, "river": st[1] if st else None, "variable": variable, "unit": "m³/s", **out,
            "source": "ANA — séries históricas de estações convencionais (HidroWeb, repositório oficial)"}


@router.get("/forecast/pedras-brancas")
def forecast_reservoir(horizon: int = Query(1, ge=1, le=3)):
    """The same backtest on the monthly mean volume of the Açude Pedras Brancas (Quixadá/CE), from the stored ANA SAR series."""
    from . import reservoir as R

    sar = R.sar()
    daily = {date.fromisoformat(r[0]): r[2] for r in sar["series"]}
    out = evaluate(monthly_means(daily), horizon)
    t = out["splits"]["teste"]
    pers, best = (t["persistence"] or {}).get("nse"), (t[out["chosenModel"]] or {}).get("nse")
    if pers is not None and (best is None or pers > best):  # a reservoir has long memory: repeating the last month is the baseline to beat
        out["verdict"]["text"] += (f" A persistência (repetir o volume do último mês) foi melhor no teste (NSE {pers:.2f})".replace(".", ",")
                                   + (": o volume é previsível a curto prazo pela memória do açude, não pela sazonalidade." if pers >= 0.5 else
                                      ", mas também insuficiente: a este horizonte o volume depende de chuvas e afluências que a série sozinha não antecipa."))
    return {"station": int(sar["id"]), "stationName": "Açude Pedras Brancas (Quixadá/CE)", "river": "Rio Sitiá", "variable": "volume", "unit": "hm³", **out,
            "source": sar["source"]}


def evaluate(q: dict[tuple[int, int], float], horizon: int) -> dict:
    rows = backtest(q, horizon)
    if len(rows) < 30:
        raise HTTPException(422, "Série curta demais para validação retrospectiva (mínimo de cerca de 6 anos de meses completos).")
    n = len(rows)
    a, b = int(n * 0.6), int(n * 0.8)
    for i, r in enumerate(rows):
        r["split"] = "treino" if i < a else "validacao" if i < b else "teste"
    out = {}
    for split in ("treino", "validacao", "teste"):
        part = [r for r in rows if r["split"] == split]
        o = [r["observed"] for r in part]
        out[split] = {"from": part[0]["month"], "to": part[-1]["month"], "months": len(part),
                      **{m: metrics(o, [r[m] for r in part]) for m in ("ar1", "climatology", "persistence")}}
    v = out["validacao"]
    chosen = "ar1" if v["ar1"] and v["climatology"] and v["ar1"]["rmse"] < v["climatology"]["rmse"] else "climatology"
    t = out["teste"]
    nse = (t[chosen] or {}).get("nse")
    skill = 1 - (t[chosen]["rmse"] ** 2) / (t["climatology"]["rmse"] ** 2) if chosen == "ar1" and t[chosen] and t["climatology"] else 0.0
    br = lambda v: f"{v:.2f}".replace(".", ",")  # noqa: E731 - pt-BR decimal comma in the sentences
    enough = nse is not None and nse >= 0.5 and (chosen == "climatology" or skill >= 0.1)
    years = {y for y, _ in q}
    gaps = [y for y in range(min(q)[0], max(q)[0] + 1) if y not in years]
    return {
        "horizonMonths": horizon,
        "series": {"from": f"{min(q)[0]:04d}-{min(q)[1]:02d}", "to": f"{max(q)[0]:04d}-{max(q)[1]:02d}", "months": len(q), "yearsWithoutCompleteMonths": gaps},
        "rows": rows, "splits": out, "chosenModel": chosen,
        "verdict": {"enough": enough, "testNse": nse, "skillVsClimatology": skill,
                    "text": ("Sem métricas no período de teste." if nse is None else
                             f"O AR(1) não superou a climatologia na validação: a {horizon} mês(es) a previsão útil é só a sazonalidade média "
                             f"(NSE {br(nse)} no teste); o modelo não acrescenta previsibilidade." if chosen == "climatology" else
                             f"Desempenho suficiente no teste: NSE {br(nse)}, erro quadrático {100 * skill:.0f}% menor que o da climatologia." if enough else
                             f"Desempenho insuficiente no teste: NSE {br(nse)}, ganho sobre a climatologia {100 * skill:.0f}%.")},
        "method": __doc__.strip(),
        "limitations": ["Último dado armazenado: " + f"{max(q)[0]:04d}-{max(q)[1]:02d}" + " — a validação é retrospectiva; não é previsão para o próximo ano.",
                        "Médias mensais; não representa cheias ou estiagens diárias.",
                        "Sem chuva, clima ou uso da água a montante como variáveis explicativas.",
                        f"Meses com menos de {MIN_DAYS} dias válidos ficam fora; lacunas longas afetam o AR(1)."],
    }
