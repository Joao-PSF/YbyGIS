# Auditoria P0: estado, uso e remoções

> Registro da auditoria, anterior às mudanças. As retiradas do caso Pedras Brancas/El Niño 2027, dos vereditos, do assistente e de `MoreTabs` foram feitas na P1.4 (16/12/2026).

Base: `main` em `33ecad0`, 16/12/2026. Leitura estática de importadores, rotas e textos. **Nada foi removido ainda**; as remoções são da etapa P1.4.

## Estado de funcionamento

| Verificação | Resultado |
|---|---|
| Build com TypeScript | passa; entrada de 2,50 MB (712 kB gzip) e worker do mapa de 0,55 MB |
| Vitest | 38 testes, 3 arquivos, passam |
| `backend/tests` | **não executada nesta etapa**: exige PostGIS e o Docker Desktop não inicia nesta máquina. Última execução completa: 93 passam em `85062ed` |
| `backend/tests_engine` (nova) | 30 passam, sem banco |
| Abrir a aba principal e a comparação salva | **não verificado**: dependem do banco local |

## Como o cálculo funcionava

- **Sem navegador:** todo o cálculo físico já estava no backend. O frontend só deriva rótulos, cores e vereditos a partir dos resultados.
- **Dependência do banco:** `hydraulics.py` e `scenarios.py` leem modelo e ativos do PostGIS e respondem só no fim. `elnino.py` usa arquivos JSON.
- **Vínculo de IDs:** `emap` guarda elemento → ativo e setor, um para um. Não cobria trecho desdobrado nem IDs iguais em camadas diferentes; `source_map` do novo contrato cobre.
- **Saída parcial:** o WNTR só devolve resultados ao terminar. Com a biblioteca do EPANET chamada passo a passo, há saída por instante.
- **Interfaces a preservar até P1.4:** `/api/scenarios/*`, `/api/hydraulic/models/*`, `/api/system/*` e o formato dos cenários salvos, em especial `explanation.affectedSectors`.
- **Primeira equivalência:** rede demonstrativa de Quixadá, 24 h a cada minuto, motor novo × `hydraulics.run`: diferença máxima de 0,005 mca e 0,005 L/s, que é o arredondamento do código atual.

## Matriz

| Área | Decisão | Chamadores e dependências | Dados persistidos | Como verificar |
|---|---|---|---|---|
| Mapa, camadas, seleção (`MapView`, `LayersPanel`, `controller`) | manter | `App.tsx` | preferências no navegador | abrir, alternar camadas |
| Cadastro e importação (`DataPage`, `ImportCenter`, `imports.py`, `data.py`) | manter | `App.tsx` | datasets e camadas | `test_data`, `test_modules` |
| Modelos EPANET (`hydraulics.py`, `hyd_edit.py`) | consolidar | `SimEditor`, `AssetsPanel`, `scenarios.py` | `hyd_models` | o `.inp` salvo roda no motor novo |
| Cenários (`scenarios.py`, `scenarios.ts`, `SystemSim`, `SimEditor`) | consolidar sobre `/api/v1` | fluxo principal | `sim_scenarios`: precisa de leitura dos antigos | abrir e comparar um cenário salvo |
| Grafo operacional (`system.py: simulate`) | manter e rotular o método | `scenarios.py`, `/system/{id}/simulate` | cenários do tipo operacional | `test_modules` |
| Simulação de 365 dias (`elnino.py`, `elnino_checks.py`, `ElNino.tsx`, `data/elnino2027/`) | retirar; levar ao motor o que é genérico (alocação, volume operável, rampas) | `AnalysisPanel`, `main.py`, `store.ts`, `Assistant`, `ResultsUI`, landing, README | arquivos JSON distribuídos | nenhuma requisição a `/api/elnino` em sessão limpa e antiga |
| Pedras Brancas (`reservoir.py`, `forecast.py`, `quixada.py`, `pedras_brancas_sar.json`, `ForecastView`, `ReservoirPanel`) | retirar o caso; `reservoir.py` tem cálculo reutilizável e 7 importadores de `ReservoirPanel` | cenários de Quixadá, `AssetCard`, `HydIndicators`, `report` | **cenários criados pelo usuário em Quixadá devem permanecer** | testes passam a usar bacia sintética |
| Seleção inicial (`App.tsx:42` abre `quixada` na primeira visita) | retirar | `study.ts` | chave `ybygis-study` | primeira visita e chave antiga levam ao seletor |
| `Decision` (`ElNino.tsx:280`) | retirar | só `ElNino.tsx` | não | busca textual e tela |
| `headline()` (`HydraulicView.tsx:181`), `verdictOf`/`EnvSummary` (`ReservoirPanel.tsx:181,197`), veredito genérico e melhorou/piorou (`SystemSim.tsx:290–359`, `scenarios.ts:435`) | retirar a narrativa e manter os números | resultados e comparação | não | telas e impressão |
| Conclusões em `report.ts` | retirar | `SystemSim` | não | impressão |
| `conclusions()` (`analysis.py:103`), `verdict` (`scenarios.py:265–276`, `forecast.py:144`) | retirar | `ReservoirPanel`, `ForecastView`, `report` | resultados antigos contêm os campos: ignorar na leitura | `test_extended` |
| `explanation.summary` (`system.py:448`, `hydraulics.py:521`) | retirar o texto; **manter `affectedSectors`** | `scenarios.py:184` e mapa | resultados salvos | comparação de cenário antigo |
| `Assistant.tsx` | retirar | só `App.tsx` (atalho em `Shell`) | não | busca textual |
| `MoreTabs.tsx` | retirar: confirmado sem importador | nenhum | não | build |
| `OpsPanel.tsx` | retirar as partes comerciais; **`Expansion` é usada por `Projections`** | `App.tsx`, `Projections.tsx` | `ops_*` | aba Projeções |
| `HydroPanel.tsx` | manter a disponibilidade | `AssetCard`, `HydIndicators`, `scenarios.ts` | não | telas hidráulicas |
| Fachadas (`Facades.tsx`, 4 rotas em `ops.py`) | retirar juntas | `PropertyCard` | `facade_images`: exportar antes | ficha do imóvel |
| Comercial (`ops.py /commercial`), inundação (`flood.py`) | retirar; confirmar uso na tela antes | 2 chamadas e 1 chamada no Web | `ops_assets` | `test_extended` |
| CBERS/NDVI (`cbers.py`, `CbersTimeline`, `Ndvi`) | retirar na primeira versão; desligados por `VITE_FEATURE_CBERS`. Permite remover `rasterio`, `rio-tiler` e `morecantile` **se** `water/` e `consumers` não os usarem | `App.tsx`, `ZoneDetail` | não | build e imagem Docker |
| Poços e bases auxiliares (`ground.py`, `water/`) | manter: servem a mananciais auxiliares (P3.1, P3.2) | `AguasPanel` | séries importadas | `test_extended` |
| Migrações do banco | manter todo o histórico | alembic | — | `upgrade head` |
