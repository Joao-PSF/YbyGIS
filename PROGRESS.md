# YbyGIS — progresso

Motor modular de simulação hídrica e hidráulica, com Web, QGIS e ArcGIS como clientes da mesma API. Branch `motor-modular`, atualizado em
17/12/2026. Motor e API: [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md). Conectores: [docs/CONECTORES.md](docs/CONECTORES.md). Auditoria:
[docs/AUDITORIA_P0.md](docs/AUDITORIA_P0.md). O registro do estudo de caso retirado está no histórico do Git.

| Etapa | Estado | Prova ou pendência |
|---|---|---|
| P0 Auditoria | feita em parte | matriz de decisões por área; remoções pendentes abaixo |
| P1.1 Motor e linha de comando | aceite cumprido | roda só com a biblioteca padrão, pydantic e o EPANET (`test_runs_in_a_clean_environment`) |
| P1.2 API e resultados incrementais | aceite cumprido | `backend/examples/cliente.py`: 30 dias, 2.881 instantes; retomada, histórico, exportação e linha de comando iguais |
| P1.3 Cliente independente e QGIS | aceite cumprido | 11 verificações no QGIS 3.40.12 e no 3.44.4 |
| P1.3 ArcGIS Pro | **integração nativa pendente** | adaptador e teste de contrato prontos; falta licença |
| P1.4 Web como cliente e retirada da demonstração | feita | verificação e ressalvas abaixo |
| P2 Consistência física, escala e confiabilidade | aceite cumprido | seção abaixo |
| P3 Ribasim: um manancial, uma tomada, um uso concorrente | aceite cumprido | seção abaixo |
| P3.1 Mananciais interligados e transferências | testes de aceite cumpridos | seção abaixo |
| P3.2 Rios, falhas de captação e poços | testes de aceite cumpridos | seção abaixo |
| P3.3 Acoplamento temporal e validação de engenharia | aceite cumprido com dados sintéticos | seção abaixo |
| P4.1 Crateús | modelo implementado; não validado hidrologicamente | Carnaubal: 2014 e 2026 dentro dos critérios, 2012–2013 fora em duas datas e no erro abaixo de 10%; Batalhão: pendente, sem critério fixado antes; trecho ago/2013–mai/2014 não testado. Cenários de 2027: 365 dias, mesmo estado em 01/01, 12 climas × 3 operações, percentual da meta de captação bruta (não atendimento urbano), avisos de qualidade na tabela. O teste de regressão só repete números, não valida. Revisão externa de 17/12/2026 aplicada. Rede urbana bloqueada: [studies/crateus](studies/crateus/README.md) |
| P4.2 a P4.8, P5 | não iniciadas | um município por vez |

**Referências numéricas do motor:** fórmula de Hazen-Williams à mão (2 mm de carga); Net1 e Net3 da EPA × WNTR por 24 h (0,01 m e 0,05 L/s);
rede sintética × cálculo do cadastro.

**Tempo medido nesta máquina (24 h, passo e saída de 15 min, sem gravação):** Net3 (97 nós) 0,07 s; ky4 (964 nós) 0,7 s; Net6 (3.356 nós) 3,7 s.

## P3.3 — acoplamento no tempo e validação

Método, falhas e limites: [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md#acoplamento-no-tempo). Motores: EPANET 2.2, Ribasim 2026.2.0; tolerância de massa de 1% por intervalo.

**Caso de referência** (`backend/examples/referencia_acoplada.json`, sintético, 20 dias) × cálculo independente (rede pelo simulador em Python do WNTR 1.5.0; lago e rio por conta à parte):

| Grandeza | Motor | Independente |
|---|---|---|
| Captado no lago | 14.342 m³ | 14.342 m³ |
| Captado no rio | 6.739 m³ | 6.739 m³ |
| Entregue ao setor 1 | 12.582 m³ | 12.668 m³ |
| Entregue ao setor 2 | 8.151 m³ | 8.103 m³ |
| Dias em que cada limite começa e termina | iguais | iguais |

A diferença nos setores (0,7% e 0,6%) está só nos dias de falta, quando a bomba liga e desliga várias vezes; os dois calculam instantes diferentes.

| Verificação em `test_reference.py` | Resultado |
|---|---|
| Balanço do conjunto, por dia | resíduo menor que 0,1% do captado; no total, 0,05 m³ |
| Mesma entrada, duas execuções | tabelas idênticas |
| Saída a cada 15 min, 1 h ou 3 h | volumes iguais; o rodízio de 7 h aparece inteiro até 1 h e parcial em 3 h |
| Passo hidráulico de 15 min × 1 min | diferença menor que 0,5% |
| Troca por dia, a cada 6 h e a cada 1 h | fecha nos três; a regra age mais cedo com troca mais curta |
| Nenhuma fonte | entrega só o que os tanques guardavam; depois, 24 h de interrupção por dia |
| Demanda zero e demanda × 4 | sem intervalo fora da tolerância |
| Duas execuções em sequência | iguais a uma, levando tanques e situação das ligações |
| Sem convergência; água voltando para a fonte | marcada ou recusada |

**Encontrado no caminho**
- Com o tanque cheio, a água do lago voltava pela FCV para o rio. A execução só marcava o dia; agora para e explica.
- Com um tanque cheio, o cálculo podia seguir de segundo em segundo por horas (35 s em 5 dias). O passo curto agora só é usado quando evita pelo menos 1 litro de erro.
- A tela não avisava intervalos sem convergência. Agora avisa.

**Não verificado:** nenhum sistema real. Esta validação prova que o cálculo está certo, não que representa uma cidade: isso depende das medições da P4. Também não foram vistos Linux, celular e modo público.

## P3.2 — rios, falhas de captação e poços

Contrato, contas e limites: [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md#rios-e-poços). Cálculo em `ybygis_engine/river.py`, com a rede no EPANET 2.2. Não usa o Ribasim: aqui não há volume armazenado.

| Caso pedido no roteiro | Teste em `test_river.py` |
|---|---|
| Vazão insuficiente | 1 m³/s, com 0,990 a permanecer e 0,004 de outro uso: 6 L/s para uma rede que pede 10; atendimento de 60% |
| Vazão suficiente e nível abaixo do mínimo | balsa com 1,4 m onde precisa de 1,5: para, com 5 m³/s passando |
| Captação normal acima do limite | capacidade das bombas, sem restrição de vazão ou nível |
| Nova bomba ou balsa em outro lugar | 0, 15 e 19 L/s em três dias; bombas novas não passam da vazão do rio |
| Fonte alternativa | poço de 20 L/s instalados e 6 sustentáveis, a partir da sua data |
| Retorno do nível | para abaixo de 101,0 e só volta em 101,3 |
| Perda de pressão | menos água produzida baixa a pressão na rede |
| Causa sem evidência | só paradas declaradas têm causa; empate entre limites recebe `several` |

**Outras verificações:** 300 sequências aleatórias de até 5 captações no mesmo rio: a retirada nunca avança sobre a vazão a permanecer. Um rio e um açude na mesma rede
fecham com o volume que o EPANET retirou. Execuções salvas nas etapas anteriores (7) abrem com os mesmos números.

**Reaproveitado:** válvula de captação, troca diária com a rede, períodos, comparação, conector e painéis da P3.1.

**Navegador:** rio, balsa e poço incluídos pelos formulários em projeto demonstrativo; 10 dias com 4 parados por nível (60%) e, com o poço a partir do sexto dia, 78%. Igual à conta à mão.

**Não verificado:** séries e curvas-chave reais, Linux, celular, modo público, tema escuro das telas novas e as colunas novas no QGIS e no ArcGIS.

## P3.1 — mananciais interligados

Contrato, ordem de uso da água e limites: [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md#mananciais-interligados).

| Caso pedido no roteiro | Teste |
|---|---|
| Sem recarga; mínimo antes de esvaziar; sangria; fechamento e recuperação da captação | `test_source.py` |
| Transferência com limite e perda | 25 L/s por dia: 2.160 m³ enviados, 216 perdidos, 1.944 recebidos |
| Origem restrita | só os 1.000 m³ acima do mínimo saem |
| Adutora indisponível, obra planejada, parada e retorno | `test_a_pipeline_works_only_when_it_exists_and_in_its_periods` |
| Duas fontes na mesma ETA, com a rede calculada pelo EPANET | uma fonte para, a outra chega à capacidade e o atendimento cai a 2/3 |
| Competição entre usos e transferências | as duas prioridades, na captação e na transferência |
| Balanço por dia e acumulado | cada manancial, cada transferência e a soma, a 0,01 m³ |
| Conferência independente | 40 dias, 3 mananciais e 2 transferências contra uma conta à parte: menos de 2 m³ por dia |

**Reaproveitado:** Ribasim em um processo por execução, válvula de captação, indicadores, comparação e vínculo com o cadastro. O cadastro já tinha ligações do tipo transferência, que agora chegam ao motor.

**Resultados antigos:** abrem com os mesmos números, e o hash das entradas já salvas não muda.

**Mudou no caminho:** a entrada passou a ser recusada quando a rede tem um caminho do manancial até o consumo sem passar pela válvula da captação. Antes, o limite seria contornado sem aviso.

**Não verificado:** dados observados, Linux, celular e modo público. Nenhuma curva, capacidade ou regra real foi cadastrada.

## P3 — manancial acoplado pelo Ribasim

Contrato, método, variáveis e custos: [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md#manancial-acoplado).

**Motores:** Ribasim 2026.2.0 (pacote oficial do GitHub, SHA-256 conferido, fora do repositório) e EPANET 2.2. O balanço em Python continua como referência.

| Verificação | Resultado |
|---|---|
| Balanço com afluência, evaporação, rede e outro uso | igual à conta à mão, dentro da precisão do EPANET (0,1% da vazão) |
| Ribasim × balanço em Python, 60 dias, curva de 3 trechos | menos de 1 m³ até o volume mudar de trecho; depois, 0,009 hm³, abaixo do limite de 0,018 explicado pela área do início do dia na referência |
| Manancial do cadastro sintético pelos dois caminhos, 3 dias | diferença menor que 2 m³ |
| Retirada no EPANET × no Ribasim | diferença menor que 0,001 m³ |
| Restrição, mínimo operacional, retorno da captação, vertimento, prioridade | `tests_engine/test_source.py` |
| Uma execução de 6 dias × duas de 3 | iguais |
| Linha de comando × motor × API, e leitura retomada pelo cursor | iguais |
| Queda do processo do Ribasim no meio | execução falha com os dias anteriores salvos |

**Encontrado no caminho:** só com cota e volume, o Ribasim deduz uma área variável em cada trecho, e o volume se afastava 1,15 hm³ da referência em 60 dias. A área passou a ser informada por trecho.

**Não verificado:** Linux e o servidor de produção, que não tem o Ribasim; dados observados.

## P2 — defeitos da auditoria e o que foi encontrado

| Item | Situação |
|---|---|
| Correção de massa depois de contar as interrupções | saiu com o cálculo anual na P1.4. No motor, entrega e interrupção vêm da mesma série |
| Extensão ignora o limite operacional da captação | **havia outro erro no balanço do cadastro:** se a referência era cruzada durante a rodada, a extensão restringia a captação duas vezes (0,0039 em vez de 0,006 hm³/dia no teste). Corrigido |
| Rateio 35/65 das perdas | saiu na P1.4. Agora um rateio entra como `water_uses` com natureza `hipotese`, mostrada ao lado do valor |
| Atendimento incluía as perdas do modelo | corrigido para modelos que identificam as perdas. Na bacia sintética, 11.250 m³ "entregues" eram 7.362 de consumo e 3.888 de perdas |

**Aceite:** `tests_engine/test_consistency.py` cobre, com conta à mão, fonte fechada, tanque vazio, retorno da fonte, falta de 30 min, períodos
diferentes e as três interrupções; `tests/test_reservoir.py`, a passagem pelo limite na extensão. Menor captação por falta de água
aparece com a entrega e o déficit, sem rótulo.

**Escala:** de 97 a 10 mil nós, em [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md#escala-medida). O cálculo passou para processos próprios.

**Resultados antigos:** execuções gravadas na P1.4 abrem com os mesmos números, e o hash das entradas já salvas não muda.
Cenários do cadastro calculados antes mostram a extensão antiga até serem executados de novo.

**Limites:** os setores só podem ser definidos pelo cadastro ou pela entrada JSON. Não foram medidas redes acima de 10 mil nós nem várias execuções simultâneas.

## P1.4 — o que mudou

- **Projetos:** a primeira visita abre o seletor (abrir, criar, importar). Nenhum sistema é escolhido, carregado ou calculado sozinho.
- **Simulação no mapa:** barra com sistema, cenário, intervalo, execução e estado; configuração à esquerda, elemento à direita, resultados e comparação embaixo.
- **Uma execução por conjunto de entradas:** repetir as mesmas entradas devolve a execução existente. Navegar, comparar e exportar não calculam.
- **Comparação:** Base, Alternativa e Δ (alternativa − base), com as entradas que mudaram.
- **Retirados:** o estudo de caso anual (código, dados, rotas, testes e capturas), o assistente e os textos de conclusão da interface, do relatório e da API.
- **Cenários do cadastro:** continuam, em seção própria. O balanço do manancial lê os campos do ativo cadastrado.

## P1.4 — verificação

| O quê | Resultado |
|---|---|
| Testes do backend com PostGIS | 86 passaram em 53 s (antes: 93 em 13 min 24 s, com o caso retirado) |
| Testes do motor e da API | 51 passaram |
| Testes do Web | 39 passaram |
| Ciclo base → demanda × 2 → volta à base | 2 execuções; nenhuma ao navegar ou comparar |
| Ciclo de 24 h, entregue ÷ solicitado | base 100%; demanda × 2: 13.675 de 22.501 m³, 60,8% |
| Navegador limpo e com a memória da versão antiga | os dois abrem no seletor, sem requisição ao caso retirado |
| Pacote inicial do Web | 2.502 kB → 1.868 kB (712 → 523 kB com gzip) |

**Não verificado:** modo público somente leitura, larguras de celular e o conteúdo do CSV baixado pela tela (a exportação da API tem teste).

## Pendências

- ArcGIS Pro: homologar no programa nativo.
- Banco de produção: as linhas que a versão antiga gravou (sistema `quixada`) continuam lá e dependem de autorização. No banco local foram apagadas em 16/12/2026.
- Remoções previstas na auditoria e não feitas: partes comerciais de Ativos, fachadas, inundação e CBERS/NDVI.
