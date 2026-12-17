# YbyGIS

Plataforma geográfica de simulação hidráulica e balanço de mananciais, criada para o Hack Brasil 2026 (trilha Meio Ambiente & Economia Verde).

O motor (EPANET 2.2) calcula passo a passo e guarda cada execução com as suas entradas. O aplicativo Web, o plugin do QGIS e scripts
leem as mesmas execuções pela API, com os mesmos identificadores e unidades.

![Resultado no mapa, com uma rede sintética](landing/plataforma.webp)

## Funcionalidades

- **Projetos:** abrir, criar ou importar (`.inp` do EPANET ou entrada JSON). Nenhum sistema vem escolhido.
- **Simulação no mapa:** linha do tempo, pressão, vazão e déficit por elemento; série e ficha do elemento selecionado.
- **Indicadores por dia, semana, mês ou total:** água (captação, processo, exportação, perdas, entrega, déficit), energia das bombas e continuidade, do sistema ou por setor.
- **Mananciais:** balanço diário pelo Ribasim acoplado à rede, com vários mananciais, transferências, regras de restrição e uso concorrente. Opcional: exige o pacote oficial e `YBY_RIBASIM_HOME`.
- **Rios e poços:** captação limitada por dia pela vazão disponível, pelo nível na captação (fixa ou flutuante) e pelo que está autorizado, cada limite à parte.
- **Comparação:** Base, Alternativa e Δ (alternativa − base), com as entradas que mudaram.
- **Exportação em CSV** com os filtros e o intervalo da tela.
- **Cadastro em PostGIS:** ativos, setores, matrículas e cenários por evento, com balanço diário do manancial acoplado ao EPANET.
- **Verificação de cada execução:** conservação de massa, instantes sem solução e nós sem abastecimento são marcados, não escondidos.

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

- **Endereço:** http://localhost:4173. O app abre no seletor de projetos.
- **Para experimentar:** Importar › [backend/examples/rede_sintetica.json](backend/examples/rede_sintetica.json) e depois **Executar**.
- **Desenvolvimento:** `npm run dev` (porta 5173).
- **Documentação da API:** http://localhost:8000/docs.
- **Só o motor e a API, sem PostGIS:** [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md).

## Testes

```powershell
npm test
cd backend
.venv\Scripts\python -m pytest tests          # exige o PostGIS
.venv\Scripts\python -m pytest tests_engine   # só o motor e a API
```

## Limitações

- Um modelo sem calibração registrada serve para comparar alternativas, não para prever a operação.
- Qualidade da água, transientes, custos e efeitos ecológicos não são calculados.

## Documentação

- [docs/DOCUMENTACAO.md](docs/DOCUMENTACAO.md): uso, indicadores, método, cadastro e endpoints.
- [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md): motor, linha de comando e API.
- [docs/CONECTORES.md](docs/CONECTORES.md): QGIS e ArcGIS.
- [PROGRESS.md](PROGRESS.md): etapas e pendências.
