# YbyGIS

Plataforma geográfica de **segurança hídrica e abastecimento de água**, feita para o HackBrazil 2026 (trilha Meio Ambiente & Economia Verde).

Num único mapa, o YbyGIS liga manancial, captação, tratamento, reservação, rede e consumidores. Para cada alternativa de operação, ele calcula:
- quanta água foi captada;
- quanta foi entregue;
- quanta se perdeu na rede;
- quanto ficou no açude.

## Problema

No semiárido, o mesmo açude atende o abastecimento, outros usuários e as liberações a jusante. Na estiagem, a resposta comum é captar mais. Só que, em Quixadá/CE, **39,4% da água produzida se perde na rede** (SINISA 2024). O YbyGIS mostra, com números verificáveis, quando reduzir perdas economiza água no manancial sem piorar o abastecimento. Desabastecimento nunca é contado como economia.

## Funcionalidades

- **Simulação hidráulica:**
  - EPANET 2.2 (via WNTR), com demanda dependente da pressão;
  - períodos de 24 h a 30 dias e passo de cálculo de 1 min;
  - linha do tempo integrada ao mapa.
- **Balanço diário do açude acoplado ao EPANET:**
  - a retirada calculada pela rede reduz o volume do açude;
  - abaixo de uma referência operacional, a captação fica restrita.
- **Indicadores:**
  - demanda atendida, perdas e matrículas em alerta;
  - armazenamento e autonomia;
  - economia **potencial**, **efetiva** e **benefício no armazenamento**.
- **Comparação de cenários:**
  - conclusão automática e cards com o antes e o depois;
  - diagrama do caminho da água;
  - aviso quando os cenários não têm as mesmas condições.
- **Verificação de cada execução:**
  - conservação de massa no período;
  - validade física (pressão negativa = rede sem água);
  - coerência do acoplamento com o açude.
- **Relatório imprimível:** separa dados observados, declarados, derivados, hipóteses, resultados simulados e dados sintéticos.
- **El Niño 2027 — Segurança Hídrica em Quixadá:** 365 dias (01/01–31/12/2027) com balanço diário do Açude Pedras Brancas, regras do Plano de Gestão Proativa de Secas (COGERH 2025) e EPANET acoplado mês a mês; cenários A (referência), B (El Niño forte, análogo 2016) e C (B com mitigação), linha do tempo no mapa e apoio à decisão. Detalhes em [PROGRESS.md](PROGRESS.md).
- **Estudo de caso:** Quixadá/CE. A arquitetura (sistemas, modelos EPANET, cenários) continua genérica para outras cidades.

## Dados de Quixadá

| Dado | Fonte | Natureza |
|---|---|---|
| Ligações, produção, consumo, exportação e perdas reais | SINISA 2024 | declarado |
| Açude Pedras Brancas: 434,04 hm³, série diária 2002–2026 | ANA SAR | observado |
| Evaporação equivalente e outras saídas | regressão sobre a série da ANA | derivado |
| Ruas, bairros e espelho d'água | OpenStreetMap | geometria |
| Rede, cotas, bombas, setores e referência operacional | — | **hipótese demonstrativa** |
| 21.833 matrículas | YbyGIS | **sintético** |

## Resultados principais (Quixadá, 30 dias de estiagem, açude em 5,6%)

A redução de perdas é relativa e representa a situação depois das intervenções. Todas as alternativas partem das mesmas condições iniciais do C.

| Alternativa | Economia efetiva de captação | Atendimento | Benefício no açude |
|---|---|---|---|
| C — referência | — | 97,47% | — |
| Perdas −5% | 6.466 m³ (−1,86%) | 97,60% | +6.326 m³ |
| Perdas −10% | 12.964 m³ (−3,72%) | 97,73% | +12.703 m³ |
| Perdas −15% | 19.295 m³ (−5,54%) | 97,88% | +18.889 m³ |
| Perdas −30% (longo prazo) | 36.835 m³ (−10,58%) | 98,94% | +36.016 m³ |

**Outras comparações:**
- **Reforço de bombas e ETA:** não muda nada. O gargalo é a rede e a reservação, não a produção.
- **Crescimento de demanda com perdas −30%:** 39.783 m³ a menos captados.

**Qualidade das contas:**
- Erro de massa abaixo de 1% em todos os cenários.
- Nenhuma água é entregue com pressão negativa.

A tabela completa e a auditoria dos resultados estão em [docs/DOCUMENTACAO.md](docs/DOCUMENTACAO.md).

## Como executar

Pré-requisitos: Docker, Python 3.13 e Node 22 (versões usadas no desenvolvimento).

```powershell
docker compose up -d db
cd backend
python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Em outro terminal, na raiz do projeto:

```powershell
npm install
npm run build; npm run preview
```

- **Endereço:** o app abre em http://localhost:4173 e carrega Quixadá automaticamente.
- **Cenários:** o botão **"Cenários A–I de Quixadá"** cria e calcula os cenários.
- **Desenvolvimento:** `npm run dev` (porta 5173).
- **Documentação da API:** http://localhost:8000/docs.
- **Testes:** `npm test` (frontend) e `backend\.venv\Scripts\python -m pytest` (backend, exige PostGIS); o motor sozinho: `python -m pytest tests_engine` dentro de `backend/`. Uso sem interface em [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md).

## Limitações

- A rede é **demonstrativa e não calibrada**. Os resultados servem para comparar alternativas, não para prever a operação real.
- Não há afluência observada nem regra oficial de liberação. A perda no tratamento é uma hipótese, porque o SINISA não a declara.
- Efeitos ecológicos, qualidade da água, energia e custos não são calculados.

## Documentação

- [docs/DOCUMENTACAO.md](docs/DOCUMENTACAO.md): metodologia, auditoria dos resultados, tabelas completas, endpoints, roteiro de demonstração e histórico das etapas.
- [docs/capturas](docs/capturas): capturas de tela da interface.
