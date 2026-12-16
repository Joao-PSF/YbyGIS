# YbyGIS — progresso

Motor modular de simulação hídrica e hidráulica, com Web, QGIS e ArcGIS como clientes da mesma API. Branch `motor-modular`, atualizado em
16/12/2026. Motor e API: [docs/MOTOR_E_API.md](docs/MOTOR_E_API.md). Conectores: [docs/CONECTORES.md](docs/CONECTORES.md). Auditoria:
[docs/AUDITORIA_P0.md](docs/AUDITORIA_P0.md). O registro do estudo de caso retirado está no histórico do Git.

| Etapa | Estado | Prova ou pendência |
|---|---|---|
| P0 Auditoria | feita em parte | matriz de decisões por área; remoções pendentes abaixo |
| P1.1 Motor e linha de comando | aceite cumprido | roda só com a biblioteca padrão, pydantic e o EPANET (`test_runs_in_a_clean_environment`) |
| P1.2 API e resultados incrementais | aceite cumprido | `backend/examples/cliente.py`: 30 dias, 2.881 instantes; retomada, histórico, exportação e linha de comando iguais |
| P1.3 Cliente independente e QGIS | aceite cumprido | 11 verificações no QGIS 3.40.12 e no 3.44.4 |
| P1.3 ArcGIS Pro | **integração nativa pendente** | adaptador e teste de contrato prontos; falta licença |
| P1.4 Web como cliente e retirada da demonstração | feita | verificação e ressalvas abaixo |
| P2, P3, P4 (Crateús primeiro), P5 | não iniciadas | a triagem de dados de Crateús ainda não foi feita |

**Referências numéricas do motor:** fórmula de Hazen-Williams à mão (2 mm de carga); Net1 e Net3 da EPA × WNTR por 24 h (0,01 m e 0,05 L/s);
rede sintética × cálculo do cadastro.

**Tempo medido nesta máquina (24 h, passo e saída de 15 min, sem gravação):** Net3 (97 nós) 0,07 s; ky4 (964 nós) 0,7 s; Net6 (3.356 nós) 3,7 s.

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
