"""Official layers shown remotely (ArcGIS REST export as map images, queried at a point), nothing stored.

Every entry names its institution, product and how to read it. The browser draws the images directly from the
official servers (they send CORS headers); identify queries go through here so the answer carries its provenance.
"""

import time
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/api/remote", tags=["Camadas oficiais remotas"])
SNIRH = "https://www.snirh.gov.br/arcgis/rest/services"
SGB = "https://geoportal.sgb.gov.br/server/rest/services"

LAYERS: dict[str, dict[str, Any]] = {
    "ana-rios-bho2017": {
        "label": "Rios — BHO 2017 (ANA, visualização)", "group": "hidrografia", "institution": "ANA",
        "service": f"{SNIRH}/Atlas2020/Bho_2017_BR/MapServer", "layer": 0, "tolerance_m": 300,
        "fields": {"noriocomp": "Rio", "nuareamont": "Área a montante (km²)", "cobacia": "Ottobacia (BHO 2017)", "nustrahler": "Strahler"},
        "note": "BHO 2017 (Atlas Águas). Usada só para desenhar a drenagem: os identificadores de trecho diferem da BHO 6 e não são "
                "combinados com ela; as relações de montante e jusante do YbyGIS usam apenas a BHO 6.",
    },
    "ana-demanda": {
        "label": "Demanda total — vazão retirada 2017, por município (ANA)", "group": "disponibilidade", "institution": "ANA",
        "service": f"{SNIRH}/DADOSABERTOS/Demanda_Total_Vaz%C3%A3o_Retirada_2017/MapServer", "layer": 0, "tolerance_m": 0,
        "fields": None, "note": "Manual de Usos Consuntivos da ANA, ano-base 2017.",
    },
    "sgb-hidrogeologia": {
        "label": "Mapa hidrogeológico do Brasil (SGB, Atlas)", "group": "subterraneas", "institution": "SGB",
        "service": f"{SGB}/hidrologia/Mapa_Hidrogeologico_Atlas_Brasil/MapServer", "layer": 1, "tolerance_m": 0,
        "fields": None, "note": "Escala nacional; contexto regional dos aquíferos.",
    },
    "sgb-inundacao": {
        "label": "Suscetibilidade a inundação (SGB, cartas municipais)", "group": "vulnerabilidade", "institution": "SGB",
        "service": f"{SGB}/gestaoterritorial/inundacao/MapServer", "layer": 0, "tolerance_m": 0,
        "fields": {"municipio": "Município", "processo": "Processo", "classe": "Classe", "ano": "Ano", "fonte": "Fonte"},
        "note": "Suscetibilidade: propensão do terreno ao processo. Não é risco nem previsão; cobre apenas os municípios mapeados.",
    },
    "sgb-risco": {
        "label": "Setores de risco geológico (SGB)", "group": "vulnerabilidade", "institution": "SGB",
        "service": f"{SGB}/gestaoterritorial/risco/MapServer", "layer": 0, "tolerance_m": 0,
        "fields": {"municipio": "Município", "tipolo_g1": "Tipologia", "grau_risco": "Grau de risco", "data_setor": "Data", "num_edif": "Edificações", "num_pess": "Pessoas"},
        "note": "Setorização de risco feita em campo pelo SGB, por município e data; avaliação qualitativa publicada, não cálculo do YbyGIS.",
    },
}

# ANA Q95 and quantitative balance in DADOSABERTOS cover only the Paranapanema basin: not listed (checked 2026-11-27).
_cache: dict[tuple, tuple[float, Any]] = {}
client = httpx.Client(headers={"User-Agent": "YbyGIS/0.4"}, timeout=30)


@router.get("/layers")
def catalogue():
    return [{"id": k, **{x: v[x] for x in ("label", "group", "institution", "note", "layer")},
             "tiles": f"{v['service']}/export?bbox={{bbox-epsg-3857}}&bboxSR=3857&imageSR=3857&size=256,256&format=png32"
                      f"&transparent=true&layers=show:{v['layer']}&f=image"} for k, v in LAYERS.items()]


def identify(layer_id: str, lon: float, lat: float) -> dict:
    spec = LAYERS.get(layer_id)
    if not spec:
        raise HTTPException(404, "Camada remota desconhecida.")
    key = (layer_id, round(lon, 4), round(lat, 4))
    if key in _cache and time.monotonic() - _cache[key][0] < 3600:
        return _cache[key][1]
    params = {"geometry": f"{lon},{lat}", "geometryType": "esriGeometryPoint", "inSR": 4326, "spatialRel": "esriSpatialRelIntersects",
              "outFields": ",".join(spec["fields"]) if spec["fields"] else "*", "returnGeometry": "false", "f": "json"}
    if spec["tolerance_m"]:
        params |= {"distance": spec["tolerance_m"], "units": "esriSRUnit_Meter"}
    try:
        r = client.get(f"{spec['service']}/{spec['layer']}/query", params=params)
        r.raise_for_status()
        d = r.json()
        if "error" in d:
            raise httpx.HTTPError(str(d["error"]))
    except (httpx.HTTPError, ValueError) as e:
        return {"layer": layer_id, "available": False, "error": f"Serviço oficial indisponível ({type(e).__name__})", "note": spec["note"]}
    feats = [f["attributes"] for f in d.get("features", [])][:5]
    labels = spec["fields"] or {}
    out = {"layer": layer_id, "label": spec["label"], "institution": spec["institution"], "available": True, "service": spec["service"],
           "features": [{labels.get(k, k): v for k, v in a.items() if v not in (None, "") and not k.lower().startswith(("objectid", "shape"))} for a in feats],
           "raw": feats, "note": spec["note"]}
    _cache[key] = (time.monotonic(), out)
    return out


@router.get("/{layer_id}/identify")
def identify_route(layer_id: str, lon: Annotated[float, Query(ge=-180, le=180)], lat: Annotated[float, Query(ge=-90, le=90)]):
    return identify(layer_id, lon, lat)
