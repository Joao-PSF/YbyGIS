"""Station inventory from the SNIRH service behind the HidroWeb map, kept only inside the imported basins.

The service is queried by the envelope of each stored level-1/2 basin (stations outside Maranhão included), and a
station is kept when its point lies inside one of those basins. Station type and capabilities are copied from the
official fields; nothing is inferred (a rain gauge never gets a discharge capability).
"""

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Connection

from .common import STATIONS_SERVICE, touch_source

log = logging.getLogger("ybygis.water")
FIELDS = ("EST_CD_FLU,EST_CD_PLU,EST_TP,EST_NM,ORG_SG_RESPONSAVEL,ORG_SG_OPERADOR,UFD_SG,MUN_NM,DNS_NM,ARD_VR,RIO_NM,"
          "TP_ESTACAO,ULTIMAATUALIZACAO,OPERANDO,POSSUI_DADOS,TP_ESTACAOESCALA,TP_ESTACAOREGISTRADORNIVEL,TP_ESTACAODESCLIQUIDA1,"
          "TP_ESTACAOPLUVIOMETRO,TP_ESTACAOREGISTRADORCHUVA,TP_ESTACAOTELEMETRICA,TP_ESTACAOQUALAGUA")
# HidroWeb inventory fields: a capability is present when the field describes the data it holds (empty = absent)
CAPS = {"nivel": ("TP_ESTACAOESCALA", "TP_ESTACAOREGISTRADORNIVEL"), "vazao": ("TP_ESTACAODESCLIQUIDA1",),
        "chuva": ("TP_ESTACAOPLUVIOMETRO", "TP_ESTACAOREGISTRADORCHUVA"), "telemetria": ("TP_ESTACAOTELEMETRICA",),
        "qualidade": ("TP_ESTACAOQUALAGUA",)}


def measures(a: dict) -> dict:
    out = {}
    for k, fields in CAPS.items():
        desc = next((a[f] for f in fields if a.get(f)), None)
        if desc:
            out[k] = {"since": None, "until": None, "desc": desc}
    if (a.get("TP_ESTACAO") or "").upper().startswith("TELEM") and "telemetria" not in out:
        out["telemetria"] = {"since": None, "until": None, "desc": a["TP_ESTACAO"]}
    return out


def parse_br_date(v: str | None):
    try:
        return datetime.strptime(v, "%d/%m/%Y").replace(tzinfo=timezone.utc) if v else None
    except ValueError:
        return None


def query(client: httpx.Client, bbox: tuple[float, float, float, float], offset: int) -> dict:
    params = {
        "where": "1=1", "geometry": ",".join(f"{v:.4f}" for v in bbox), "geometryType": "esriGeometryEnvelope", "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects", "outFields": FIELDS, "returnGeometry": "true", "outSR": 4326,
        "orderByFields": "OBJECTID", "resultOffset": offset, "resultRecordCount": 1000, "f": "json",
    }
    for attempt in range(5):
        try:
            r = client.get(STATIONS_SERVICE + "/query", params=params, timeout=120)
            r.raise_for_status()
            data = r.json()
            if "error" in data:
                raise httpx.HTTPError(str(data["error"]))
            return data
        except (httpx.HTTPError, ValueError):
            if attempt == 4:
                raise
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("unreachable")


def import_stations(c: Connection) -> dict[str, Any]:
    boxes = c.execute(text("SELECT code, ST_XMin(geom), ST_YMin(geom), ST_XMax(geom), ST_YMax(geom) FROM water_basins WHERE level = 1 OR (level = 2 AND code NOT LIKE '6%')")).all()
    touch_source(c, "ana-snirh-estacoes")
    seen = 0
    with httpx.Client(headers={"User-Agent": "YbyGIS/0.3"}) as client:
        for code, *bbox in boxes:
            offset = 0
            while True:
                data = query(client, tuple(bbox), offset)
                feats = data.get("features", [])
                for f in feats:
                    a, g = f["attributes"], f.get("geometry") or {}
                    code = a.get("EST_CD_FLU") or a.get("EST_CD_PLU")
                    if g.get("x") is None or not code:
                        continue  # no position or code: not invented
                    c.execute(
                        text("""INSERT INTO water_stations (code, name, kind, operating, measures, river, subbasin, uf, municipality,
                                  drainage_km2, operator, responsible, updated_at, source_id, geom)
                                VALUES (:code, :name, :kind, :op, CAST(:measures AS jsonb), :river, :sub, :uf, :mun, :area, :opr, :resp, :upd,
                                  'ana-snirh-estacoes', ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
                                ON CONFLICT (code) DO UPDATE SET name = excluded.name, kind = excluded.kind, operating = excluded.operating,
                                  measures = excluded.measures, river = excluded.river, subbasin = excluded.subbasin, uf = excluded.uf,
                                  municipality = excluded.municipality, drainage_km2 = excluded.drainage_km2, operator = excluded.operator,
                                  responsible = excluded.responsible, updated_at = excluded.updated_at, geom = excluded.geom"""),
                        {
                            "code": int(code), "name": a["EST_NM"], "op": a.get("OPERANDO") == "Sim",
                            "kind": "fluviometrica" if str(a.get("EST_TP", "")).lower().startswith("fluvi") else "pluviometrica",
                            "measures": json.dumps({**measures(a), **({"dados": True} if a.get("POSSUI_DADOS") == "Sim" else {})}),
                            "river": a.get("RIO_NM") or None, "sub": a.get("DNS_NM"), "uf": a.get("UFD_SG"), "mun": a.get("MUN_NM"),
                            "area": a.get("ARD_VR"), "opr": a.get("ORG_SG_OPERADOR"), "resp": a.get("ORG_SG_RESPONSAVEL"),
                            "upd": parse_br_date(a.get("ULTIMAATUALIZACAO")), "lon": g["x"], "lat": g["y"],
                        },
                    )
                seen += len(feats)
                log.info("stations %s: offset %s, +%s", code, offset, len(feats))
                if len(feats) < 1000 and not data.get("exceededTransferLimit"):
                    break
                offset += len(feats)
    # outside every imported basin (the envelopes are larger than the basins): not part of this study area
    removed = c.execute(text("""DELETE FROM water_stations s WHERE NOT EXISTS (
        SELECT 1 FROM water_basins b WHERE b.level <= 2 AND ST_Intersects(b.geom, s.geom))""")).rowcount
    kept = c.execute(text("SELECT count(*) FROM water_stations")).scalar()
    return {"read": seen, "removedOutsideBasins": removed, "stations": kept}
