# Crateús – CE (Cagece): triagem

Estado: **dados suficientes para o balanço dos açudes; rede urbana bloqueada por falta de dados.** Acesso às fontes em 17/12/2026. Nada aqui é previsão oficial.

```
python studies/crateus/fetch.py    # baixa as fontes para raw/ e grava hash em sources.json
python studies/crateus/triage.py   # refaz os números desta página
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
| 02/12/2012 | Carnaubal abaixo de 5% da curva atual | leituras [2] |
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
- **Aceite do volume:** erro médio de até 2% da capacidade (0,93 hm³ no Carnaubal) e, com o açude abaixo de 10%, de até 0,25 hm³.
- **Aceite de data:** até 30 dias de diferença ao cruzar 5%, 2% e 1%.
- **2013:** a transferência do Flor do Campo entra pela série lida. A perda no rio é resultado, não ajuste.
- **De 04/07/2016 a 28/02/2018:** fora do cálculo de erro, por causa da régua.
- **Rede:** um nó por setor, declarado como não calibrado. Sem validação hidráulica enquanto não houver cadastro ou medições.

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
