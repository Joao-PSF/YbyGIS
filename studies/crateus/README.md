# Crateús – CE (Cagece): triagem

Estado: **modelo dos açudes implementado; não validado hidrologicamente** (um dos dois trechos históricos fica fora dos critérios). **Rede urbana bloqueada por falta de dados.** Acesso às fontes em 17/12/2026. Nada aqui é previsão oficial.

```
python studies/crateus/fetch.py    # baixa as fontes para raw/ e grava hash em sources.json
python studies/crateus/triage.py   # refaz os números desta página
python studies/crateus/hindcast.py # reconstituição com o motor; precisa de YBY_RIBASIM_HOME
python studies/crateus/scenarios.py # cenários de 2027 (cerca de 6 minutos)
```

## Sistema

| Item | Dado | Fonte |
|---|---|---|
| Operador | Cagece; alocação decidida pelo comitê de bacia com a Cogerh | [1][3] |
| Açude Carnaubal (rio Poti) | 46,62 hm³, batimetria concluída em 2022; a ANA ainda publica 87,69 hm³ | [1][2][5] |
| Barragem do Batalhão (jusante) | 2,77 hm³ no portal; 1,64 hm³ no plano; 1,53 hm³ na ANA | [1][2][5] |
| Alocação até 31/01/2027 | Carnaubal 105 L/s (98 urbano, 4 rural, 3 outros); Batalhão 50 L/s (45 urbano, 5 outros) | [3] |
| Alocação ago/2025 a jan/2026 | Carnaubal 163 L/s (156 urbano); Batalhão 5 L/s | [4] |
| Demanda de referência do plano | 140 L/s em normalidade; 101 L/s em escassez | [1] |
| Captação em 2012–2014 | no Batalhão (EEAB-01, 497 m³/h); o Carnaubal solta água pelo rio por comporta com vertedor. De 26/08/2013 a 02/04/2014, captação direta no Carnaubal (EEAB-02, 345 m³/h, adutora de 13,6 km); suspensa quando o Batalhão sangrou | [10] |
| ETA Poty | 650 m³/h de projeto (181 L/s); 480 m³/h em média, 24 h/dia, em abril de 2014 (133 L/s) | [10] |
| Adução | Carnaubal–ETA, 13 km, de 2013; substituída a partir de 2022 | [1][4] |
| Araras–Crateús | 156 km, de montagem rápida, 2015, até 100 L/s; estado atual não encontrado | [1] |
| População | 76.390 em 2022, 55.929 urbana; 80.435 estimada em 2026 | IBGE |
| Rede | 135,7 km em 2013 [10]; 242,8 km mais 8,9 km de adutora de água tratada em 2023 [11]; quatro reservatórios na ETA, 2.370 m³ (500 e 1.000 m³ semienterrados, 750 m³ elevado para a zona alta, 120 m³ para lavar filtros) [10]; cotas de 268 a 310 m [7] | [7][10][11] |
| Ligações ativas | 16.912 em 2012, 17.240 em abril de 2014 [10]; 20.416 em dezembro de 2023 [11] | [10][11] |

**Realejo** não abastece a cidade: a alocação de 2026 é para irrigação e usos difusos [3]. **Lago de Fronteiras** está em obra: entra só como cenário declarado, sem data de conclusão confirmada.

## Demanda e perdas (plano de saneamento e prestação de contas)

| Item | Valor | Equivalente | Fonte |
|---|---|---|---|
| Consumo medido (hidrômetros), média mensal 2008–2012 | 166.198 m³ | 64 L/s | [10] |
| Volume faturado, mesma média | 207.978 m³ | 80 L/s | [10] |
| Índice de perdas (IPD), média 2011–2013 | 32,2% (Ceará: 35,6%) | — | [10] |
| Água não faturada (IANF), média 2011–2013 | 16,7% | — | [10] |
| Vazão média da ETA, abril/2014 | 480 m³/h | 133 L/s | [10] |
| Demanda de projeto na sede | 150 L/hab/dia, perdas incluídas | — | [10] |
| Continuidade em 2023 | 22,8 a 24,0 horas por dia, mês a mês | — | [11] |

Os números não fecham entre si: 64 L/s medidos com 32% de perdas dariam cerca de 95 L/s distribuídos, mas a ETA tratava 133 L/s em abril de 2014. A diferença pode vir da lavagem de filtros, da definição do índice ou do mês escolhido. Fica registrada, sem ajuste. Para o modelo dos açudes, a captação usada é a vazão bruta: 133 L/s em 2014 é o único valor medido; 140 L/s (normal) e 101 L/s (escassez) vêm do plano de secas [1].

A prestação de contas de 2023 não traz volume produzido nem perdas; traz rede, ligações e continuidade.

O plano de saneamento cita o relatório de fiscalização da ARCE RF/CSB/0047/2013: em 2013, rodízio em dias alternados entre zona alta e zona baixa, comunicado às casas, e uma de quatro medições de pressão abaixo de 10 mca em 15/10/2013 [10].

## Cronologia da crise

| Data | Observado | Fonte |
|---|---|---|
| 16/01/2013 | Carnaubal abaixo de 5% da curva atual (2,31 hm³); em 02/12/2012 estava em 3,78 hm³, cerca de 8% | leituras [2] |
| 29/07/2013 | começa a liberação do Flor do Campo pelo rio; chega a Crateús em 10/08 | [8] |
| 09/08 a 30/09/2013 | Flor do Campo perde 7,7 hm³; Carnaubal ganha 2,4 hm³ (as duas quedas incluem evaporação e uso) | leituras [2] |
| 2013 | começa o racionamento; rodízio em dias alternados entre zona alta e baixa | [1][10] |
| 26/08/2013 a 02/04/2014 | captação direta no Carnaubal pela adutora de 13,6 km; volta ao Batalhão quando este sangra | [10] |
| abril/2014 | Carnaubal com 2,0% da capacidade antiga; Batalhão com 93,6% | [10] |
| 16/08/2014 a 08/04/2018 | Carnaubal abaixo de 1% | leituras [2] |
| jan–fev/2015 | rodízio de um dia com água e dois sem | notícia [9] |
| fev–mar/2015 | Carnaubal seco; adutora do Araras entra em operação | entrevista em [1] |
| até 2017 | relatos de 30 a 40 dias sem água em casas | [1] |
| 2020 | Carnaubal sangra | [1], leituras [2] |

Rodízio e dias sem água vêm de entrevista e notícia, não de medição. Servem para datar o evento, não para calcular erro.

## Qualidade das séries

| Série | Cobertura | Atenção |
|---|---|---|
| Carnaubal | 10.503 leituras, 1992–2026; diária de 2012 em diante | de 04/07/2016 a 28/02/2018 a cota é sempre 287,05 m: parece o limite da régua, não uma medição |
| Batalhão | 4.578 leituras, 2013–2026 | na ANA, a cota muda de referência em 25/03/2023 (cerca de 177 m de diferença) |
| Flor do Campo | 9.427, 1999–2026 | — |
| Realejo, Araras | desde 1990 | esparsas antes de 2012 |

O portal recalcula os volumes antigos com a curva atual. Percentuais divulgados na época usavam a capacidade antiga e não são comparáveis.

## Balanço simples

Evaporação aparente: o que sobra da queda do volume depois da captação aprovada. Inclui infiltração e a diferença entre a captação aprovada e a real.

| | Carnaubal | Batalhão |
|---|---|---|
| Ajuste em ago–nov/2025 | 6,1 mm/dia | 8,6 mm/dia |
| Teste em 29/06–17/12/2026, sem novo ajuste: erro médio | 0,10 hm³ | 0,15 hm³ |
| Volume em 17/12/2026, calculado × lido | 4,18 × 4,03 hm³ | 0,63 × 0,78 hm³ |

A Cogerh simulou em junho 1,49 hm³ no Carnaubal e 0,12 hm³ no Batalhão em 31/01/2027 [6]. Em linha reta entre as duas datas, isso daria cerca de 3,0 e 0,6 hm³ em 17/12; as leituras são 4,03 e 0,78 hm³.

**Teste de estresse, sem nenhuma afluência, a partir de 17/12/2026** (evaporação ajustada, com 2 mm/dia a menos e a mais):

| Açude e captação | 31/01/2027 | Cai a 0,5 hm³ | Cai a 0,1 hm³ |
|---|---|---|---|
| Carnaubal, 105 L/s | 2,9 a 3,2 hm³ | 07/06 a 09/08/2027 | 12/07 a 17/09/2027 |
| Carnaubal, 163 L/s | 2,7 a 3,0 hm³ | 04/05 a 11/06/2027 | 28/05 a 07/07/2027 |
| Batalhão, 50 L/s | 0,36 a 0,44 hm³ | 15/01 a 23/01/2027 | 10/03 a 28/03/2027 |

0,5 e 0,1 hm³ são marcas de leitura, não mínimos operacionais: esses não foram encontrados. A captação pode falhar antes.

**Recarga já observada** no Carnaubal, do menor ao maior volume da estação chuvosa, em 27 anos com ao menos 150 leituras: menos de 1 hm³ em 8 anos (2001, 2010, 2012 a 2017); entre 2 e 10 hm³ em 8; mais de 10 hm³ em 11. A contagem não dá a probabilidade de 2027.

## O que falta

| Dado | Para quê | Onde pedir |
|---|---|---|
| Cota mínima de captação no Carnaubal e no Batalhão | data em que a captação falha | Cogerh, Cagece |
| Captação medida, e não só aprovada | separar captação de evaporação | Cogerh |
| Volume produzido mês a mês de 2012 a 2018 | captação real no período da crise; o plano só dá a média de abril/2014 | Cagece, SINISA |
| Rede (.inp ou cadastro), bombas e curvas | pressão e atendimento por setor; um estudo da UFC tem modelo com 1.657 nós, não publicado [7] | Cagece, autores |
| Calendário executado do rodízio de 2013 a 2017 | validar interrupção | Cagece, ARCE |
| Estado da adutora do Araras e vazão dos poços | alternativas em 2027 | Cogerh, Sohidra |
| Afluência e chuva diária na bacia | reconstituição com recarga e cenários de clima | Funceme, HidroWeb |

## Critérios para o modelo

Fixados antes do modelo. O resultado de 2026 no balanço simples já era conhecido, então a prova independente é a queda de 2012 a 2014:

- **Ajuste:** estação seca (agosto a novembro) de 2021 a 2025, um valor de evaporação por mês. **Teste:** 2026 e a queda de 2012 a 2014, sem novo ajuste.
- **Aceite do volume:** erro médio de até 2% da capacidade (0,93 hm³ no Carnaubal) e, com o açude abaixo de 10%, de até 0,25 hm³. Os números foram fixados para o Carnaubal; para o Batalhão não foi fixado critério antes do modelo, e o estado dele fica pendente.
- **Aceite de data:** até 30 dias de diferença ao cruzar 5%, 2% e 1%.
- **2013:** a transferência do Flor do Campo entra pela série lida. A perda no rio é resultado, não ajuste.
- **De 04/07/2016 a 28/02/2018:** fora do cálculo de erro, por causa da régua.
- **Rede:** um nó por setor, declarado como não calibrado. Sem validação hidráulica enquanto não houver cadastro ou medições.

## Modelo e reconstituição

Configurado pelo contrato genérico do motor (EPANET + Ribasim), sem código próprio de Crateús. Entradas em [model/](model/), resultados em [hindcast.json](hindcast.json); o teste `backend/tests_engine/test_studies.py` refaz as entradas salvas (também duas de 2027) e confere os volumes finais. Esse teste só garante que os números se repetem; não é validação física. O aceite de cada critério, por açude e trecho, fica gravado em `hindcast.json` (verdadeiro, falso ou não avaliado).

**Como está montado:** Carnaubal e Batalhão como mananciais com as curvas do portal; a cidade como um nó (fidelidade `sectors`, calibração `none`). Em 2012–2014 a captação é no Batalhão e o Carnaubal solta água pelo rio [10]; em 2026, captação nos dois, com a alocação aprovada [3]. Afluência zero. As hipóteses vão escritas em cada entrada.

**Desvios dos critérios, declarados antes de rodar:**
- A evaporação foi ajustada só em 2025, e não em 2021–2025: não encontrei a captação aprovada de 2021 a 2024. Resultado: agosto 4,41, setembro 5,75, outubro 6,98, novembro 7,58 mm/dia; nos outros meses, a média, 6,18 mm/dia (hipótese).
- A queda de 2012–2014 é testada em dois trechos, 01/01/2012–08/08/2013 e 20/05–31/12/2014. O trecho do meio fica de fora: tem a soltura do Flor do Campo, a troca de captação e a sangria do Batalhão em 2014, que exigiriam afluência.
- Captação de 130 L/s, a média operada de 2008 a 2014 pelo plano de secas [1], com sensibilidade de 101 e 140 L/s. O rodízio não está representado.

**Carnaubal, simulado × lido, sem novo ajuste:**

| Trecho | Erro médio (aceite 0,93) | Abaixo de 10% (aceite 0,25) | Cruza 5% | Cruza 2% | Cruza 1% (aceite ±30 dias) |
|---|---|---|---|---|---|
| 2012–2013, 130 L/s | 0,62 hm³ | **0,31 hm³** | +13 dias | **−32 dias** | **−51 dias** |
| 2012–2013, 101 L/s | 0,59 | **0,53** | **+43** | +5 | −10 |
| 2012–2013, 140 L/s | 0,69 | **0,32** | +3 | **−42** | **−64** |
| 2014, 130 L/s | 0,12 | 0,12 | não avaliado (já abaixo no início) | +7 | −12 |
| 2014, 101 L/s | 0,12 | 0,12 | não avaliado | +18 | 0 |
| 2014, 140 L/s | 0,12 | 0,12 | não avaliado | +3 | −16 |
| 2026, 105 + 50 L/s | 0,13 | 0,17 | não avaliado (sem cruzamento) | não avaliado | não avaliado |

Em negrito, o que fica fora do critério. Sinal negativo: o modelo chega antes da leitura.

- **2012–2013:** com 130 L/s, o modelo esvazia o Carnaubal cedo demais abaixo de 2%. Chega a zero, quando a leitura parou em 0,21 hm³. O volume morto abaixo da comporta não é conhecido e não está no modelo. A redução da captação pelo rodízio de 2013 também não está representada.
- **Nenhuma das três vazões passa em todos os critérios em 2012–2013.** Não escolhi a vazão que melhor encaixa: isso seria ajustar no período de teste.
- **Batalhão: estado pendente.** Não foi fixado critério para ele antes do modelo. Como referência, a regra de 2% da capacidade daria 0,055 hm³, e o erro médio passa disso em quase todos os casos: 0,48 hm³ em 2012–2013 a 130 L/s (só 97 leituras, de maio a agosto de 2013, com volume inicial de 1,7 hm³ por hipótese), 0,21 em 2014 e 0,09 em 2026. Um critério definido agora, depois de ver esses números, não poderia contar como teste independente.
- **2014:** os critérios de volume e de data são atendidos nas três vazões.
- **2026:** final calculado de 4,23 × 4,03 hm³ lidos no Carnaubal e de 0,97 × 0,78 no Batalhão. O balanço simples tinha dado 0,10 hm³ de erro no Carnaubal; o motor usa evaporação por mês.

**Não verificado:** afluência e chuva (nenhuma série diária da bacia), captação real mês a mês, volume morto, perda no rio, pressão e atendimento na cidade.

## Cenários de 2027

O ano de 2027 inteiro, de 01/01/2027 00h a 01/01/2028 00h (fim exclusivo, 365 dias completos), com o mesmo modelo testado em 2026. Script: `scenarios.py`; resultados, com os contadores de qualidade de cada execução: [scenarios.json](scenarios.json).

**Mesmo ponto de partida:** uma preparação comum vai das leituras de 17/12/2026 (Carnaubal 4,03 hm³, Batalhão 0,78 hm³) até 01/01/2027, com a alocação em vigor (105 + 50 L/s) e sem afluência. Todas as execuções de 2027 partem do estado dela: Carnaubal 3,683 hm³ e Batalhão 0,658 hm³. As alternativas só diferem a partir de janeiro. A sensibilidade da evaporação também parte desse estado.

**Clima e operação variam de forma independente:** cada clima roda com cada operação.

**Clima:** a afluência de janeiro a junho de um ano já observado, aplicada a 2027 pelo dia do ano. De julho a dezembro não há afluência. Foi derivada das leituras dos dois açudes: a subida do volume mais a evaporação do modelo, entre leituras seguidas, nunca negativa. É uma aproximação da entrada líquida, não a contribuição natural da bacia:
- **Pode ficar abaixo da real:** a captação daquele ano, que não é conhecida, não foi somada de volta, e a sangria acima da curva não aparece.
- **Pode ficar acima da real:** no Batalhão, a soltura do Carnaubal pelo rio, quando houve, entra como afluência (anos em que a captação era no Batalhão, até 2021). Chuva direta e arredondamento das leituras também entram.

Entram os anos com leituras cobrindo a estação nos dois açudes: 2014–2016 e 2019–2026. Ficaram de fora 2013 (o Batalhão só tem leituras a partir de maio) e 2017 e 2018 (régua parada no Carnaubal). Mais um clima sem nenhuma afluência, que é teste de estresse, não previsão. Nenhum ano é tratado como mais provável que outro, e o conjunto não é uma previsão probabilística.

**Operação**, o ano inteiro, como **meta de captação bruta**:
- `alocacao-2026`: 105 L/s no Carnaubal e 50 L/s no Batalhão, a resolução 01/2026, que vale até 31/01/2027; daí em diante, por hipótese. Dos 155 L/s, 143 são para a cidade (98 + 45); os outros 12 L/s, rural e outros usos, não estão separados no modelo.
- `plano-escassez-101` e `plano-normal-140`: as demandas de escassez e de normalidade do plano de secas, 2/3 do Carnaubal e 1/3 do Batalhão [1]. O plano não separa os usos.

**O que a tabela mostra:**
- **Percentual:** a água captada dividida pela meta de captação bruta da própria operação. Não é o atendimento da cidade, que depende de perdas, ETA e rede, fora do modelo. As metas são diferentes, então um percentual maior com meta menor pode significar menos água captada; o volume captado está em `scenarios.json`.
- **Data:** o primeiro dia com captação abaixo de 95% da meta.
- **Volume do Carnaubal:** o volume ao fim de 31/12, isto é, o estado de 01/01/2028 00h.
- **Volume morto:** o modelo leva o açude até zero, porque o volume morto não é conhecido. A falta pode começar antes do que a tabela mostra.
- **⚠:** execução com intervalos fora da tolerância do balanço.

A tabela compara sem ordenar e não indica uma operação. Cada célula: percentual da meta captada; primeiro dia abaixo de 95% da meta; Carnaubal ao fim de 31/12.

| Clima (jan–jun) | Afluência Carnaubal / Batalhão, hm³ | alocacao-2026 (155,0 L/s) | plano-escassez-101 (101,0 L/s) | plano-normal-140 (140,0 L/s) |
|---|---|---|---|---|
| sem afluência (estresse) | 0,00 / 0,00 | 51,9%, 17/04, 0,00 hm³ | 66,6%, 19/05, 0,00 hm³ ⚠ | 55,1%, 22/04, 0,00 hm³ |
| 2014 | 1,65 / 3,37 | 91,2%, 14/11, 0,00 hm³ | 100,0%, nenhum, 0,22 hm³ | 95,2%, 05/12, 0,00 hm³ |
| 2015 | 0,64 / 3,14 | 81,3%, 22/09, 0,00 hm³ | 94,8%, 03/12, 0,00 hm³ | 85,0%, 11/10, 0,00 hm³ |
| 2016 | 0,26 / 0,87 | 64,4%, 06/08, 0,00 hm³ | 82,1%, 01/10, 0,00 hm³ ⚠ | 68,4%, 15/08, 0,00 hm³ |
| 2019 | 8,57 / 3,07 | 100,0%, nenhum, 3,17 hm³ | 100,0%, nenhum, 4,04 hm³ | 100,0%, nenhum, 3,41 hm³ |
| 2020 | 50,46 / 3,11 | 100,0%, nenhum, 31,44 hm³ | 100,0%, nenhum, 32,49 hm³ | 100,0%, nenhum, 31,77 hm³ |
| 2021 | 14,46 / 3,13 | 100,0%, nenhum, 6,96 hm³ | 100,0%, nenhum, 7,93 hm³ | 100,0%, nenhum, 7,27 hm³ |
| 2022 | 10,80 / 3,55 | 100,0%, nenhum, 4,40 hm³ | 100,0%, nenhum, 5,31 hm³ | 100,0%, nenhum, 4,69 hm³ |
| 2023 | 19,48 / 2,21 | 100,0%, nenhum, 11,04 hm³ | 100,0%, nenhum, 12,04 hm³ | 100,0%, nenhum, 11,35 hm³ |
| 2024 | 10,51 / 3,01 | 100,0%, nenhum, 4,42 hm³ | 100,0%, nenhum, 5,29 hm³ | 100,0%, nenhum, 4,70 hm³ |
| 2025 | 6,43 / 2,69 | 100,0%, nenhum, 1,67 hm³ | 100,0%, nenhum, 2,54 hm³ | 100,0%, nenhum, 1,92 hm³ |
| 2026 | 6,06 / 2,96 | 100,0%, nenhum, 1,47 hm³ | 100,0%, nenhum, 2,30 hm³ | 100,0%, nenhum, 1,70 hm³ |

**Avisos de qualidade:** 4 execuções, todas de `plano-escassez-101`, têm intervalos marcados `mass_balance`, entre 36 e 94 cada. Acontecem quando o açude está vazio e a vazão é quase nula. Na execução sem afluência, o maior resíduo foi 0,00034 m³ (0,34 litro) num intervalo que retirou 0,024 m³: passa da tolerância de 1% só porque o volume é minúsculo. A tolerância não foi alterada. Um limite mínimo em volume precisa de justificativa física e fica para o motor. Nenhuma execução teve falta de convergência.

**Sensibilidade da evaporação**, sem afluência:

| Operação | Evaporação ×0,8 | ×1,0 | ×1,2 |
|---|---|---|---|
| alocacao-2026 | 56,3%, abaixo de 95% desde 23/04 | 51,9%, abaixo de 95% desde 17/04 | 48,2%, abaixo de 95% desde 11/04 |
| plano-escassez-101 | 73,5%, abaixo de 95% desde 30/05 ⚠ | 66,6%, abaixo de 95% desde 19/05 ⚠ | 61,1%, abaixo de 95% desde 10/05 ⚠ |
| plano-normal-140 | 60,1%, abaixo de 95% desde 29/04 | 55,1%, abaixo de 95% desde 22/04 | 50,9%, abaixo de 95% desde 16/04 |

**Não entram:** a adutora do Araras e poços (o estado atual não é conhecido), Lago de Fronteiras (sem data), regras de racionamento por estado de seca (os limiares do plano não foram transcritos), chuva sobre o lago separada da evaporação, outros usos separados da captação urbana, rede e pressão na cidade.

## Fontes

1. [Plano de Gestão Proativa de Secas, Hidrossistema Carnaubal](https://www.cogerh.com.br/wp-content/uploads/planosgestaodesecas/Plano%20de%20Gesta%CC%83o%20Proativa%20de%20Secas%20-%20Hidrossistema%20Carnaubal-%20final.pdf), Cogerh/UFC. A vazão de 98% de garantia do Carnaubal aparece como 125,33 L/s na tabela 2.1 e 69,32 L/s no texto: não usar sem esclarecer.
2. [Portal Hidrológico do Ceará](https://www.hidro.ce.gov.br/), curvas e leituras. Licença de redistribuição não informada: por isso `raw/` não é versionado.
3. [Resolução 01/2026 do comitê](http://www.cbhsertoesdecrateus.com.br/wp-content/uploads/2026/08/Resolucao-01.2026-CBHSC-Comite-aprova-vazoes-da-operacao-2026.2-02.07.2026.pdf)
4. [Resolução 01/2025 do comitê](http://www.cbhsertoesdecrateus.com.br/wp-content/uploads/2025/06/Resolucao-01.2025-CBHSC-Comite-aprova-vazoes-da-operacao-2025.2-11.06.2025.pdf)
5. [SAR/ANA](https://www.ana.gov.br/sar0/Medicao), códigos 12109 (Carnaubal) e 12523 (Batalhão)
6. [Ata da 24ª reunião extraordinária do comitê, 02/07/2026](http://www.cbhsertoesdecrateus.com.br/wp-content/uploads/2026/08/Ata-da-24a-reuniao-extraordinaria-do-CBHSC.pdf)
7. [Análise hidráulica da rede de Crateús](https://abes-dn.org.br/wp-content/uploads/2023/05/ESANT_v3n1_87-96.pdf), Cavalcante e outros, 2023
8. [Conclusão da adutora emergencial](https://vermelho.org.br/?p=287901), agosto de 2013
9. [Rodízio em fevereiro de 2015](http://radialistajucelinoaraujo.blogspot.com/2015/02/abastecimento-dagua-iminencia-de.html), imprensa local
10. [Plano Municipal de Saneamento Básico de Crateús, água e esgoto](https://www.arce.ce.gov.br/wp-content/uploads/sites/53/2015/11/pmsb-crates-gua-e-esgoto-1.pdf), Prefeitura, ARCE e Cagece, 2015. Dados da Cagece de 2013 e 2014. Baixado pelo navegador (o site recusa acesso automático); sha256 04b53901…a822a58.
11. [Prestação de contas de Crateús, exercício 2023](https://www.arce.ce.gov.br/wp-content/uploads/sites/53/2024/06/2.-Relatorio-de-Prestacao-de-Contas-de-Crateus-Exercicio-2023.pdf), Cagece. Baixado pelo navegador; sha256 07924e9c…6a7ca.
