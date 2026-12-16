"""File imports centralised in Dados: one data contract per base type. The same contract generates the downloadable
template (columns, types, required fields, units, example) and validates the rows before anything is written, so the
template and what the backend accepts can never differ.

Flow: the browser reads CSV/XLSX/GeoJSON into rows -> POST /validate (errors per row and column, duplicates,
coordinates) -> the user confirms -> POST /commit (validated again; invalid rows are written only when the user asked
to skip them, and the response lists every rejected row).
"""

import json
import re
import uuid
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import engine, get_db
from .system import SITUACOES

router = APIRouter(prefix="/api/imports", tags=["Importação de dados"])
Db = Annotated[Session, Depends(get_db)]


def C(name, typ, required=False, unit=None, example=None, desc=None, options=None, maps=None):
    return {"name": name, "type": typ, "required": required, "unit": unit, "example": example, "description": desc,
            **({"options": options} if options else {}), "maps": maps or name}


ID = lambda desc="Identificador único do ativo": C("id_ativo", "texto", True, example="POC-001", desc=desc, maps="id")  # noqa: E731
NOME = C("nome", "texto", True, example="Poço Cohama 1", maps="name")
LAT = C("latitude", "decimal", True, "graus (WGS 84)", -2.5005, "Latitude em graus decimais, negativa ao sul")
LON = C("longitude", "decimal", True, "graus (WGS 84)", -44.2449, "Longitude em graus decimais, negativa a oeste")
ANO = C("ano_instalacao", "inteiro", False, None, 2004, maps="ano_instalacao")
STATUS = C("status", "texto", False, None, "em operação", "Situação operacional", SITUACOES, maps="situacao")
SISTEMA = C("sistema", "texto", False, None, "meu-sistema", "Sistema de abastecimento ao qual pertence", maps="system")

CONTRACTS: dict[str, dict] = {
    "pocos": {"label": "Poços", "group": "Recursos Hídricos", "kind": "poco", "target": "assets", "geometry": "point",
              "description": "Poços tubulares operados pela concessionária, cada um com seus próprios atributos (capacidade, profundidade, níveis).",
              "columns": [ID(), {**NOME, "example": "Poço Cohama 1"}, LAT, LON, C("profundidade_m", "decimal", False, "m", 150),
                          ANO, C("vazao_nominal_ls", "decimal", False, "L/s", 40, "Capacidade em regime normal", maps="capacidade_nominal_ls"),
                          C("vazao_maxima_ls", "decimal", False, "L/s", 55, "Capacidade em regime intensivo", maps="capacidade_maxima_ls"),
                          C("nivel_estatico_m", "decimal", False, "m", 32), C("nivel_dinamico_m", "decimal", False, "m", 61), STATUS,
                          C("aquifero", "texto", False, None, "Itapecuru"), SISTEMA]},
    "captacoes": {"label": "Captações", "group": "Recursos Hídricos", "kind": "captacao", "target": "assets", "geometry": "point", "intake": True,
                  "description": "Captações superficiais: entram como ativo operacional e como captação de água (avaliação hidrológica e balanço da ANA).",
                  "columns": [ID(), {**NOME, "example": "Captação Rio Itapecuru"}, LAT, LON, C("manancial", "texto", True, None, "Rio Itapecuru"), ANO,
                              C("capacidade_nominal_ls", "decimal", False, "L/s", 420), C("vazao_outorgada_ls", "decimal", False, "L/s", 450),
                              C("vazao_captada_ls", "decimal", False, "L/s", 360, "Vazão captada informada (medida ou declarada)", maps="producao_atual_ls"),
                              C("municipio", "texto", False, None, "Rosário"), STATUS, SISTEMA]},
    "etas": {"label": "ETAs", "group": "Bases Operacionais", "kind": "eta", "target": "assets", "geometry": "point",
             "description": "Estações de tratamento de água.",
             "columns": [ID(), {**NOME, "example": "ETA Sacavém"}, LAT, LON, C("tipo_tratamento", "texto", False, None, "convencional"), ANO,
                         C("capacidade_nominal_ls", "decimal", False, "L/s", 400), C("producao_atual_ls", "decimal", False, "L/s", 360), STATUS, SISTEMA]},
    "reservatorios": {"label": "Reservatórios", "group": "Bases Operacionais", "kind": "reservatorio", "target": "assets", "geometry": "point",
                      "description": "Reservatórios de distribuição.",
                      "columns": [ID(), {**NOME, "example": "Reservatório Cohama"}, LAT, LON, C("volume_m3", "decimal", False, "m³", 10000), ANO,
                                  C("capacidade_transferencia_ls", "decimal", False, "L/s", 400), STATUS, SISTEMA]},
    "setores": {"label": "Setores de abastecimento", "group": "Bases Operacionais", "kind": "setor", "target": "assets", "geometry": "polygon",
                "description": "Setores atendidos. A área vem em WKT (POLYGON) no CSV/XLSX, ou como polígono num GeoJSON.",
                "columns": [ID("Identificador único do setor"), {**NOME, "example": "Setor Cohama"},
                            C("geometria_wkt", "WKT", True, "graus (WGS 84)", "POLYGON((-44.269 -2.51, -44.235 -2.51, -44.235 -2.493, -44.269 -2.493, -44.269 -2.51))",
                              "Polígono do setor (dispensado em GeoJSON)"),
                            C("consumo_ls", "decimal", False, "L/s", 150, "Consumo médio (faturado + aparente)"), C("perdas_reais_pct", "decimal", False, "%", 25),
                            C("perdas_aparentes_pct", "decimal", False, "%", 15), C("populacao_estimada", "inteiro", False, None, 21000), C("ligacoes", "inteiro", False, None, 1800),
                            STATUS, SISTEMA]},
    "redes": {"label": "Redes e tubulações", "group": "Bases Operacionais", "kind": "rede", "target": "assets", "geometry": "line",
              "description": "Trechos de rede e adutoras. A linha vem em WKT (LINESTRING) no CSV/XLSX, ou como linha num GeoJSON.",
              "columns": [ID("Identificador único do trecho"), {**NOME, "example": "Rede R-12"},
                          C("tipo", "texto", False, None, "rede", "rede ou adutora", ["rede", "adutora"], maps="kind"),
                          C("geometria_wkt", "WKT", True, "graus (WGS 84)", "LINESTRING(-44.26 -2.50, -44.25 -2.50)", "Linha do trecho (dispensada em GeoJSON)"),
                          C("material", "texto", False, None, "pvc"), C("diametro_mm", "decimal", False, "mm", 150), ANO, C("pressao_mca", "decimal", False, "mca", 30), STATUS, SISTEMA]},
    "relacoes": {"label": "Relações entre ativos e setores", "group": "Bases Operacionais", "target": "links", "geometry": None,
                 "description": "Grafo operacional: de onde a água sai e para onde vai. Os ativos de origem e destino precisam existir.",
                 "columns": [C("id_relacao", "texto", True, None, "REL-001", maps="id"), C("origem_id", "texto", True, None, "POC-001", "id_ativo de origem", maps="source_id"),
                             C("destino_id", "texto", True, None, "SET-COHAMA", "id_ativo de destino (outro ativo ou setor)", maps="target_id"),
                             C("tipo_conexao", "texto", True, None, "distribuicao", None, ["aducao_bruta", "aducao_tratada", "distribuicao", "transferencia"], maps="kind"),
                             C("capacidade_transferencia_ls", "decimal", False, "L/s", 60, "Quando conhecida", maps="capacity_ls"), SISTEMA]},
    "ocorrencias": {"label": "Ocorrências", "group": "Bases Operacionais", "target": "events", "geometry": "point",
                    "description": "Vazamentos, rompimentos, manutenções e faltas de água registrados em campo.",
                    "columns": [C("id_ocorrencia", "texto", True, None, "OC-2026-001", maps="id"), C("tipo", "texto", True, None, "vazamento", None,
                                ["vazamento", "rompimento", "manutencao", "falta_agua", "baixa_pressao", "outro"], maps="kind"),
                                C("data", "data", True, "AAAA-MM-DD ou DD/MM/AAAA", "2026-10-14"), LAT, LON,
                                C("id_ativo", "texto", False, None, "R-12", "Ativo relacionado, quando houver", maps="asset_id"),
                                C("descricao", "texto", False, None, "Vazamento na calçada")]},
    "series": {"label": "Séries hidrológicas", "group": "Recursos Hídricos", "target": "series", "geometry": None,
               "description": "Valores diários de uma estação (cota, vazão ou chuva) de monitoramento próprio ou arquivo oficial já baixado.",
               "columns": [C("codigo_estacao", "inteiro", True, None, 33680000), C("data", "data", True, "AAAA-MM-DD ou DD/MM/AAAA", "2023-05-23"),
                           C("variavel", "texto", True, None, "vazao", None, ["vazao", "cota", "chuva"]),
                           C("valor", "decimal", True, "m³/s (vazão), cm (cota), mm (chuva)", 165.72)]},
}


def norm(h: str) -> str:
    import unicodedata

    s = unicodedata.normalize("NFD", str(h)).encode("ascii", "ignore").decode().lower().strip()
    return re.sub(r"[\s\-]+", "_", s)


def parse_num(v) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = str(v).strip().replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_date(v) -> date | None:
    s = str(v).strip()[:10]
    try:
        return date(int(s[6:10]), int(s[3:5]), int(s[0:2])) if re.match(r"^\d{2}/\d{2}/\d{4}$", s) else date.fromisoformat(s)
    except ValueError:
        return None


def wkt_geom(v: str, kind: str) -> dict | None:
    from shapely import wkt

    try:
        g = wkt.loads(str(v))
    except Exception:  # noqa: BLE001
        return None
    want = {"polygon": ("Polygon", "MultiPolygon"), "line": ("LineString", "MultiLineString")}[kind]
    if g.geom_type not in want or g.is_empty or not g.is_valid:
        return None
    return json.loads(json.dumps(g.__geo_interface__))


class RowsIn(BaseModel):
    rows: list[dict[str, Any]] = Field(max_length=50000)
    skip_invalid: bool = False
    source: str | None = Field(default=None, max_length=200)


def validate(kind: str, rows: list[dict], db: Session) -> tuple[list[dict], list[dict]]:
    """Returns (clean rows with mapped keys, errors). Each error names the row (1-based, as in the file) and the column."""
    ct = CONTRACTS[kind]
    cols = ct["columns"]
    errors, clean, seen = [], [], {}
    existing = set()
    if ct["target"] == "links":
        existing = {r[0] for r in db.execute(text("SELECT id FROM ops_assets"))}
    for i, raw in enumerate(rows, start=2):  # row 1 of the file is the header
        r = {norm(k): v for k, v in raw.items() if k != "__geometry"}
        out: dict[str, Any] = {}
        bad = False

        def err(col, msg):
            nonlocal bad
            bad = True
            errors.append({"row": i, "column": col, "message": msg})

        for c in cols:
            v = r.get(c["name"])
            if c["name"] == "geometria_wkt" and raw.get("__geometry"):
                out["geometry"] = raw["__geometry"]
                continue
            if v is None or str(v).strip() == "":
                if c["required"]:
                    err(c["name"], "obrigatório")
                continue
            t = c["type"]
            if t in ("decimal", "inteiro"):
                n = parse_num(v)
                if n is None:
                    err(c["name"], f"{t} esperado, recebido “{str(v)[:30]}”")
                    continue
                if t == "inteiro" and n != int(n):
                    err(c["name"], "número inteiro esperado")
                    continue
                if c["name"] not in ("latitude", "longitude") and n < 0:
                    err(c["name"], "não pode ser negativo")
                    continue
                out[c["maps"]] = int(n) if t == "inteiro" else n
            elif t == "data":
                d = parse_date(v)
                if not d:
                    err(c["name"], "data inválida (use AAAA-MM-DD ou DD/MM/AAAA)")
                    continue
                out[c["maps"]] = d.isoformat()
            elif t == "WKT":
                g = wkt_geom(v, ct["geometry"])
                if not g:
                    err(c["name"], f"WKT inválido: esperado {'POLYGON' if ct['geometry'] == 'polygon' else 'LINESTRING'} válido")
                    continue
                out["geometry"] = g
            else:
                s = str(v).strip()
                if c.get("options") and s not in c["options"]:
                    err(c["name"], f"valor “{s[:30]}” fora da lista: {', '.join(c['options'])}")
                    continue
                out[c["maps"]] = s[:300]
        if ct.get("geometry") == "point" and "latitude" in out and "longitude" in out:
            lat, lon = out.pop("latitude"), out.pop("longitude")
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                err("latitude", "coordenada fora do intervalo válido")
            elif not (-34 <= lat <= 5.5 and -74.5 <= lon <= -28.5):
                err("latitude", "coordenada fora do Brasil" + (" (latitude e longitude trocadas?)" if -34 <= lon <= 5.5 and -74.5 <= lat <= -28.5 else ""))
            else:
                out["geometry"] = {"type": "Point", "coordinates": [lon, lat]}
        if ct["target"] == "links":
            for col, key in (("origem_id", "source_id"), ("destino_id", "target_id")):
                if out.get(key) and out[key] not in existing:
                    err(col, f"ativo “{out[key]}” não cadastrado: importe os ativos antes das relações")
            if out.get("source_id") and out.get("source_id") == out.get("target_id"):
                err("destino_id", "origem e destino iguais")
        key = out.get("id") or (f"{out.get('codigo_estacao')}|{out.get('data')}|{out.get('variavel')}" if kind == "series" else None)
        if key:
            if key in seen:
                err(cols[0]["name"], f"duplicado (mesmo identificador da linha {seen[key]})")
            else:
                seen[key] = i
        if not bad:
            clean.append({**out, "_row": i})
    return clean, errors


@router.get("/contracts")
def contracts():
    return [{"type": k, **{x: v[x] for x in ("label", "group", "description", "geometry")},
             "columns": [{y: c[y] for y in ("name", "type", "required", "unit", "example", "description") if y in c} | ({"options": c["options"]} if "options" in c else {})
                         for c in v["columns"]]} for k, v in CONTRACTS.items()]


@router.post("/{kind}/validate")
def validate_rows(kind: str, body: RowsIn, db: Db):
    if kind not in CONTRACTS:
        raise HTTPException(404, "Tipo de base desconhecido.")
    clean, errors = validate(kind, body.rows, db)
    return {"type": kind, "rows": len(body.rows), "valid": len(clean), "invalidRows": len({e["row"] for e in errors}), "errors": errors[:500],
            "preview": [{k: v for k, v in r.items() if k not in ("geometry", "_row")} for r in clean[:5]]}


@router.post("/{kind}/commit")
def commit(kind: str, body: RowsIn, db: Db):
    if kind not in CONTRACTS:
        raise HTTPException(404, "Tipo de base desconhecido.")
    ct = CONTRACTS[kind]
    clean, errors = validate(kind, body.rows, db)
    if errors and not body.skip_invalid:
        raise HTTPException(422, f"{len({e['row'] for e in errors})} linha(s) com erro: corrija o arquivo ou confirme a importação só das linhas válidas.")
    src = body.source or f"Importado pelo usuário ({ct['label']})"
    with engine.begin() as c:
        if ct["target"] == "series":
            from .water.common import touch_source

            touch_source(c, "proprio")
        for r in clean:
            r.pop("_row")
            if ct["target"] == "assets":
                rid, name, g = r.pop("id"), r.pop("name"), r.pop("geometry")
                k = r.pop("kind", None) or ct["kind"]
                c.execute(text("""INSERT INTO ops_assets (id, kind, name, attrs, synthetic, source, geom)
                    VALUES (:id, :k, :n, CAST(:a AS jsonb), false, :s, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))
                    ON CONFLICT (id) DO UPDATE SET kind = excluded.kind, name = excluded.name, attrs = ops_assets.attrs || excluded.attrs,
                    geom = excluded.geom, source = excluded.source"""),
                          {"id": rid, "k": k, "n": name, "a": json.dumps(r), "s": src, "g": json.dumps(g)})
                if ct.get("intake"):
                    lon, lat = g["coordinates"]
                    c.execute(text("""INSERT INTO water_intakes (id, name, municipality, uf, kind, water_body, flow_captured_m3s, flow_granted_m3s,
                            status, source, synthetic, geom, created_at, updated_at)
                        VALUES (:id, :n, :mun, NULL, 'superficial', :wb, :fc, :fg, :st, :s, false, ST_SetSRID(ST_MakePoint(:x, :y), 4326), now(), now())
                        ON CONFLICT (id) DO UPDATE SET name = excluded.name, water_body = excluded.water_body, flow_captured_m3s = excluded.flow_captured_m3s,
                        flow_granted_m3s = excluded.flow_granted_m3s, status = excluded.status, updated_at = now(),
                        bho = CASE WHEN water_intakes.geom IS NOT DISTINCT FROM excluded.geom THEN water_intakes.bho END, geom = excluded.geom"""),
                              {"id": rid, "n": name, "mun": r.get("municipio"), "wb": r.get("manancial"),
                               "fc": r["producao_atual_ls"] / 1000 if r.get("producao_atual_ls") is not None else None,
                               "fg": r["vazao_outorgada_ls"] / 1000 if r.get("vazao_outorgada_ls") is not None else None,
                               "st": r.get("situacao"), "s": src, "x": lon, "y": lat})
                    c.execute(text("UPDATE ops_assets SET attrs = attrs || jsonb_build_object('intake_id', CAST(:id AS text)) WHERE id = :id"), {"id": rid})
            elif ct["target"] == "links":
                c.execute(text("""INSERT INTO ops_links (id, source_id, target_id, kind, capacity_ls, system, attrs, synthetic, source)
                    VALUES (:id, :s_, :t, :k, :cap, :sys, '{}'::jsonb, false, :src)
                    ON CONFLICT (id) DO UPDATE SET source_id = excluded.source_id, target_id = excluded.target_id, kind = excluded.kind,
                    capacity_ls = excluded.capacity_ls, system = excluded.system"""),
                          {"id": r["id"], "s_": r["source_id"], "t": r["target_id"], "k": r["kind"], "cap": r.get("capacity_ls"),
                           "sys": r.get("system"), "src": src})
            elif ct["target"] == "events":
                c.execute(text("""INSERT INTO ops_events (id, kind, occurred_at, asset_id, attrs, synthetic, source, geom)
                    VALUES (:id, :k, :d, :a_id, CAST(:a AS jsonb), false, :s, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))
                    ON CONFLICT (id) DO UPDATE SET kind = excluded.kind, occurred_at = excluded.occurred_at, attrs = excluded.attrs, geom = excluded.geom"""),
                          {"id": r["id"], "k": r["kind"], "d": r["data"], "a_id": r.get("asset_id"), "a": json.dumps({"descricao": r.get("descricao")}),
                           "s": src, "g": json.dumps(r["geometry"])})
            else:  # series: own monitoring, raw consistency level
                c.execute(text("""INSERT INTO water_series (station_code, variable, obs_date, consistency, value, status, source_id, imported_at)
                    VALUES (:s, :v, :d, 1, :val, NULL, 'proprio', now())
                    ON CONFLICT (station_code, variable, obs_date, consistency) DO UPDATE SET value = excluded.value, source_id = 'proprio', imported_at = now()"""),
                          {"s": r["codigo_estacao"], "v": r["variavel"], "d": r["data"], "val": r["valor"]})
    return {"type": kind, "imported": len(clean), "rejected": errors[:500], "rejectedRows": len({e["row"] for e in errors})}
