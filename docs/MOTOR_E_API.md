# YbyGIS Engine: uso sem interface

O motor valida um modelo hidráulico, calcula passo a passo e grava resultados por elemento e instante. Não precisa de navegador,
PostGIS, QGIS ou ArcGIS. O aplicativo Web usa esta mesma API.

| Peça | Onde | Depende de |
|---|---|---|
| Motor e linha de comando | `backend/ybygis_engine/` | Python, pydantic e a biblioteca do EPANET 2.2 (vem no pacote `wntr`, que não é importado; ou `YBY_EPANET_LIB`) |
| API | `backend/app/runs.py` (`/api/v1`) | o motor e FastAPI; resultados em um arquivo SQLite (`YBY_RUNS_DB`) |
| Servidor só da API | `backend/app/headless.py` | idem, sem PostGIS |
| Cliente de referência | `backend/examples/cliente.py` | só a biblioteca padrão do Python |

## Linha de comando (dentro de `backend/`)

```
python -m ybygis_engine validate examples/rede_sintetica.json
python -m ybygis_engine run examples/rede_sintetica.json --db runs.sqlite --csv resultado.csv
```

Resposta esperada da rede sintética: `"state": "completed"`, 1.339,2 m³ pedidos, 97 instantes e 5.045 linhas no CSV.
Códigos de saída: 0 concluída, 1 falhou, 2 entrada inválida.

## API

```
uvicorn app.headless:app --host 127.0.0.1 --port 8010
python examples/cliente.py --dias 30
```

O cliente inicia uma execução com dois consumidores (eventos e consulta), derruba um deles, retoma pelo cursor e confere se os dois
chegam aos mesmos valores do histórico e da exportação. O contrato fica em `/openapi.json` e `/api/v1/schemas/run-request`.

Todas as rotas abaixo começam com `/api/v1/projects/{projeto}`.

| Rota | Uso |
|---|---|
| `GET /api/v1/projects` | projetos do motor |
| `GET /`, `PUT /` | projeto: nome, entradas de trabalho, problemas e elementos; `PUT` com `{name, input?, new?}` valida e salva, sem executar |
| `POST /validate` | valida sem executar e devolve `input_hash` |
| `POST /runs` | enfileira e devolve `run_id` (202). Com `Idempotency-Key` repetida devolve a mesma execução (200); com outra entrada, 409 |
| `GET /runs`, `GET /runs/{id}` | estado: `queued`, `running`, `completed`, `cancelled`, `failed`; `partial` e `last_valid_at` |
| `POST /runs/{id}/cancel` | para após o instante em gravação; o que foi confirmado continua legível |
| `GET /runs/{id}/stream` | eventos por SSE; retome com `Last-Event-ID` ou `after` |
| `GET /runs/{id}/events?after=N` | os mesmos eventos por consulta; use `next_cursor` até `done` |
| `GET /runs/{id}/instant?at=…&variable=…` | todos os elementos em um instante, em páginas; sem `at`, o último confirmado |
| `GET /runs/{id}/series?variable=…&element_id=…` | série de um elemento, com `since` e `until` |
| `GET /runs/{id}/map` | geometria e correspondência com o cadastro: leia uma vez; `crs=EPSG:4326` converte |
| `GET /runs/{id}/input`, `/export.csv` | cópia das entradas usadas; tabela longa |
| `GET /runs/{id}/summary?period=total\|day\|week\|month` | indicadores por período, com as datas de cada linha |
| `GET /compare/summary?base=…&alternative=…&period=…` | os mesmos indicadores lado a lado, a diferença, os avisos e as entradas alteradas |
| `GET /compare?base=…&alternative=…&variable=…&element_id=…` | base, alternativa, diferença (alternativa − base) e entradas alteradas |

**Por que SSE:** o envio é só do servidor para o cliente e o projeto não usava WebSocket. Os eventos são lidos do arquivo por cursor,
então um cliente lento não segura o cálculo. Eles não expiram enquanto a execução existir. Cursor à frente do último evento: 409 com `resume_from`.

**Acesso:** `YBY_PROJECT_TOKENS='{"projeto":"token"}'` e `Authorization: Bearer <token>`. Sem token configurado, o modo local lê de
qualquer lugar e só escreve deste computador; o modo público recusa o projeto.

## Entrada

Exemplo completo: [rede_sintetica.json](../backend/examples/rede_sintetica.json). A rede vem estruturada ou como `.inp` do EPANET
(`"network": {"format": "epanet-inp", "inp": "…"}`).

- A unidade está no nome do campo: `elevation_m`, `diameter_mm`, `demand_ls`, `head_m`. Campo desconhecido é erro. Unidades do `.inp` são convertidas e o aviso `units_converted` é registrado.
- `start` exige fuso. O primeiro valor de cada padrão vale nesse instante.
- `changes` altera condições do modelo só nesta execução: `{"element_kind": "link", "element_id": "T1", "field": "status", "value": 0}`. Campos: `status`, `diameter_mm`, `roughness`, `head_m`, `init_level_m`, `demand_ls`.
- `source_map` liga o cadastro ao modelo: `source`, `layer`, `source_id` (texto, preserva zeros), `element_kind`, `element_id`, `part` para um ativo dividido em vários trechos e `reversed` para o trecho desenhado ao contrário. O [conector](CONECTORES.md) monta e usa esses vínculos. Vínculo ambíguo ou para elemento inexistente bloqueia a execução.
- Cada problema informa `code`, `element_id`, `field`, `expected_unit` e `message`.

## Saída

- `flow` é positiva de `from_node` para `to_node`. `requested_volume`, `served_volume` e `withdrawn_volume` somam o intervalo que termina no instante; o resto é instantâneo.
- `simulated_at` é o tempo simulado; `published_at`, o horário real da gravação.
- Um instante grande vem em vários lotes; só use quando chegar o lote com `completes_instant: true`.
- `quality` por valor:

| Código | Significado |
|---|---|
| `valid` | calculado e reconciliado |
| `disconnected` | sem caminho aberto até uma fonte: valor nulo, não zero |
| `negative_pressure` | pressão calculada negativa: o nó não tem abastecimento |
| `mass_balance` | intervalo fora da tolerância de balanço (`mass_balance_tolerance_pct`, padrão 1%) |
| `unbalanced` | o EPANET não convergiu no intervalo |
| `missing` | não há o que informar (somas no primeiro instante) |
| `emitter_inflow` | emissor com pressão negativa, que no EPANET 2.2 injeta água |
| `unsupported` | o método não calcula (déficit sem demanda dependente de pressão) |

**Diferença em relação ao EPANET puro.** O EPANET arredonda para segundos inteiros o tempo de esvaziar um tanque. Se sobra menos de um
segundo de água, o passo seguinte é inteiro e entrega água que não existe: 27 m³ de um tanque com 19,6 m³ no teste. O motor dá a esse
resto um passo de 1 s. Com isso a entrega é igual ao volume armazenado.

## Limites conhecidos

- Não calcula qualidade da água, disponibilidade do manancial, continuidade por setor nem energia.
- O cálculo roda em threads do servidor (2 por vez, 50 na fila). Use um processo de servidor por arquivo SQLite.
- Não há rota para apagar execuções; o arquivo cresce cerca de 6 MB a cada 2.881 instantes de uma rede de 6 nós.
- Reduzir `output_interval_s` abaixo de `hydraulic_step_s` também reduz o passo de cálculo do EPANET.
- No `.inp`, as opções que leem ou gravam arquivos (`HYDRAULICS`, `MAP`, seção `[REPORT]`) são ignoradas.
