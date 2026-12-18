# YbyGIS Engine: uso sem interface

O motor valida um modelo hidráulico, calcula passo a passo e grava resultados por elemento e instante. Não precisa de navegador,
PostGIS, QGIS ou ArcGIS. O aplicativo Web usa esta mesma API.

| Peça | Onde | Depende de |
|---|---|---|
| Motor e linha de comando | `backend/ybygis_engine/` | Python, pydantic e a biblioteca do EPANET 2.2 (vem no pacote `wntr`, que não é importado; ou `YBY_EPANET_LIB`) |
| Balanço do manancial (opcional) | `ribasim.py`, `source.py` | o pacote oficial do Ribasim 2026.2.0, extraído em uma pasta indicada por `YBY_RIBASIM_HOME` |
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

- `water_uses` diz que parte da demanda não é consumo: `{"use": "process"|"export"|"loss", "kind": "declarado", "node_id": "…"}` ou, no `.inp`, `"category": "…"` (a categoria da demanda). Um rateio de perdas que ninguém mediu é `"kind": "hipotese"`. O que não é listado é consumo.
- `sectors` agrupa nós: `{"id": "s1", "name": "Setor 1", "nodes": ["n17"]}`.
- `fidelity` declara o que a rede é: `representation` (`network`, tubulações cadastradas; `skeleton`, só as principais; `sectors`, um nó por setor), `calibration` (`none`, `partial`, `calibrated`, esta com `reference` obrigatório) e `hypotheses`. Acompanha o resultado. Sem ela, a tela diz que a calibração não foi declarada.
- `simulation.pump_efficiency_pct` é o rendimento das bombas. Sem ele, e sem rendimento no `.inp`, a energia não é calculada: o EPANET assumiria 75%.

## Manancial acoplado

Cada item de `sources` dá volume a um nó de nível fixo. Sem ele, a fonte não acaba. Vários mananciais e as transferências entre eles estão na próxima seção.

```json
"sources": [{
  "node_id": "LAGO", "intake_link": "FCV-CAP",
  "level_volume": [[110, 0], [120, 40]], "capacity_hm3": 40, "initial_volume_hm3": 20, "min_operable_volume_hm3": 2,
  "inflow_m3s": {"values": [0.05], "kind": "hipotese"},
  "evaporation_mm_day": {"values": [5], "kind": "declarado"},
  "limits": [{"below_hm3": 10, "max_ls": 60}],
  "other_use": {"name": "irrigação", "demand_m3s": {"values": [0.1], "kind": "declarado"}, "min_volume_hm3": 5, "priority": "after_supply"}
}]
```

Em cada dia, contado do início da simulação:

1. A regra calcula o limite da captação: o menor entre a capacidade da válvula, a faixa de `limits` em vigor e o volume acima do mínimo.
2. O EPANET resolve o dia com esse limite na válvula e retira o que a rede pede, até ele.
3. A retirada efetiva volta ao Ribasim, que fecha o balanço do dia.

| Variável (só no fim de cada dia) | Motor |
|---|---|
| `source_volume`, `source_level` e os volumes de afluência, evaporação, vertimento, retirada da rede, descarga, transferências e outro uso | Ribasim |
| `source_authorized` (capacidade, outorga, períodos e regra), `source_available` (volume disponível), `source_limit` (o menor dos dois) | YbyGIS |
| `source_gap_volume`: retirada no EPANET − retirada no Ribasim | YbyGIS |

- **Rastreio:** `engine.source_engine` informa motor e versão. `/engine` diz qual motor produz cada variável e se o Ribasim está disponível.
- **Conciliação:** um dia com diferença acima da tolerância de massa recebe qualidade `mass_balance` e conta em `totals.source_days_unmatched`.
- **Alocação:** a camada de alocação do Ribasim é experimental nessa versão e fica desligada. A prioridade entre os usos é uma regra nossa, em `source.py`.
- **Evaporação:** a biblioteca não informa o volume evaporado. Ele é a parcela que fecha o balanço do Ribasim, conferida nos testes contra o balanço em Python.
- **Área:** é a inclinação de cada trecho da curva cota–volume, como no cadastro.
- **Ajustes numéricos:** a captação para 2 mm acima do mínimo, e o vertimento deixa uma lâmina de até 1 mm sobre a capacidade.
- **Continuar uma simulação:** veja [Acoplamento no tempo](#acoplamento-no-tempo).
- **Falha:** se o Ribasim faltar, a entrada é recusada (`ribasim_missing`). Se ele parar no meio, a execução falha e os dias anteriores ficam salvos.
- **Custo medido:** cerca de 4 s de abertura e 12 s a mais em um ano simulado; 830 MB por execução, devolvidos no fim. O pacote ocupa 2,2 GB em disco.

## Mananciais interligados

Um manancial com `node_id` e `intake_link` abastece a rede. Com `id`, ele fica fora da rede e só participa de transferências e dos próprios usos.

```json
"sources": [
  {"node_id": "LAGO", "intake_link": "FCV-CAP", "license_ls": 80, "dead_volume_hm3": 1, "...": "..."},
  {"id": "ACUDE-2", "name": "Açude dois", "release_m3s": {"values": [0.05], "kind": "declarado"}, "...": "..."}
],
"transfers": [{
  "id": "ADUTORA-1", "from_source": "ACUDE-2", "to_source": "LAGO",
  "capacity_ls": 100, "pump_capacity_ls": 60, "hours_per_day": 20,
  "stage": "planned", "periods": [{"since": "2027-03-01"}],
  "from_min_volume_hm3": 2, "to_below_hm3": 15,
  "loss_pct": 8, "loss_kind": "hipotese", "travel_days": 1, "priority": "after_supply"
}]
```

**Campos opcionais do manancial**

| Campo | Efeito |
|---|---|
| `dead_volume_hm3` | volume morto: ninguém retira abaixo dele; a evaporação continua |
| `min_operable_volume_hm3` | mínimo da captação, que pode ser maior que o volume morto |
| `license_ls`, `intake_periods` | outorga e datas em que a captação opera |
| `release_m3s` | vazão remanescente, deixada no rio antes de todos os usos |
| `rain_mm_day` | chuva que cai no espelho. Deixe de fora se a evaporação já for líquida da chuva |
| `extra_loss` | outra perda, com `reason` obrigatório |
| `curve_reference`, `initial_reference` | fonte e data da curva e do volume inicial |

**Ordem de uso da água em cada manancial, por dia**

1. Descarga ao rio.
2. Outro uso e transferências com `before_supply`, nessa ordem.
3. Abastecimento, com a retirada que o EPANET calcular.
4. Outro uso e transferências com `after_supply`, com o que sobrou.

**Transferências**

- A vazão do dia é a menor entre adutora e elevatória × horas de operação, limitada pelo volume da origem.
- Uma obra `planned` sem `periods` não transfere nada. A data de início é uma entrada do cenário.
- Enviado − perda − recebido = variação da água em trânsito. A perda precisa dizer a sua origem (`loss_kind`).
- A água que chega em um dia pode ser usada a partir do dia seguinte.
- Variáveis: `transfer_limit`, `transfer_sent_volume`, `transfer_loss_volume`, `transfer_received_volume` e `transfer_transit_volume`.

**Onde ler:** em `/summary`, `source_balance` é a soma. `sources` e `transfers` trazem cada um, com os volumes total (`final_m3`), útil (`useful_m3`, acima do volume
morto) e captável (`operable_m3`, acima do mínimo da captação; nulo fora da rede). `source_map` aceita mananciais e transferências, para vincular ao cadastro da empresa.

**Políticas:** compare execuções da mesma entrada com períodos, limites, prioridades ou demandas de perda diferentes. A API lista o que mudou e não recomenda nenhuma.
Poços entram como descrito na próxima seção.

**Limites**

- Uma captação e um uso concorrente por manancial.
- O vertimento sai do sistema: não chega a outro manancial.
- No início da simulação não há água em trânsito.
- A chuva sobre o espelho usa a área do início do dia.
- A entrada é recusada quando há caminho do manancial até um consumo sem passar pela válvula da captação (`source_intake_bypassed`).

## Rios e poços

`rivers` e `wells` limitam, por dia, a retirada de um nó de nível fixo. Não têm volume armazenado e não usam o Ribasim: rodam em qualquer instalação do motor.

```json
"rivers": [{
  "node_id": "RIO", "intake_link": "FCV-RIO", "name": "Rio", "station": "código da estação",
  "at_intake": false, "to_intake": {"flow_factor": 0.8, "level_offset_m": -1.2, "kind": "hipotese", "reason": "razão entre áreas de drenagem, ±20%"},
  "gauge_m": {"values": [1.9, null, 1.6], "kind": "observado", "gaps": "interpolate"}, "gauge_zero_m": 98.4, "datum": "…",
  "rating": {"points": [[1, 0.2], [2, 3]], "outside": "refuse"},
  "remaining_m3s": {"values": [0.1], "kind": "declarado"}, "license_ls": 60,
  "structures": [{"name": "Balsa", "type": "floating", "capacity_ls": 80, "bed_m": 97.5, "min_depth_m": 1.5,
                  "limits_kind": "hipotese", "limits_range_m": 0.2, "restart_margin_m": 0.1}],
  "stops": [{"cause": "maintenance", "periods": [{"since": "2027-03-01", "until": "2027-03-05"}]}]
}],
"wells": [{"node_id": "POCO", "intake_link": "FCV-POCO", "sustainable_ls": {"values": [6], "kind": "hipotese"},
           "stage": "planned", "periods": [{"since": "2027-04-01"}]}]
```

**Quatro grandezas diferentes**

| Grandeza | Variável | Origem |
|---|---|---|
| Leitura da régua | `river_gauge` | `gauge_m`, ou a vazão pela curva-chave |
| Cota da água na captação | `river_level` | leitura + `gauge_zero_m` + `level_offset_m` |
| Profundidade local | `river_depth` | cota da água − `bed_m` |
| Vazão | `river_flow` | `flow_m3s`, ou a leitura pela curva-chave; × `flow_factor` |

**Três limites, calculados no início de cada dia.** A válvula recebe o menor (`river_limit`).

| Limite | Variável | Conta |
|---|---|---|
| Disponível | `river_available` | vazão − vazão a permanecer − captado a montante − outro uso com prioridade; no máximo `max_share_pct` da vazão |
| Físico | `river_physical` | soma das estruturas em operação que alcançam a água |
| Autorizado | `river_authorized` | válvula, outorga, regra (`limits`), ETA (`plant_limit_ls`) e paradas declaradas |

- **Estruturas:** a fixa para pela cota mínima, pela submergência da boca ou pela altura de sucção; a flutuante, pela cota mínima ou pela profundidade sob a balsa. Vale a condição que exige a maior cota.
- **Mudança de lugar ou bomba nova:** inclua outra estrutura, com as suas datas. Estruturas que operam no mesmo dia se somam. A soma não aumenta a água do rio.
- **Redução progressiva:** `capacity_by_level` dá a capacidade das bombas em cada cota.
- **Retorno:** depois de parar por nível, a estrutura só volta com `restart_margin_m` acima do limite.
- **`river_restriction`** diz qual limite é o menor, não por que o rio está baixo. Os códigos estão em `/engine`, em `restriction_values`. Empate recebe `several`.
- **Incerteza:** um limite de nível por hipótese exige a faixa. `river_uncertain` marca os dias com o nível dentro dela.
- **Outro uso:** com `before_supply`, sai antes; com `after_supply`, fica com o que o abastecimento deixou.

**O que é recusado em vez de suposto**

- Dia sem leitura, salvo com `gaps`: `hold` repete o último valor, `interpolate` liga os dois vizinhos.
- Leitura fora da curva-chave, salvo com `outside: extrapolate`, que prolonga o último trecho.
- Estação em outro ponto sem a relação com a captação. Sem `level_offset_m`, nenhum limite de nível é aceito.
- Vazão a permanecer não informada. Se não houver, escreva zero.

Os dias preenchidos ou extrapolados têm qualidade `estimated`.

**Captações no mesmo rio:** `upstream` lista as que estão a montante e cuja retirada a vazão informada ainda não desconta. A de jusante só recebe o que sobra depois de
reservar o máximo permitido às de montante naquele dia.

**Poços:** `sustainable_ls` é a média diária que o poço, ou o conjunto, mantém. A capacidade instalada é a regulagem da válvula; vale a menor. Poço `planned` sem data não fornece água.

**Onde ler:** em `/summary`, `rivers` traz o balanço de cada rio (vazão − montante − outro uso − rede = jusante), a menor folga de nível e os dias por limite;
`wells` traz o volume sustentável, o captado e os dias parados.

**Limites**

- As séries têm um valor por dia: variação do nível dentro do dia não é representada, mesmo com troca mais frequente.
- Não há tempo de viagem da água no rio. Cada ponto recebe a própria série; o motor não propaga a vazão de um ponto a outro.
- A água reservada a uma captação de montante e não usada não é oferecida a jusante no mesmo dia.
- Rio e açude não trocam água: a descarga e o vertimento de um açude não entram na vazão do rio, e as transferências só ligam mananciais com volume.
- O poço é acionado por data, não pela falta de outra fonte.
- Conjuntos de poços no mesmo aquífero não têm limite comum: some-os em um só item.

## Acoplamento no tempo

A simulação hidráulica é contínua do início ao fim: tanques, bombas, controles e rodízio seguem de um dia para o outro. Nenhum dia é calculado uma vez e multiplicado.

**O que cada parte calcula**

| Parte | Capacidade nativa usada | Extensão nossa |
|---|---|---|
| EPANET 2.2 | rede em período estendido, demanda dependente da pressão, bombas, válvulas, controles e tanques | passo de 1 s quando um tanque está prestes a encher ou esvaziar; qualidade de cada valor |
| Ribasim 2026.2.0 | balanço do volume, evaporação, retiradas, transferências sem tempo de trânsito e vertimento | ordem entre os usos, outorga, períodos, regras, chuva sobre o espelho e tempo de trânsito (`source.py`) |
| YbyGIS | — | rios, estruturas de captação e poços (`river.py`) |

**Troca entre a rede e as fontes**

- O método é sequencial, sem iteração: no início de cada passo saem os limites, o EPANET resolve o passo e a retirada efetiva volta para as fontes.
- O passo padrão é um dia. `simulation.exchange_step_s` aceita menos: precisa dividir um dia e ser múltiplo do intervalo de saída.
- Uma regra cruzada no meio do passo só vale no seguinte. No caso de referência, trocar a cada 6 h em vez de uma vez por dia mudou a captação do lago em 1,2%.
- As variáveis diárias (`daily_instant`, `daily_sum`) passam a ter um valor por passo de troca. O passo usado fica em `engine.settings.exchange_step_s`.

**Balanço do conjunto:** em `/summary`, `system_balance` soma tudo o que entra e sai de mananciais, rios, poços e rede. A retirada do lago é interna, então qualquer diferença
entre os motores aparece em `residual_m3`. `residual_pct` é relativo ao volume captado, não à evaporação.

**O que não passa por resultado**

| Situação | O que acontece |
|---|---|
| Intervalo sem convergência | valores com qualidade `unbalanced`, conta em `totals.intervals_unbalanced` e aviso na tela |
| Modelo que manda parar sem convergência | execução falha com `not_converged`; os instantes anteriores ficam salvos |
| Retirada diferente entre os motores | qualidade `mass_balance` e `totals.source_days_unmatched`, em passos de troca |
| Água voltando da rede para uma fonte | execução falha com `intake_backflow`. A FCV do EPANET não retém água no sentido contrário: use uma tubulação `CV` entre a fonte e a rede |
| Cota do manancial ou do rio a mais de 10 m do nó que ela move | aviso `level_datum` |

Nenhum volume entregue é corrigido depois do cálculo.

**Continuar uma simulação:** uma execução nova começa pelos valores do modelo. Para emendar, use o volume final como `initial_volume_hm3`, e leve em `changes` o nível de cada tanque
(`init_level_m`) e a situação das bombas e tubulações com controle (`status`), lidos em `/instant`. Não passam de uma para outra a água em trânsito nas transferências nem a espera
para religar de uma estrutura parada por nível.

**Caso de referência:** [referencia_acoplada.json](../backend/examples/referencia_acoplada.json), com dados sintéticos: lago, rio com balsa, ETA, bomba controlada por nível, reservatório elevado, dois
setores e rodízio, por 20 dias. `tests_engine/test_reference.py` compara com um cálculo que não usa o motor: a rede pelo simulador em Python do WNTR, e o lago e o rio por uma conta à parte.

## Saída

- A execução informa `variables`, `provenance`, `water_uses` e `sectors`; `totals` traz os intervalos fora da tolerância e os que não convergiram.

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
| `estimated` | o dia usa leitura preenchida ou curva-chave extrapolada, como a entrada pediu |

**Diferença em relação ao EPANET puro.** O EPANET arredonda para segundos inteiros o tempo de esvaziar um tanque. Se sobra menos de um
segundo de água, o passo seguinte é inteiro e entrega água que não existe: 27 m³ de um tanque com 19,6 m³ no teste. O motor dá a esse
resto um passo de 1 s. Com isso a entrega é igual ao volume armazenado.

## Indicadores

`/runs/{id}/summary` e `/compare/summary` usam a mesma série por nó e intervalo que o mapa e a exportação. Aceitam `period` e `sector`.
Nulo significa que a execução não tem como calcular, nunca zero.

| Indicador | Como é calculado |
|---|---|
| `withdrawn_volume` | captação bruta: o que saiu dos mananciais de nível fixo |
| `process_volume`, `export_volume`, `loss_volume` | volume recebido pelas demandas declaradas em `water_uses` |
| `treated_volume` | captação bruta − água de processo |
| `requested_volume`, `served_volume`, `deficit_volume`, `service` | só o consumo |
| `river_supply_volume`, `well_supply_volume` | volume retirado pela rede em rios e em poços |
| `river_downstream_volume` | volume que passa pelas captações mais a jusante |
| `river_below_remaining` | dias em que a vazão que passa por alguma captação é menor que a declarada para permanecer |
| `pump_energy` | potência hidráulica ÷ rendimento informado, em kWh |
| `interruption` | equivalente: horas em que o nó recebeu menos de 5% do solicitado, ponderadas pelo volume solicitado |
| `longest_interruption` | a mais longa de um único nó. Intervalo sem demanda não soma nem interrompe a contagem |
| `full_interruption` | horas com todos os nós de consumo do sistema (ou setor) interrompidos ao mesmo tempo |
| `balance` | captação − entregue a todos os usos − emissores − variação dos reservatórios = resíduo, por período |

- A resolução da continuidade é o intervalo de saída (`resolution_s`). Uma falta mais curta reduz o volume entregue, mas não conta como interrupção.
- Interrupções são cortadas na fronteira do período. Uma falta das 22 h às 3 h soma 2 h em um dia e 3 h no outro.
- Todas as demandas de um nó recebem a mesma fração do que pedem.
- Demanda negativa é injeção: fica no balanço físico (`balance`), mas não entra em `requested_volume`, `served_volume`, `service` nem nas interrupções. Um nó com consumo e injeção misturados só aparece pelo saldo: separe-os em nós diferentes.
- Um intervalo de saída que atravessa a meia-noite (ou o início da semana ou do mês) é dividido na fronteira, na proporção do tempo. Isso é exato com vazão constante dentro do intervalo; com demanda que varia nele, alinhe o intervalo de saída ao dia. Volumes, níveis e pressão mínima são instantes e ficam no período que contém o fim do intervalo.
- A comparação só subtrai períodos que coincidem e avisa `mass_balance` quando uma das execuções tem intervalo fora da tolerância.

## Escala medida

`python bench/bench_engine.py`, servidor local, passo hidráulico de 15 min, 12 núcleos, Python 3.13.7. "Memória" é o pico do processo do servidor, sem o do motor.

| Rede | Nós | Instantes | Clientes | Cálculo | 1º lote | Tudo | Só pressão e vazão | Sem valores | Memória | Mapa | Resumo | Retomada | Disco |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Net3 | 97 | 97 | 1 | 0,2 s | 0,8 s | 14 MB | 3 MB | 0,1 MB | 69 MB | 17 ms | 153 ms | 9 ms | 5 MB |
| ky4 | 964 | 97 | 1 | 1,6 s | 0,9 s | 141 MB | 29 MB | 0,1 MB | 76 MB | 16 ms | 101 ms | 21 ms | 13 MB |
| ky4, 10 clientes | 964 | 97 | 10 | 1,8 s | 0,9 s | 141 MB | 29 MB | 0,1 MB | 158 MB | 16 ms | 97 ms | 25 ms | 29 MB |
| Net6 | 3.356 | 97 | 1 | 7,3 s | 1,0 s | 495 MB | 102 MB | 0,3 MB | 90 MB | 41 ms | 337 ms | 13 ms | 39 MB |
| malha 100 × 100 | 10.001 | 25 | 1 | 11,2 s | 2,7 s | 399 MB | 88 MB | 0,2 MB | 110 MB | 30 ms | 132 ms | 40 ms | 42 MB |
| ky4, 30 dias | 964 | 721 | 1 | 33,0 s | 0,9 s | 1.048 MB | 215 MB | 1,0 MB | 82 MB | 12 ms | 202 ms | 4 ms | 74 MB |

- O cálculo roda em processos próprios. Antes, com 10 clientes recebendo tudo, a rede de 964 nós passava de 2,5 s para 23 s; agora fica em 1,8 s.
- O número de execuções e os valores não mudam com o número de clientes nem com o tamanho da página.
- Transmitir tudo é o gargalo em redes grandes. Peça só as variáveis exibidas (`variable=pressure&variable=flow`) ou use `values=false` e leia `/instant` quando o instante for anunciado.
- Não foi medido: redes acima de 10 mil nós, rede externa e várias execuções simultâneas.

## Limites conhecidos

- Não calcula qualidade da água.
- Mananciais, rios e poços: passo diário e tomada por válvula FCV. A chuva não é convertida em vazão.
- O acoplamento foi verificado só no Windows.
- O limite de um dia é uma vazão média. Perto do volume mínimo, ele também corta o pico do dia, mesmo quando o volume diário bastaria.
- O cálculo roda em até 2 processos, com 50 execuções na fila. Se um deles cair, as execuções em andamento e na fila falham com `engine_process`; o servidor continua e aceita novas. Use um processo de servidor por arquivo SQLite.
- Não há rota para apagar execuções; o arquivo cresce cerca de 6 MB a cada 2.881 instantes de uma rede de 6 nós.
- Reduzir `output_interval_s` abaixo de `hydraulic_step_s` também reduz o passo de cálculo do EPANET.
- No `.inp`, as opções que leem ou gravam arquivos (`HYDRAULICS`, `MAP`, seção `[REPORT]`) são ignoradas.
