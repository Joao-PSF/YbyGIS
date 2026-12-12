# YbyGIS — documentação completa

**Plataforma geográfica para segurança hídrica e abastecimento de água** — trilha Meio Ambiente & Economia Verde (HackBrazil, 30/11/2026). Protótipo sem login; o mapa é o centro de tudo.

> **Atualização de 12/12/2026:** o estudo de caso Italuís/MA foi **removido** (código, dados e cenários); Quixadá/CE é o único estudo. As seções abaixo que citam o Italuís são **registro histórico** do desenvolvimento. A simulação **El Niño 2027** e a auditoria do atendimento estão em [PROGRESS.md](../PROGRESS.md). Ponto de restauração da versão anterior: tag `restore/pre-elnino-2027`.

## O que é

O YbyGIS liga, num mesmo mapa, o **manancial**, a **captação**, o **tratamento**, a **reservação**, a **rede** e os **consumidores**, e calcula o que acontece com cada um quando muda a água disponível ou a forma de operar.

## O problema ambiental

No semiárido, a água de um açude atende ao mesmo tempo o abastecimento humano, outros usuários e as liberações a jusante. Quando falta água, a resposta mais comum é captar mais, o que aumenta a pressão sobre o manancial. Uma parte grande da água captada não chega a ninguém: em Quixadá, as **perdas reais declaradas são 39,4% da produção** (SINISA 2024).

## A proposta

Mostrar, com números verificáveis, que **melhorar o abastecimento não exige necessariamente captar mais água**. Para cada alternativa, o YbyGIS calcula:
- a água captada;
- a água entregue aos consumidores;
- a água perdida na rede;
- o volume final do açude.

Uma regra determinística diz se houve **economia real de água no manancial** ou apenas desabastecimento.

## Funcionalidades principais

- **Simulação hidráulica EPANET 2.2** (WNTR):
  - pressões, vazões, níveis e demanda dependente da pressão;
  - períodos de 24 h, 72 h, 7 e 30 dias;
  - linha do tempo com "1ª falha" e "pior instante";
  - verificação de massa de cada execução (fontes − variação dos tanques = água nos nós; mais de 3% de diferença invalida o resultado).
- **Balanço hídrico diário do açude, acoplado ao EPANET:**
  - a retirada calculada pela rede alimenta o volume do açude;
  - o volume abaixo de uma referência restringe a captação.
- **Indicadores ambientais:**
  - armazenamento e autonomia condicional;
  - saídas por componente;
  - margem para outros usos;
  - economia **potencial** (perdas a menos), **efetiva** (captação a menos) e **benefício no armazenamento**.
- **Território:**
  - matrículas sintéticas junto às ruas (OSM), ligadas a setor e nó;
  - gravidade por duração e volume;
  - camadas por cenário, comparação no mapa e relatório imprimível.
- **Estudo de caso:** Quixadá/CE (o Italuís/MA foi removido em 12/12/2026). Ativos, matrículas, modelos, cenários e camadas são separados por sistema, de modo que outras cidades podem ser cadastradas.

## Estudo de caso: Quixadá/CE

| Dado | Fonte | Natureza |
|---|---|---|
| Quixadá: 21.833 ligações ativas (99,96% hidrometradas), 51.564 habitantes atendidos; produção de 4.354,25 mil m³ = consumo 2.355,78 + exportação 133,67 + autorizado não faturado 148,78 + perdas reais 1.716,02 (fecha em 0,00) | SINISA 2024 (planilhas oficiais, retificação 25/05/2026) | declarado, ano-base 2024 |
| ETA Quixadá: 166,7 L/s nominais (manancial não declarado; coordenada possivelmente trocada com a ETA Juatama, sinalizada) | SINISA 2024 (UTAs) | declarado |
| Açude Pedras Brancas: 434,04 hm³; série diária 2002–2026 (73,08 hm³, 16,84% em 30/11/2026) | ANA SAR, reservatório 12323 | observado |
| Evaporação equivalente de 4,42 mm/dia e outras saídas de 0,049 hm³/dia (regressão nos meses secos até 2019; teste retrospectivo 2020–2025 com erro de 0,8 a 4,8 hm³) | derivado da série ANA | derivado — balanço parcial |
| Ruas, bairros, espelho d'água e captação flutuante | OpenStreetMap | geometria; açude e captação identificados por localização |
| Rede, cotas, diâmetros, bombas e setores; referência operacional de 5%; captação restrita a 60% abaixo dela | — | **hipótese demonstrativa** |
| 21.833 matrículas | geradas pelo YbyGIS | **sintéticas** (não são clientes reais) |

Todos os dados da demonstração estão no próprio projeto (`backend/data/`, 1,4 MB para Quixadá). Só o mapa base e camadas oficiais opcionais dependem de serviços externos.

### Resultados definitivos (modelo `quixada-demo` v4, método de cálculo c2, executados em 30/11/2026, noite)

**Método:**
- Passo calculado de 1 min em todas as durações.
- Acoplamento iterativo com o açude: a captação é restringida a partir do dia em que o volume cruza a referência no balanço com as retiradas do EPANET.

**Definições das colunas:**
- **Captada:** água bruta tirada do açude. Nenhum cenário canônico tem perda no tratamento, então é igual à água que o EPANET leva à ETA.
- **Entregue:** água que chega aos consumidores.
- **Perdas:** perdas reais na distribuição.
- **Massa:** erro de integração do período, em % e em m³.

**Volume inicial do açude:**
- A, E, F, G e H: 73,08 hm³ (observado no SAR);
- B e I: 5,2% (hipótese);
- C e D: 5,6% (hipótese).

| Cenário | Período | Atendimento | Captada (m³) | Entregue (m³) | Perdas (m³) | Não atendida (m³) | Pressão mín. | Açude no fim (hm³) | Dias abaixo da ref. | Matrículas com alerta (interrupção) | Massa |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A — referência | 7 d | 100% | 83.917 | 48.152 | 32.904 | 0 | 10,1 mca | 72,109 | 0 | 0 | 0,00% (3 m³) |
| B — armazenamento em 5,2% | 7 d | 100% | 83.927 | 48.152 | 32.904 | 0 | 10,1 mca | 21,920 | 0 | 0 | −0,01% (−8 m³) |
| C — estiagem prolongada (5,6%) | 30 d | 97,47% | 348.186 | 201.139 | 137.970 | 5.228 | < 0 (rede sem água) | 21,508 | 3 | 21.833 (21.833) | 0,16% (547 m³) |
| D5 — C com perdas −5% | 30 d | 97,60% | 341.720 | 201.411 | 131.266 | 4.955 | < 0 | 21,514 | 3 | 21.833 (21.833) | 0,14% (483 m³) |
| D10 — C com perdas −10% | 30 d | 97,73% | 335.222 | 201.675 | 124.506 | 4.691 | < 0 | 21,520 | 3 | 21.833 (0) | 0,15% (511 m³) |
| D15 — C com perdas −15% | 30 d | 97,88% | 328.891 | 201.991 | 117.773 | 4.376 | < 0 | 21,527 | 2 | 21.833 (0) | 0,12% (399 m³) |
| D — C com perdas −30% (longo prazo / sensibilidade) | 30 d | 98,94% | 311.351 | 204.188 | 97.844 | 2.178 | < 0 | 21,544 | 2 | 21.833 (0) | 0,06% (188 m³) |
| E — +2% a.a. por 5 anos | 7 d | 99,86% | 87.833 | 53.090 | 32.870 | 76 | < 0 (2,2 nó·h) | 72,106 | 0 | 21.833 (0) | 0,24% (206 m³) |
| F — E com bombas e ETA reforçadas | 7 d | 99,87% | 87.869 | 53.094 | 32.871 | 72 | < 0 (2,2 nó·h) | 72,106 | 0 | 21.833 (0) | 0,18% (158 m³) |
| G — crescimento, 30 dias | 30 d | 99,87% | 377.170 | 227.565 | 140.888 | 287 | < 0 | 68,918 | 0 | 21.833 (0) | 0,35% (1.333 m³) |
| H — G com perdas −30% | 30 d | 100% | 337.387 | 227.851 | 98.724 | 0 | 10,6 mca | 68,957 | 0 | 0 | −0,01% (−43 m³) |
| I — restrição e outros usos explícitos (5,2%, perdas −15%) | 30 d | 84,79% | 285.049 | 174.972 | 104.775 | 31.394 | < 0 | 20,155 | 20 | 21.833 (21.833) | 0,80% (2.274 m³) |

**Como ler as colunas:**
- **Pressão mínima "< 0":** a rede ficou sem água em algum trecho, e a pressão negativa é um valor calculado pelo EPANET, não físico. Nesses instantes a entrega é zero em todos os cenários.
- **"Matrículas com alerta":** conta qualquer nó com pressão abaixo de 10 mca ou entrega reduzida. Entre parênteses, as que têm interrupção (entrega abaixo de 5% por pelo menos 2% do período). Em E, F e G o alerta é de atenção ou crítico, sem interrupção; em C, D5 e I há interrupção.

**Cenários preservados, fora da tabela canônica:**
- **C\*:** é o C com o volume inicial do SAR (16,8%) e 10% de perda no tratamento, como foi editado às 21:19. Dá 100% de atendimento: 397.946 m³ de água bruta, 358.152 m³ produzidos e 39.794 m³ perdidos no tratamento.
- **I\*:** é o I com 12% de perda no tratamento e sem redução de perdas. Dá 76,05% de atendimento: 308.109 m³ de água bruta, 271.136 m³ produzidos e 36.973 m³ perdidos no tratamento. Antes da correção abaixo, dava 82,02%.
- Esses dois cenários **não são comparáveis** com D e com o I canônico, e a comparação avisa isso.

**Comparações** (mesmas condições iniciais; só muda a redução relativa das perdas físicas, entendida como a condição **depois** das intervenções):

| Comparação | Economia potencial (perdas a menos) | Economia efetiva (captação a menos) | Redução da captação | Benefício no açude | Atendimento | Entregue a mais |
|---|---|---|---|---|---|---|
| C × D5 (−5%) | 6.704 m³ | **6.466 m³** | 1,86% | +6.326 m³ | 97,47% → 97,60% | +272 m³ |
| C × D10 (−10%) | 13.464 m³ | **12.964 m³** | 3,72% | +12.703 m³ | 97,47% → 97,73% | +536 m³ |
| C × D15 (−15%) | 20.197 m³ | **19.295 m³** | 5,54% | +18.889 m³ | 97,47% → 97,88% | +852 m³ |
| C × D (−30%) | 40.126 m³ | **36.835 m³** | 10,58% | +36.016 m³ | 97,47% → 98,94% | +3.049 m³ |
| G × H (−30%) | 42.164 m³ | **39.783 m³** | 10,55% | +39.376 m³ | 99,87% → 100% | +286 m³ |
| E × F (reforço de produção) | 0 | −36 m³ (abaixo de 1%) | −0,04% | −37 m³ | 99,86% → 99,87% | +4 m³ |

**Leitura:**
- Todas as reduções de perdas dão **economia efetiva**: menos captação e atendimento igual ou melhor.
- A economia cresce quase em proporção à redução: cerca de 1.300 m³ por ponto percentual relativo em 30 dias.
- O reforço de bombas e ETA (E × F) não muda nada, porque o gargalo é a rede e a reservação.
- Nenhuma comparação tem ressalvas de comparabilidade.

**Acoplamento:**
- O D e o D15 precisaram de execuções extras.
- No D, a restrição passou do dia 28 para o 29, coerente com o cruzamento.
- O D15 está na fronteira, e o acoplamento oscila entre os dias 28 e 29. O resultado fica com a passada **conservadora** (restrição no dia 28, um dia antes do cruzamento) e registra o aviso "sem ponto fixo".

**O que é defensável:**
- As contas são verificadas: massa abaixo de 1% em todos os cenários, nenhuma água entregue sem pressão, nenhum tanque abaixo do mínimo, restrição coerente com o açude e comparações com as mesmas condições.
- A rede é **demonstrativa e não calibrada**. Os volumes valem como ordem de grandeza e como comparação entre alternativas na mesma rede, **não como previsão da operação real da CAGECE**.

### Auditoria dos resultados (relatório do cenário I, 30/11/2026, noite)

Os relatórios gerados às 21:22 mostravam C com 100% de atendimento, D com 98,5% e I com 82,02%. A auditoria reproduziu cada número antes de mudar o código.

| Possível problema | Causa identificada | Erro? | Correção | Evidência |
|---|---|---|---|---|
| C com 100% e D com 98,5% (antes 97,61% e 98,53%) | Os parâmetros salvos de C foram editados às 21:19: o C perdeu o volume inicial de 5,6% (passou a usar o último volume do SAR, 16,8%) e ganhou 10% de perda no tratamento. Com o açude cheio não há restrição, e C e D deixaram de ser comparáveis. Nada avisava disso. | **Sim**, de comparabilidade (não de cálculo) | C e I voltam à definição do estudo; as versões editadas foram preservadas como **C\*** e **I\***. A comparação agora lista todo parâmetro diferente e, à parte, as **condições do açude diferentes**. A perda no tratamento e as regras de restrição entram nas ressalvas. | O C canônico reproduz 97,61% (5 min); `test_regressions_of_the_scenario_audit` (item 5) |
| I: 288.842 m³ (hidráulico) × 328.229 m³ (ambiental) | O I editado tinha 12% de perda no tratamento: 288.842 ÷ 0,88 = 328.229. O EPANET leva à ETA a água que vira produção; a água bruta do açude inclui a perda. Não há dupla contagem, mas o relatório chamava os dois valores de "retirado do açude". | **Apresentação** | O resultado separa **água bruta retirada**, **água tratada produzida** e **perda no tratamento** (`reservoir.treatment`). O relatório, o card "Água captada" e o diagrama mostram as três. | Teste (item 1): produzida = EPANET; bruta = produzida ÷ 0,88 |
| −18 mca com "convergência sem avisos" | A rede fica sem água (o tanque da rede no mínimo e a captação restrita): o EPANET calcula uma carga abaixo da cota do nó. Isso é convergência numérica, não pressão física: o EPANET não representa ar nem escoamento parcialmente cheio. A PDD entrega **0 m³** nesses instantes. | **Apresentação** (modelo correto, leitura errada) | Pressão negativa passa a ser mostrada como "< 0 mca (rede sem água)". O relatório separa **convergência numérica**, **conservação de massa** e **validade física** (horas de pressão negativa e água entregue nelas). | `indicators.physical.deliveredAtNegativePressureM3 = 0` em todos os cenários; teste (item 4) |
| 109,04 h × 113,58 h | Mesmo critério e mesmos 36 nós, mas a tabela por setor lia o passo arredondado para 0,01 h (5 min = 0,08 h em vez de 0,0833 h): 4% a menos. | **Sim** (cálculo) | O agregado usa os tempos exatos. | As duas seções dão o mesmo valor; teste (item 2) |
| "43 nós de demanda" | O número era o de junções do modelo: 36 de consumo, exportação, ETA e passagem. | **Apresentação** | "43 junções, 36 de consumo". Os indicadores declaram `consumerNodes`. | Teste (item 4) |
| 21.833 matrículas em "possível interrupção" no I | Pelo critério declarado (entrega < 5% por pelo menos 2% do período), todos os nós ficam sem água em média 82 h, em blocos diários de até 4,5 h depois da restrição. É abastecimento **intermitente** em toda a cidade. | **Não** (resultado legítimo) | Abastecimento separa **interrupção**, **entrega parcial** e **só pressão baixa** (média por nó). | `duration.interruptionH/partialH/lowPressureOnlyH` |
| Restrição antecipada no acoplamento | O dia da restrição era estimado com a captação no limite (166,7 L/s). Quem retira menos (redução de perdas) cruzava a referência depois, mas era restringido no mesmo dia: o D era restringido no dia 28 e cruzava no 29. | **Sim** (acoplamento) | Acoplamento iterativo simples: se o balanço com as retiradas do EPANET cruza em outro dia, a execução se repete com esse dia (até 3 vezes). O resultado registra cada passada (`couplingPasses`). | D: dia 28/29 → 29/29; teste (item 3) |
| Massa e "água saindo do tanque no mínimo" | O nível dos tanques é exato (o EPANET o integra), mas as vazões são amostradas: a elevatória da ETA liga e desliga entre dois instantes. A diferença de massa do período é esse erro de amostragem: 2,23% a 5 min e 0,80% a 1 min no I. Nenhum tanque passa do nível mínimo, e a entrega abaixo de 0 mca é zero. | **Sim**, de precisão (não de física) | Passo calculado de **1 min** para todas as durações (antes 5 min para 7 e 30 dias). O erro aparece no relatório em m³ e em %. | Sensibilidade abaixo |
| Perda no tratamento sem efeito no atendimento (relatado depois da auditoria) | O limite da captação (166,7 L/s) era aplicado à água **produzida**. A perda só aumentava a água bruta (30%: 198 L/s de média numa captação de 166,7 L/s, fisicamente impossível). Valores acima de 30% falhavam só ao executar, e a tela continuava com o resultado anterior. | **Sim** (modelagem e validação) | A captação limita a **água bruta**: produção máxima = captação × (1 − perda), também na restrição. As condições do açude são validadas ao salvar, com mensagem clara (limite de 30%). | Agora o A (7 d) cai de 100% para 85,72% com 30% de perda e o C (30 d) de 97,47% para 81,98%; `test_treatment_loss_comes_out_of_the_intake_limit` |
| Resultados antigos parecendo atuais | Só mudanças no cadastro ou no modelo marcavam um resultado como desatualizado; mudança no **método de cálculo** não. | **Sim** | `CALC_VERSION` na versão esperada; os resultados antigos aparecem como "desatualizado: o método de cálculo mudou". | API |
| Relatório de Quixadá citando Italuís | Textos fixos no relatório e nas premissas do backend. | **Sim** (texto) | Textos por estudo; legenda da natureza dos dados (observado, declarado, derivado, hipótese, simulado, sintético); a premissa de poços só aparece quando há poço. | Relatório regenerado |

**Sensibilidade ao passo de cálculo** (I canônico, 30 dias):

| Passo | Atendimento | Erro de massa | Tempo |
|---|---|---|---|
| 15 min | 89,45% | 5,73% (seria invalidado) | 9 s |
| 5 min (antes) | 86,11% | 2,23% (6.355 m³) | 11 s |
| 2 min | 85,09% | 1,12% (3.192 m³) | 12 s |
| **1 min (agora)** | **84,79%** | **0,80% (2.273 m³)** | 28 s |

No C, a 5 min e a 1 min, o atendimento é 97,61% e 97,47%; no D, 98,53% e 98,39% (antes da correção do acoplamento).

**Reexecução:**
- Os cenários de Quixadá (A–I, D5, D10, D15, C\* e I\*) e os 14 de Italuís foram reexecutados com o método c2.
- Italuís segue isolado: as mesmas 14 simulações, sem nenhum cenário de Quixadá. Com o passo de 1 min, o C passou de 75,6% para 74,5% e o D, de 88,7% para 88,1%.
- Um 30 dias leva de 17 a 23 s pela API (antes, de 6 a 10 s). Com uma passada extra do acoplamento, o D e o D15 levam de 22 a 23 s.

**Limitações que continuam:**
- A rede não é calibrada.
- O erro de amostragem (até 0,8%) continua porque o EPANET só entrega as vazões nos instantes de relatório.
- O acoplamento é diário e pode oscilar na fronteira: nesse caso o resultado fica com a passada conservadora e registra o aviso.
- A perda no tratamento é uma hipótese; o SINISA não a declara.
- O nível do açude fica fixo durante a execução hidráulica.

**Por que valores anteriores (antes desta auditoria) eram diferentes:**

| Valor anterior (C × D) | Causa | Correção |
|---|---|---|
| 38.100 m³ (modelo v1) | a exportação de água desligava da rede quando a elevatória parava | exportação ligada ao tanque da ETA (v2) |
| 37.200 e 40.000 m³ | a retirada era guardada com resolução de 100 m³ | resolução de 1 m³ |
| — (modelo v2) | com a captação restrita, o controle que religava a elevatória brigava com o que a desligava; o EPANET reportava saída de um tanque vazio (no I, 82.899 m³ "saindo" do tanque da ETA para 302 m³ de queda de nível). A continuidade instantânea do solver passava e o resultado parecia válido: o I tinha 96,85% de atendimento e o C, 99,34% | religamento só com o tanque da ETA acima de 1,5 m e parada abaixo de 0,8 m (v3/v4); verificação de massa do período, que invalida diferenças acima de 3% |

### Painéis de resultados (redesenho de 30/11/2026)

Esse redesenho mudou só a apresentação. Os números atuais são os da auditoria (ver "Resultados definitivos" e "Auditoria dos resultados").

**Resultado de um cenário.** A linha do tempo fica sempre no topo da janela, com o instante exibido no mapa, os botões ‹ › e os atalhos "1ª falha" e "pior instante". Abaixo dela, quatro abas:

| Aba | O que mostra |
|---|---|
| **Resumo** | Conclusão em uma linha e seis indicadores: demanda atendida, água captada, água entregue, perdas físicas, matrículas em alerta e manancial no fim. Também o caminho da água em números, as matrículas por gravidade e a demanda requerida × atendida. |
| **Ambiental** | Diagrama do caminho da água (açude → captação → tratamento → distribuição → consumidores), armazenamento simulado com a referência operacional, captação diária com os dias restritos destacados e alertas do manancial. |
| **Hidráulica** | Pressão mínima, nós abaixo de 10 mca, série de pressão ou nível no período, quando e onde falhou, reservatórios, bombas, adutoras, pressões por setor, cores do mapa e a seção "Modelo e execução". |
| **Abastecimento** | Demanda não atendida, duração das falhas, matrículas por gravidade, tabela de setores, atendimento por dia, projeção e inundação, quando houver. |

**Comparação de cenários.** No topo ficam a conclusão automática e seis cards com o valor da base, o da alternativa e a diferença: economia de água, redução da captação, perdas evitadas, benefício no armazenamento, demanda atendida e água adicional entregue. Logo abaixo, o modo do mapa (base, alternativa ou diferenças). Depois vêm as abas:
- **Ambiental:** barras na mesma escala e os dois caminhos da água lado a lado, também na mesma escala.
- **Abastecimento:** tabela de indicadores e setores.
- **Ativos.**

As conclusões vêm da regra determinística do backend:

| Situação | Conclusão |
|---|---|
| Captação cai mais de 1%, a água entregue não diminui e o atendimento melhora | "Menos captação, melhor abastecimento." |
| Captação cai mais de 1% e a água entregue não diminui | "Economia de água sem reduzir o atendimento." |
| Captação cai, mas com menos água entregue (desabastecimento, nunca contado como economia) | "Menor captação, mas com redução do atendimento." |
| Perdas menores com a mesma captação | "Menos perdas, mesma captação." |
| Captação muda menos de 1% | "Intervenção sem benefício significativo." |

Os critérios e as definições de economia potencial, economia efetiva e benefício no armazenamento ficam no botão (?) ao lado da conclusão. Italuís não tem balanço de açude, então a comparação mostra atendimento, déficit, matrículas, perdas e pressão, e diz que a economia no manancial não é calculada.

**Interação:**
- Cada janela pode ser minimizada (fica só o cabeçalho, para ver o mapa), restaurada ou expandida.
- Na visão expandida, as seções ficam em colunas e os diagramas das duas alternativas aparecem lado a lado.
- O botão (?) abre a explicação ao passar o mouse e também ao tocar ou clicar, e fecha com Esc ou com um toque fora dele.
- Os avisos essenciais continuam visíveis em uma linha: DEMONSTRATIVO · NÃO CALIBRADO, RESULTADO NÃO VALIDADO e DESATUALIZADO.

**Caminho da água (diagrama):**
- A largura de cada faixa é proporcional ao volume do período, a partir dos resultados armazenados.
- O resíduo numérico do balanço (a diferença de massa da execução) e os componentes não modelados aparecem escritos e nunca como fluxo inventado. Um exemplo de componente não modelado é a perda no tratamento.
- "Exportação/outros" é a demanda dos nós fora dos setores, como a exportação declarada no SINISA.

**Formatação e cores:**
- Os números seguem o padrão brasileiro: m³ sem casas decimais, % com uma ou duas, hm³ com três, mca e L/s com uma.
- Cada cor tem um único significado:
  - azul para água, captação e infraestrutura;
  - verde para economia, melhoria e atendimento adequado;
  - amarelo para atenção;
  - vermelho para perdas, déficit e situação crítica;
  - cinza para informação secundária.
- Nas diferenças entre setores, "melhorou" passou de azul para verde.

**Mapa:**
- Drenagem (raster da ANA e linhas), bacias e rótulos de rios ficam mais transparentes por padrão. O controle de opacidade e a ativação manual de todas as camadas continuam em Camadas.
- Os rótulos das diferenças entre setores não se sobrepõem mais, e os rótulos dos ativos crescem com o zoom.
- As adutoras do estudo ficam mais largas que a rede.
- Nos cenários de Quixadá, o açude mostra o armazenamento no fim do período ("fim: 5% (21,51 hm³)"). O contorno fica laranja quando o volume termina abaixo da referência operacional.

**Capturas antes e depois:** ficam em [docs/capturas/antes](capturas/antes) e [docs/capturas/depois](capturas/depois).
- Resultado de C nas abas Resumo e Ambiental (expandida).
- Comparação C × D: normal, expandida e com o caminho da água.
- Botão (?) aberto.
- Tema claro.
- E × F em 1024 × 680.
- Comparação de Italuís.

### Como executar

```powershell
docker compose up -d db
cd backend; .venv\Scripts\alembic upgrade head; .venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Em outro terminal, na raiz:

```powershell
npm run build; npm run preview
```

O app fica em http://localhost:4173. Para desenvolvimento, use `npm run dev` (porta 5173). A primeira abertura carrega Quixadá sozinha, criando o estudo em cerca de 35 s na primeira vez. Os cenários (A–I e D5, D10, D15) ficam salvos; o botão **"Cenários A–I de Quixadá"** cria os que faltam e reexecuta só os desatualizados, sem duplicar.

**Modo público:** `YBY_MODE=publico` deixa a API somente leitura. Ver "Disponibilidade e segurança".

### Roteiro de demonstração (cerca de 5 min)

1. **0:00** — Abra o app: Quixadá carrega sozinho. No mapa aparecem o Açude Pedras Brancas, a captação flutuante, a ETA, as adutoras, os 4 setores e a rede.
2. **0:40** — Clique no açude: 73,08 hm³ (16,8%), série da ANA desde 2002, evaporação derivada e teste retrospectivo. Em Ativos › ETA, veja os dados do SINISA e o alerta de coordenadas.
3. **1:30** — Abra Simulações: os nove cenários já estão calculados. Abra **C** (estiagem de 30 dias com o açude em 5,6%):
   - na aba Resumo: 97,5% da demanda atendida, 348.186 m³ captados, 137.970 m³ perdidos, 21.833 matrículas em alerta e o açude em 21,508 hm³ no fim;
   - na aba Ambiental (expanda a janela): o caminho da água mostra que **o abastecimento é a menor saída do açude** (cerca de 0,35 hm³ contra cerca de 0,99 hm³ de evaporação e 1,46 hm³ de outros usos e liberações); há 3 dias abaixo da referência.
4. **2:30** — Na linha do tempo, clique em "pior instante" (dia 28, 19:00, quando a captação fica restrita): setores e matrículas em alerta no mapa.
5. **3:10** — Abra **D15** (redução de 15% das perdas, conservadora) e clique em "Comparar no mapa": 19.295 m³ a menos captados (−5,54%), atendimento de 97,47% para 97,88% e 18.889 m³ a mais no açude. Mostre o **D** (−30%, longo prazo) como sensibilidade: 36.835 m³. O (?) da conclusão mostra os critérios.
6. **3:50** — Compare **G × H** (crescimento de 5 anos: 39.133 m³ economizados, pressão de volta acima de 10 mca) e **E × F**: reforçar bombas e ETA não muda nada.
7. **4:30** — Gere o relatório. Recarregue a página: os cenários continuam lá. Alterne para Italuís (MA) e volte: cada estudo mantém seus dados.

### Limitações principais

- A rede de Quixadá é **demonstrativa e não calibrada** (sem cadastro de rede, cotas ou bombas da CAGECE).
- Não há afluência observada, curva cota–área oficial, alocações negociadas nem regras de liberação cadastradas.
- Os dados do SINISA são de 2024 (declarados); o SAR vai até a última medição.
- O YbyGIS **não calcula** efeitos ecológicos, qualidade da água ou recuperação de ecossistemas: mostra pressões hídricas e a necessidade de investigação.

---

# Documentação técnica e histórico das etapas

As seções abaixo registram como cada parte foi construída e validada, em ordem cronológica. Os nomes de menus e os números das etapas antigas podem ter mudado depois:
- "Operações e Comercial" é hoje **Ativos**;
- "Análises Integradas" é hoje **Simulações**;
- o botão "Estudo Italuís" virou o seletor **Quixadá (CE) / Italuís (MA)**.

**O estado atual e os resultados definitivos são os desta página, acima.**

## Como rodar

```powershell
docker compose up -d db                      # PostGIS na porta 5433 (limite de 512 MB de RAM)
cd backend
python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\alembic upgrade head           # cria/atualiza o esquema (migrações 0001–0006)
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Em outro terminal, na raiz:

```powershell
npm install
npm run dev        # http://localhost:5173 (o Vite encaminha /api para :8000)
```

- **Documentação da API:** http://localhost:8000/docs
- **Testes:**
  - frontend: `npm test`;
  - backend: `backend\.venv\Scripts\python -m pytest`, que usa um banco próprio, `ybygis_test`, no mesmo contêiner.
- **Build:** `npm run build`. Depois, `npm run preview` serve o build na porta 4173, também com proxy para a API.
- **`.env.local` (opcional, só nesta máquina):** com `VITE_CBERS_TILE_HOSTS=http://localhost:8000/api,http://127.0.0.1:8000/api`, os tiles CBERS-4A são pedidos à API por dois nomes de host. Veja “Desempenho das imagens”.

## Onde ficam os dados

| No servidor (PostgreSQL/PostGIS) | No navegador (IndexedDB/localStorage) |
| --- | --- |
| Zonas (polígonos, nome, cor, revisão) | Tema, mapa base, última visualização |
| Zonas excluídas (marcas de exclusão) | Cópia do projeto para uso sem servidor |
| Bases de imóveis e todos os registros | Alterações e exclusões ainda não confirmadas pelo servidor |
| Camadas GeoJSON (feições em PostGIS) | Cópia intacta do projeto anterior ao servidor |
| Ordem, visibilidade e estilo das camadas; visualização inicial | Metadados das bases (sem os registros) |

O navegador recebe só o que está na tela:

- os pontos chegam como vector tiles (MVT) do PostGIS;
- indicadores, a lista de imóveis da zona (300 por vez), a ficha e a pesquisa por matrícula são consultas ao servidor.

## Sincronização

O PostgreSQL é a fonte principal. A cópia do navegador nunca sobrescreve uma versão mais nova do servidor.

- **Revisões:** cada zona tem uma revisão (`rev`), controlada pelo servidor.
  - Toda alteração vai com a revisão em que foi baseada (`baseRev`). Se o servidor já estiver em outra revisão, a gravação é recusada (409) e a cópia do servidor é devolvida.
  - Repetir uma gravação idêntica (resposta perdida, nova tentativa) não é conflito.
- **Alterações pendentes:** uma zona alterada no navegador fica marcada como pendente até o servidor confirmar.
  - Exclusões ficam numa lista de exclusões pendentes, que sobrevive a recarregar a página e a períodos sem servidor.
  - Ao reconectar, o app envia primeiro as exclusões, depois as zonas pendentes e então adota o estado do servidor.
- **Regra de conflito:** os dados nunca se perdem.

  | Situação | Resultado |
  | --- | --- |
  | Zona editada offline e também no servidor | A versão do servidor é mantida; a sua vira “Nome (versão local)”, com aviso. |
  | Zona editada offline e excluída no servidor | A sua edição é preservada como “Nome (versão local)”. |
  | Zona excluída offline e alterada no servidor | A exclusão não é aplicada; a zona do servidor volta, com aviso. |
  | Zona excluída offline, sem alteração no servidor | A exclusão é aplicada e não é revertida. |

- **Exclusões definitivas:** o servidor guarda uma marca de exclusão (`zone_tombstones`). Uma cópia antiga em outro navegador ou outra porta não recria a zona.
- **Bases de imóveis:**
  - a base sintética tem id fixo (`exemplo-cohama`) e só uma cópia vai para o servidor;
  - cada base enviada guarda uma impressão digital do conteúdo original (`fingerprint`). A mesma base vinda de outra origem do navegador é reconhecida e não é duplicada;
  - uma base nova, importada de propósito, continua sendo enviada;
  - um envio interrompido é refeito por inteiro na próxima conexão, por isso a migração é idempotente;
  - importações em uma base do servidor levam a revisão (`baseRev`) e falham se a base mudou desde a última leitura.
- **Servidor caiu durante o uso:** o app passa a trabalhar offline, avisa e tenta reconectar sozinho (de 5 em 5 s, crescendo até 60 s, e também quando o navegador volta a ficar online).

## Imóveis no mapa

- **Agrupamento** (padrão até o zoom 14): círculos menores, com área proporcional à quantidade.
  - O servidor agrupa em células de 64 px e o navegador, em um raio de 40 px.
  - Rótulos que se sobrepõem são omitidos em vez de empilhados.
  - Passar o mouse destaca o grupo ou ponto. Clicar em um grupo aproxima até ele se dividir; a partir do zoom 15 cada imóvel aparece separado.
- **Pontos individuais:** opção por base no painel Camadas (“Agrupar” | “Pontos individuais”).
  - Abaixo do zoom 13, o servidor envia no máximo um ponto a cada 2 px, então o tile tem tamanho limitado para qualquer tamanho de base.
  - Cores por categoria são mantidas nos dois modos.

## CBERS-4A — INPE

> Desligado na demonstração HackBrasil (`VITE_FEATURE_CBERS`, padrão desligado). O que segue vale quando a flag está ligada.

- **Fonte única:** catálogo STAC do INPE (`https://data.inpe.br/bdc/stac/v1/`), coleção `CB4A-WPM-PCA-FUSED-1`, RGB fusionado de 2 m em COG. Nenhuma outra imagem orbital é usada. Onde não há cena, o mapa mostra um fundo neutro e uma mensagem.
- **Leitura sob demanda:** os arquivos têm cerca de 4,4 GB e o servidor de dados do INPE não envia cabeçalhos CORS.
  - O backend lê apenas os blocos necessários, com *range requests* via GDAL/rio-tiler, e devolve tiles WEBP de 256 px.
  - Nenhum TIFF é gravado em disco.
- **Contorno real de cada cena:** o STAC publica o retângulo envolvente, mas a faixa do WPM é inclinada e tem cantos vazios.
  - O backend calcula o contorno dos pixels válidos uma vez por cena, a partir da menor visão geral (cerca de 340 KB, 1,6 s) e o guarda em memória.
  - Se não conseguir ler, usa o retângulo e marca `footprint: "catalogo"`.

### Seleção temporal

- **Padrão:** a imagem **mais recente** que cobre a vista.
  - Se ela não cobre a vista inteira, as próximas mais recentes preenchem o resto, até 4 cenas.
  - Cada região mostra a sua data no mapa, e a barra avisa “N datas nesta vista”. O mosaico nunca é apresentado como uma única foto.
- **Histórico:** a barra sobre o mapa tem:
  - um marcador por data que realmente tem cena na vista, posicionado no tempo (oco quando a cobertura é parcial);
  - setas para a data anterior e a seguinte;
  - o botão “Mais recente”;
  - um seletor com as datas, o número de cenas e a cobertura.
- **Data escolhida:**
  - fica fixa ao mover o mapa enquanto cobrir a área;
  - mostra só cenas daquele dia (cenas vizinhas da mesma passagem formam um mosaico do mesmo dia);
  - se não cobrir a área, o mapa fica sem imagem e avisa, sem trocar sozinho de data.
- **Cena específica:** com mais de uma cena na mesma data, o painel Camadas permite escolher uma delas.
- **Detalhes da cena:** o painel Camadas mostra a identificação de cada cena exibida, a sua cobertura (O, S, L, N) e a parcela da vista coberta.
- **Painel da zona:** lista as datas com imagem sobre a zona e a cobertura de cada uma.
- **Nuvens:** não há detecção nem escolha por qualidade visual. O INPE publica `eo:cloud_cover` vazio nesta coleção, e a escolha de uma data anterior é do usuário.

### Desempenho das imagens

Medido contra os servidores reais do INPE, com a cena de 15/09/2024 e uma tela de 1024×768 no zoom 15 (20 tiles). Os scripts ficam em `backend/bench/`.

**Onde vai o tempo:**

| Etapa | Tempo |
| --- | --- |
| Busca no catálogo STAC | 0,3–0,5 s |
| Abertura da cena (cabeçalho de 16 KB) | 0,5–1,4 s |
| Leitura de um tile novo no INPE | 5 s (mediana) |
| Trabalho local por tile (decodificar, reamostrar e gerar WEBP) | 47 ms (33 + 14) |

Mais de 98% do tempo é rede. Cada conexão com o INPE rende cerca de 0,5 MB/s.

**Problema encontrado:** no modo padrão do GDAL (blocos de cada leitura em paralelo), as leituras não passam pelo cache de bytes.

- Tiles vizinhos baixam de novo os mesmos blocos de 512×512 (cerca de 700 KB cada).
- Voltar a uma área já vista também baixava tudo de novo: 62 s e 33 MB.

**Mudanças, cada uma medida:**

- **`GDAL_HTTP_MULTIRANGE=SERIAL`:** todas as leituras usam o mesmo cache em memória de 96 MB.
  - Uma tela nova baixa 19,5 MB em vez de 37,5 MB.
  - Revisitar ou mudar de zoom sobre os mesmos blocos custa 1,0 s e 0 MB.
- **12 leituras simultâneas no backend, em vez de 6:** são menos conexões com o INPE do que antes (6 leituras × cerca de 4 blocos em paralelo).
- **Dois nomes de host para os tiles (`.env.local`):** o navegador abre só 6 conexões HTTP/1.1 por host.
  - Sem isso, as 12 leituras do backend não são usadas: com um host só, a tela leva 17,2 s.
- **Prévia de baixa resolução:** uma camada no zoom 11 cobre a tela inteira com cerca de 1 MB enquanto os tiles nítidos chegam (no teste, 3–8,6 s).
- **Progresso:** a barra de histórico e o painel mostram “blocos lidos: x de y”.
- **Cancelamento:** tiles que saem da tela são cancelados e não chegam a ser lidos no INPE (já existia).

**Antes e depois** (tela nova, processo novo, `bench/run_api_bench.ps1`):

| | Tela completa | Metade dos tiles | Dados baixados do INPE |
| --- | --- | --- | --- |
| Antes (paralelo, 6 leituras, 1 host) | 17,6 s | 11,6 s | 37,5 MB |
| Depois (serial, 12 leituras, 2 hosts) | **11,8 s** | **6,5 s** | 22,3 MB |
| Depois, voltando a uma área vista | 1,0 s | — | 0 MB |

No navegador, uma tela de 1280×800 no zoom 12,6 completou 24 tiles em 13,0 s.

**Memória e disco:**

- O processo da API ficou entre 142 e 199 MB de RAM durante os testes.
- Limites dos caches em memória: 32 MB de tiles WEBP, 64 MB de blocos do GDAL e 96 MB de bytes HTTP. Todos descartam o item menos usado.
- Contornos e buscas também ficam só em memória.
- Nada de imagem vai para o disco.

**Cache em disco:** não foi adotado. O ganho principal veio de reaproveitar os bytes em memória; um cache em disco só ajudaria depois de reiniciar a API.

## Disponibilidade e segurança

- **Modo local (padrão):** qualquer cliente pode ler; alterações (POST/PUT/PATCH/DELETE) só são aceitas a partir deste computador (loopback).
- **Modo público** (`YBY_MODE=publico`):
  - a API fica somente leitura, e o CORS só libera GET;
  - alterações exigem o cabeçalho `X-YbyGIS-Token` igual a `YBY_WRITE_TOKEN`, para scripts do dono. O token nunca vai para o app;
  - o app detecta isso em `/api/health` (`writable: false`), mostra os dados do servidor e mantém as edições do visitante só no navegador dele.
  - Atrás de um proxy reverso todos os clientes parecem locais, por isso uma publicação deve usar sempre o modo público.
- **Limites:**
  - requisições de até 60 MB (`YBY_MAX_BODY_MB`);
  - 200 mil registros por envio;
  - 20 mil vértices por zona;
  - consultas ao banco limitadas a 60 s (`statement_timeout`);
  - área de busca CBERS de até 4°;
  - zooms CBERS de 9 a 18;
  - identificadores de cena validados, e COGs aceitos só em `data.inpe.br`.
- **Mensagens de erro:** não incluem SQL nem credenciais; erros do banco mostram só a primeira linha da mensagem.
- **PostgreSQL externo:** somente leitura (`default_transaction_read_only=on`). As credenciais ficam em `backend/.env` e nunca chegam ao navegador.

## PostgreSQL externo (somente leitura)

Defina em `backend/.env` (o arquivo é ignorado pelo controle de versão):

```
YBY_EXTERNAL_DATABASE_URL=postgresql+psycopg://usuario:senha@host:5432/banco
```

O cartão Dados → Banco de dados lista as tabelas e views que o usuário pode ler. As linhas, no máximo 50.000, passam pelo mesmo assistente de mapeamento e validação.

## Testes com grandes bases

Dados sintéticos distribuídos em 40 bairros na ilha de São Luís, com categorias, economias, consumo, faturamento e situação.

- **Ambiente isolado:** banco `ybygis_bench` no mesmo contêiner e API própria na porta 8002. O banco principal não foi tocado, e o banco de benchmark foi removido no fim.
- **Importação:** pela API, como o navegador faz (lotes de 5.000).
- **Medidas:** mediana de 3 a 5 repetições, após um aquecimento.
- **Reproduzir:** `backend/bench/bench_large.py`.

| | 10 mil | 100 mil | 500 mil |
| --- | ---: | ---: | ---: |
| Importação | 4,9 s | 43,9 s | 198,6 s (~2.500 registros/s) |
| Espaço da tabela de imóveis (com índices) | 3,3 MB | 31,9 MB | 159,3 MB |
| Ficha de um imóvel | 3,5 ms | 11,1 ms | 6,6 ms |
| Pesquisa por matrícula (prefixo) | 6,1 ms | 24,1 ms | 22,4 ms |
| Consulta espacial, retângulo de 1 km (681 imóveis em 500 mil) | 5,5 ms | 35,1 ms | 93,3 ms |
| Abrir zona de bairro (1 km²: lista de 300 + total) | 6,2 ms | 31,3 ms | 43,5 ms |
| Abrir zona de região (25 km², 39 mil imóveis em 500 mil) | 20,8 ms | 65,5 ms | 178,8 ms |
| Abrir zona da cidade inteira (todos os imóveis) | 34,2 ms | 424 ms | 793 ms |
| Indicadores da zona de região | 5,7 ms | 26,1 ms | 69,9 ms |
| Indicadores da zona da cidade inteira | 14,8 ms | 124 ms | 387 ms |
| Tile agrupado z10, antes → depois | 32 → 49 ms | 1.159 → 388 ms | 1.724 → 553 ms |
| Tile agrupado z12, antes → depois | 15 → 14 ms | 514 → 86 ms | 720 → 125 ms |
| Tile agrupado z14, antes → depois | 9 → 11 ms | 62 → 18 ms | 572 → 29 ms |
| Tile z15 (pontos individuais, tamanho) | 7 ms, 2 KB | 12 ms, 19 KB | 48 ms, 98 KB |
| “Pontos individuais” z10 (tamanho limitado) | 106 ms, 139 KB | 587 ms, 393 KB | 1.486 ms, 653 KB |
| RAM da API | 162 MB | 193 MB | 199 MB |

“Depois” se refere à nova consulta de agrupamento. Nas colunas de 10 mil e 100 mil, o “depois” foi medido com a base de 500 mil também presente na tabela, então é um valor pessimista.

**No navegador, com 500 mil imóveis** (Chromium, 1280×800):

- **Tempo até o mapa ficar completo:**
  - ilha inteira (z11): 1,3 s;
  - z13: 0,7 s;
  - z15: 1,0 s;
  - z17: 0,5 s.
- **Fluidez:** 6 s de zoom e deslocamento a 30 fps em média, p95 de 42 ms por quadro e nenhum quadro acima de 50 ms. A memória JS ficou em 66 MB.
- **“Pontos individuais” na ilha inteira:** 2,6 s até completar, 21 fps no zoom e 107 MB de memória JS.

**Gargalos:**

- **Agrupamento afastado (corrigido):** custava 1,7 s por tile com 500 mil imóveis. Agora a célula é calculada direto de lon/lat, numa grade global, e só os centros dos grupos são reprojetados: 3 a 20 vezes mais rápido.
- **Restantes:**
  - zonas do tamanho da cidade: cerca de 0,8 s para abrir e 0,4 s para os indicadores, porque contam todos os imóveis da zona a cada consulta;
  - importação, em cerca de 2.500 registros/s pela API;
  - o modo “Pontos individuais” afastado, com tiles de até 650 KB.

Não foi necessário pré-agregar nada para esses tamanhos.

## Demonstração HackBrasil: interface e fluxo principal

O YbyGIS relaciona recursos hídricos, ativos operacionais e consumidores para estudar como estiagens e falhas de ativos afetam o abastecimento, e quais alternativas mitigam esses impactos. O mapa é o centro de tudo.

### Interface

- **Mapa em tela cheia:** o mapa ocupa toda a aplicação, inclusive a área atrás do menu.
- **Menu sobreposto:** o menu lateral flutua sobre o mapa. Abrir ou recolher o menu não redimensiona o mapa nem muda centro ou zoom; só as janelas da esquerda acompanham a largura do menu (variável CSS `--sb`).
- **Menu:** Mapa · Zonas · Camadas · Operações e Comercial · Análises Integradas · Dados · Configurações · Estudo Italuís · YbyGIS AI.
- **Zonas:** expandem dentro do próprio menu (acordeão). Cada zona pode ser selecionada (Shift + clique soma à seleção) e centralizada, mostrada ou ocultada. O menu ⋯ tem renomear, cor, duplicar e excluir (com confirmação). Os detalhes e indicadores abrem na ficha móvel da zona.
- **Camadas:** organizadas em grupos, que substituem o antigo menu Águas:
  - Recursos Hídricos: bacias, rios, estações, Monitor de Secas, aquíferos, poços SIAGAS/RIMAS/próprios, captações, limite do MA e serviços oficiais remotos (demanda ANA, inundação e risco SGB, mapa hidrogeológico);
  - Infraestrutura e Operações: estudo do sistema, ativos pontuais, redes, setores, ocorrências e resultados calculados;
  - Consumidores: bases de matrículas;
  - Zonas e Áreas;
  - Camadas adicionais: GeoJSON importado.
- **Ordem das camadas:**
  - Arrastar pela alça (eventos de ponteiro: mouse, caneta e toque) ou usar ↑/↓ reordena camadas dentro do grupo e reordena os grupos.
  - A ordem do painel é a ordem real de desenho no MapLibre (`src/map/layerTree.ts`, função `applyOrder`).
  - Bases cartográficas ficam sempre por baixo; ferramentas de desenho, destaques e rótulos, por cima.
  - Visibilidade, transparência, cor (bases e GeoJSON) e nível da BHO ficam em cada linha.
  - A ordem é guardada no navegador, e a parte das bases e zonas também no servidor.
- **Legibilidade:**
  - A drenagem da BHO 2017 aparece a partir do zoom 7.
  - Opacidades dos polígonos equilibradas.
  - A primeira abertura usa uma combinação limpa de camadas, sem a rede, os setores e as ocorrências do cenário antigo.
  - O estudo destaca o ativo selecionado (anel amarelo) e, ao abrir, desliga as camadas secundárias.
- **Janelas móveis:** fichas (estação, bacia, captação, poço, aquífero, ativo, camada oficial), ficha da zona e resultados da simulação se movem pelo cabeçalho.
  - Ficam dentro da área útil, nunca sob o menu, e vêm para a frente ao clicar.
  - Guardam a última posição durante a sessão.
  - Barra de desenho, busca, zoom e controles do mapa continuam fixos.
- **CBERS-4A e NDVI:** desligados nesta demonstração pela flag `VITE_FEATURE_CBERS`. Sem a opção na interface, sem linha do tempo e sem consultas ao catálogo do INPE. O código continua no projeto: `VITE_FEATURE_CBERS=true` em `.env.local` traz tudo de volta.

- **Inicialização do mapa:** começa assim que o estilo carrega (`style.load`), sem esperar os primeiros tiles; um servidor de tiles lento (OSM, SNIRH) não segura mais o mapa.

### Validação no navegador (30/11/2026)

Testado no painel do navegador do app (792 × 630 px):

- **Menu:** abrir e recolher não redimensiona o mapa (0 eventos de resize; centro e zoom iguais).
- **Zonas:** a lista expande no menu, e selecionar, ocultar, mostrar e o menu de ações funcionam.
- **Camadas:**
  - ↑/↓ e arrastar com o mouse reordenam; a ordem real no MapLibre muda junto (aquíferos acima das bacias: índice 6 → 9);
  - visibilidade e transparência alteram as camadas reais;
  - a ordem persiste após recarregar.
- **Ficha do poço:** abre ao clicar no mapa, move-se pelo cabeçalho (o mapa não acompanha), e o mapa se move sem levar a ficha. A edição grava no PostGIS (P1: 165 m, 42,5 L/s), e o P2 mantém os seus valores.
- **Dados:**
  - o modelo `modelo_pocos.csv` é gerado pelo contrato;
  - um arquivo com 4 linhas, 3 delas com erro (duplicado, número inválido, valor fora da lista, coordenadas trocadas, campo obrigatório), mostra os erros por linha e coluna sem gravar nada;
  - um arquivo válido grava 2 poços (registros de teste removidos depois).
- **Estudo Italuís:**
  - conexões, setores e matrículas aparecem no mapa;
  - A, B e C mostram 100%, 78% e 89% da necessidade atendida (com o P1 editado);
  - com o P2 desligado e sem estiagem, não há déficit, porque Vinhais também recebe do reservatório;
  - no cenário B, os setores ficam vermelhos com o percentual atendido e o P2 aparece desligado;
  - o relatório do estudo é gerado com as 8 seções.
- **Previsão:** gráfico de validação e teste, métricas e veredito.
- **CBERS-4A:** nenhuma requisição a CBERS, STAC ou INPE e nenhuma menção na interface, inclusive na ficha da zona.

### Estudo demonstrativo — Sistema Italuís

- **Abertura:** botão **Estudo Italuís** no menu (ou "Abra o estudo do Sistema Italuís" no YbyGIS AI).
  - Cria o estudo uma vez (`POST /api/system/italuis`, idempotente).
  - Centraliza nos ativos, desenha as conexões e os setores, liga as camadas do sistema e desliga as secundárias.
- **Modelo simplificado e DEMONSTRATIVO:** não é a configuração real da concessionária. Ele tem:
  - uma captação no Rio Itapecuru (420 L/s nominais, outorga de 450 L/s);
  - uma ETA (400 L/s);
  - um reservatório (transferência de 400 L/s);
  - dois poços com atributos próprios: P1 Cohama (150 m, 2004, 40 L/s nominais, 55 L/s máximos) e P2 Vinhais (120 m, 1998, 30/38 L/s);
  - os setores Cohama (consumo de 150 L/s, perdas reais de 25%, 1.113 matrículas) e Vinhais (135 L/s, 25%, 679 matrículas);
  - seis conexões com capacidade de transferência.
- **Dados oficiais junto:** bacia, estações, séries, seca, balanço hídrico da ANA, aquíferos e poços SIAGAS.
- **Ficha do ativo:** clicar num ativo abre a ficha individual, com as abas Identificação, Características, Operação, Conexões e Monitoramento.
  - Os campos variam com o tipo: uma ETA não tem profundidade.
  - A idade é calculada a partir do ano de instalação. A aba Conexões mostra os ativos de origem, os abastecidos e os setores atendidos seguindo o grafo; a de Monitoramento, as ocorrências próximas e a captação ligada.
  - "Editar atributos" valida os tipos e grava no PostGIS (`PATCH /api/system/assets/{id}`). Editar um poço não muda o outro.
- **Simulação:** Análises Integradas › Simulação.
  - Cada fonte usa os seus próprios valores de cadastro. O cenário pode desligar um ativo, mudar a capacidade, pôr um poço em regime intensivo (capacidade máxima) e aplicar parâmetros globais: estiagem (% de redução da vazão superficial), variação da demanda e redução das perdas reais.
  - **O cenário nunca grava no cadastro.**
- **Modelo da simulação:**
  - necessidade do setor = consumo × (1 + variação) ÷ (1 − taxa de perdas reais);
  - a água só percorre as conexões cadastradas, respeitando a capacidade de fontes, ETA, reservatório e conexões;
  - fluxo máximo com racionamento equitativo: todos os setores recebem primeiro a mesma fração da necessidade.
- **Cenários de referência:** A — operação normal; B — estiagem de 40% e P2 desligado; C — mitigação: B com P1 em regime intensivo e perdas reais 30% menores.

  | | A | B | C |
  |---|---|---|---|
  | Oferta disponível (L/s) | 490 | 292 | 307 |
  | Necessidade dos setores (L/s) | 380 | 380 | 346 |
  | Déficit (L/s) | 0 | 88 | 38 |
  | Necessidade atendida | 100% | 77% | 89% |
  | Matrículas em setores com déficit | 0 | 1.792 | 1.792 |

- **Resultado no mapa:**
  - setores em verde, âmbar ou vermelho conforme o atendimento;
  - conexões com espessura pela vazão, laranja quando passam de 95% da capacidade e tracejadas quando não levam água;
  - ativos desligados em cinza com contorno vermelho, e poços em regime intensivo com contorno laranja.
- **Janela móvel de resultados:** tabela comparativa A/B/C, setores e matrículas afetados, uso de cada fonte e interpretação por regras estruturadas. A interpretação diz o que mudou, quais ativos e setores foram afetados, as premissas e os impactos ambientais que ainda exigem estudo.
- **Uso adicional de poços:** aparece como pressão operacional adicional, não como previsão validada de rebaixamento do aquífero.
- **Relatório do estudo:** HTML imprimível com mapa, ativos e atributos, conexões, matrículas por setor, monitoramento (bacia, área a montante validada, última vazão defasada, seca, balanço ANA), previsão, cenários, premissas, fontes e limitações.

### Simulação hidráulica detalhada (EPANET 2.2)

- **Motor:** EPANET 2.2 (US EPA), executado pelo WNTR 1.5.0 (`wntr.sim.EpanetSimulator`). O YbyGIS não tem solver hidráulico próprio.
  - O WNTRSimulator é usado só na verificação do motor, como solver independente.
  - Código: `backend/app/hydraulics.py` (API, validação, execução, resultados) e `backend/app/hydraulic_demo.py` (rede demonstrativa).
- **Duas metodologias, sempre identificadas na interface e nos relatórios:**
  - **Operacional:** balanço preliminar com fluxo máximo, médias de vazão e sem pressões.
  - **Hidráulica EPANET:** pressões, vazões, velocidades, perdas de carga, bombas e níveis de reservatório em 24 h.
- **Rede demonstrativa do Italuís:** é DEMONSTRATIVA. Ela foi desenhada sobre os ativos do estudo e não é a rede real da CAEMA.
  - **Elementos:** 38 nós e 50 trechos.
    - 24 nós de demanda, 12 no Cohama e 12 no Vinhais;
    - 3 níveis fixos: o rio e o nível dinâmico de cada poço;
    - 2 tanques: a câmara de água tratada da ETA e o reservatório Cohama, com 10.000 m³;
    - 43 tubulações e adutoras, 3 bombas e 4 válvulas FCV;
    - uma interligação entre os setores, normalmente fechada;
    - 2 controles e 2 regras.
  - **Tipos de elemento do EPANET:**
    - o rio é um *Reservoir* (carga fixa, sem limite de vazão);
    - o limite de produção da captação é uma **FCV** com a capacidade operacional cadastrada, min(nominal, outorga) = 420 L/s;
    - a ETA é uma FCV de 400 L/s mais o tanque da câmara de água tratada; o tratamento não é modelado;
    - cada poço tem um *Reservoir* no nível dinâmico cadastrado, a bomba submersa com a sua curva e uma FCV com a capacidade nominal (ou a máxima, em regime intensivo). O rebaixamento não é modelado.
  - **Demanda e perdas:**
    - o consumo segue um padrão horário residencial demonstrativo, com picos de manhã e à noite;
    - as perdas reais são uma segunda categoria de demanda em cada nó, constante e igual à taxa cadastrada (25%);
    - os emissores do EPANET não são usados: no EPANET 2.2, um emissor com pressão negativa *injeta* água na rede, o que inventaria oferta quando o reservatório esvazia. Se um modelo importado tiver emissores e isso acontecer, o resultado é marcado como não validado.
  - **Controles:**
    - a bomba de água bruta para com 4,8 m na câmara da ETA e volta abaixo de 3,5 m;
    - a adutora tratada fecha com o reservatório acima de 5,8 m (válvula de altitude) ou com a câmara abaixo de 0,6 m, e abre com o reservatório abaixo de 5,2 m e a câmara acima de 1,5 m.
  - **Demanda dependente da pressão (PDA/PDD):** nenhuma entrega com 0 mca e entrega plena a partir de 10 mca (pressão dinâmica mínima da NBR 12218), com expoente 0,5. A demanda requerida nunca aparece como atendida com pressão baixa.
  - **Unidades:** o .inp usa LPS, m, mm e Hazen-Williams. Internamente o WNTR trabalha em SI, e a API devolve L/s, mca, m/s, m/km e m. As conversões ficam todas em `hydraulics.run`.
- **Vínculo com o cadastro:** o mapa `elemento EPANET → {asset, link, sector}` fica guardado com o modelo, pelo identificador do elemento e não pelo nome. Exemplos:
  - PB-P2 e FCV-P2 → `ita-poco-vinhais`;
  - ADU-BRUTA → `demo-adutora-2` e a conexão `ita-l1`;
  - V-11 → setor `ita-setor-vinhais`.
  - **Integração com a ficha:** a FCV de cada fonte recebe a capacidade cadastrada na ficha do ativo, então editar a ficha muda a próxima execução. Os resultados guardados ficam "desatualizados", porque a impressão digital do cadastro e a revisão do modelo mudam.
- **Execução:** o `.inp` é guardado uma única vez, em `hyd_models`.
  - Cada execução lê o modelo em memória e aplica os valores do cenário:
    - desligar um ativo fecha a bomba e a FCV dele;
    - fechar ou abrir tubulações e adutoras;
    - rotação relativa das bombas;
    - variação da demanda, só no consumo;
    - padrão horário;
    - disponibilidade operacional de cada fonte, que é o ajuste da FCV;
    - redução das perdas reais.
  - O EPANET roda 24 h com passo hidráulico de 15 min e resultados a cada 15 min. Os volumes e percentuais do dia são integrados nesses instantes.
  - Os arquivos temporários (.inp, .rpt, .bin) ficam numa pasta temporária apagada ao fim da execução.
  - O modelo e o cadastro nunca são alterados por um cenário.
- **Validação antes de executar:** um modelo com inconsistência impeditiva não roda (resposta 422 com a lista de erros). São verificados:
  - fontes ausentes;
  - comprimento, diâmetro ou rugosidade inválidos;
  - cotas ausentes;
  - curva de bomba inexistente;
  - nível inicial fora da faixa ou tanque sem geometria;
  - parâmetros PDD inválidos;
  - nós sem ligação com nenhuma fonte e nós isolados.
  - Viram avisos: demandas negativas, unidades americanas, diâmetros fora da faixa usual e emissores.
- **Validade do resultado:**
  - erros do EPANET viram 422 e nunca um resultado;
  - avisos de desequilíbrio, desconexão ou pressão negativa marcam o resultado como **não validado**;
  - a continuidade (Σ das vazões de todos os nós, tanques e reservatórios em cada instante) é registrada e precisa ficar abaixo de 0,05 L/s.
  - Os avisos "FCV open but cannot deliver flow" aparecem contados e explicados: outro elemento limita a vazão naquele instante, e isso não é erro de convergência.
- **Cenários como camadas:** o mesmo sistema de cenários salvos de antes, agora com `params.method = "hidraulica"`.
  - Reexecutar atualiza a mesma camada.
  - O resultado guardado mantém as séries **horárias** de nós, trechos, tanques e bombas, além dos agregados calculados a 15 min (26 a 31 KB por cenário no PostgreSQL).
  - A linha do tempo (00:00 → 24:00) só recolore a camada a partir dessas séries, sem nova execução: de 57 a 117 ms até o mapa redesenhar.
  - **Cores e legenda:**
    - nós por pressão ou por % da demanda atendida;
    - trechos por vazão, velocidade, perda de carga ou situação;
    - tanques pelo nível;
    - bombas e válvulas pela situação.
    - Os limites da legenda são configuráveis.
  - Um único cenário fica ativo por vez; a comparação A/B/Diferenças continua igual.
- **Matrículas:** cada matrícula é associada ao setor (polígono) e, dentro dele, ao **nó de demanda mais próximo do mesmo setor**. Nunca a um nó de outro setor.
  - O cálculo é espacial no PostGIS, nos tiles vetoriais, sem carregar a base no navegador.
  - **Agrupamentos:** mostram "afetadas/total", pela pior hora do dia ou pelo horário exibido (opção na legenda).
  - **Ficha da matrícula:** mostra o nó associado, a pressão estimada no horário e a curva de 24 h, com o aviso de que é uma condição estimada e não medição no imóvel.
- **Ficha dos elementos:** clicar numa tubulação, bomba, válvula, tanque ou nó, na camada "Rede hidráulica (modelo EPANET)" ou na camada do cenário, abre a ficha do elemento.
  - Mostra os parâmetros do EPANET, o vínculo com o ativo e, com um cenário ativo, os resultados do horário e a série de 24 h.
  - A ficha do ativo (poço, adutora…) lista os elementos que o representam.
- **Dados › Modelos Hidráulicos:**
  - listar, validar e exportar `.inp`;
  - importar um `.inp` de até 2 MB, com coordenadas em graus ou UTM 23S/24S, reprojetadas para graus;
  - ver os vínculos;
  - planilhas CSV com modelo vazio e valores atuais para nós, tubulações, bombas, reservatórios, padrões e vínculos.
    - Nós, tubulações, padrões e vínculos são importados com validação linha a linha e nova validação do modelo antes de gravar.
    - Bombas e reservatórios são editados pelo `.inp`.

**Cenários de referência** (os mesmos do teste automatizado; "estiagem" é uma hipótese operacional explícita, captação disponível de 220 L/s, nunca uma tradução automática da vazão do rio):

| | A — operação normal | B — captação a 220 L/s e P2 desligado | C — B + P1 intensivo, interligação aberta, perdas −30% |
|---|---|---|---|
| Demanda atendida (24 h, PDD) | 100% | 88,6% | 97,0% |
| Déficit médio | 0 L/s | 32,5 L/s | 8,7 L/s |
| Pressão mínima nos nós | 12,2 mca | sem pressão (reservatório vazio) | sem pressão em instantes |
| Horas com atendimento insuficiente (média por nó) | 0 | 2,62 h | 0,79 h |
| Perdas reais (média) | 95 L/s | 86 L/s | 65 L/s |
| Nível mínimo do reservatório Cohama | 3,0 m | 0,3 m (mínimo operacional) | 0,3 m |

Em B, o reservatório (10.000 m³) e a câmara da ETA cobrem a falta durante o dia. A partir das 16 h o reservatório chega ao nível mínimo, a saída fecha de forma intermitente e, nesses instantes, a rede fica só com os 40 L/s do P1: às 20:00 são 16 nós sem pressão e 8 abaixo de 10 mca. Todas as 1.792 matrículas dos dois setores ficam "potencialmente afetadas" em algum horário, porque a rede tem uma única fonte principal. A diferença entre B e C está na duração: 2,62 h contra 0,79 h por nó.

**Validação do motor:**

| Verificação | Resultado |
|---|---|
| Net1 (US EPA): EpanetSimulator × toolkit EPANET 2.2 chamado diretamente | carga: diferença máxima de 3,1 × 10⁻⁵ m; vazão: 5,2 × 10⁻⁵ L/s (tolerâncias de 10⁻³ m e 10⁻² L/s) |
| Net1: EpanetSimulator × WNTRSimulator (solver independente) | carga: 1 × 10⁻⁴ m; vazão: 1 × 10⁻⁴ L/s (tolerâncias de 0,05 m e 0,5 L/s) |
| Continuidade na rede demonstrativa | menor que 10⁻⁴ L/s em cada instante |
| Volume dos tanques × vazão líquida integrada | dentro de 2% (instantes de 1 min) |

A verificação Net1 roda em `GET /api/hydraulic/engine/check` e entra no relatório. **Validar o motor não equivale a calibrar a rede do Italuís**, que continua hipotética.

**Testes automatizados (`backend/tests/test_hydraulics.py`, 12):**

- Net1 contra o toolkit e contra o WNTRSimulator;
- validade e tamanho do modelo;
- ida e volta do `.inp` com resultados iguais;
- 24 h com continuidade, volume dos tanques e ausência de transbordamento;
- emissor dentro da demanda do EPANET;
- PDD: entrega plena acima de 10 mca, nula em 0 mca e √(p/10) entre os dois;
- falha da bomba e estiagem contra a mitigação;
- fechamento de tubulação e demanda +30%;
- modelo inválido bloqueado;
- API de modelos (exportar, importar, vínculos inválidos, `.inp` inválido, planilha);
- cenário hidráulico como camada: reexecutar sem duplicar, 422 para elemento fora do modelo, matrícula ligada ao nó do mesmo setor, tiles por horário, desatualização após mudança do modelo;
- cenários: criar, renomear sem perder o resultado, 409 de janela antiga, persistência e ordem, comparação, parâmetros que desatualizam, caso operacional sem déficit e conexão com capacidade 0.

**Desempenho (medido em 30/11/2026):**

- **Bibliotecas:** a importação leva 4,4 s, uma vez, quando a API sobe. A primeira chamada hidráulica, ainda fria, leva de 8 a 11 s; depois, cerca de 80 ms por modelo.
- **Modelo:** ler o `.inp` leva 0,03 s e validar, 0,001 s.
- **Execução de 24 h:** 0,18 s no total, sendo 0,12 s no EPANET.
- **Cenário completo:** executar pela API e voltar com o resultado leva de 0,5 a 1,0 s.
- **Mapa:** trocar o horário redesenha em cerca de 0,1 s.
- **Memória:** o processo da API ocupa 274 MB, contando pandas, SciPy e WNTR.
- **Relatório:** gerar o relatório hidráulico leva 1,9 s, com o mapa e a verificação Net1.

**Espaço em disco desta etapa:**

- **WNTR 1.5.0 e dependências:** 291 MB a mais no ambiente Python (336 MB → cerca de 627 MB). Entraram pandas 3.1, SciPy 1.18, networkx 3.7, matplotlib 3.11 e six, este último exigido pelo WNTR. O wheel de 2,6 MB já traz as DLLs do EPANET 2.2.
- **Banco:** o modelo ocupa 18,9 KB (`hyd_models` com 64 kB no total) e os três cenários hidráulicos, de 26 a 31 KB cada.
- **Temporários:** nenhum arquivo `.inp`, `.rpt` ou `.bin` fica no disco.
- **Ausências:** nenhum contêiner novo, QGIS ou rede nacional.

### Simulações longas, projeções, ativos e inundação (etapa de 30/11/2026)

**Menus.**
- "Operações e Comercial" virou **Ativos**:
  - **Cadastro:** pesquisa e grupos — sistemas, redes, captações, poços, bombas, ETAs, reservatórios e tanques, adutoras, tubulações, válvulas, nós, setores e matrículas. Também permite criar, editar, mover e excluir, com verificação de dependências.
  - **Perdas físicas** e **Comercial**, como antes.
- "Análises Integradas" virou **Simulações**, com as abas Cenários, Projeções, Previsibilidade, Monitoramento, Abastecimento e Prioridades. Camadas continua independente, com uma camada por cenário.
- A importação em lote continua só em **Dados**.

**Cadastro manual (Ativos › Novo).**
- **Ativos do YbyGIS** (captação, poço, ETA, reservatório): localização escolhida no mapa e atributos da ficha, incluindo a vulnerabilidade a inundação. Endpoints: `POST /api/system/assets`, `PATCH /api/system/assets/{id}` (aceita `geometry`) e `DELETE /api/system/assets/{id}`. A exclusão é recusada (409) se houver conexões ou elementos hidráulicos ligados; nesse caso, desative o ativo.
- **Elementos EPANET** (nó, tanque, nível fixo, tubulação, bomba, válvula): `POST/PATCH/DELETE /api/hydraulic/models/{id}/elements`.
  - Bomba: curva de 1 ou 3 pontos e controles por nível ou horário.
  - Novo nó: entra já ligado à rede por uma tubulação.
  - Cada alteração é revalidada e testada no EPANET antes de gravar; se o modelo ficar inválido, nada é gravado. O modelo passa a "editado pelo usuário" e os cenários antigos ficam desatualizados.
  - Captação, ETA e matrícula não são elementos do EPANET: os elementos apenas apontam para eles (`asset`, `sector`).
- **Matrícula:** clicar no mapa sugere o setor (polígono) e os nós de demanda do mesmo setor, ordenados pelo caminho na rua. Uma associação distante ou escolhida à mão exige confirmação, e um nó de outro setor é recusado (`POST /api/consumers/italuis`). A situação cadastral fica separada do resultado simulado. O cadastro não altera a demanda do modelo.

**Editor de simulação em 8 seções recolhíveis:**
1. Configuração geral (método, duração, data de referência, modelo).
2. Condições ambientais (estiagem progressiva, inundação).
3. Demanda (variação, padrão, dia elevado, fim de semana, fatores por dia, projeção).
4. Fontes.
5. Rede (trechos, bombas, níveis iniciais).
6. Falhas e eventos programados.
7. Mitigação.
8. Resultados.

Cada seção mostra um resumo quando fechada, marca o que difere do padrão, restaura os padrões, tem unidades em todos os campos e ajuda [?], e bloqueia valores incompatíveis (por exemplo, um evento fora do período). A origem de cada valor aparece como cadastro, modelo ou usuário.

**Períodos de 24 h, 72 h, 7 dias e 30 dias** (`duration_h`).
- Passo hidráulico de 15 min; o EPANET intercala passos nos controles e nos tanques. Padrões em passos de 1 h.
- **Instantes de cálculo:** 1 min até 72 h e 5 min em 7 e 30 dias. O mapa e o resultado salvo guardam 1 valor por hora (pressão mínima da hora; demanda e vazão médias), para que um abastecimento intermitente não desapareça na amostragem.
- **Acima de 24 h, sem fatores por dia:** o padrão de 24 h se repete a cada dia, como **repetição assumida**, e o relatório diz isso.
- **Ajustes do período:** fator de fim de semana e fatores por dia; nível inicial dos tanques.
- **Eventos programados** (`events`: desligar ou religar um ativo, mudar a disponibilidade de uma fonte, abrir ou fechar um trecho) viram controles EPANET `AT TIME`.
- **Estiagem progressiva** (`source_ramps`): a disponibilidade da captação cai linearmente, um passo por dia. Nada extrapola uma vazão histórica do rio.

**Indicadores do período** (`result.indicators`, com as definições no próprio resultado):
- Primeira pressão < 10 mca, primeira demanda não atendida e primeiro ativo indisponível (inclusive o tanque no nível mínimo).
- Horas insuficientes por nó e por setor (média e máxima), maior duração contínua e interrupção.
- Instante de maior demanda não atendida, de mais nós críticos e de pressão mínima.
- Volumes requerido, entregue e não atendido; volume retirado de cada fonte; evolução dos tanques (quando começam a baixar e quando chegam ao mínimo); resumo por dia.

**Percentual de atendimento.** É **volumétrico**: volume entregue aos consumidores ÷ volume requerido pelos consumidores, integrado no tempo pela regra do trapézio. Não é média de percentuais horários nem valor instantâneo, e as perdas reais ficam à parte, sem dupla contagem.

Com o cálculo a cada 1 min, os ciclos de liga/desliga das bombas deixaram de ser perdidos, e os números mudaram:

| Cenário | Antes (15 min) | Agora (1 min) |
|---|---|---|
| A — operação normal | 100% | 100% |
| B — falha e estiagem | 88,6% | **86,0%** |
| C — mitigação | 97,0% | **95,6%** |

Na falha de 72 h, o fechamento de massa amostrado caiu de 4,9% para 0,5%.

**Gravidade nas matrículas e setores.** A gravidade usa duração e volume, não uma contagem binária:
- **atenção:** pressão < 10 mca ou falha curta;
- **crítica:** ≥ 2 h insuficiente ou ≥ 10% do volume não atendido;
- **interrupção:** ≥ 1 h com < 5% entregue.

A ficha da matrícula mostra o nó associado, a demanda atribuída, as horas insuficientes, o maior período contínuo, o horário crítico e o volume não atendido no nó.

**Matrículas demonstrativas: 8.000 junto às ruas.**
- **Base:** malha viária OpenStreetMap da área (ODbL, © colaboradores do OpenStreetMap), consultada uma vez e guardada em `backend/data/osm_italuis.json` (0,6 MB).
- **Posicionamento:** os imóveis ficam dos dois lados das vias locais, a 9–13 m do eixo. Nunca em esquinas, sobre outra via, a menos de 12 m de um curso d'água, dentro de água ou a menos de 6 m de outro imóvel. O gerador é determinístico.
- **Por que 8.000:** a população estimada dos setores (40 mil) a cerca de 5 pessoas por matrícula dá esse número, que os tiles mostram sem esforço.
- **Associação de cada matrícula:** sistema, setor, nó de demanda do **mesmo setor** mais próximo **pela rua** e demanda atribuída. A demanda do nó é repartida pelo consumo, e a soma continua 285 L/s: mais imóveis não multiplicam a demanda.
- **Base antiga:** a base aleatória de 1.800 pontos foi mantida, oculta e fora das contagens do estudo. Nada foi apagado.
- **Limite:** não há cadastro de lotes. As posições são aproximações sintéticas e nunca localização oficial.

**Traçado da rede (modelo demonstrativo, versão 3).**
- **Nós e tubulações:** os nós de demanda ficam nos cruzamentos de rua mais próximos da grade antiga. Cada tubulação dos setores e os troncos seguem o menor caminho pelas ruas do próprio setor, e trechos já usados custam três vezes mais, para espalhar a rede.
- **Comprimento:** o comprimento hidráulico é o comprimento pela rua; o comprimento em linha reta fica registrado no vínculo (`straightM`, `routedM`).
- **Adutoras regionais:** continuam esquemáticas, porque o traçado real é desconhecido.
- **Diâmetros:** como os trechos ficaram 10–40% mais longos, os alimentadores norte-sul passaram de DN 250/150 para DN 300/200, para manter a operação normal acima de 10 mca (mínima de 11,4 mca). É uma decisão de projeto de rede hipotética, não um ajuste visual.
- **Validação:** topologia e conectividade revalidadas, com continuidade < 0,001 L/s.

**Rótulos e cores.**
- **Rótulos:** prioridade por tipo (produção, depois poços, depois os demais), âncoras alternativas, espaçamento e nenhum rótulo forçado por cima de outro.
- **Agrupamentos:** as contagens não bloqueiam os nomes de setores; os rótulos da rede só aparecem do zoom 15 em diante.
- **Matrículas:** agrupadas por célula maior (cerca de 5 por tile) e pontos individuais pequenos. A camada-base do estudo fica oculta enquanto um cenário mostra os mesmos imóveis.
- **Cores:** a cor do ponto indica o tipo do ativo, o contorno indica o estado e o preenchimento do setor indica a variável. Adutoras aparecem em azul-escuro e mais largas que a distribuição.

**Projeção de demanda** (Simulações › Projeções e seção 3 do cenário).
- **Horizontes:** 1 e 6 meses, 1 a 5 anos.
- **Fórmula:** crescimento composto, demanda × (1 + taxa)^anos, com fração de ano abaixo de 12 meses. A taxa padrão de 2% a.a. é **demonstrativa e editável**; não é a taxa de São Luís.
- **Origens:**
  - **consumo:** mesmos imóveis, cada um consumindo mais;
  - **novas matrículas:** mais imóveis com o consumo médio atual;
  - **desmembramento:** novas unidades que consomem uma fração do consumo médio;
  - **combinado:** taxas cadastral e por unidade separadas, sem aplicar a mesma taxa duas vezes.
- **Taxas por setor** e **onde a expansão ocorre:** dentro dos setores, numa zona desenhada ou na área demonstrativa do noroeste do Cohama.
- **Simulação:** o horizonte gera a condição futura; o EPANET roda a duração escolhida (dia típico, dia elevado ou 72 h a 30 dias) com a rede atual. Não se simula continuamente o horizonte.
- **Natureza do resultado:** é rotulado como cenário condicional.
- **Previsão estatística:** tendência mais sazonalidade, testadas com os últimos 12 meses ocultados. Só roda com ≥ 36 competências; hoje o cadastro tem 1 e o YbyGIS diz que os dados são insuficientes. Vazões do rio nunca entram como consumo.
- **Resultado no estudo:** 5 anos a 2% a.a. dão +10,4% (Cohama 150 → 165,6 L/s; Vinhais 135 → 149,1 L/s). Num dia típico o atendimento fica em 99,99%, mas a pressão mínima cai para 9,05 mca às 19:00, o que aponta um gargalo de pressão.

**Inundação — exposição de ativos** (`/api/flood`, seção 2 do cenário).
- **Área:** demonstrativa ou zona desenhada, com cota da lâmina ou profundidade.
- **Vulnerabilidade de cada ativo:** cota do terreno, cota do equipamento crítico, altura de proteção, sensibilidade, regra de indisponibilidade e tempo hipotético de recuperação.
- **Indisponibilidade:** o ativo só fica indisponível quando a lâmina passa da proteção do equipamento. Sem dados de cota, ele fica "exposto — dados insuficientes", nunca desligado automaticamente.
- **EPANET:** os indisponíveis viram eventos do EPANET (desliga no início, religa após a recuperação). O EPANET não calcula a inundação.
- **Adutoras expostas** geram alerta, e sobreposição não indica contaminação.
- **Áreas demonstrativas** (não são mapa oficial): margem do Itapecuru na captação (lâmina de 9 m) e baixada do Vinhais (19 m).
- **Resultado em 72 h:** atendimento de 29,6%, porque a captação fica fora por 72 h e o P2 por 36 h. Com 1 m de proteção adicional: 100%.
- **Motor 2D:** SFINCS e ANUGA não foram instalados; a entrada `areas` (extensão e profundidade) é o ponto de integração de um motor 2D futuro.

**Comparação.**
- **Pares:** quaisquer dois cenários, chamados base e alternativa.
- **Avisos** quando o método, o período ou a demanda (hoje × projeção) diferem.
- **Indicadores do período:** volume atendido, não atendido, primeira falha, duração média e maior contínua.

**Desempenho medido** (EPANET + pós-processamento, máquina de desenvolvimento):

| Período | Total | EPANET | Pico de memória Python | Resultado (JSON) |
|---|---|---|---|---|
| 24 h | 2,3 s | 0,28 s | 23 MB | 0,08 MB |
| 72 h | 5,4 s | 0,47 s | 67 MB | 0,2 MB |
| 7 dias | 3,7 s | 0,61 s | 32 MB | 0,42 MB |
| 30 dias | 11,6 s | 1,2 s | 133 MB | 1,72 MB |

- **Pela interface:** criar e executar um cenário leva 0,7–1,2 s em 24–72 h.
- **No banco:** resultados de 31–89 kB cada (jsonb comprimido); `properties` com 11 MB (8.000 matrículas novas); `sim_scenarios` com 0,95 MB; banco inteiro com 77 MB.
- **Ambiente Python:** sem crescimento nesta etapa (667 MB); networkx e shapely já estavam instalados.

**Testes:** `tests/test_extended.py`, 15 testes.
- **Períodos:** 24 h, 72 h, 7 dias e 30 dias, com continuidade de massa e dos tanques.
- **Sem água artificial:** com pressão ≤ 0, não há entrega nem vazamento; entregue + perdas = fontes + armazenamento, dentro de 3%.
- **Indicadores:** primeira falha, duração e pior instante; eventos programados e estiagem progressiva; padrão multidiário explícito.
- **Projeção:** 2% composto, horizontes, origens sem dupla contagem e taxas por setor; previsão estatística fora da amostra e recusa sem dados; projeção no EPANET sem alterar o modelo.
- **Inundação:** exposição, falha e proteção.
- **Comparação:** aviso de períodos diferentes.
- **Cadastro manual:** validado, com dependências e conflito de revisão.
- **Matrículas:** junto às ruas, no próprio setor, demanda preservada e nó de outro setor recusado.

**Limitações.**
- **Tanque da ETA em 72 h:** o tanque de água tratada liga e desliga a bomba dezenas de vezes entre passos do EPANET, e a integral amostrada do seu volume se desvia cerca de 7%. O teste de continuidade de 72 h verifica só o reservatório de distribuição; a continuidade instantânea do EPANET continua < 0,05 L/s.
- **Perdas reais:** seguem como demanda dependente da pressão (PDD), sem reproduzir a relação física contínua entre vazamento e pressão. Emissores não são usados, porque injetariam água com pressão negativa.
- **Rede e associação:** são hipotéticas; o modelo não está calibrado.

**Roteiro de demonstração (cerca de 5 min).**
1. Clique em Estudo Italuís: os imóveis junto às ruas e a rede pelas ruas aparecem.
2. Em Ativos › Poços › Poço P1, clique no lápis para ver a ficha.
3. Em Ativos › Novo › Matrícula, use Escolher no mapa e observe o setor e o nó sugeridos.
4. Em Simulações › Nova simulação, crie "Falha" com duração de 72 h, P2 desligado e captação a 220 L/s, e execute.
5. Na janela de resultados, veja a linha do tempo: o T-COHAMA começa a baixar no dia 1 às 09:06 e chega ao mínimo às 15:30; a 1ª falha ocorre às 16:46 e o pior instante às 19:00 (380,7 L/s não atendidos).
6. Clique numa matrícula para ver as horas insuficientes e o horário crítico.
7. Crie uma Mitigação com referência à falha (perdas −30%, P1 intensivo, interligação aberta) e compare: 73,7% → 82,9%.
8. Em Projeções, use "Expansão de 2% ao ano — 5 anos": atendimento de 99,99% e pressão mínima de 9,05 mca às 19:00.
9. Crie uma Inundação demonstrativa de 72 h e veja os ativos expostos. Depois repita com 1 m de proteção e compare: 29,6% → 100%.
10. Gere o relatório e recarregue a página: os cenários continuam lá.

### Hidrologia → EPANET e ampliação territorial (etapa de 30/11/2026, tarde)

**Auditoria da disponibilidade antes desta etapa (conferida no código).**
- **Capacidade da captação:** vinha só da ficha do ativo (`ops_assets.attrs`, valores DEMONSTRATIVOS): capacidade nominal de 420 L/s e outorga de 450 L/s. O EPANET recebia `min(nominal, outorga)` como ajuste de uma válvula de controle de vazão (FCV-CAP), constante no período, salvo eventos programados.
- **Os 220 L/s da "estiagem":** eram uma hipótese do cenário (`HDEFAULTS`), sem ligação com dado hidrológico.
- **Ficha de `water_intakes`:** registra 1,65 m³/s captados e 2,1 m³/s outorgados, valores demonstrativos antigos e incoerentes com a ficha do ativo. Não entram no cálculo.
- **Dados hidrológicos já associados ao ponto:** trecho BHO (52.849 km² a montante) e Q95 do balanço nacional da ANA (43,7 m³/s, escala 1:1.000.000). Também não eram usados no cálculo.
- **Falha corrigida:** `capacity_ls` do cenário substituía o limite cadastrado e podia passar da capacidade e da outorga. Agora:
  - `capacity_ls` é sempre limitado pelo cadastro;
  - só `expansion_ls` ("ampliação hipotética", obra suposta) vai além, rotulado e com aviso de nova outorga quando a passa.
- **Volume:** o EPANET entregava no máximo o ajuste da FCV; não havia volume finito do rio.

**Conceitos separados na interface e no cálculo** (`availability.py`): vazão do rio (medida na estação), vazão de referência (Q95/Q90 da série), disponibilidade para retirada (hipótese), capacidade operacional (cadastro), retirada autorizada (outorga cadastrada) e produção efetiva (resultado do EPANET).

**Estação e captação.**
- **Relação:** a estação 33680000 Cantanhede (Rio Itapecuru, série diária de 1968-06 a 2023-05) fica **a montante** da captação, no mesmo curso (topologia BHO 2017). Drena 94% da área da captação (49.914 de 52.849 km²).
- **Uso permitido:** `estimativa por razão de áreas`, aceita apenas para estação no mesmo curso e razão de áreas entre 0,8 e 1,25. Nunca é medição na captação.
- **Fora da estimativa:** retiradas e afluências entre estação e captação, maré no baixo Itapecuru e qualidade da água.
- **Q95 nacional:** aparece só como contexto.

**Ficha de disponibilidade** (`GET /api/hydro/{captação}/profile`, também na ficha do ativo).
- **Conteúdo:** manancial, trecho BHO, capacidade operacional, outorga, restrição hidrológica e restrições ambientais (nenhuma registrada).
- **Origem de cada limite:** todos marcados como demonstrativos; os ausentes aparecem como "não disponível".
- **Série e referência:** estação vinculada com relação e uso; Q95 33,7, Q90 38,4 e mediana 74,4 m³/s da série diária.
- **Contexto e ressalvas:** Q95 nacional, qualidade e limitações dos dados.
- **Estiagens da série:** menor média móvel de 30 dias por ano. 2016 aparece em primeiro (desde 06/09, 25,9 m³/s).

**Três modos** (`POST /api/hydro/series`; no cenário, `params.hydro`):
1. **Histórico observado:** dias reais da série, com data e unidade. Uma lacuna repete a disponibilidade do dia anterior, como hipótese sinalizada; nenhuma vazão é inventada. Período sem nenhum dado: 422.
2. **Cenário manual:** trajetória explícita em múltiplos de Q95 (inicial, redução, permanência baixa, recuperação, final).
3. **Projeção estatística:** AR(1) mensal sobre anomalias do log da vazão, o modelo de `forecast.py` (treino, validação e teste cronológicos; o AR(1) só é escolhido se vencer a climatologia na validação). Parte do último mês armazenado (2023-05), vale para horizontes de 1 a 3 meses e é rotulada "validada só retrospectivamente; não é previsão para a data atual". É mensal: um valor por mês.

**Regra de conversão (HIPÓTESE editável, não é critério de outorga):**
- I = Q_estação / Q95_estação;
- fração = 1 se I ≥ 1,0; 0,5 se I ≤ 0,6; linear entre os dois;
- disponibilidade = min(capacidade, outorga) × fração, nunca acima de 20% da vazão estimada na captação.

A série diária vira **um limite por dia**, aplicado às 00:00 de cada dia como controle EPANET `AT TIME` na FCV da captação. Não há variação horária inventada. A troca de fonte de dados não altera nenhum outro parâmetro do cenário.

**Pressão sobre as fontes** (`result.sources`, na janela de resultados e no relatório).
- **Por fonte:** vazão média e de pico, volume captado, capacidade, outorga, limite usado, utilização, dias limitados pela hidrologia e dados ausentes.
- **Classes separadas:**
  - estresse operacional (≥ 95% da capacidade);
  - restrição hídrica (limitada pelo manancial);
  - risco ambiental potencial (retirada > 5% da vazão estimada, ou poço acima da capacidade nominal: pede avaliação);
  - impacto quantificado: **não calculado**. Nunca se afirma dano ao rio nem rebaixamento.

**Ampliação territorial (modelo v4).**
- **Bairros:** localizados pelos lugares do OSM (Overpass, 10 kB): Maranhão Novo (−2,530; −44,254), Bequimão (−2,529; −44,246), Angelim (−2,530; −44,235) e Turu (−2,520; −44,225).
- **Cohajap** (−2,499; −44,242) já fica dentro do retângulo do setor antigo "Cohama". Os nomes antigos de setor não coincidem com os bairros reais: o lugar OSM "Cohama" fica a −2,514, perto da divisa. Por isso cada matrícula agora traz o **bairro aproximado = lugar OSM mais próximo** (84 bairros diferentes).
- **Setores novos:** 4 setores demonstrativos (retângulos com o nome do bairro mais próximo; vínculo de abastecimento hipotético, não é cadastro da CAEMA) e 1 bateria de poços planejada, "P3 Turu" (80 L/s, registrada como desligada e marcada `planejado`; só o cenário F a liga).
- **Malha viária:** ampliada para a bbox −44,2725/−2,5415/−44,2115/−2,4905. São 4.559 vias, 1,3 MB, um superconjunto exato da versão 1 (nenhuma via mudou): os nós, as tubulações e as 8.000 matrículas de Cohama e Vinhais ficaram idênticos.
- **Rede:** 71 nós, 96 tubulações e 105 trechos no total (antes eram 38 e 50).
  - grades 3×3 nos setores novos, com tubulações pelas ruas;
  - adutoras MAIN-SUL (DN 450, 2,1 km) e MAIN-LESTE (DN 400, 2,1 km);
  - ligações abertas Bequimão–Maranhão Novo e Bequimão–Angelim (DN 250).
  - Topologia validada e continuidade < 0,001 L/s.
- **Matrículas:** **20.000** — 8.000 preservadas (mesmos ids e posições) e 12.000 novas (Maranhão Novo 3.000, Bequimão 2.600, Angelim 3.200, Turu 3.200).
  - **Posicionamento:** junto às ruas, com o mesmo método determinístico da etapa anterior.
  - **Vínculos de cada uma:** bairro, setor, código do setor, sistema, nó do mesmo setor pela rua, demanda e a marca "demonstrativo YbyGIS (identificador sintético, não é matrícula real)".
  - **Distribuição da demanda:** a demanda se espalha pelos 60 nós de demanda; a base aleatória antiga continua oculta e fora das contagens.
  - **Por que não 30.000:** criar o estudo levou 24 s e a suíte de testes passou a levar 7 min. Os tiles responderam bem, mas não medi o carregamento com 30.000.
- **Duas leituras da expansão, nunca misturadas:**
  - **cadastral** (padrão do modelo): as 20.000 matrículas representam os mesmos 285 L/s, repartidos por matrícula (Cohama 59,9; Vinhais 54,2; Maranhão Novo 42,8; Bequimão 37,0; Angelim 45,6; Turu 45,6 L/s). A demanda cadastrada de Cohama e Vinhais (150/135) foi atualizada no estudo, porque ainda era o valor de demonstração.
  - **efetiva** (`demand_basis: "efetiva"`): os bairros novos são população nova, com 0,0356 L/s por matrícula. Cohama e Vinhais voltam a 150 e 135 L/s, e os setores novos somam +427,5 L/s, num total de 712,5 L/s. As capacidades das fontes não mudam: o déficit é resultado.

**Gravidade das matrículas.**
- **Base:** é a gravidade do **nó associado** a cada matrícula (`result.consumerSeverity`). Uma matrícula associada só ao setor fica como "potencialmente afetada".
- **Limiares:** crescem com o período, para que 30 dias não virem "todos com interrupção":
  - interrupção: ≥ max(1 h, 2% do período);
  - crítico: ≥ max(2 h, 5% do período) insuficiente ou ≥ 10% do volume não atendido.

**Cenários do estudo ampliado:** um botão em Simulações cria e executa os seis, uma vez.

| Cenário | Atendimento (volume) | Destaque |
|---|---|---|
| A — operação normal (cadastral) | 100% | pressão mínima 10,1 mca |
| B — estiagem histórica set/2016, 72 h | 100% | captação limitada a 309 L/s (Q/Q95 = 0,79, restrição hídrica); pressão cai a 8,5 mca às 19 h; 487 matrículas em atenção e 448 críticas |
| C — estiagem prolongada (cenário manual, mínimo 0,45 × Q95 por 15 dias) com o P2 desligado, 30 dias | 75,6% | 180.906 m³ não atendidos; 1ª falha no dia 4, 19:00 |
| D — mitigação de C | 88,7% | P2 religado, perdas −30%, P1 intensivo, interligação aberta; 83.649 m³ não atendidos |
| E — expansão com demanda efetiva | 72,8% | Angelim 52,9%, Maranhão Novo 61,6%, Turu 60,4% |
| F — E com reforço | 86,8% | P3 Turu, ETA e captação ampliadas para 560 L/s (hipótese; acima da outorga, exigiria nova outorga) |

Em F, Turu sobe para 97%, mas Angelim (59,9%) e Maranhão Novo (68,2%) continuam com déficit: **o gargalo é a rede** (ligações DN 250 a partir de Bequimão), não a produção.

**Testes:** `tests/test_hydro.py`, 5 testes com série sintética de teste no banco isolado.
- Ficha separando os conceitos (estação a montante não é medição; Q95 nacional é só contexto).
- Datas, unidades e lacunas sinalizadas no histórico; período sem dados recusado.
- Modos cenário e projeção (aviso de validação retrospectiva; um valor por mês).
- **Fundamental:** menos água no manancial reduz a produção e o atendimento. Mais água nunca leva a produção acima da capacidade ou da outorga; só a ampliação explícita passa, com aviso. Conservação de massa dentro de 3%, continuidade < 0,05 L/s.
- Rede ampliada: 6 setores, 285 vs 712,5 L/s, 20.000 matrículas sem duplicatas, demanda em ≥ 60 nós.

A suíte inteira tem 82 testes de backend.

**Desempenho e espaço (medidos).**

| Medida | Valor |
|---|---|
| Criar o estudo ampliado (gerar as 12.000 matrículas e a rede) | 24 s, uma vez |
| Cenários de 24 h | 0,8–1,6 s |
| Cenários de 72 h com histórico | 2–3,7 s |
| Cenários de 30 dias | 7–12 s |
| Tiles de impacto das matrículas (z12, z14, z16) | 0,4–0,6 s cada (0,4–10 kB) |
| Tile da base de matrículas (z14) | 0,25 s |
| Navegador | nunca recebe as 20.000 matrículas: só tiles vetoriais agrupados |

- **Banco:** de 77 MB para 94 MB (`properties` 24 MB). Resultados A–F de 60 kB a 945 kB; `sim_scenarios` com 5,0 MB.
- **Arquivos:** malha OSM de 0,6 para 1,3 MB.
- **Ambiente Python:** 667 MB, sem nenhuma dependência nova.

**Limitações.**
- A regra Q/Q95 → disponibilidade é hipotética, e a outorga e as capacidades são demonstrativas.
- Não há modelo do rio nem do aquífero.
- A série termina em 2023, então o modo histórico reconstrói o passado.
- A rede ampliada e o vínculo dos bairros ao Italuís são hipotéticos.
- Os setores são retângulos, não limites oficiais de bairro.

**Roteiro de demonstração (cerca de 5 min).**
1. Clique em Estudo Italuís e afaste o zoom: aparecem os 6 setores e cerca de 20 mil matrículas agrupadas. Aproxime em Bequimão: os imóveis ficam junto às ruas.
2. Clique na captação: a ficha mostra a disponibilidade hídrica (limites e origens, estação a montante, Q95, ressalvas).
3. Em Simulações › Cenários A–F do estudo ampliado, espere cerca de 35 s.
4. Abra B › seção 2 › Ver disponibilidade considerada: set/2016, Q/Q95 de 0,79, 309 L/s.
5. Na janela de resultados de B, veja Mananciais e captações (restrição hídrica) e a pressão de 8,5 mca às 19:00.
6. Mostre C no mapa no dia 16 às 19:00: setores e agrupamentos por gravidade. Na linha do tempo, salte para "1ª falha" e veja o T-COHAMA.
7. Compare C × D (Camadas › Comparar com…): os 6 setores melhoram de 11 a 15 pontos percentuais.
8. Mostre E e F: o reforço de produção não resolve Angelim e Maranhão Novo, porque o gargalo é a rede.
9. Gere o relatório de D comparado com C e recarregue a página: os cenários continuam lá.

### Previsibilidade hidrológica (validação retrospectiva)

- **Onde:** Análises Integradas › Previsão. Estação 33680000 — Cantanhede (Rio Itapecuru, a montante da captação). Série de vazão de 1968-06 a 2023-05, com 659 meses completos.
- **Modelo:** vazão média mensal; anomalia padronizada de ln(Q) por mês do ano; AR(1) para 1 a 3 meses à frente. Comparado com a climatologia (mediana dos anos anteriores) e a persistência.
- **Sem vazamento:** cada previsão usa só dados até o mês de origem; média, desvio e φ são reestimados em janela crescente. O teste (`tests/test_modules.py`) confirma que mudar um valor futuro não altera uma previsão anterior.
- **Divisão cronológica:** treino (60%, até 2002-07), validação (20%, 2002-08 a 2012-12, usada para escolher entre AR(1) e climatologia) e teste (20%, 2013-01 a 2023-05, nunca usado para escolher).
- **Resultado:**
  - a 1 mês, NSE de 0,70 no teste, contra 0,61 da climatologia e 0,27 da persistência (erro quadrático 23% menor que o da climatologia);
  - a 3 meses, a validação escolhe a climatologia, e o painel diz que o modelo não acrescenta previsibilidade nesse horizonte.
- **Limitação:** é validação retrospectiva até 2023, não previsão para 2026, e não usa chuva, clima ou usos a montante.

### Importações centralizadas em Dados

- **Página Dados:** todas as importações por arquivo ficam aqui. Os painéis operacionais e hidrológicos só têm o atalho "Importar em Dados" e o cadastro manual.
- **Grupos:**
  - Bases Comerciais: matrículas, consumo e faturamento;
  - Bases Operacionais: ETAs, reservatórios, setores (WKT ou GeoJSON), redes e tubulações, relações entre ativos e setores, ocorrências;
  - Recursos Hídricos: poços, captações, séries hidrológicas e arquivo HidroWeb;
  - Camadas Geográficas: GeoJSON, API e banco externo;
  - Dados de exemplo.
- **Um contrato por tipo (`backend/app/imports.py`):** o mesmo contrato gera o modelo (colunas, tipo, obrigatório, unidade, exemplo e valores aceitos; CSV com `;` e XLSX com a aba "Colunas") e valida o arquivo antes de gravar.
- **Validação:** colunas obrigatórias, números, datas, listas, coordenadas (fora do Brasil ou latitude e longitude trocadas), WKT, duplicações e, nas relações, a existência dos ativos de origem e destino.
  - Os erros aparecem por linha e coluna.
  - Nada é gravado sem confirmação, e as linhas inválidas só ficam de fora se o usuário escolher "Importar só as válidas".
- **Matrículas:** usam o assistente de importação já existente (`FIELDS` em `src/lib/importer.ts`), agora com a tabela de colunas e o modelo incluindo faturamento e setor.
- **Captações:** o modelo grava o ativo operacional e a captação de água, que recebe a avaliação hidrológica e o balanço da ANA.

## Estudo principal: Quixadá/CE — segurança hídrica, EPANET e balanço do Açude Pedras Brancas (30/11/2026, noite)

O seletor da barra lateral alterna entre **Quixadá (CE)**, o estudo principal, e **Italuís (MA)**, preservado com seus cenários. Cada estudo tem ativos (`attrs.system`), modelo EPANET (`quixada-demo` / `italuis-demo`), base de matrículas (`quixada-ruas` / `italuis-ruas`) e cenários próprios. Os dados não se misturam.

**Dados e rastreabilidade** (arquivos em `backend/data/`):

| Dado | Origem | Natureza | Arquivo |
|---|---|---|---|
| Linha de Quixadá (IBGE 2311306): CAGECE (sede) e SISAR BBA (rural); 2 UTAs | SINISA 2024, publicação 18/12/2025, retificação 25/05/2026, planilhas fornecidas (SHA-256 gravado) | **declarado** pelo prestador, ano-base 2024 | `quixada_sinisa.json` (30 kB), lido com `xlsx_lite.py` (biblioteca padrão, sem dependência nova) |
| Pedras Brancas: cota, volume e % diários 2002–2026 (6.575 dias; última 30/11/2026: 73,08 hm³, 16,84%); capacidade 434,04 hm³ | ANA SAR, reservatório 12323 | **observado** | `pedras_brancas_sar.json` (222 kB) |
| Ruas e bairros da sede; espelho d'água (relation 6523348, sem nome) e "FLUTUANTE" (way 399926590) | OpenStreetMap | geometria; identificação do açude e da captação **por localização (hipótese)** | `osm_quixada.json` (554 kB) |

**SINISA (CAGECE) conferido.**
- **Ligações e hidrometração:** 21.833 ligações ativas, 21.825 micromedidas (99,96%).
- **Economias e população:** 22.968 economias (21.604 residenciais); 51.564 habitantes atendidos.
- **Volumes (mil m³/ano):** produção 4.354,25 = consumo 2.355,78 + exportado 133,67 + autorizado não faturado 148,78 + perdas reais 1.716,02. O fechamento é exato (0,00).
- **Derivados (÷ 365 dias):** consumo de 74,70 L/s; perdas reais de 54,41 L/s (39,4% da produção); 125,2 L/hab·dia; 2,36 habitantes e 1,052 economia por ligação. Não se aplicou nenhum "150–200 L/economia".
- **Estrutura e qualidade:** 221,99 km de rede, 9,89 km de adutora de água bruta, reservação útil de 1.120 m³. Registrou 14 paralisações e 7 interrupções sistemáticas em 2024.

**UTAs.**
- **ETA Quixadá:** 166,7 L/s nominais, 4.352,55 mil m³.
- **ETA Juatama:** 22,2 L/s nominais, 110,97 mil m³.
- **Manancial:** as duas declaram a água bruta como "Outro", sem manancial informado.
- **Juatama não foi somada:** o volume da CAGECE já fecha só com a ETA Quixadá. Ela fica fora do modelo, com aviso na ficha.
- **Alerta de coordenadas:** a "ETA QUIXADÁ" foi declarada a 1,3 km da vila de Juatama (OSM), e a "ETA JUATAMA" a 3,5 km da sede: possível troca, a verificar com a CAGECE. Os valores declarados foram mantidos.
- **Vínculo com o Pedras Brancas:** a adutora de 24 km Pedras Brancas → sede, citada pelo governo estadual e pela imprensa, sustenta o vínculo. Ele está modelado como **hipótese documentada**, não como cadastro.

**Rede EPANET demonstrativa.**
- **Tamanho:** 43 nós e 61 trechos.
- **Elementos:**
  - Pedras Brancas como nível fixo, com a **cota do volume inicial** (curva cota–volume derivada do SAR);
  - bomba EB-PB e FCV-CAP (166,7 L/s — sem capacidade de captação declarada, adotada a da ETA, hipótese);
  - adutora de água bruta com o comprimento declarado no SINISA (9,89 km);
  - ETA (FCV 166,7 L/s e tanque), elevatória EEAT e adutora até a reservação equivalente de 1.120 m³ (GTA1208);
  - 4 setores de grade 3×3 pelas ruas OSM;
  - exportação (4,24 L/s, ligada ao tanque da ETA).
- **Diâmetros, cotas e curvas:** hipóteses, com a origem gravada no vínculo de cada elemento.
- **Demanda:** consumo mais autorizado não faturado nos nós, e perdas reais como categoria separada (PDD, sem água artificial).
- **Calibração:** a retirada simulada é de 137,9 L/s, contra 138,07 L/s de produção no SINISA (teste: ±3%).
- **Matrículas:** 21.833 sintéticas (= ligações ativas), junto às ruas, ligadas a setor, nó e demanda (consumo SINISA repartido). Não são clientes reais.

**Balanço do açude** (`reservoir.py`, passo diário):
- **Equação:** V[d+1] = V[d] + afluência − evaporação − abastecimento − outros usos − liberação − vertimento. O volume nunca fica negativo e o falta aparece como "não atendido".
- **Área:** dV/dh da curva observada (derivada).
- **Componentes não observados:** evaporação, outros usos e liberações não são medidos separadamente.
  - **Regressão nos meses secos até 2019:** perda = e·área + b. Exclui meses com liberações elevadas (2010 e 2012, > 15 mm/dia).
  - **Resultado:** evaporação equivalente de **4,42 mm/dia**; saída constante de 0,0608 hm³/dia, dos quais 0,0119 são a produção do SINISA e 0,0488 são outros usos e liberações (R² 0,61).
- **Teste retrospectivo 2020–2025:** volume de 1º de julho como condição inicial, sem afluência, parâmetros até 2019 (os volumes observados depois não entram). Erro quadrático médio de 0,8 a 4,8 hm³; viés no fim da estação de −43% (2021, volume muito baixo) a +3%. É um teste do **balanço parcial**, não uma validação completa.
- **Acoplamento:**
  1. Com a captação no limite, o balanço indica em que dia o volume cruza a referência operacional (5%, **hipótese**). Desse dia em diante, a captação fica limitada (60%, hipótese).
  2. O EPANET simula a operação.
  3. A vazão diária pela FCV-CAP, dividida pela perda no tratamento quando assumida, alimenta o balanço até o horizonte (extensão condicional com a retirada média).
  4. Um passo só, sem iteração (documentado).
- **Indicadores:**
  - armazenamento inicial, final e variação; entradas e saídas por componente; vertimento;
  - margem acima da referência (outros usos);
  - autonomia **condicional**;
  - alertas nas classes "dentro dos parâmetros", "atenção", "restrição relevante" e "dados insuficientes", cada um com seu método e a marca de parâmetro demonstrativo.
- **O que não é calculado:** nenhum efeito ecológico (peixes, habitats, qualidade da água, aquíferos).
- **Outros usos sem dupla contagem:** no modo "derivado", os outros usos e liberações vêm juntos; para separar, use o modo "explícito". Uma referência de liberação só pode ser conferida no modo explícito.

**Benefício da redução de perdas** (comparação, `environment`):
- economia **potencial** (perdas a menos);
- economia **efetiva** (retirada a menos no EPANET, considerada só acima de 1% da retirada);
- benefício no **armazenamento** (balanço).

O veredito é calculado: "economia efetiva com atendimento igual ou melhor"; "retirada menor, mas com menos água entregue"; "eficiência sem redução da retirada"; ou "sem economia". A comparação avisa quando período, volume inicial ou demanda diferem.

**Cenários A–I:** os valores desta etapa (modelos v1/v2) foram substituídos. Ver a **tabela definitiva no topo do README** e a explicação das diferenças.

**Validação:**
- `tests/test_quixada.py`: conservação de volume, vertimento, sem volume negativo, conversão vazão → volume, perda no tratamento, teste retrospectivo independente, SINISA e ETAs, calibração e testes ambientais A–F.
- A suíte inteira tem 85 testes.
- O teste visual encontrou o nó de exportação desligado da rede quando a elevatória parava; foi corrigido (modelo v2) e todos os 9 cenários ficaram válidos.

**Desempenho e espaço:**
- **Criar o estudo** (rede e 21.833 matrículas): cerca de 35 s, uma vez.
- **Cenários pela interface:** 3–6 s em 7 dias e 11–17 s em 30 dias, com o balanço de 365 dias.
- **Arquivos novos:** 0,8 MB.
- **Dependências:** nenhuma nova.

**Limitações.**
- A rede, as cotas, as bombas e os setores são hipotéticos.
- Captação e açude foram identificados por localização.
- Não há afluência observada, curva cota–área oficial, alocação negociada nem regra de liberação cadastrada.
- O SINISA é de 2024 e o SAR termina na data da consulta.

**Roteiro (cerca de 5 min).**
1. Clique em Quixadá (CE): aparecem o açude, a captação, as ETAs e a rede.
2. Abra a ficha do açude: histórico SAR, parâmetros derivados e teste retrospectivo.
3. Abra a ficha da ETA: dados do SINISA e alerta de coordenadas.
4. Em Simulações, use "Cenários A–I".
5. Abra C: armazenamento, restrição e matrículas afetadas.
6. Compare C × D: retirada, armazenamento e economia efetiva.
7. Compare G × H, e depois E × F (o reforço não muda nada).
8. Gere o relatório (seção 5b, balanço; seção 6, segurança hídrica).
9. Alterne para Italuís (MA): os cenários dele continuam lá.

## Módulos integrados

Todos os módulos rodam na mesma aplicação, no mesmo mapa e com o mesmo backend. As camadas de Águas estão em **Camadas › Recursos Hídricos**, e as consultas do antigo painel Águas (bacias, estações, secas, aquíferos, captações) estão em **Análises Integradas › Monitoramento**. A ficha de cada zona inclui as fotos de fachada; cenas CBERS-4A e NDVI voltam com a flag `VITE_FEATURE_CBERS`.

### Carga dos dados oficiais (uma vez, a partir de `backend/`)

```powershell
.venv\Scripts\alembic upgrade head                 # migrações 0001–0007 (0007: grafo operacional ops_links)
.venv\Scripts\python -m app.water.load basins      # BHO 6 (níveis 1–4) + limites estaduais do IBGE
.venv\Scripts\python -m app.water.load stations    # inventário de estações do HidroWeb dentro das bacias
.venv\Scripts\python -m app.water.load names       # nomeia bacias pares pelo rio da estação de maior área de drenagem
.venv\Scripts\python -m app.water.load drought 3   # catálogo do Monitor de Secas + os 3 mapas mais recentes
.venv\Scripts\python -m app.water.load validate MA # confere a localização BHO 6 das estações com a área oficial do HidroWeb
.venv\Scripts\python -m app.ground units           # domínios hidrogeológicos (SGB)
.venv\Scripts\python -m app.ground siagas          # poços SIAGAS do Maranhão (SGB)
.venv\Scripts\python -m app.ground rimas           # poços de monitoramento RIMAS (SGB)
```

Cada passo é idempotente. Séries de uma estação: botão **Atualizar da fonte oficial** na ficha da estação, ou `POST /api/water/stations/{código}/series/fetch`. O cenário operacional demonstrativo é criado pelo painel Operações › Infraestrutura, ou com `POST /api/ops/demo`.

### Águas (superficiais)

- **Bacias:** BHO 6 v6.2.4 da ANA, níveis 1 a 4. Mostra a extensão completa (inclusive fora do MA), a área por estado, as sub-bacias e a relação de montante/jusante pela codificação de Otto Pfafstetter. Códigos ímpares aparecem como “Interbacia”.
- **Rios:** visualização da BHO 2017 da ANA como imagem do serviço ArcGIS (só exibição; os identificadores de trecho não são os da BHO 6). Para localizar uma captação ou estação, usa-se o trecho da BHO 6 mais próximo, lido do GeoPackage oficial por leitura remota (`/vsicurl`). O resultado é guardado no banco.
- **Estações:** 2.474 do inventário HidroWeb (SNIRH). A ficha mostra as capacidades (nível, vazão, chuva, qualidade), o último registro com o estado “atual/defasada” e o gráfico com janelas de 30 dias a 5 anos. Também compara a média com a mesma janela de anos anteriores. A tendência só é calculada com 3 anos ou mais.
- **Monitor de Secas:** mapas mensais da ANA, guardados como faixas exclusivas (S0…S4) a partir dos polígonos acumulados do shapefile. Mostra a classe no ponto e a área por classe na bacia ou na zona.
- **Captações:** cadastro próprio, ou importação em CSV/GeoJSON. A avaliação de uma captação reúne a bacia, o trecho, a área a montante, as estações próximas e as de montante/jusante que medem vazão, o balanço hídrico da ANA, a seca no ponto e um diagnóstico informativo com alertas e lacunas.
- **Validação hidrológica:**
  - Uma relação montante/jusante só aparece como **validada** com duas condições. A primeira: a área a montante do trecho BHO 6 onde a estação foi localizada confere (±15%) com a área de drenagem oficial do HidroWeb. A segunda: a captação está a até 500 m do seu trecho BHO 6.
  - Nos outros casos, aparece **"relação não validada"**, com o motivo.
  - A área de contribuição da captação é validada quando uma estação validada no mesmo rio tem área oficial na ordem certa (menor a montante, maior a jusante).
  - O resultado está em "Validação com casos reais", abaixo.
- **Disponibilidade hídrica (ANA):**
  - Vem do Balanço Hídrico Quantitativo por microbacia, a base usada no relatório Conjuntura. A cobertura é nacional e inclui o Maranhão.
  - Os dados são: Q95 (com regularização), demanda de retirada acumulada (2020), comprometimento % e classe.
  - O GeoPackage oficial de 3,9 GB é lido por range requests, só na área do ponto, e o resultado fica guardado na captação.
  - O trecho só é considerado o da captação quando o rio da microbacia é o mesmo do trecho BHO 6. Nos outros casos, aparece "relação não validada".
  - Escala 1:1.000.000: a própria ANA não recomenda o uso para análises locais.

### Validação com casos reais (estações do MA, 27/11/2026)

`python -m app.water.load validate MA` localiza na BHO 6 as 69 estações fluviométricas do MA que medem vazão e têm área de drenagem oficial no HidroWeb.

- **Áreas:** 63 conferem (±15%; erro mediano 0,5%, por exemplo Cantanhede 49.900 km² oficiais contra 49.914 km² na BHO 6). 6 divergem, porque o ponto caiu num afluente ou num trecho vizinho:
  - 23310000 UHE Estreito Montante 1: 275.000 contra 16 km²;
  - 23650000 Lajeado Novo: 2.520 contra 68 km²;
  - 33025000 Vale do Pindaré: 5.480 contra 6 km²;
  - 33270000 Flores: 1.320 contra 15 km²;
  - 32740000 Maracaçumé: 2.200 contra 2.589 km²;
  - 33212000 Papagaio: 93 contra 237 km².

  Essas estações nunca validam uma relação: aparecem como "relação não validada".
- **Montante/jusante:** 69 pares de estações validadas no mesmo curso d'água. Em todos, a estação de menor área oficial ficou a montante pela codificação de Otto (69 concordam, 0 discordam).
- **Captação demonstrativa no Itapecuru:** área a montante de 52.849 km², coerente com Cantanhede (49.900 km², a montante no mesmo rio). Fica validada.

### Águas subterrâneas e camadas oficiais

- **Poços:** o SIAGAS foi carregado no retângulo do Maranhão, em tiles vetoriais.
  - **MA completo:** 17.391 poços, a mesma contagem que o serviço do SGB devolve para `str_uf = 'MA'` (conferido em 27/11/2026).
  - **Vizinhos, parciais:** PI 24.031 (de 37.741), PA 6.549 (de 12.987), BA 739 e TO 610.
  - **RIMAS:** a camada pública do SGB tem só 63 poços (61 BA, 2 MG), nenhum no MA. O único poço RIMAS armazenado está na BA.
  - A aba Subterrâneas mostra os totais por origem e UF, com a cobertura.
  - A ficha informa o **tipo de dado**: observado (cadastro do SIAGAS, medido uma vez na construção/teste), observado por monitoramento (RIMAS), informado pelo usuário ou demonstrativo.
  - A ficha separa a vazão de teste, a vazão outorgada e o volume extraído (que o SIAGAS não informa). Nos 17.391 poços do MA não há vazão de teste nem outorgada; há profundidade em 14.959 e nível estático em 6.801.
- **Domínios hidrogeológicos:** 890 polígonos (SGB).
- **Balanço hídrico:** os componentes (recarga, entradas, descargas, bombeamento, armazenamento) são informados com a referência do estudo. Sem recarga, descarga e bombeamento, o painel mostra “Balanço indisponível — dados insuficientes”. Uma simulação hipotética fica marcada como tal.
- **Camadas remotas (sem cópia local):** mapa hidrogeológico, suscetibilidade a inundação e setores de risco (SGB), demanda por município de 2017 (ANA) e BHO 2017. Clicar no mapa consulta o serviço de origem (identify).

### Ativos (antes "Operações e Comercial")

- **Infraestrutura:** ativos e ocorrências de campo, importados em CSV/GeoJSON ou criados no cenário **demonstrativo** (Cohama, 35 ativos e 70 ocorrências, todos marcados `synthetic`).
- **Perdas físicas:** prioridade de inspeção por trecho, com pesos configuráveis (ocorrências, reincidência, idade, material, pressão). O escore explica cada critério e vem com o aviso de que não é diagnóstico.
- **Comercial (perdas aparentes):** sinais no cadastro de imóveis (consumo zero, queda brusca, categoria × consumo) e lacunas de cobertura em grade.
- **Fachadas:** foto ligada ao imóvel (reduzida no navegador, até 300 KB, guardada no banco), com classificação **manual** (`method = manual`). Nenhum modelo de visão computacional é usado.
- **Expansão por zona:** agora em Simulações › Projeções; compara valores observados e projeções informadas.

### Simulações (antes "Análises Integradas")

- **Análise Integrada de Abastecimento:** escolha a captação, o setor e a zona. O painel reúne fonte, bacia, vazão relacionada (com o estado de defasagem), seca, poços, domínio hidrogeológico, demanda da zona e perdas, e lista as lacunas.
- **Cenários A/B:**
  - Produção necessária P = C / (1 − IPD), com a parcela física separada. Reduzir perdas reais diminui a água que precisa ser produzida; reduzir perdas aparentes aumenta só o volume faturado.
  - As conclusões são condicionais e as hipóteses ficam explícitas.
  - A disponibilidade de referência vem preenchida com o Q95 da ANA quando o trecho confere. A hipótese registra que esse Q95 é o do manancial inteiro, que também atende outros usuários.
- **Demonstração integrada:**
  - Botão em Análises Integradas. Cria (uma vez) o cenário operacional sintético, seleciona a captação e o setor demonstrativos, liga todas as camadas e calcula o cenário A (sem redução) e o B (25% de redução das perdas reais).
  - **Sintéticos e rotulados:** captação, ETA, adutora, setor, rede, ocorrências, índices de perdas e os 1.792 imóveis do setor.
  - **Oficiais:** bacia, estações, séries, seca, balanço hídrico, aquíferos e poços.
- **Mapa de prioridades:** ordenação de zonas e setores para acompanhamento (seca, falta de estação, perdas, demanda), com pesos ajustáveis. Não é um índice de risco validado.
- **Relatório:** HTML imprimível (o navegador salva em PDF) com o mapa, os indicadores, os cenários, as limitações e as fontes. Há também exportação dos cenários em CSV e das camadas em GeoJSON.

### NDVI (CBERS-4A)

> Desligado na demonstração HackBrasil junto com o CBERS-4A (`VITE_FEATURE_CBERS`).

- **Bandas:** NDVI = (NIR − vermelho)/(NIR + vermelho), com as bandas 8 (NIR) e 7 (vermelho) da coleção **CB4A-MUX-L4-SR-1** do INPE (MUX, 16 m, reflectância de superfície).
- **Leitura:** por janela, no retângulo envolvente da zona (até 0,3° por lado). Nenhum arquivo é gravado.
- **Recorte:** os indicadores e a imagem usam só os pixels com centro dentro do polígono da zona. Em Vinhais Sul são 4.158 pixels, contra 6.336 no retângulo; na cena de 23/05/2026 a mediana passa de 0,41 (retângulo) para 0,36 (polígono).
- **O que nunca entra:** o produto WPM PCA fundido (RGB, 2 m), que continua servindo só como imagem de fundo.
- **Nuvens:** máscara CMASK conforme a documentação do Brazil Data Cube (127 = limpo, 255 = nuvem, 0 = sem dado). Só pixels limpos entram. Sombras de nuvem não são removidas.
- **Resultado:** percentual sem nuvem, mediana, P10/P90 e classes. Com menos de 20% sem nuvem, o painel pede outra data.

### YbyGIS AI

- **Comandos:** predefinidos e determinísticos, sobre as APIs acima: abrir um estudo (Quixadá ou Italuís), resumir os cenários calculados (em Quixadá, os resultados EPANET A–I salvos; no Italuís, o balanço operacional A/B/C), bacias do MA, estações da bacia, histórico de uma estação, seca na zona, imóveis por categoria e comparação de cenários. Uma frase que não corresponde a nenhum comando recebe essa resposta.
- **Sem modelo de linguagem:** nenhum está conectado e nenhuma chave existe no frontend. Se um modelo for ligado no futuro, a chave fica só no backend.

### Dados reais × demonstrativos

| Dado | Origem | Situação |
|---|---|---|
| Bacias BHO 6, estações, séries convencionais, Monitor de Secas, demanda 2017 | ANA | oficial |
| Poços SIAGAS/RIMAS, domínios e mapa hidrogeológico, inundação, risco | SGB | oficial |
| Limites estaduais | IBGE | oficial |
| Imagens WPM e NDVI MUX | INPE | oficial |
| Captação “Rio Itapecuru (Rosário)”, setor Cohama, ativos, ocorrências, índices de perdas | gerado pelo YbyGIS | **demonstrativo**, marcado `synthetic` e rotulado na interface e no relatório |
| Balanço hídrico quantitativo (Q95, demanda, comprometimento) | ANA | oficial, estimativa nacional (1:1.000.000) |
| Imóveis “Imóveis — exemplo sintético” (fonte `exemplo`) | gerado pelo YbyGIS | **demonstrativo**; a demanda vinda deles é rotulada |
| Parâmetros de cenário | informados pelo usuário | hipotéticos |

### Fontes: o que funciona e o que não funciona (verificado em 27/11/2026)

- **Funciona:**
  - `www.snirh.gov.br`: o inventário de estações do HidroWeb (`Hidroweb_BH/INVENTARIOS_ESTACOES`).
  - GeoPackages da BHO 6 e serviço Atlas 2020 (BHO 2017).
  - API e arquivos do Monitor de Secas.
  - Geoportal do SGB.
  - STAC do INPE.
- **`portal1.snirh.gov.br`:** fora do ar o dia todo (HTTP 500). Por isso a drenagem da BHO 6 como camada vetorial (`load rivers`) não foi importada, e os rios usam a BHO 2017 só para exibição.
- **Séries:**
  - O download do portal HidroWeb exige reCAPTCHA, por isso não é usado.
  - As séries vêm do repositório oficial da ANA `anagovbr/hidro-dados-estacoes-convencionais` (cota e vazão até 2023; chuva só em `.mdb`, não importada). Por isso a série da estação 33680000 aparece como **defasada**.
  - O HidroWebService (dados recentes e telemétricos) exige cadastro. Para usá-lo, defina `YBY_HIDRO_IDENTIFICADOR` e `YBY_HIDRO_SENHA` no ambiente do backend.
- **Disponibilidade hídrica:**
  - O serviço ArcGIS de Q95/balanço do DADOSABERTOS cobre só o Paranapanema, mas isso não vale para os dados nacionais.
  - O Balanço Hídrico Quantitativo por microbacia ([registro de metadados](https://metadados.snirh.gov.br/geonetwork/srv/api/records/35f247ac-b5c4-419e-9bdb-dcb20defb1f4)) cobre o Brasil inteiro, com cenários 2020, 2040 e 2040 com mudança climática, e é usado na avaliação.
  - O servidor `metadados.snirh.gov.br` aceita range requests, mas responde cerca de 1 s por requisição. A consulta espera no máximo 45 s e, se não terminar, conclui em segundo plano e fica guardada.
  - A versão por UGRH (52 MB) não aceita range requests e não foi usada.
- **STAC do INPE:** responde de forma intermitente; consultas a frio às vezes passam de 20 s. A API devolve 503 com a mensagem, sem repetir indefinidamente.

### Espaço em disco

- **Banco `ybygis`:** de 21,6 MB antes dos módulos para **66 MB** (+44 MB). Maiores tabelas: poços 16 MB, domínios 10 MB, séries 9,6 MB, bacias 6,4 MB, estações 2,3 MB e secas 0,7 MB.
- **Banco de testes `ybygis_test`:** 17 MB.
- **Volume Docker `hackbrasil_ybygis-pg`:** 356 MB no total. Inclui os bancos acima, os modelos do PostGIS (cerca de 49 MB, já existentes) e cerca de 210 MB de WAL do PostgreSQL. O WAL é reciclado pelo próprio PostgreSQL até o `max_wal_size` padrão (1 GB) e não guarda dados novos.
- **Build `dist/`:** 3,7 MB.
- **Arquivos temporários:** os ZIPs do Monitor de Secas são baixados para um arquivo temporário e apagados após a importação.
- **Imagens:** CBERS (fundo e NDVI) só em cache de memória.
- **Dependências novas no ambiente virtual:** `pyogrio` (69 MB, com GDAL embutido) e `python-multipart` (0,2 MB). Nenhuma dependência nova no frontend.
- **Total efetivamente acrescentado ao disco:** cerca de 140 MB (44 MB de dados + 17 MB do banco de testes + 69 MB de dependências + build), mais o WAL temporário do PostgreSQL. Nenhuma base nacional foi baixada.

## Principais endpoints (`/api`)

- `GET /health`, `GET /workspace`, `PUT /workspace/settings`
- `GET|POST /datasets`, `PATCH|DELETE /datasets/{id}`, `POST /datasets/{id}/records` (`replace`|`merge`, `baseRev`), `GET /datasets/{id}/records`, `GET /datasets/{id}/tiles/{z}/{x}/{y}.pbf?display=agrupar|pontos`
- `GET /properties?q=&dataset=&cat=&bbox=&zone=&limit=&offset=`, `GET|PUT /properties/{dataset}/{matricula}`
- `GET /zones`, `GET /zones/stats`, `GET|PUT|DELETE /zones/{id}` (`baseRev`), `GET /zones/{id}/stats`, `GET /zones/{id}/properties`
- `GET|POST /layers`, `PATCH|DELETE /layers/{id}`, `GET /layers/{id}/geojson`
- Ativos: `POST /system/assets`, `PATCH|DELETE /system/assets/{id}`, `GET /system/assets/{id}/dependencies`; elementos EPANET: `POST /hydraulic/models/{id}/elements`, `PATCH|DELETE /hydraulic/models/{id}/elements/{eid}`, `GET …/{eid}/dependencies`
- Matrículas do estudo: `GET /consumers/{system}/suggest?lon&lat`, `POST /consumers/{system}`; projeção estatística: `GET /hydraulic/projection/statistical`
- Disponibilidade hídrica: `GET /hydro/{captação}/profile`, `POST /hydro/series`; cenários aceitam `hydro` (modo, período, regra) e `demand_basis` (`cadastral`|`efetiva`); ativos aceitam `expansion_ls` (ampliação hipotética)
- Inundação: `GET /flood/demo-areas`, `POST /flood/{system}/exposure`; cenários aceitam `duration_h`, `events`, `source_ramps`, `tank_init`, `weekend_factor`, `day_factors`, `condition`, `projection`, `flood`
- `GET /cbers/scenes?bbox=`, `GET /cbers/scenes/{id}`, `GET /cbers/tiles/{id}/{z}/{x}/{y}.webp`, `GET /cbers/status`
- `GET /external/status`, `GET /external/relations`, `GET /external/relations/{schema}/{nome}/rows`
- `GET /cbers/ndvi/scenes?bbox=`, `POST /cbers/ndvi` (`{geometry, scene}`)
- `/water`: `basins` (lista, tiles, `at`, `{code}`, `geojson`, `drought`, `diagnosis`), `stations` (tiles, `{code}`, `series`, `series/fetch`), `series/import`, `drought` (`maps`, `import`, tiles, `at`), `intakes` (CRUD, `import`, `assessment`)
- `/ground`: `units` (tiles, `at`, `{id}`), `wells` (tiles, lista, `{id}`, `import`, `levels`), `balance`, `balance/components`, `near`, `municipalities`, `summary`
- `/ops`: `assets`, `events`, `import`, `leak-priority`, `commercial`, `coverage-gaps`, `facades`, `expansion`, `demo`
- `/analysis`: `supply`, `scenario`, `scenarios`, `priorities`, `basin-summary/{code}`
- `/remote`: `layers`, `{id}/identify`
- `/system`: `POST italuis` (cria o estudo), `GET {sistema}`, `POST {sistema}/simulate`, `GET|PATCH assets/{id}` (ficha e edição)
- `/analysis/forecast?station=&variable=&horizon=` (validação retrospectiva)
- `/imports`: `GET contracts`, `POST {tipo}/validate`, `POST {tipo}/commit` (`skip_invalid` só por escolha do usuário)
- `/hydraulic`: `GET engine`, `GET engine/check` (Net1), `GET|POST models`, `GET|DELETE models/{id}`, `GET models/{id}/inp`, `PUT models/{id}/map`, `GET templates/{tipo}.csv?mid=`, `POST models/{id}/csv/{tipo}`
- `/scenarios`: `GET|POST`, `GET|PATCH|DELETE {id}`, `POST {id}/run`, `POST {id}/duplicate`, `GET compare?a=&b=`, `GET {id}/consumers/tiles/{z}/{x}/{y}.pbf?t=`, `GET {id}/consumer?lon=&lat=`

## Limites conhecidos

- **Nuvens:** não há informação de nuvens no catálogo. A mais recente pode estar nublada (21/05/2025 sobre o Cohama), e o usuário escolhe outra data.
- **Imagens:**
  - uma tela nova de imagem ainda leva cerca de 12 s; o limite é a vazão do servidor do INPE;
  - o primeiro acesso a uma área nova leva cerca de 3,5 s a mais, porque calcula os contornos das cenas (uma vez por cena enquanto a API estiver no ar);
  - a divisão em dois hosts funciona em `localhost`. Numa publicação, o certo é servir a API por HTTP/2.
- **Sincronização:**
  - conflitos são detectados por zona;
  - nas bases de imóveis, a detecção vale para importações em uma base do servidor (`baseRev`). Preferências de exibição (cor, transparência, ordem) alteradas sem servidor são substituídas pelas do servidor;
  - uma base importada de novo, sem servidor, com conteúdo idêntico a uma já enviada é reconhecida como a mesma base.
- **Projeto único:** não há vários projetos no servidor (“default”). Arquivos de projeto `.json` continuam servindo para levar ou recuperar projetos.
- **Bases só no servidor:** não aparecem no mapa enquanto ele estiver indisponível.
- **Ruas:** os tiles públicos do OSM servem só para demonstração.
- **Botões Geoprocessar e Geoprocessar + Analisar:** continuam desativados. A análise integrada está em Simulações.
- **Simulação operacional:** médias em L/s num grafo simplificado; sem reservação, variação horária, pressões, qualidade da água ou custo. As capacidades, demandas e conexões do Italuís são demonstrativas.
- **Simulação hidráulica (EPANET):**
  - a rede é demonstrativa e não está calibrada;
  - as perdas reais não variam com a pressão acima de 10 mca;
  - o rebaixamento dos poços não é modelado;
  - os volumes são integrados nos instantes calculados (1 min até 72 h, 5 min em 7 e 30 dias);
  - sem qualidade da água, transientes ou energia;
  - a primeira chamada depois de subir a API é lenta (de 8 a 11 s);
  - planilhas de bombas e reservatórios são só para consulta: a edição desses elementos é pelo `.inp`.
- **Matrículas e setores:** a ligação é espacial (matrícula dentro do polígono do setor). A coluna `setor` do modelo de matrículas fica guardada como atributo, mas ainda não é usada para o vínculo.
- **Ordem das camadas:** a ordem dos grupos e das camadas de Águas fica no navegador (`localStorage`); a das bases e zonas também vai ao servidor.
- **Arquivos nacionais remotos (BHO 6 e balanço da ANA):** cerca de 1 s por requisição em `metadados.snirh.gov.br`. Localizar um ponto numa região ainda não consultada leva de 2 a 11 min; as consultas seguintes ficam guardadas e levam menos de 1 s. A primeira avaliação de uma captação numa região nova pode, então, demorar bastante.
- **NDVI:**
  - a georreferência L4 do INPE não foi conferida com pontos de controle;
  - cenas de órbitas diferentes (205 × 206) podem dar valores bem diferentes em datas próximas;
  - uma cena pedida só pelo identificador pode vir do catálogo sem a CMASK (visto com 28/05/2026). O painel sempre lista as cenas por área, que vêm completas.
- **Balanço hídrico da ANA:** escala 1:1.000.000, nomes de rio da BHO 2017 comparados com os da BHO 6. Só o cenário atual (2020) é mostrado.
- **Balanço subterrâneo:** continua dependendo de componentes de estudo informados; o YbyGIS não estima recarga.
- **Validação hidrológica:** a amostra é limitada às estações do MA que medem vazão e têm área oficial (detalhes acima). Estações sem área oficial nunca validam uma relação.
