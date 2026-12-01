"""Hydrological series: parsing the HidroWeb monthly layout, official connectors and descriptive statistics.

HidroWeb files (portal downloads and the ANA GitHub publication) hold one row per station, month and consistency
level, with 31 day columns (Cota01..31, Vazao01..31 or Chuva01..31) and a status column per day. Format
verified on real ANA files (e.g. 33680000_vazoes.csv): ';' separator, MM/YYYY or DD/MM/YYYY dates, empty cells for
days without a value. Portal downloads may add '//' comment lines and use decimal commas; both are handled.
"""

import calendar
import csv
import io
import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable

import httpx

from .common import GITHUB_SERIES

VARIABLES = {"cota": ("Cota", "cm"), "vazao": ("Vazao", "m³/s"), "chuva": ("Chuva", "mm")}
STATUS = {0: "branco", 1: "normal", 2: "estimado", 3: "duvidoso", 4: "régua seca", 5: "rio cortado", 6: "rio seco", 7: "régua coberta"}


@dataclass(frozen=True)
class Obs:
    station: int
    variable: str
    day: date
    consistency: int  # 1 bruto, 2 consistido
    value: float | None  # None: the day is in the file without a value (a gap, not zero)
    status: int | None


class SeriesFormatError(ValueError):
    pass


def decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise SeriesFormatError("Codificação de texto não reconhecida.")


def number(cell: str | None) -> float | None:
    cell = (cell or "").strip()
    if not cell:
        return None
    try:
        v = float(cell.replace(",", "."))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def month_of(cell: str) -> tuple[int, int]:
    m = re.fullmatch(r"(?:(\d{1,2})/)?(\d{1,2})/(\d{4})(?:\s.*)?", cell.strip())
    if not m:
        raise SeriesFormatError(f"Data fora do formato do HidroWeb: {cell!r}")
    return int(m[3]), int(m[2])


def parse_hidroweb(raw: bytes) -> tuple[str, list[Obs]]:
    """Return (variable, observations). Raises SeriesFormatError on files that are not HidroWeb series."""
    text_ = decode(raw)
    lines = [l for l in text_.splitlines() if l.strip() and not l.lstrip().startswith("//")]
    start = next((i for i, l in enumerate(lines) if l.split(";")[0].strip().lower() == "estacaocodigo"), None)
    if start is None:
        raise SeriesFormatError("Cabeçalho 'EstacaoCodigo' não encontrado: não parece uma série do HidroWeb.")
    reader = csv.DictReader(io.StringIO("\n".join(lines[start:])), delimiter=";")
    cols = reader.fieldnames or []
    variable = next((v for v, (prefix, _) in VARIABLES.items() if f"{prefix}01" in cols), None)
    if not variable:
        raise SeriesFormatError("Colunas diárias (Cota01, Vazao01 ou Chuva01) não encontradas.")
    prefix = VARIABLES[variable][0]
    out: dict[tuple[int, date, int], Obs] = {}
    for row in reader:
        if not (row.get("EstacaoCodigo") or "").strip():
            continue
        media = (row.get("MediaDiaria") or "1").strip()
        if variable != "chuva" and media not in ("1", ""):
            continue  # only daily means; other aggregations are not mixed in
        station = int(float(row["EstacaoCodigo"]))
        consistency = int(float(row.get("NivelConsistencia") or 1))
        year, month = month_of(row["Data"])
        for d in range(1, calendar.monthrange(year, month)[1] + 1):
            value = number(row.get(f"{prefix}{d:02d}"))
            st = number(row.get(f"{prefix}{d:02d}Status"))
            day = date(year, month, d)
            # the last occurrence wins, so a later file or row updates an earlier one
            out[(station, day, consistency)] = Obs(station, variable, day, consistency, value, int(st) if st is not None else None)
    if not out:
        raise SeriesFormatError("O arquivo não tem registros diários.")
    return variable, sorted(out.values(), key=lambda o: (o.day, o.consistency))


# ---------------------------------------------------------------- official connectors

# rain is published there only as Access (.mdb) files: it comes from HidroWeb file imports or the HidroWebService
GITHUB_PATHS = {
    "cota": "fluviometricas/csv/{c}/{c}_cotas.csv",
    "vazao": "fluviometricas/csv/{c}/{c}_vazoes.csv",
}


def github_url(station: int, variable: str) -> str | None:
    return f"{GITHUB_SERIES}/{GITHUB_PATHS[variable].format(c=station)}" if variable in GITHUB_PATHS else None


def fetch_github(client: httpx.Client, station: int, variable: str) -> bytes | None:
    """The ANA publication of conventional-station series; None when the station has no file for the variable."""
    if variable not in GITHUB_PATHS:
        return None
    r = client.get(github_url(station, variable), timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.content


class HidroWebService:
    """Official HidroWebService. Credentials are issued by ANA and live only in backend/.env."""

    BASE = "https://www.ana.gov.br/hidrowebservice/EstacoesTelemetricas"
    ENDPOINTS = {"cota": "HidroSerieCotas/v1", "vazao": "HidroSerieVazao/v1", "chuva": "HidroSerieChuva/v1"}

    def __init__(self, identificador: str, senha: str, client: httpx.Client):
        self.identificador, self.senha, self.client, self.token = identificador, senha, client, None

    def authenticate(self) -> str:
        r = self.client.get(f"{self.BASE}/OAUth/v1", headers={"Identificador": self.identificador, "Senha": self.senha}, timeout=30)
        r.raise_for_status()
        body = r.json()
        token = (body.get("items") or {}).get("tokenautenticacao") if isinstance(body, dict) else None
        if not token:
            raise RuntimeError("A ANA não devolveu um token de autenticação.")
        self.token = token
        return token

    def series(self, station: int, variable: str, start: date, end: date) -> list[dict]:
        if not self.token:
            self.authenticate()
        params = {
            "Código da Estação": station,
            "Tipo Filtro Data": "DATA_LEITURA",
            "Data Inicial (yyyy-MM-dd)": start.isoformat(),
            "Data Final (yyyy-MM-dd)": end.isoformat(),
        }
        r = self.client.get(f"{self.BASE}/{self.ENDPOINTS[variable]}", params=params,
                            headers={"Authorization": f"Bearer {self.token}"}, timeout=120)
        r.raise_for_status()
        return (r.json() or {}).get("items") or []


def rows_to_csv(items: list[dict]) -> bytes:
    """HidroWebService returns the same monthly fields as the files; reuse one parser for both."""
    if not items:
        return b""
    cols = list(items[0].keys())
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, delimiter=";")
    w.writeheader()
    for it in items:
        w.writerow({k: ("" if it.get(k) is None else it.get(k)) for k in cols})
    return buf.getvalue().encode()


# ---------------------------------------------------------------- descriptive statistics


@dataclass
class Stats:
    start: date
    end: date
    days: int
    valid: int
    missing_pct: float
    mean: float | None
    minimum: float | None
    maximum: float | None
    range_: float | None
    trend_per_year: float | None


def best_by_day(obs: Iterable[tuple[date, int, float | None]]) -> dict[date, float | None]:
    """One value per day: the consistent (2) value when it exists, else the raw (1) one."""
    out: dict[date, tuple[int, float | None]] = {}
    for d, cons, v in obs:
        cur = out.get(d)
        if cur is None or (cons > cur[0] and v is not None) or (cur[1] is None and v is not None):
            out[d] = (cons, v)
    return {d: v for d, (_, v) in out.items()}


def describe(values: dict[date, float | None], start: date, end: date) -> Stats:
    days = (end - start).days + 1
    pts = [(d, v) for d, v in values.items() if start <= d <= end and v is not None]
    vals = [v for _, v in pts]
    trend = None
    # a straight line over less than 3 years mostly measures the wet/dry season, not a change
    if len(pts) >= 30 and days >= 3 * 365:
        xs = [(d - start).days / 365.25 for d, _ in pts]
        mx, my = sum(xs) / len(xs), sum(vals) / len(vals)
        sxx = sum((x - mx) ** 2 for x in xs)
        if sxx > 0:
            trend = sum((x - mx) * (y - my) for x, y in zip(xs, vals)) / sxx
    return Stats(
        start, end, days, len(vals), round(100 * (1 - len(vals) / days), 1) if days else 100.0,
        sum(vals) / len(vals) if vals else None, min(vals) if vals else None, max(vals) if vals else None,
        (max(vals) - min(vals)) if vals else None, trend,
    )


def same_window_previous_years(values: dict[date, float | None], start: date, end: date, min_coverage=0.8) -> list[dict]:
    """Mean of the same calendar window in earlier years, only for years with enough valid days."""
    out = []
    for back in range(1, 41):
        try:
            s, e = start.replace(year=start.year - back), end.replace(year=end.year - back)
        except ValueError:  # 29 February
            s, e = start.replace(year=start.year - back, day=28), end.replace(year=end.year - back, day=28)
        vals = [v for d, v in values.items() if s <= d <= e and v is not None]
        span = (e - s).days + 1
        if span and len(vals) / span >= min_coverage:
            out.append({"year": s.year, "start": s.isoformat(), "end": e.isoformat(), "mean": sum(vals) / len(vals), "valid": len(vals)})
    return out


def staleness(last: date | None, today: date, limit_days: int) -> dict:
    if last is None:
        return {"state": "sem-dados", "days": None, "limitDays": limit_days}
    age = (today - last).days
    return {"state": "defasada" if age > limit_days else "recente", "days": age, "limitDays": limit_days}


def window(period: str, last: date, custom: tuple[date, date] | None = None) -> tuple[date, date]:
    """Periods count back from the last record, so an old series still shows its own last 30 days."""
    if period == "custom" and custom:
        return custom
    span = {"30d": 30, "90d": 90, "12m": 365, "5a": 5 * 365}.get(period, 365)
    return last - timedelta(days=span - 1), last
