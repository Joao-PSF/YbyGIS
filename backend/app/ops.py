"""YbyGIS Operações e Comercial: supply infrastructure, field events, physical-loss inspection priorities, commercial
(apparent-loss) indicators, facade images with manual review, and market expansion by zone.

Rules are explicit and configurable; a priority never asserts that a pipe leaks. Demonstration data is created only by
/api/ops/demo and is flagged synthetic everywhere.
"""

import json
import math
import random
import uuid
from datetime import date, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import engine, get_db
from .water.common import now

router = APIRouter(prefix="/api/ops", tags=["Operações e Comercial"])
Db = Annotated[Session, Depends(get_db)]
KINDS = ("captacao", "poco", "eta", "reservatorio", "rede", "adutora", "setor", "valvula", "hidrometro", "outro")
EVENT_KINDS = ("vazamento", "rompimento", "manutencao", "falta_agua", "baixa_pressao", "outro")
DEMO_NOTE = "DEMONSTRATIVO — dados operacionais simulados para apresentação; não representam a concessionária real."


def feature(r, props: dict) -> dict:
    return {"type": "Feature", "geometry": json.loads(r["g"]), "properties": props}


@router.get("/assets")
def assets(db: Db, kind: str | None = None):
    rows = db.execute(text("""SELECT id, kind, name, attrs, synthetic, source, ST_AsGeoJSON(geom, 6) g FROM ops_assets
        WHERE CAST(:k AS text) IS NULL OR kind = :k ORDER BY kind, name"""), {"k": kind}).mappings().all()
    return {"type": "FeatureCollection", "features": [feature(r, {"id": r["id"], "kind": r["kind"], "name": r["name"], "synthetic": r["synthetic"],
                                                                 "source": r["source"], **(r["attrs"] or {})}) for r in rows]}


@router.get("/events")
def events(db: Db, kind: str | None = None):
    rows = db.execute(text("""SELECT id, kind, occurred_at, asset_id, attrs, synthetic, source, ST_AsGeoJSON(geom, 6) g FROM ops_events
        WHERE CAST(:k AS text) IS NULL OR kind = :k ORDER BY occurred_at DESC NULLS LAST"""), {"k": kind}).mappings().all()
    return {"type": "FeatureCollection", "features": [feature(r, {"id": r["id"], "kind": r["kind"], "date": r["occurred_at"].isoformat() if r["occurred_at"] else None,
                                                                 "asset": r["asset_id"], "synthetic": r["synthetic"], "source": r["source"], **(r["attrs"] or {})}) for r in rows]}


class ImportIn(BaseModel):
    target: str = Field(pattern="^(assets|events)$")
    features: list[dict[str, Any]] = Field(max_length=50000)  # GeoJSON features (CSV/XLSX rows become points in the browser)
    kind: str | None = None  # default kind when rows do not carry one
    source: str | None = Field(default=None, max_length=300)


@router.post("/import")
def import_features(body: ImportIn, db: Db):
    ok, bad = 0, []
    with engine.begin() as c:
        for i, f in enumerate(body.features):
            p = dict(f.get("properties") or {})
            g = f.get("geometry")
            kind = str(p.pop("kind", None) or p.pop("tipo", None) or body.kind or "outro").lower()
            allowed = KINDS if body.target == "assets" else EVENT_KINDS
            if kind not in allowed:
                kind = "outro"
            if not g:
                bad.append({"row": i + 1, "reason": "sem geometria (coordenadas ausentes)"})
                continue
            try:
                if body.target == "assets":
                    c.execute(text("""INSERT INTO ops_assets (id, kind, name, attrs, synthetic, source, geom)
                        VALUES (:id, :k, :n, CAST(:a AS jsonb), false, :s, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))
                        ON CONFLICT (id) DO UPDATE SET kind = excluded.kind, name = excluded.name, attrs = excluded.attrs, geom = excluded.geom"""),
                              {"id": str(p.pop("id", None) or uuid.uuid4()), "k": kind, "n": p.pop("name", None) or p.pop("nome", None),
                               "a": json.dumps(p, default=str), "s": body.source or "Importado pelo usuário", "g": json.dumps(g)})
                else:
                    d = p.pop("date", None) or p.pop("data", None)
                    c.execute(text("""INSERT INTO ops_events (id, kind, occurred_at, asset_id, attrs, synthetic, source, geom)
                        VALUES (:id, :k, :d, :a_id, CAST(:a AS jsonb), false, :s, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))
                        ON CONFLICT (id) DO NOTHING"""),
                              {"id": str(p.pop("id", None) or uuid.uuid4()), "k": kind, "d": parse_day(d), "a_id": p.pop("asset", None),
                               "a": json.dumps(p, default=str), "s": body.source or "Importado pelo usuário", "g": json.dumps(g)})
                ok += 1
            except Exception as e:  # noqa: BLE001 - one bad geometry does not stop the import
                bad.append({"row": i + 1, "reason": str(e).splitlines()[0][:150]})
    return {"imported": ok, "rejected": bad}


def parse_day(v) -> date | None:
    if not v:
        return None
    s = str(v)[:10]
    try:
        return date(int(s[6:10]), int(s[3:5]), int(s[0:2])) if "/" in s else date.fromisoformat(s)
    except ValueError:
        return None


@router.delete("/assets/{id}", status_code=204)
def delete_asset(id: str, db: Db):
    db.execute(text("DELETE FROM ops_assets WHERE id = :id"), {"id": id})
    db.commit()


# ---------------------------------------------------------------- physical losses: inspection priority

DEFAULT_RULES = {
    "events_weight": 0.4, "recurrence_weight": 0.2, "age_weight": 0.2, "material_weight": 0.1, "pressure_weight": 0.1,
    "radius_m": 30, "years": 3, "max_age_years": 50, "pressure_high_mca": 40,
    "material_risk": {"fofo": 1.0, "ferro fundido": 1.0, "cimento amianto": 0.9, "pvc": 0.4, "pead": 0.2, "defofo": 0.3},
}


@router.post("/leak-priority")
def leak_priority(db: Db, rules: dict[str, Any] | None = None):
    """Inspection priority of network segments from explicit, weighted rules (0-100). A score is a reason to inspect,
    never evidence that a pipe is leaking."""
    r = {**DEFAULT_RULES, **(rules or {})}
    since = date.today() - timedelta(days=int(365 * r["years"]))
    rows = db.execute(text("""SELECT a.id, a.name, a.attrs, a.synthetic, ST_AsGeoJSON(a.geom, 6) g,
               ST_Length(a.geom::geography) len_m,
               count(e.id) FILTER (WHERE e.kind IN ('vazamento','rompimento') AND (e.occurred_at IS NULL OR e.occurred_at >= :since)) ev
        FROM ops_assets a LEFT JOIN ops_events e ON ST_DWithin(a.geom::geography, e.geom::geography, :rad)
        WHERE a.kind IN ('rede', 'adutora') GROUP BY a.id"""), {"since": since, "rad": r["radius_m"]}).mappings().all()
    max_ev = max([x["ev"] for x in rows] or [1]) or 1
    year = date.today().year
    feats = []
    for x in rows:
        a = x["attrs"] or {}
        km = max(x["len_m"] / 1000, 0.05)
        events_n = min(x["ev"] / max_ev, 1)
        recur = 1.0 if x["ev"] >= 2 else 0.0
        inst = a.get("ano_instalacao")
        age = min((year - int(inst)) / r["max_age_years"], 1) if str(inst or "").isdigit() else None
        mat = r["material_risk"].get(str(a.get("material", "")).lower()) if a.get("material") else None
        pr = a.get("pressao_mca")
        press = (1.0 if float(pr) >= r["pressure_high_mca"] else 0.3) if pr not in (None, "") else None
        parts = {"ocorrencias": (events_n, r["events_weight"]), "reincidencia": (recur, r["recurrence_weight"]),
                 "idade": (age, r["age_weight"]), "material": (mat, r["material_weight"]), "pressao": (press, r["pressure_weight"])}
        known = {k: v for k, v in parts.items() if v[0] is not None}
        wsum = sum(w for _, w in known.values()) or 1
        score = round(100 * sum(v * w for v, w in known.values()) / wsum)
        feats.append(feature(x, {
            "id": x["id"], "name": x["name"], "score": score, "events": x["ev"], "eventsPerKm": round(x["ev"] / km, 2), "lengthM": round(x["len_m"]),
            "unknown": [k for k, v in parts.items() if v[0] is None], "synthetic": x["synthetic"],
            "explain": {k: round(v * 100) for k, (v, _) in known.items()},
        }))
    feats.sort(key=lambda f: -f["properties"]["score"])
    return {"type": "FeatureCollection", "features": feats, "rules": r,
            "method": "Escore 0-100 = média ponderada dos critérios conhecidos de cada trecho (pesos configuráveis); critérios sem dado "
                      "são excluídos e listados. Ocorrências de vazamento/rompimento num raio de %(radius_m)s m nos últimos %(years)s anos." % r,
            "warning": "Prioridade de inspeção não é diagnóstico: um trecho prioritário não está necessariamente vazando."}


# ---------------------------------------------------------------- commercial / apparent losses


def zone_filter(zone_id: str | None) -> tuple[str, dict]:
    if not zone_id:
        return "true", {}
    return "ST_Intersects(p.geom, (SELECT geom FROM zones WHERE id = :zone))", {"zone": zone_id}


@router.get("/commercial")
def commercial(db: Db, zone: str | None = None):
    """Commercial indicators of the property register in a zone (or everywhere), with the rule behind each flag."""
    cond, p = zone_filter(zone)
    base = f"FROM properties p WHERE {cond}"
    cats = db.execute(text(f"""SELECT cat, count(*) n, sum(coalesce(economias,0)) eco, sum(consumo) con, sum(faturamento) fat,
        count(consumo) n_con, count(faturamento) n_fat {base} GROUP BY cat ORDER BY n DESC"""), p).mappings().all()
    flags = db.execute(text(f"""SELECT
          count(*) total,
          count(*) FILTER (WHERE upper(coalesce(situacao,'')) LIKE 'ATIV%' AND (consumo IS NULL OR consumo = 0)) ativo_sem_consumo,
          count(*) FILTER (WHERE lower(coalesce(extra->>'hidrometro', extra->>'medicao', '')) IN ('nao','não','sem','n','false','0')) sem_medicao,
          count(*) FILTER (WHERE cat = 'SEM_DEFINICAO') sem_categoria,
          count(*) FILTER (WHERE economias IS NULL) sem_economias,
          count(*) FILTER (WHERE geom IS NULL) sem_localizacao,
          count(*) FILTER (WHERE upper(coalesce(situacao,'')) IN ('CORTADA','SUSPENSA')) cortadas_suspensas
        {base}"""), p).mappings().one()
    outliers = db.execute(text(f"""WITH q AS (SELECT cat, percentile_cont(0.99) WITHIN GROUP (ORDER BY consumo) p99 {base} AND consumo IS NOT NULL GROUP BY cat)
        SELECT count(*) FROM properties p JOIN q ON q.cat = p.cat WHERE {cond} AND p.consumo > q.p99 * 3"""), p).scalar()
    rules = {
        "ativo_sem_consumo": "Ligação ATIVA sem consumo registrado (possível falta de leitura, hidrômetro parado ou imóvel vazio — verificar).",
        "sem_medicao": "Cadastro informa ausência de hidrômetro (campo 'hidrometro'/'medicao' no arquivo importado).",
        "sem_categoria": "Categoria não definida no cadastro.",
        "sem_economias": "Número de economias não informado.",
        "sem_localizacao": "Imóvel sem coordenadas (fora do mapa).",
        "consumo_atipico": "Consumo acima de 3× o percentil 99 da categoria (possível erro de leitura ou de categoria).",
    }
    return {"byCategory": [dict(c) for c in cats], "flags": {**dict(flags), "consumo_atipico": outliers}, "rules": rules,
            "note": "Sinais para revisão cadastral (perdas aparentes); não comprovam fraude nem irregularidade."}


@router.get("/coverage-gaps")
def coverage_gaps(db: Db, zone: str, cell_m: int = Query(150, ge=50, le=1000), near_network_m: int = Query(100, le=1000)):
    """Grid cells of the zone with no registered property but within reach of the network: places to check the register.
    Without a building footprint base this is a gap in the register's coverage, not proof of unregistered buildings."""
    rows = db.execute(text("""WITH z AS (SELECT ST_Transform(geom, 3857) g FROM zones WHERE id = :z),
        cells AS (SELECT (ST_SquareGrid(:cell, z.g)).geom g FROM z),
        inside AS (SELECT c.g FROM cells c, z WHERE ST_Intersects(c.g, z.g))
        SELECT ST_AsGeoJSON(ST_Transform(i.g, 4326), 6) g,
               EXISTS (SELECT 1 FROM ops_assets a WHERE a.kind IN ('rede','adutora') AND ST_DWithin(ST_Transform(a.geom, 3857), i.g, :near)) near_net
        FROM inside i WHERE NOT EXISTS (SELECT 1 FROM properties p WHERE p.geom IS NOT NULL AND ST_Intersects(ST_Transform(p.geom, 3857), i.g))"""),
                      {"z": zone, "cell": cell_m, "near": near_network_m}).mappings().all()
    feats = [feature(r, {"nearNetwork": r["near_net"]}) for r in rows]
    return {"type": "FeatureCollection", "features": feats, "cellM": cell_m,
            "note": "Células sem imóvel cadastrado. Sem base de edificações não é possível afirmar que existem imóveis não cadastrados."}


# ---------------------------------------------------------------- facades (manual review)


@router.post("/facades", status_code=201)
async def add_facade(db: Db, dataset_id: str = Form(...), matricula: str = Form(...), classification: str | None = Form(None),
                     notes: str | None = Form(None), image: UploadFile = File(...)):
    data = await image.read(300 * 1024 + 1)
    if len(data) > 300 * 1024:
        raise HTTPException(413, "Imagem maior que 300 KB: o navegador reduz a foto antes de enviar.")
    if image.content_type not in ("image/jpeg", "image/webp", "image/png"):
        raise HTTPException(415, "Envie JPEG, WEBP ou PNG.")
    id = str(uuid.uuid4())
    db.execute(text("""INSERT INTO facade_images (id, dataset_id, matricula, mime, data, classification, method, notes, created_at)
        VALUES (:id, :d, :m, :mime, :data, :c, 'manual', :n, :t)"""),
               {"id": id, "d": dataset_id, "m": matricula, "mime": image.content_type, "data": data, "c": classification, "n": notes, "t": now()})
    db.commit()
    return {"id": id, "method": "manual"}


@router.get("/facades")
def list_facades(db: Db, dataset_id: str, matricula: str):
    rows = db.execute(text("""SELECT id, classification, method, notes, created_at FROM facade_images
        WHERE dataset_id = :d AND matricula = :m ORDER BY created_at DESC"""), {"d": dataset_id, "m": matricula}).mappings().all()
    return [{**dict(r), "created_at": r["created_at"].isoformat(), "url": f"/api/ops/facades/{r['id']}/image"} for r in rows]


@router.get("/facades/{id}/image")
def facade_image(id: str, db: Db):
    from fastapi import Response

    r = db.execute(text("SELECT mime, data FROM facade_images WHERE id = :id"), {"id": id}).first()
    if not r:
        raise HTTPException(404, "Imagem não encontrada.")
    return Response(bytes(r.data), media_type=r.mime, headers={"Cache-Control": "max-age=3600"})


class FacadePatch(BaseModel):
    classification: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=500)


@router.patch("/facades/{id}")
def review_facade(id: str, body: FacadePatch, db: Db):
    db.execute(text("UPDATE facade_images SET classification = :c, notes = :n, method = 'manual' WHERE id = :id"),
               {"id": id, "c": body.classification, "n": body.notes})
    db.commit()
    return {"id": id, "method": "manual"}


# ---------------------------------------------------------------- expansion


class ExpansionIn(BaseModel):
    zone: str
    new_buildings: int | None = Field(default=None, ge=0, alias="newBuildings")  # counted by the user (field survey, images)
    target_coverage: float | None = Field(default=None, ge=0, le=1, alias="targetCoverage")
    households_estimate: int | None = Field(default=None, ge=0, alias="householdsEstimate")  # e.g. from IBGE census, informed
    economies_per_connection: float = Field(default=1.1, gt=0, alias="economiesPerConnection")
    persons_per_economy: float = Field(default=3.0, gt=0, alias="personsPerEconomy")
    per_capita_l_day: float = Field(default=150, gt=0, alias="perCapitaLDay")
    model_config = {"populate_by_name": True}


@router.post("/expansion")
def expansion(body: ExpansionIn, db: Db):
    """Observed register of the zone and a demonstrative projection of new connections and demand from informed parameters."""
    obs = db.execute(text("""SELECT count(*) n, sum(coalesce(economias,1)) eco, sum(consumo) con,
            count(*) FILTER (WHERE cat='RESIDENCIAL') res FROM properties p WHERE ST_Intersects(p.geom, (SELECT geom FROM zones WHERE id = :z))"""),
                     {"z": body.zone}).mappings().one()
    z = db.execute(text("""SELECT name, ST_Area(geom::geography)/1e6 km2,
            (SELECT coalesce(sum(ST_Length(ST_Intersection(a.geom, z.geom)::geography)), 0) FROM ops_assets a WHERE a.kind IN ('rede','adutora') AND ST_Intersects(a.geom, z.geom)) net_m
            FROM zones z WHERE id = :z"""), {"z": body.zone}).mappings().first()
    if not z:
        raise HTTPException(404, "Zona não encontrada.")
    facade_new = db.execute(text("""SELECT count(*) FROM facade_images f JOIN properties p ON p.dataset_id = f.dataset_id AND p.matricula = f.matricula
            WHERE lower(coalesce(f.classification,'')) IN ('em obra','nova edificação','nova edificacao') AND ST_Intersects(p.geom, (SELECT geom FROM zones WHERE id = :z))"""),
                            {"z": body.zone}).scalar()
    new = None
    basis = None
    if body.new_buildings is not None:
        new, basis = body.new_buildings, "edificações novas informadas pelo usuário"
    elif body.households_estimate is not None and body.target_coverage is not None:
        new = max(0, round(body.households_estimate * body.target_coverage / body.economies_per_connection - obs["n"]))
        basis = "domicílios estimados × cobertura-alvo ÷ economias por ligação − ligações cadastradas"
    projection = None
    if new is not None:
        eco = new * body.economies_per_connection
        demand_ls = eco * body.persons_per_economy * body.per_capita_l_day / 86400
        projection = {"newConnections": new, "newEconomies": round(eco), "demandLs": round(demand_ls, 2),
                      "demandM3Month": round(demand_ls * 86.4 * 30, 0), "basis": basis,
                      "params": body.model_dump(by_alias=True, exclude={"zone"}), "label": "PROJEÇÃO DEMONSTRATIVA"}
    return {
        "zone": {"id": body.zone, "name": z["name"], "areaKm2": round(z["km2"], 3)},
        "observed": {"properties": obs["n"], "economies": obs["eco"], "consumptionM3": obs["con"], "residential": obs["res"],
                     "networkKm": round(z["net_m"] / 1000, 2), "facadesNewBuildings": facade_new,
                     "label": "OBSERVADO (cadastro e redes armazenados)"},
        "projection": projection,
        "note": "Projeção = parâmetros informados, não previsão. Sem número de edificações novas ou de domicílios, a projeção não é calculada.",
    }


# ---------------------------------------------------------------- demonstration scenario


@router.post("/demo")
def demo(db: Db):
    """Create (once) a synthetic operational scenario in São Luís: intake on the Itapecuru, treatment plant, trunk main,
    reservoir, supply sector over the demo properties (Cohama), distribution network and field events. All flagged."""
    if db.execute(text("SELECT 1 FROM ops_assets WHERE synthetic LIMIT 1")).first():
        return {"created": False, "note": "Cenário demonstrativo já existe."}
    rnd = random.Random(2026)
    src = "Cenário demonstrativo YbyGIS (simulado)"
    A = []

    def add(kind, name, geom, **attrs):
        A.append({"id": f"demo-{kind}-{len(A)}", "k": kind, "n": name, "a": json.dumps({**attrs, "aviso": DEMO_NOTE}), "g": json.dumps(geom)})

    intake = (-44.247, -2.94)
    add("captacao", "Captação demonstrativa — Rio Itapecuru", {"type": "Point", "coordinates": intake}, capacidade_ls=2100, vazao_captada_ls=1650)
    eta = (-44.21, -2.80)
    add("eta", "ETA demonstrativa", {"type": "Point", "coordinates": eta}, capacidade_ls=2000, producao_media_ls=1580)
    res = (-44.247, -2.512)
    add("adutora", "Adutora demonstrativa", {"type": "LineString", "coordinates": [intake, eta, (-44.23, -2.65), res]}, material="fofo", diametro_mm=1200, ano_instalacao=1982)
    add("reservatorio", "Reservatório demonstrativo Cohama", {"type": "Point", "coordinates": res}, volume_m3=10000)
    cx, cy = -44.252, -2.507
    add("setor", "Setor demonstrativo Cohama", {"type": "Polygon", "coordinates": [[[cx - 0.017, cy - 0.014], [cx + 0.017, cy - 0.014], [cx + 0.017, cy + 0.014], [cx - 0.017, cy + 0.014], [cx - 0.017, cy - 0.014]]]},
        populacao_estimada=21000, ligacoes=1800, perdas_ipd_pct=48, perdas_reais_fracao=0.6, volume_produzido_m3_mes=310000)
    mats = ["pvc", "pvc", "pead", "fofo", "cimento amianto", "defofo"]
    for i in range(12):  # streets east-west and north-south
        y = cy - 0.012 + i * 0.0022
        add("rede", f"Rede L{i + 1}", {"type": "LineString", "coordinates": [[cx - 0.015, y], [cx + 0.015, y]]},
            material=rnd.choice(mats), diametro_mm=rnd.choice([50, 75, 100, 150]), ano_instalacao=rnd.randint(1975, 2018),
            pressao_mca=rnd.choice([18, 25, 32, 45, 52]))
        x = cx - 0.014 + i * 0.0025
        add("rede", f"Rede C{i + 1}", {"type": "LineString", "coordinates": [[x, cy - 0.013], [x, cy + 0.013]]},
            material=rnd.choice(mats), diametro_mm=rnd.choice([50, 75, 100]), ano_instalacao=rnd.randint(1975, 2018), pressao_mca=rnd.choice([20, 30, 42]))
    for i in range(6):
        add("valvula", f"Válvula V{i + 1}", {"type": "Point", "coordinates": [cx - 0.012 + i * 0.005, cy + 0.006]})
    with engine.begin() as c:
        c.execute(text("""INSERT INTO ops_assets (id, kind, name, attrs, synthetic, source, geom)
            VALUES (:id, :k, :n, CAST(:a AS jsonb), true, :s, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))"""), [{**a, "s": src} for a in A])
        hot = [(cx + 0.006, cy - 0.004), (cx - 0.009, cy + 0.007)]  # two clusters of recurring leaks
        ev = []
        for i in range(70):
            if i < 40:
                hx, hy = hot[i % 2]
                pt = (hx + rnd.gauss(0, 0.0012), hy + rnd.gauss(0, 0.0012))
            else:
                pt = (cx + rnd.uniform(-0.015, 0.015), cy + rnd.uniform(-0.013, 0.013))
            ev.append({"id": f"demo-ev-{i}", "k": rnd.choice(["vazamento"] * 5 + ["rompimento", "manutencao", "baixa_pressao"]),
                       "d": date.today() - timedelta(days=rnd.randint(5, 900)), "a": json.dumps({"aviso": DEMO_NOTE}),
                       "s": src, "g": json.dumps({"type": "Point", "coordinates": pt})})
        c.execute(text("""INSERT INTO ops_events (id, kind, occurred_at, asset_id, attrs, synthetic, source, geom)
            VALUES (:id, :k, :d, NULL, CAST(:a AS jsonb), true, :s, ST_SetSRID(ST_GeomFromGeoJSON(:g), 4326))"""), ev)
        c.execute(text("""INSERT INTO water_intakes (id, name, municipality, uf, kind, water_body, supply_system, flow_captured_m3s,
                flow_granted_m3s, status, source, notes, synthetic, geom, created_at, updated_at)
            VALUES ('demo-captacao-itapecuru', 'Captação demonstrativa — Rio Itapecuru (Rosário)', 'Rosário', 'MA', 'superficial', 'Rio Itapecuru',
                'Sistema demonstrativo São Luís', 1.65, 2.1, 'em operação (simulado)', :s, :n, true,
                ST_SetSRID(ST_MakePoint(-44.247, -2.94), 4326), now(), now()) ON CONFLICT (id) DO NOTHING"""),
                  {"s": src, "n": DEMO_NOTE})
    return {"created": True, "assets": len(A), "events": 70, "note": DEMO_NOTE}
