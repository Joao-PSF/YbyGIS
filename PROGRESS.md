# PROGRESS — motor modular

Branch `motor-modular`, atualizado em 16/12/2026. Guia de uso: [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md). Conectores: [docs/CONECTORES.md](docs/CONECTORES.md). Auditoria: [docs/AUDITORIA_P0.md](docs/AUDITORIA_P0.md).

| Etapa | Estado | Prova ou pendência |
|---|---|---|
| P0 Auditoria | feita em parte | matriz, build, Vitest. Faltam a suíte com PostGIS e a referência das telas (Docker local parado) |
| P1.1 Motor e linha de comando | aceite cumprido | roda só com a biblioteca padrão, pydantic e o EPANET (`test_runs_in_a_clean_environment`) |
| P1.2 API e resultados incrementais | aceite cumprido | `backend/examples/cliente.py`: 30 dias, 2.881 instantes; 2.870 e 2.827 chegaram antes do fim; retomada, histórico, exportação e linha de comando iguais |
| P1.3 Cliente independente e QGIS | aceite cumprido | [docs/CONECTORES.md](docs/CONECTORES.md): 11 verificações no QGIS 3.40.12 e no 3.44.4 |
| P1.3 ArcGIS Pro | **integração nativa pendente** | adaptador e teste de contrato prontos; falta licença. Roteiro em docs/CONECTORES.md |
| P1.4 Web como cliente e retirada da demonstração | não iniciada | a matriz lista as dependências |
| P2, P3, P4 (Crateús primeiro), P5 | não iniciadas | a triagem de dados de Crateús ainda não foi feita |

**Referências numéricas do motor:** fórmula de Hazen-Williams à mão (2 mm de carga); Net1 e Net3 da EPA × WNTR por 24 h (0,01 m e
0,05 L/s); rede de Quixadá × cálculo atual (0,005, o arredondamento antigo).

**Origem da "água artificial" (item 1 da tabela 0.1 abaixo):** o EPANET arredonda o tempo de esvaziar o tanque para segundos inteiros e
entrega um passo inteiro com o resto. O motor novo evita isso no cálculo. A simulação de 365 dias continua com a correção posterior.

**Tempo medido nesta máquina (24 h, passo e saída de 15 min, sem gravação):** Net3 (97 nós) 0,07 s; ky4 (964 nós) 0,7 s; Net6 (3.356 nós) 3,7 s,
com o primeiro instante em 0,03 s.

---

# PROGRESS — El Niño 2027 · Segurança Hídrica em Quixadá

> *Não controlamos o próximo El Niño. Controlamos a decisão antes do Dia Zero.*

Atualizado em 12/12/2026. Ponto de restauração da versão anterior: tag local `restore/pre-elnino-2027` (commit `4683a29`).

## 0. Revisão crítica da simulação (12/12/2026) — por que ~98% e o que foi corrigido

**Pergunta:** uma estiagem severa em 2027 mantinha ~98% de atendimento. Era defeito do motor ou comportamento físico?
**Resposta curta:** as duas coisas. O motor tinha **cinco defeitos que inflavam o atendimento** (corrigidos abaixo). Corrigidos, o
atendimento sem mitigação cai para **94,83%** — e o motivo de **não despencar em 2027** é físico e verificado com dados: o açude começa
2027 com 68 hm³ e, num ano como 2016, perde ~30 hm³; ele termina 2027 acima do nível em que Quixadá já operou (30 hm³ em 2017, 12 hm³
em 2022). Pelo Plano de Secas, o abastecimento humano só é cortado na **seca severa**, que no cenário chega em **julho de 2028**.

### 0.1 Causas encontradas e correções

| # | Causa encontrada no código | Efeito | Correção |
|---|---|---|---|
| 1 | **EPANET retirava água de tanque vazio** sob déficit (lacuna de massa de −3% a −19%: mais água entregue do que entrou) | inflava o atendimento justamente nos períodos críticos (ex.: demanda +60%: 85,3% → real 69,0%) | balanço diário fonte + variação dos tanques × saídas; o excedente é **removido das entregas** (76.598 m³ no cenário sem mitigação). Tolerância de 3% mantida e reportada à parte |
| 2 | **Sem água de processo da ETA** (captado = tratado) | 140 L/s brutos pareciam bastar para 138 L/s | 3% da água bruta (hipótese; faixa usual 2–5%): 140 L/s brutos = 135,8 L/s úteis |
| 3 | **Todas as perdas SINISA tratadas como vazamento** (GTA1218 não separa reais e aparentes) | perdas aparentes (água consumida e não faturada) fora da demanda requerida; redução de "perdas físicas" superestimada | 35% aparentes (hipótese) passam à demanda requerida; só 65% são vazamento e só eles são reduzidos pela mitigação |
| 4 | **Afluências reconstruídas com saída de estado Normal** (703 L/s) em anos de seca | recarga artificial: 2016 tinha 13,10 hm³, o consistente é **11,26 hm³** (−14%) | cada mês reconstruído com a saída do estado do plano no início do mês — a mesma que o cenário aplica; teste de reprodução de 2016 (±1 hm³) |
| 5 | **Regras do plano lidas da imagem da Fig. 5.5** (290/220/137 L/s) | seca severa com 116 L/s para Quixadá | texto do item 5.3.1 e Tab. 5.2 (cenário A escolhido, Racionamento 1): Alerta 297,5; **Seca 230** (= Fig. 5.6); Seca severa 150,2 L/s; Quixadá 127,4 L/s (−9%) |
| 6 | "Rede desconectada" tratada como falha numérica; lacuna de massa dividida pela fonte (= 0 sem captação) | captação desligada dava execução inválida (−4.519%) e o teste foi trocado por 60 L/s | desconexão causada por links fechados = **indisponibilidade física** (atendimento vai a zero quando os reservatórios esvaziam); falhas numéricas continuam invalidando; lacuna relativa ao maior volume envolvido |
| 7 | Mitigação reduzia a demanda de referência (−5% "campanha") | melhorava o indicador reduzindo o denominador | removida; substituída por **operação estratégica do reservatório R-QXD** (religar a EEAT a 4,8 m) |
| 8 | Cota do açude transferida ao EPANET, mas a curva da bomba tem folga (68 m a 170 L/s; necessário ~45 m) | cota baixa nunca limitava a captação | limite físico representado por **volume operável** (pleno ≥ 11 hm³ — o sistema operou a 11,8 hm³ em jan/2022 —, zero em 3 hm³; hipótese explícita) |

Verificados sem defeito: carga do açude varia dia a dia no EPANET; restrições diárias entram no dia em que ocorrem (controles
diários, não mensais); tanques preservados entre meses; nó EXPORTACAO e vazamentos fora do atendimento; nenhuma entrega contada em
nó sem pressão; os 138 L/s são **produção bruta** (consumo 74,7 + não faturado autorizado 4,72 + perdas 54,41 + exportação 4,24 L/s),
não consumo líquido; per capita ≈ 125 L/hab·dia (74,7 L/s ÷ 51.527 hab.).

### 0.2 Demanda de Quixadá (SINISA 2024, CAGECE sede; L/s = volume anual ÷ 365 dias)

| Componente | L/s | Tratamento no modelo |
|---|---|---|
| Produção (GTA1001, saída da ETA) | 138,07 | referência |
| Consumo medido/estimado (GTA1211) | 74,70 | demanda requerida |
| Autorizado não faturado (GTA1207) | 4,72 | demanda requerida |
| Perdas (GTA1218, sem separação) | 54,41 | 35% aparentes → demanda requerida (19,04); 65% vazamento (35,37) |
| Exportação (GTA1203) | 4,24 | saída na ETA, fora do atendimento |
| Água de processo da ETA (não declarada) | ≈ 4,2 | 3% da água bruta (hipótese) |
| **Água bruta necessária** | **≈ 142,3** | alocação do plano: 140 L/s |
| Capacidade da ETA Quixadá (modelo) | 166,7 | FCV-CAP / FCV-ETA |

Sazonalidade e calor: SINISA dá só a média anual; não há série oficial de consumo mensal — **não incluída** (limitação).

### 0.3 Testes extremos de consistência (semana de outubro, tanques a meio nível) — `python -m app.elnino_checks`

| # | Caso | Atendimento | Horas sem água por setor (7 dias) | Observação |
|---|---|---|---|---|
| 1 | Captação 140 L/s | 95,1% | 4,4 | 134,2 L/s efetivamente bombeados (ciclos da bomba pelo nível da ETA) |
| 2 | 100 L/s | 70,1% | 38,8 | proporcional à água útil (97 ÷ 138) |
| 3 | 60 L/s | 41,4% | 88,9 | |
| 4 | 20 L/s | 13,0% | 142,4 | |
| 5 | 0 L/s | 0,8% | 165,4 | só a água já reservada |
| 6 | Reservatórios cheios, captação desligada | 1,5% | 163,2 | ~1.600 m³ reservados; depois zero |
| 7 | Reservatórios vazios, captação desligada | **0,0%** | 168,0 | |
| 8 | Afluência zero por 365 dias | 93,0% | 372 h/ano | seca severa já em jul/2027 (Quixadá 127,4 L/s); açude termina em 30,1 hm³ |
| 9 | Demanda 60% acima | 69,0% | 17,3 | antes da correção 1: 85,3% (água artificial) |
| 10 | ETA parada | 0,8% | 165,4 | |
| 11 | Cota caindo 114,4 → 110,6 m | 95,1% | 4,4 | a cota não limita a bomba do modelo (folga); a curva cota–volume do SAR não desce abaixo de 110,6 m |
| 12 | Mesma descida com volume operável | 66,5% | 51,5 | captação 140 → 87,5 → 35 → 0 L/s |

Todos sem falha numérica; desconexões registradas como indisponibilidade física.

### 0.4 Validação histórica

| Período (1/jul → 31/dez) | Observado inicial | Simulado final | Observado final | Erro |
|---|---|---|---|---|
| 2016 | 50,5 | 32,8 | 30,8 | +2,0 hm³ |
| 2017 | 36,9 | 22,5 | 23,1 | −0,6 hm³ |
| 2020 | 43,9 | 28,2 | 28,0 | +0,2 hm³ |
| 2021 | 22,6 | 11,1 | 12,9 | −1,8 hm³ (modelo mais pessimista) |

Ano análogo: em 2016 o açude caiu de 60,7 (jan) para 30,7 hm³ (jan/2017); o cenário sem mitigação cai de 68,3 para 37,6 hm³.
Registros operacionais (imprensa local, CAGECE): em 2017, com o açude entre ~4% e 8%, houve água turva, mudança do ponto de captação,
**rodízio por quedas de energia** e baixa vazão atribuída a **intervenções indevidas na adutora** — nem toda interrupção foi falta de água
([Monólitos Post, ago/2017](https://www.monolitospost.com/2017/08/18/cagece-emite-nota-explicando-motivos-da-falta-de-agua-que-ha-quatro-dias-atinge-quixada/),
[out/2017](https://www.monolitospost.com/2017/10/18/tv-monolitos-gerente-da-cagece-esclarece-sobre-abastecimento-de-agua-aos-consumidores-de-quixada/),
[Diário de Quixadá](https://diariodequixada.com.br/cidades/com-chuvas-de-marco-volume-do-acude-pedras-brancas-foi-de-6-32-para-8-21)).
Não há série oficial de continuidade/rodízio da CAGECE incorporada: **calibração do atendimento não é possível** — modelo PRELIMINAR.

### 0.5 Sensibilidade (cenário sem mitigação)

| Hipótese | Volume final | Seca severa | Atendimento | Horas sem água/setor |
|---|---|---|---|---|
| Base (análogo 2016) | 37,6 hm³ | não em 2027 (jul/2028) | 94,83% | 237 |
| Quadra chuvosa mais seca do registro (2021) | 35,9 hm³ | não em 2027 | 94,84% | 236 |
| Afluência zero (+ degradação desde 30 hm³, tipo 2017) | 30,1 hm³ | jul/2027 | 93,04% | 372 (a degradação não é acionada: o volume não passa abaixo de 30 hm³) |
| Água de processo 5% | 37,5 hm³ | não em 2027 | 94,39% | 283 |

### 0.6 Tabela mensal dos dois cenários finais (m³ salvo indicado; afluência, evaporação e retiradas concorrentes em hm³)

#### El Niño 2027 sem mitigação

| Mês | V inicial (hm³) | Afluência | Evaporação | Retiradas concorrentes | Captado (m³) | Tratado | Distribuído | Requerido | Entregue | Déficit | V final (hm³) | Cota final (m) | Interrupção (h/setor) | Baixa pressão (h/setor) | Atendimento |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 01 (alerta) | 68,26 | 3,44 | 2,31 | 1,19 | 360.452 | 349.639 | 341.977 | 264.384 | 250.837 | 13.546 | 67,83 | 116,30 | 20,1 | 8,4 | 94,88% |
| 02 (normal) | 67,83 | 1,06 | 2,09 | 1,36 | 325.886 | 316.110 | 309.004 | 238.798 | 226.450 | 12.348 | 65,11 | 116,14 | 18,2 | 7,6 | 94,83% |
| 03 (normal) | 65,11 | 1,11 | 2,27 | 1,51 | 360.814 | 349.989 | 342.109 | 264.384 | 250.728 | 13.656 | 62,08 | 115,97 | 20,2 | 8,5 | 94,83% |
| 04 (normal) | 62,08 | 4,42 | 2,15 | 1,46 | 349.003 | 338.533 | 330.875 | 255.855 | 242.465 | 13.390 | 62,54 | 116,00 | 20,0 | 8,2 | 94,77% |
| 05 (alerta) | 62,54 | 0,93 | 2,19 | 1,19 | 360.805 | 349.981 | 342.167 | 264.384 | 250.696 | 13.688 | 59,72 | 115,80 | 20,2 | 8,4 | 94,82% |
| 06 (alerta) | 59,72 | 0,30 | 2,05 | 1,16 | 349.188 | 338.712 | 331.084 | 255.855 | 242.639 | 13.216 | 56,47 | 115,60 | 19,5 | 8,2 | 94,83% |
| 07 (seca) | 56,47 | 0,00 | 2,05 | 1,01 | 360.814 | 349.989 | 342.180 | 264.384 | 250.717 | 13.667 | 53,04 | 115,36 | 20,2 | 8,4 | 94,83% |
| 08 (seca) | 53,04 | 0,00 | 1,96 | 1,01 | 360.746 | 349.924 | 342.067 | 264.384 | 250.683 | 13.700 | 49,71 | 115,13 | 20,2 | 8,5 | 94,82% |
| 09 (seca) | 49,71 | 0,00 | 1,79 | 0,98 | 349.087 | 338.615 | 331.012 | 255.855 | 242.602 | 13.253 | 46,59 | 114,93 | 19,6 | 8,2 | 94,82% |
| 10 (seca) | 46,59 | 0,00 | 1,78 | 1,01 | 360.822 | 349.997 | 342.214 | 264.384 | 250.733 | 13.650 | 43,44 | 114,66 | 20,0 | 8,4 | 94,84% |
| 11 (seca) | 43,44 | 0,00 | 1,60 | 0,98 | 349.264 | 338.786 | 331.202 | 255.855 | 242.679 | 13.176 | 40,50 | 114,42 | 19,2 | 8,1 | 94,85% |
| 12 (seca) | 40,50 | 0,00 | 1,57 | 1,01 | 360.923 | 350.095 | 342.287 | 264.384 | 250.769 | 13.614 | 37,56 | 114,16 | 19,8 | 8,4 | 94,85% |

#### El Niño 2027 com mitigação

| Mês | V inicial (hm³) | Afluência | Evaporação | Retiradas concorrentes | Captado (m³) | Tratado | Distribuído | Requerido | Entregue | Déficit | V final (hm³) | Cota final (m) | Interrupção (h/setor) | Baixa pressão (h/setor) | Atendimento |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 01 (alerta) | 68,26 | 3,44 | 2,31 | 1,19 | 360.452 | 349.639 | 341.977 | 264.384 | 250.837 | 13.546 | 67,83 | 116,30 | 20,1 | 8,4 | 94,88% |
| 02 (normal) | 67,83 | 1,06 | 2,09 | 1,08 | 325.626 | 315.857 | 308.783 | 238.798 | 226.905 | 11.893 | 65,40 | 116,16 | 17,6 | 7,2 | 95,02% |
| 03 (normal) | 65,40 | 1,11 | 2,29 | 1,19 | 374.976 | 363.726 | 355.227 | 264.384 | 263.168 | 1.215 | 62,65 | 116,01 | 2,6 | 3,8 | 99,54% |
| 04 (normal) | 62,65 | 4,42 | 2,18 | 0,98 | 361.553 | 350.706 | 342.265 | 255.855 | 255.326 | 529 | 63,55 | 116,05 | 1,1 | 2,4 | 99,79% |
| 05 (alerta) | 63,55 | 0,93 | 2,22 | 1,01 | 371.347 | 360.206 | 351.491 | 264.384 | 263.872 | 511 | 60,87 | 115,89 | 1,1 | 2,2 | 99,81% |
| 06 (alerta) | 60,87 | 0,30 | 2,07 | 0,98 | 356.958 | 346.249 | 337.958 | 255.855 | 255.591 | 264 | 57,75 | 115,69 | 0,5 | 2,0 | 99,90% |
| 07 (seca) | 57,75 | 0,00 | 2,07 | 1,01 | 366.383 | 355.391 | 347.187 | 264.384 | 264.174 | 210 | 54,30 | 115,45 | 0,3 | 2,4 | 99,92% |
| 08 (seca) | 54,30 | 0,00 | 2,00 | 1,01 | 365.660 | 354.690 | 346.186 | 264.384 | 264.329 | 54 | 50,92 | 115,22 | 0,0 | 1,1 | 99,98% |
| 09 (seca) | 50,92 | 0,00 | 1,81 | 0,98 | 353.590 | 342.982 | 335.048 | 255.855 | 255.793 | 62 | 47,77 | 115,01 | 0,0 | 1,8 | 99,98% |
| 10 (seca) | 47,77 | 0,00 | 1,82 | 1,01 | 365.383 | 354.422 | 346.047 | 264.384 | 264.305 | 79 | 44,57 | 114,75 | 0,0 | 2,0 | 99,97% |
| 11 (seca) | 44,57 | 0,00 | 1,65 | 0,98 | 353.808 | 343.194 | 334.936 | 255.855 | 255.810 | 45 | 41,59 | 114,50 | 0,0 | 1,2 | 99,98% |
| 12 (seca) | 41,59 | 0,00 | 1,59 | 1,01 | 365.316 | 354.356 | 346.273 | 264.384 | 264.308 | 76 | 38,62 | 114,26 | 0,0 | 2,2 | 99,97% |


### 0.7 Comparação

| Indicador | Sem mitigação | Com mitigação |
|---|---|---|
| Data da primeira restrição | 01/01/2027 | 01/01/2027 |
| Data da primeira interrupção (dia classe interrupção, ≥ 6 h/dia) | não ocorre | não ocorre |
| Pior dia | 20/04/2027 (94,5%) | 03/01/2027 (94,6%) |
| Pior mês | 04/2027 (94,77%) | 01/2027 (94,88%) |
| Maior interrupção contínua de um setor inteiro | 0 h | 0 h |
| Horas sem água (média por setor, ano) | 237,2 | 43,2 |
| Déficit acumulado | 160.904 m³ | 28.484 m³ |
| Atendimento volumétrico | 94,83% | 99,08% |
| Setores com dias comprometidos | QN, QO, QS, QE | QN, QO, QS, QE |
| Volume mínimo do açude | 37,6 hm³ (31/12/2027) | 38,6 hm³ (31/12/2027) |
| Horas sem água evitadas (soma dos setores) | — | 776 h |
| Volume preservado no açude em 31/12 | — | 1,06 hm³ |
| Ganho de autonomia (extensão condicional) | — | alerta 11 hm³: +16 dias; açude vazio: +16 dias; seca severa: 0 dias |
| Eventos da extensão (sem → com) | seca severa 01/07/2028, 11 hm³ 20/10/2029, vazio 26/11/2030 | seca severa 01/07/2028, 11 hm³ 05/11/2029, vazio 12/12/2030 |

Teste da seca severa (2028-07, Quixadá 127,4 L/s brutos): sem mitigação 89,5%, com mitigação 93,3%.
B: água artificial removida 76.598 m³; meses fora da tolerância EPANET []; gap máx 1.852%
C: água artificial removida 12.724 m³; meses fora da tolerância EPANET []; gap máx 1.815%

### 0.8 Antes × depois

| Indicador (sem mitigação) | Antes da revisão | Depois |
|---|---|---|
| Atendimento volumétrico 2027 | 98,83% | **94,83%** |
| Déficit 2027 | 29.270 m³ | **160.904 m³** |
| Afluência jan–jun (análogo 2016) | 13,10 hm³ | 11,26 hm³ |
| Volume em 31/12/2027 | 39,2 hm³ | 37,6 hm³ |
| Liberação em Seca / Quixadá em seca severa | 220 / 116,2 L/s | 230 / 127,4 L/s |
| Açude vazio (extensão condicional) | não até 2030 | 26/11/2030 |
| Teste de seca severa (jul/2028) | 85,0% | 89,5% (alocação correta do plano) |

### 0.9 Limitações que permanecem
- Sem série oficial de continuidade, rodízio ou reclamações da CAGECE: o atendimento não é calibrado.
- Sem série de chuva FUNCEME nem modelo chuva–vazão: a não linearidade chuva→escoamento e a umidade antecedente entram só pelos anos análogos (2016, 2021).
- Evaporação equivalente constante (4,42 mm/dia sobre a área variável), sem sazonalidade medida.
- Água de processo (3%), divisão das perdas (35/65) e volume operável (11 → 3 hm³) são hipóteses; ver sensibilidade.
- Qualidade da água (turbidez, algas) e falhas elétricas/mecânicas, que pesaram em 2017, não são modeladas.
- "Maior interrupção contínua de um setor inteiro" = 0 h: as faltas simuladas são parciais (pontos altos e horários de pico), não o setor todo sem água por uma hora.
- Rede, cotas e setores continuam DEMONSTRATIVOS; Ribasim não integrado (balanço em Python).

## 1. O que mudou

| Item | Antes | Agora |
|---|---|---|
| Estudos de caso | Quixadá/CE e Italuís/MA | **Somente Quixadá/CE**; arquitetura continua genérica (sistema, modelo EPANET, cenários por sistema) |
| Horizonte | 24 h a 30 dias | **365 dias** (01/01–31/12/2027), mais extensão condicional até 2030 só com balanço |
| Clima | Volume inicial hipotético (5,2–5,6%) e restrição hipotética de 60% abaixo de 5% | Afluências mensais **derivadas da série ANA SAR**: A = mediana 2013–2026; B = análogo 2016 (seca 2012–2017) |
| Condição inicial | Percentual escolhido à mão | 71,14 hm³ observados em 11/12/2026, propagados 21 dias pelo ajuste da estação seca → **68,26 hm³ em 01/01/2027 (ESTIMADO)** |
| Regras de operação | Referência operacional inventada | **Plano de Gestão Proativa de Secas Pedras Brancas (COGERH 2025)**: curvas guia VM1–VM3, vazões por estado (415/290/220/137 L/s), prioridade humana (165 L/s, Quixadá 140) |
| Nível do lago no EPANET | Carga fixa durante toda a simulação | Carga do `RES-PB` segue a cota diária do balanço |
| Açude vazio | Só registrava "não atendido"; a captação continuava (fonte infinita) | A captação diária nunca passa do que o lago contém (`daily_allowed`); lago vazio → captação 0 |
| Acoplamento | Retirada média | Retirada diária medida no `FCV-CAP` do EPANET entra no balanço; níveis dos tanques passam de um mês para o outro, sem reinício |
| Indicadores | Atendimento volumétrico agregado | Atendimento, déficit diário e acumulado, horas com água e sem água por setor, baixa pressão, pressão mín./média, população, estados do plano, datas de eventos, pior semana, recuperação, autonomia |
| Interface | Cenários de 30 dias | Aba **El Niño 2027**: linha do tempo (dia/semana/mês, reproduzir, avançar/recuar), faixa de estados, eventos clicáveis, setores coloridos no mapa, gráficos A/B/C, comparação e apoio à decisão |

## 2. Auditoria do resultado anterior (~83–85%) — primeira rodada

Causas encontradas no código (não eram efeito da seca):

1. **84,79% (cenário I) vinha de hipóteses, não de dados:** volume inicial de 5,2% e, abaixo de 5%, a captação caía para 60% (`restricted_fraction`, hipótese). O percentual é volumétrico (entregue ÷ requerido); ele esconde a distribuição das faltas no tempo.
2. **Carga do açude fixa:** `RES-PB` mantinha a mesma cota durante toda a execução.
3. **Fonte infinita:** com o açude abaixo de zero, o balanço anotava "não atendido", mas a captação no EPANET continuava.
4. **Alerta de 11 hm³ não representado fisicamente:** a altura da bomba basta até o lago vazio. Agora ele é tratado como **alerta** (marcado nos gráficos e na extensão), não como desligamento.
5. **Verificados e corretos:** PDD (demanda dependente da pressão) ativa; avisos de convergência já invalidam a execução; conversões de unidade (L/s ↔ m³ ↔ hm³) corretas.

## 3. Resultados ANTERIORES à revisão crítica (substituídos pela seção 0; mantidos como registro)

| Indicador | A — Referência | B — El Niño forte | C — B + mitigação |
|---|---|---|---|
| Volume em 31/12/2027 | 44,4 hm³ (9,7%) | 39,2 hm³ (8,6%) | 40,5 hm³ (8,9%) |
| Afluência 2027 | 20,9 hm³ | 13,1 hm³ | 13,1 hm³ |
| Evaporação | 25,6 hm³ | 24,2 hm³ | 24,6 hm³ |
| Estado Seca | 01/08/2027 | 01/07/2027 | 01/07/2027 |
| Seca severa em 2027 | não | não | não |
| Atendimento volumétrico | 98,82% | 98,83% | 99,80% |
| Déficit no ano | 29.567 m³ | 29.270 m³ | 4.839 m³ |
| Horas sem água (soma dos 4 setores) | 341 | 338 | 58 |
| Dias classificados como interrupção (≥ 6 h) | 0 | 0 | 0 |
| Seca severa (extensão condicional) | 07/2028 | 07/2028 | 07/2028 |
| Volume < 11 hm³ (extensão) | não até 2030 | 18/12/2029 | 23/08/2030 |
| Açude vazio | não até 2030 | não até 2030 | não até 2030 |

**Leitura honesta:**
- **Não há Dia Zero em 2027**, nem na extensão até 2030. Nenhuma data é inventada.
- Em 2027, A e B têm atendimento quase igual, porque o plano mantém 140 L/s para Quixadá (prioridade humana) enquanto não há seca severa. O El Niño consome a **reserva** (−5,2 hm³ em relação a A) e antecipa o estado de Seca em um mês. O corte recai sobre os usos múltiplos (−78% em Seca).
- As faltas de 2027 são **hidráulicas**: a captação opera no limite da demanda, a reservação da cidade é pequena e o Setor Norte, mais alto, fica abaixo de 10 mca. As horas sem água são iguais nos quatro setores porque todos dependem do mesmo reservatório (R-QXD).
- **Teste adicional (parametrizado, fora da série de 2027):** em 07/2028, já em seca severa, Quixadá fica limitada a 116,2 L/s pelo plano. Nesse caso, B atende 85,0% (3 h/dia sem água em todos os setores) e C atende 92,7% (1,4 h/dia).

**C × B (benefício quantificado):**
- +1,36 hm³ no açude em 31/12/2027;
- −0,205 hm³ de retirada de Quixadá e −1,51 hm³ nos usos múltiplos;
- 280 h sem água evitadas e 24.431 m³ de déficit evitado;
- +248 dias até o alerta de 11 hm³.

A gestão antecipada **não adia** a seca severa (0 dias): ela é definida pelo volume nas curvas guia, e a mitigação preserva pouco volume em relação à evaporação (~24 hm³/ano). Consumo reprimido não é contado como economia.

## 4. Fontes e natureza dos dados

| Dado | Fonte | Natureza |
|---|---|---|
| Volume e cota diários 2002–2026 | ANA SAR | medido |
| 71,14 hm³ / 15,60% / cota 116,49 m (11/12/2026) | COGERH (hidro.ce.gov.br) | medido (a confirmar) |
| Volume em 01/01/2027 | ajuste da estação seca | **estimado** |
| Curvas guia, vazões por estado, demandas, alerta de 11 hm³ | Plano de Gestão Proativa de Secas Pedras Brancas 2025, cap. 2, 5 e 6 | declarado |
| Afluências A e B | derivadas da série SAR (jan–jun 2013–2026) | derivado |
| Evaporação equivalente 4,42 mm/dia; saída não alocada ~288 L/s | regressão sobre a série SAR (R² 0,61) | derivado |
| Ligações, produção, consumo, perdas | SINISA 2024 | declarado |
| Rede, cotas, bombas, setores, matrículas | YbyGIS | **DEMONSTRATIVO** |
| Medidas de C (prazos, rampas, metas) | hipóteses de planejamento | **hipotético** |

**Não incluídos:**
- poços (2,4 L/s, ~1,5% da demanda; não alteram o resultado);
- Açude Cedro (sem dado de disponibilidade operacional);
- falhas aleatórias de equipamentos.

## 5. Motores

- **Ribasim não foi integrado.** A alocação e o balanço são feitos em Python (`backend/app/elnino.py`), verificáveis e documentados. O texto nunca chama esse balanço de Ribasim.
- **EPANET 2.2 via WNTR**: passo hidráulico de 15 min, instantes de 1 min, uma execução por mês, com os níveis dos tanques herdados do mês anterior.
- A rede nunca recebe mais água do que a alocação do plano, a capacidade da captação (166,7 L/s) e o volume do lago permitem.

## 6. Validação e testes

- `backend/tests/test_elnino.py` (7 testes), cobrindo:
  - regras do plano e unidades;
  - lago vazio sem captação;
  - conservação de massa e respeito à alocação;
  - captação indisponível (todos os setores > 6 h sem água no 3º dia);
  - bomba EEAT fora de serviço (< 50% atendido);
  - demanda acima da capacidade (déficit, nunca água extra);
  - rampas progressivas das medidas;
  - ano armazenado completo (365 dias, balanço fecha dia a dia, B e C com o mesmo clima e o mesmo início).
- **Validação histórica:** apenas o ajuste das estações secas 2020–2025 (`reservoir.validation`). Não houve comparação com registros de continuidade ou reclamações da CAGECE (não disponíveis). **Modelo PRELIMINAR, não calibrado.**

## 7. Segurança (rede pública)

- O banco `ybygis-db` passou a publicar a porta só em `127.0.0.1:5433`; antes publicava em todas as interfaces, com senha de desenvolvimento.
- API (127.0.0.1:8000) e Vite (localhost:5173) já eram locais.

## 8. Pendências (P1/P2)

- Integrar Ribasim, se disponível, e comparar com o balanço Python.
- Série de chuva FUNCEME e afluência por modelo chuva-vazão; sazonalidade da evaporação.
- Validação com a seca 2015–2017 (volumes observados × simulados) e com registros da CAGECE.
- Rede real e cadastro oficial (hoje são demonstrativos).
- Custos das medidas de C.
- O cenário canônico C dos "Cenários" antigos mantém uma edição inválida (perda de tratamento de 50%) e aparece como desatualizado.
