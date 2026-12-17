# YbyGIS — documentação completa

Para uso rápido, veja o [README](../README.md). Motor e API: [MOTOR_E_API.md](MOTOR_E_API.md). QGIS e ArcGIS: [CONECTORES.md](CONECTORES.md).

## O que é

Plataforma geográfica de simulação hidráulica e balanço de mananciais. O motor (EPANET 2.2) roda separado da interface e
guarda cada execução com as suas entradas. O aplicativo Web, o plugin do QGIS e qualquer script leem as mesmas execuções pela API `/api/v1`.

## Projeto

Um projeto reúne o modelo, as entradas de trabalho e o histórico de execuções. Na primeira visita o app abre o seletor:
nenhum sistema é escolhido, carregado ou calculado sozinho. Nas visitas seguintes ele retoma o último projeto, se ainda existir.

- **Abrir:** lista os projetos do motor e os sistemas com ativos no cadastro (PostGIS). Quando os dois têm o mesmo identificador, são o mesmo projeto.
- **Criar:** projeto vazio; importe um modelo depois ou use o modelo já cadastrado no PostGIS.
- **Importar:** arquivo `.inp` do EPANET (informe o sistema de coordenadas) ou uma entrada `.json` da API.

## Simular no mapa

1. **Configurar** abre o painel à esquerda: período, passo, demanda, método e condições alteradas. Cada campo é conferido e salvo no servidor ao sair dele.
2. Para mudar um elemento, selecione-o no mapa. A ficha à direita mostra a série e as condições do próximo cálculo. O modelo importado não muda.
3. **Executar** calcula o que está configurado. Se essas entradas já foram calculadas, a execução existente volta à tela.
4. A linha do tempo percorre os instantes gravados. Navegar, comparar e exportar não iniciam cálculo.

Se as entradas mudarem depois da execução, o painel avisa que o resultado é de outra versão.

### Representação e calibração

Na seção **Modelo**, declare o que a rede representa (tubulações cadastradas, só as principais ou um nó por setor), se foi calibrada e com quais medições, e as hipóteses.
A declaração acompanha o resultado. O programa não avalia o modelo.

### Manancial

Na seção **Manancial** do painel, o nó de nível fixo pode ganhar volume. Se o modelo vier do cadastro, o balanço já chega preenchido com o ativo
do tipo manancial; a afluência não está no cadastro e entra como zero, marcada como hipótese. Em outros modelos, informe a curva cota–volume, a
capacidade, o volume inicial, a afluência e a evaporação. A captação precisa de uma válvula de controle de vazão (FCV).

- O limite do dia não é a retirada: o que a rede não usa fica no manancial.
- É possível incluir uma regra de restrição e um uso concorrente, antes ou depois do abastecimento.
- O resultado informa o motor de cada parte: rede pelo EPANET, manancial pelo Ribasim. O **balanço do manancial** mostra as duas retiradas e a diferença.
- **Vários mananciais:** inclua cada um no painel, ligado a um nó da rede ou fora dela. Com dois ou mais, aparecem as **transferências**.
- Uma obra planejada só transfere água a partir da data informada. Para testar a antecipação, mude a data e compare as execuções.
- O balanço mostra cada manancial e a soma; a tabela de transferências mostra enviado, perda, recebido e em trânsito.
- Volume total, acima do volume morto e acima do mínimo da captação são valores diferentes e aparecem separados.
- O cadastro traz os mananciais associados ao modelo e as ligações do tipo transferência com capacidade cadastrada.
- Os indicadores do manancial só aparecem em períodos formados por dias inteiros da simulação.
- Sem o Ribasim instalado no servidor, o nível continua fixo e o painel avisa.

### Rios e poços

Na seção **Rios e poços** do painel, um nó de nível fixo passa a ter a captação limitada por dia. Não depende do Ribasim. O cadastro não tem
série de vazão, curva-chave nem vazão sustentável: esses dados são informados no painel ou na entrada JSON.

- **Rio:** informe a vazão, ou a leitura da régua com a curva-chave. Use `-` no dia sem leitura. A vazão que deve permanecer no rio é obrigatória; se não houver, escreva 0.
- **Estação em outro ponto:** informe a relação com a captação e como ela foi obtida.
- **Estruturas de captação:** fixa ou flutuante, com a capacidade das bombas e o nível de que precisa. Para mudar a balsa de lugar, encerre uma e inclua outra.
- **Paradas:** manutenção, energia, qualidade ou outra. Só as declaradas; nada é deduzido do rio.
- **Poço:** a vazão sustentável limita a captação, mesmo com bomba maior.
- **Troca entre a rede e as fontes:** uma vez por dia. Pode ser a cada 12, 6 ou 1 h, quando uma regra ou o volume mínimo precisa agir antes do fim do dia.
- A captação precisa de uma tubulação com retenção (CV) se a água puder voltar da rede para a fonte; sem ela, a execução para e explica.
- A tabela **Balanço do conjunto** soma mananciais, rios, poços e rede, com o resíduo.
- A tabela **Rios** mostra o balanço, a menor folga de nível e quantos dias cada limite foi o menor. O painel do nó mostra o limite do dia e a cota de que cada estrutura precisa.

## Indicadores

| Indicador | Unidade | Definição |
|---|---|---|
| Volume nos reservatórios (fim) | m³ | soma dos reservatórios do modelo no último instante do período; manancial de nível fixo não tem volume |
| Captação bruta | m³ | volume que saiu dos mananciais no período |
| Água de processo, exportação, perdas reais | m³ | volume recebido pelas demandas declaradas com esse uso, com a origem do dado (declarado, hipótese…) |
| Água tratada | m³ | captação bruta − água de processo |
| Volume solicitado, entregue e déficit | m³ | só consumo; déficit = solicitado − entregue |
| Atendimento volumétrico | % | entregue ÷ solicitado |
| Energia das bombas | kWh | só com o rendimento informado no painel ou no `.inp` |
| Interrupção equivalente | h | horas em que cada nó recebeu menos de 5% do solicitado, ponderadas pelo volume solicitado |
| Maior interrupção contínua | h | a mais longa de um único nó, dentro do período |
| Interrupção integral | h | horas com todos os nós de consumo do sistema ou setor interrompidos juntos |
| Pressão mínima simulada | mca | menor pressão entre todos os nós e instantes do período, com o nó e o instante |

Os indicadores podem ser do sistema inteiro ou de um setor, por dia, semana, mês ou total, com as datas escritas. O que o modelo não
informa é listado como "Sem dado no modelo", não aparece como zero. O **balanço de massa** de cada período fica em uma tabela própria.
Com demanda fixa (DDA) não há déficit, atendimento nem interrupção calculados.

Para dizer que a demanda de um nó não é consumo, selecione-o no mapa e escolha **Uso da água**. Os setores vêm do cadastro ou da entrada JSON.

## Comparar

Marque uma execução como **Base** no histórico ou na aba Comparação. A tabela mostra Base, Alternativa e Δ (alternativa − base),
em p.p. para o atendimento e na unidade física para os demais. Ao lado ficam as entradas que mudaram. Avisos curtos indicam série
incompleta, revisões diferentes do modelo e períodos que não coincidem.

## Exportar

O CSV sai com os identificadores, as unidades e o intervalo da tela: variáveis do mapa no período, volumes no período ou a execução completa.

## Cenários do cadastro

Para sistemas com ativos no PostGIS, **Simulações › Cenários do cadastro** mantém os cenários por evento (falha, estiagem, projeção de demanda,
inundação) e o balanço diário do manancial acoplado ao EPANET. O balanço usa os campos do ativo do tipo manancial: capacidade, curva cota–volume
(`cota:volume; cota:volume`), volume e data, evaporação e outras saídas. O relatório imprimível traz entradas, resultados, verificações e premissas.

### Método

- **Motor:** EPANET 2.2 pelo WNTR, com passo hidráulico de 15 min. Os indicadores são integrados a cada 1 min, em qualquer duração.
- **Demanda dependente da pressão (PDA):** sem entrega na pressão mínima, entrega plena na requerida; entre as duas, expoente 0,5.
- **Atendimento:** volume entregue ÷ volume requerido, integrado no tempo; perdas reais à parte.
- **Perdas reais:** demanda contínua por nó, sujeita ao mesmo PDA. Não variam com a pressão acima da requerida.
- **Produção:** limitada por válvulas de vazão com a capacidade cadastrada ou definida no cenário.
- **Manancial:** volume do dia = volume anterior + afluência − evaporação × área do espelho − captação − outras saídas − vertimento. A área vem da curva cota–volume. Depois da rodada hidráulica, a extensão usa a retirada média e o mesmo limite de captação.
- **Acoplamento:** a captação é restringida a partir do dia em que o volume cruza a referência. A primeira execução estima esse dia; se o balanço com as retiradas do EPANET cruzar em outro, a execução é repetida (até 3). Quando não há dia que satisfaça os dois, o resultado avisa.
- **Pressão negativa:** indica rede esvaziada. O EPANET não representa escoamento parcialmente cheio.

## Limites

- Modelo sem calibração registrada serve para comparar alternativas, não para prever a operação.
- Qualidade da água, transientes, custos e efeitos ecológicos não são calculados.
- As séries de uma execução são lidas por instante; a troca muito rápida de instantes em redes grandes depende da rede local.

---

# Documentação técnica e histórico das etapas

As seções abaixo registram como cada parte foi construída e validada, em ordem cronológica. Os nomes de menus e os números das etapas antigas podem ter mudado depois:
- "Operações e Comercial" é hoje **Ativos**;
- "Análises Integradas" é hoje **Simulações**.

**O estado atual é o descrito acima.**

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
- `/system`: `GET` (sistemas cadastrados), `GET {sistema}`, `POST {sistema}/simulate`, `GET|PATCH assets/{id}` (ficha e edição)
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
- **Zonas, bases e camadas** são comuns a todos os projetos do servidor. Arquivos de área de trabalho `.json` continuam servindo para levar ou recuperar projetos.
- **Bases só no servidor:** não aparecem no mapa enquanto ele estiver indisponível.
- **Ruas:** os tiles públicos do OSM servem só para demonstração.
- **Botões Geoprocessar e Geoprocessar + Analisar:** continuam desativados. A análise integrada está em Simulações.
- **Simulação operacional:** médias em L/s num grafo simplificado; sem reservação, variação horária, pressões, qualidade da água ou custo.
- **Simulação hidráulica (EPANET):**
  - sem calibração registrada;
  - as perdas reais não variam com a pressão acima de 10 mca;
  - o rebaixamento dos poços não é modelado;
  - os volumes são integrados nos instantes calculados (a cada 1 min);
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
