"""Shared pieces of the Águas module: provenance records and the official source catalogue."""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

BHO6_FILES = "https://metadados.snirh.gov.br/files/32e309da-a8c1-443f-90ac-0cd79ce6a33d/"
BHO6_RECORD = "https://metadados.snirh.gov.br/geonetwork/srv/api/records/32e309da-a8c1-443f-90ac-0cd79ce6a33d"
BHO6_RIVERS_SERVICE = "https://portal1.snirh.gov.br/server/rest/services/Hosted/main_geoft_bho6_trecho_drenagem/FeatureServer/0"
STATIONS_SERVICE = "https://www.snirh.gov.br/arcgis/rest/services/Hidroweb_BH/INVENTARIOS_ESTACOES/MapServer/0"
GITHUB_SERIES = "https://raw.githubusercontent.com/anagovbr/hidro-dados-estacoes-convencionais/dev"
DROUGHT_API = "https://apimsbr.ana.gov.br/rest/cms-msne/mapa-monitor"
DROUGHT_FILES = "https://ana-monitor-secas-files.s3.sa-east-1.amazonaws.com/"
IBGE_STATES = "https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR?formato=application/vnd.geo%2Bjson&qualidade=intermediaria&intrarregiao=UF"

# Fixed descriptions of every source this module reads. collected_at is set when data is actually fetched.
BALANCE_RECORD = "https://metadados.snirh.gov.br/geonetwork/srv/api/records/35f247ac-b5c4-419e-9bdb-dcb20defb1f4"
BALANCE_GPKG = "https://metadados.snirh.gov.br/files/35f247ac-b5c4-419e-9bdb-dcb20defb1f4/balanco_hidrico_quantitativo_microbacia.gpkg"

SOURCES: dict[str, dict[str, Any]] = {
    "ana-balanco-quantitativo": {
        "institution": "ANA",
        "name": "Balanço Hídrico Quantitativo por microbacia/trecho (base do relatório Conjuntura dos Recursos Hídricos)",
        "url": BALANCE_RECORD,
        "version": "cenário atual (demandas de 2020); camadas 2040 e 2040 com mudança climática no mesmo arquivo",
        "unit": "m³/s (disp_q95 = Q95 + regularização; dem_acm = demanda de retirada acumulada); bal_perc = 100 × dem_acm / disp_q95",
        "coverage": "Nacional (401.275 microbacias, trechos da BHO 2017), inclusive o Maranhão",
        "notes": "Lido por range requests do GeoPackage oficial de 3,9 GB (só a área do ponto; nada é gravado). Escala do "
        "milionésimo: a própria ANA não recomenda o uso para análises locais. Não substitui estudo de disponibilidade nem outorga.",
    },
    "ana-bho6": {
        "institution": "ANA",
        "name": "Base Hidrográfica Ottocodificada Multiescalas 6 (BHO 6) — ottobacias por nível",
        "url": BHO6_RECORD,
        "version": "6.2.4 (publicação 2022-10-20)",
        "unit": "km² (área oficial wts_gm_area, projeção de Albers da ANA)",
        "coverage": "Tocantins-Araguaia (nível 1: 6) e bacias costeiras 71-74 associadas ao Maranhão, com extensão completa",
        "notes": "Lida por range requests dos GeoPackages oficiais (sem baixar o arquivo nacional). SIRGAS 2000 (EPSG:4674) "
        "gravado como EPSG:4326 (diferença inferior a 1 m). Geometria simplificada para armazenamento (tolerância 0,001°, "
        "~110 m) e para mapas afastados (0,01°); a área informada é a oficial, não recalculada.",
    },
    "ana-bho6-trechos": {
        "institution": "ANA",
        "name": "BHO 6 — trechos de drenagem (geoft_bho6_trecho_drenagem)",
        "url": BHO6_RIVERS_SERVICE,
        "version": "6.2.4",
        "unit": "km² (nuareamont: área a montante do trecho)",
        "coverage": "Trechos com área a montante acima do limiar de cada bacia importada",
        "notes": "Rede simplificada por área a montante: trechos menores ficam de fora por escala, não por limite estadual.",
    },
    "ibge-ufs": {
        "institution": "IBGE",
        "name": "Malhas territoriais — Unidades da Federação (API de malhas v3, qualidade intermediária)",
        "url": IBGE_STATES,
        "coverage": "Brasil",
        "notes": "Usada para identificar os estados abrangidos por cada bacia e desenhar o limite do Maranhão.",
    },
    "ana-snirh-estacoes": {
        "institution": "ANA",
        "name": "Inventário de estações do HidroWeb (SNIRH, Hidroweb_BH/INVENTARIOS_ESTACOES)",
        "url": STATIONS_SERVICE,
        "coverage": "Estações dentro das bacias importadas, em qualquer estado",
        "notes": "Tipo de estação (fluviométrica/pluviométrica) e capacidades (escala, descarga, pluviômetro, telemetria) "
        "conforme o inventário oficial; nenhuma capacidade é inferida.",
    },
    "ana-github-convencionais": {
        "institution": "ANA",
        "name": "Séries históricas de estações convencionais (repositório oficial anagovbr/hidro-dados-estacoes-convencionais)",
        "url": "https://github.com/anagovbr/hidro-dados-estacoes-convencionais/tree/dev",
        "version": "branch dev, atualizado em 2023-11-21",
        "unit": "cota em cm, vazão em m³/s, chuva em mm (médias/totais diários)",
        "notes": "Publicação temporária da ANA após o incidente cibernético de 2023 (os arquivos foram retirados do branch "
        "main em 2025-12-18). Dados até 2023: servem como histórico, nunca como situação atual.",
    },
    "ana-hidroweb-arquivo": {
        "institution": "ANA",
        "name": "HidroWeb — arquivo de série histórica importado pelo usuário",
        "url": "https://www.snirh.gov.br/hidroweb/serieshistoricas",
        "unit": "cota em cm, vazão em m³/s, chuva em mm",
        "notes": "Arquivo baixado no portal HidroWeb e enviado ao YbyGIS.",
    },
    "ana-hidrowebservice": {
        "institution": "ANA",
        "name": "HidroWebService (API oficial, requer credenciais)",
        "url": "https://www.ana.gov.br/hidrowebservice/swagger-ui/index.html",
        "unit": "cota em cm, vazão em m³/s, chuva em mm",
        "notes": "Usada somente quando YBY_HIDRO_IDENTIFICADOR e YBY_HIDRO_SENHA estão configurados no servidor.",
    },
    "ana-monitor-secas": {
        "institution": "ANA",
        "name": "Monitor de Secas do Brasil — mapas mensais de severidade",
        "url": "https://monitordesecas.ana.gov.br/",
        "unit": "classes S0 (fraca) a S4 (excepcional)",
        "coverage": "Polígonos recortados à extensão das bacias importadas (não ao Maranhão)",
        "notes": "Condição observada de seca. Não representa vazão disponível, volume armazenado nem risco de desabastecimento.",
    },
    "sgb-siagas": {
        "institution": "SGB (Serviço Geológico do Brasil)",
        "name": "SIAGAS — Sistema de Informações de Águas Subterrâneas (serviço SIAGAS_MODDAD)",
        "url": "https://geoportal.sgb.gov.br/server/rest/services/hidrologia/SIAGAS_MODDAD/FeatureServer/0",
        "unit": "profundidade e níveis em m; vazão específica em m³/h/m",
        "coverage": "Poços cadastrados no envelope do Maranhão",
        "notes": "Cadastro de poços: a situação registrada (equipado, abandonado...) não indica operação atual.",
    },
    "sgb-rimas": {
        "institution": "SGB (Serviço Geológico do Brasil)",
        "name": "RIMAS — Rede Integrada de Monitoramento das Águas Subterrâneas (serviço rimas)",
        "url": "https://geoportal.sgb.gov.br/server/rest/services/hidrologia/rimas/FeatureServer/0",
        "coverage": "Poços de monitoramento dentro das bacias importadas (nenhum no Maranhão no serviço)",
        "notes": "As séries de nível do RIMAS não têm API pública: entram por arquivo exportado do RIMASWeb.",
    },
    "sgb-dominios": {
        "institution": "SGB (Serviço Geológico do Brasil)",
        "name": "Domínios hidrogeológicos do Brasil",
        "url": "https://geoportal.sgb.gov.br/server/rest/services/hidrologia/Dominios_hidrogeologicos_Brasil/FeatureServer/0",
        "coverage": "Unidades que intersectam as bacias importadas, com extensão completa",
        "notes": "Escala nacional (1:5.000.000 aproximadamente): indica o contexto hidrogeológico, não substitui estudo local.",
    },
    "proprio": {
        "institution": "Usuário / concessionária",
        "name": "Cadastro importado no YbyGIS",
        "notes": "Dados enviados pelo usuário; a fonte informada no arquivo fica em cada registro.",
    },
    "demonstracao": {
        "institution": "YbyGIS",
        "name": "Dados sintéticos de demonstração",
        "notes": "Criados para demonstrar o fluxo; claramente identificados e nunca misturados a medições oficiais.",
    },
}


def now() -> datetime:
    return datetime.now(timezone.utc)


def touch_source(c: Connection, source_id: str, **extra: Any) -> None:
    """Upsert the provenance record of a source, stamping when it was collected."""
    s = {**SOURCES[source_id], **extra}
    cols = ("institution", "name", "url", "version", "reference_date", "unit", "coverage", "notes")
    c.execute(
        text(
            f"""INSERT INTO water_sources (id, collected_at, {', '.join(cols)})
                VALUES (:id, :collected_at, {', '.join(':' + k for k in cols)})
                ON CONFLICT (id) DO UPDATE SET collected_at = excluded.collected_at,
                {', '.join(f'{k} = excluded.{k}' for k in cols)}"""
        ),
        {"id": source_id, "collected_at": now(), **{k: s.get(k) for k in cols}},
    )


def remote_gdal() -> None:
    """GDAL settings for reading remote files by byte ranges, in memory only (pyogrio)."""
    import os

    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ.setdefault("GDAL_HTTP_MULTIRANGE", "SERIAL")
    os.environ.setdefault("CPL_VSIL_CURL_CHUNK_SIZE", str(1 << 20))
    os.environ.setdefault("CPL_VSIL_CURL_CACHE_SIZE", str(256 << 20))
    os.environ.setdefault("GDAL_HTTP_TIMEOUT", "60")
    os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "3")
