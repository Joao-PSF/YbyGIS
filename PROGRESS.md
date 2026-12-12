# PROGRESS — El Niño 2027 · Segurança Hídrica em Quixadá

> *Não controlamos o próximo El Niño. Controlamos a decisão antes do Dia Zero.*

Atualizado em 12/12/2026. Ponto de restauração da versão anterior: tag local `restore/pre-elnino-2027` (commit `4683a29`).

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

## 2. Auditoria do resultado anterior (~83–85%)

Causas encontradas no código (não eram efeito da seca):

1. **84,79% (cenário I) vinha de hipóteses, não de dados:** volume inicial de 5,2% e, abaixo de 5%, a captação caía para 60% (`restricted_fraction`, hipótese). O percentual é volumétrico (entregue ÷ requerido); ele esconde a distribuição das faltas no tempo.
2. **Carga do açude fixa:** `RES-PB` mantinha a mesma cota durante toda a execução.
3. **Fonte infinita:** com o açude abaixo de zero, o balanço anotava "não atendido", mas a captação no EPANET continuava.
4. **Alerta de 11 hm³ não representado fisicamente:** a altura da bomba basta até o lago vazio. Agora ele é tratado como **alerta** (marcado nos gráficos e na extensão), não como desligamento.
5. **Verificados e corretos:** PDD (demanda dependente da pressão) ativa; avisos de convergência já invalidam a execução; conversões de unidade (L/s ↔ m³ ↔ hm³) corretas.

## 3. Resultados (pré-calculados; todos os 36 meses válidos, erro de massa ≤ 0,37%)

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
