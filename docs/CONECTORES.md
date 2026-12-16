# Conectores: cadastro, QGIS e ArcGIS

```
cadastro.gpkg ──(só leitura)──> ybygis_link.py <──HTTP──> API do motor
                                      │
                                      └──> resultados.gpkg ──> QGIS (plugin) ou ArcGIS Pro (caixa de ferramentas)
```

O conector usa só a biblioteca padrão do Python. O programa GIS lê um arquivo e não precisa conhecer a API.

| Peça | Onde | Estado |
|---|---|---|
| Conector | `connectors/ybygis_link.py` | testado (`backend/tests_engine/test_connector.py`) |
| Plugin do QGIS | `connectors/qgis/ybygis/` | **validado** no QGIS 3.40.12 LTR (Qt 5) e 3.44.4 (Qt 6), Windows |
| Ferramentas do ArcGIS Pro | `connectors/arcgis/YbyGIS.pyt` | **integração nativa pendente**: sem ArcGIS Pro neste ambiente; testada contra um substituto do `arcpy` |

## 1. Resultados nas camadas do cadastro

Copie [config.json](../connectors/examples/config.json) e informe o cadastro, a revisão do modelo e o campo de identificação de cada
camada. Com a execução já iniciada na API:

```
python connectors/ybygis_link.py seguir config.json run-xxxxxxxx --saida resultados.gpkg
```

O token do projeto, se houver, vai na variável `YBYGIS_TOKEN`. Pode rodar enquanto o cálculo acontece. Se parar, repita o comando: ele
continua do último instante gravado. Para cada camada, o arquivo tem:

- `nos`: geometria e chave, gravadas uma vez;
- `nos_resultado`: uma linha por ativo e instante, com unidade no nome da coluna (`pressure_mca`, `flow_ls`) e `quality`;
- `nos_tempo`: visão que une as duas pela chave. É a camada que o GIS abre.

`simulated_at` está em UTC; `local_time` traz o horário com o fuso da simulação.

**Um ativo com vários elementos.** Pressão: mínima. Demandas, déficit e volumes: soma. Vazão: a da parte 1 (o que entra no ativo).
Velocidade: máxima. Estado: fechado se alguma parte estiver fechada. Mude em `"rules"` na camada. Variável sem regra não é publicada.
Se uma parte não tem valor, o ativo fica sem valor. `reversed: true` no `source_map` troca o sinal quando o trecho foi desenhado ao contrário.

**O que é recusado:** revisão do modelo diferente da configurada, identificador repetido, vazio ou decimal, e arquivo de saída de
outra execução. Ativos vinculados que sumiram do cadastro aparecem em `errors`; ativos fora do modelo são contados em `without_model`.

## 2. Modelo a partir do cadastro

```
python connectors/ybygis_link.py pedido config.json --saida pedido.json
```

Acrescente à configuração `start`, `simulation`, `network` (padrões e curvas) e, em cada camada, o papel e os campos:

```json
{"layer": "trechos", "id": "codigo", "role": "pipes", "ends": {"from": "no_ini", "to": "no_fim", "layers": ["nos"]},
 "fields": {"length_m": {"field": "extensao"}, "diameter_mm": {"field": "dn", "unit": "pol"}, "roughness": {"value": 120}}}
```

- `role`: `junctions`, `reservoirs`, `tanks`, `pipes`, `pumps` ou `valves`.
- Unidades locais aceitas: m, cm, mm, ft (comprimento); mm, cm, m, pol (diâmetro); L/s, m3/h, m3/dia, m3/s (demanda).
- `value` fixa um valor para todos e é uma hipótese: registre em `provenance`.
- A conexão vem dos campos de extremidade. Linhas que se cruzam ou se tocam no mapa não são ligadas.

## 3. QGIS

Copie `connectors/qgis/ybygis` para a pasta de plugins do perfil e ative **YbyGIS** no gerenciador (marque "experimentais").

- **Abrir resultados…** carrega as camadas com cores por faixa de pressão, seta no sentido do fluxo e nível do reservatório, e prepara o controlador temporal. Enquanto a execução roda, as camadas se atualizam a cada 2 s.
- **Exportar camadas selecionadas como cadastro…** gera o GeoPackage que o conector lê, a partir de PostGIS, shapefile ou outra origem.

Com o controlador temporal desligado, o QGIS desenha todos os instantes sobrepostos. O contador de feições do painel não é confiável
em visões com mais de 100 mil linhas; os dados e o mapa estão completos.

### Homologação registrada em 16/12/2026

`connectors/qgis/homologar.py`, rede sintética, 365 dias a cada 15 min (35.041 instantes). As 11 verificações passam nas duas versões.

| | QGIS 3.40.12 LTR (Qt 5.15) | QGIS 3.44.4 (Qt 6.8) |
|---|---|---|
| Formato | GeoPackage em modo WAL, camadas por visão SQL | igual |
| Aberto com a execução em andamento | sim | sim |
| Registros de nós na abertura → última leitura durante a gravação | 5.592 → 134.940 | 7.188 → 126.872 |
| Associados: nós, reservatórios, trechos | 4, 2, 5 | 4, 2, 5 |
| Fora do modelo; erros de associação | 1; 0 | 1; 0 |
| Pressão do nó 0017 às 01h e às 19h igual à da API | sim | sim |
| Trecho 2 inverte o sentido entre 01h e 19h | sim | sim |
| Voltar às 01h: mesmos valores e mesma imagem, sem nova execução | sim | sim |

O plugin também foi carregado no aplicativo das duas versões, sem janela visível. Os diálogos de escolha de arquivo não foram
exercitados por uma pessoa. Nesta máquina o QGIS avisa que o `proj.db` do OSGeo4W é de outra versão; não afetou o teste, que usa um só sistema de coordenadas.

Para repetir, com a API em `127.0.0.1:8010`:

```
python-qgis-ltr.bat connectors\qgis\homologar.py --saida pasta
```

## 4. ArcGIS Pro (pendente de homologação)

Ferramentas de `YbyGIS.pyt`: **Exportar cadastro**, **Atualizar camada em um instante** (troca atributos pela chave em `<camada>_atual`) e
**Criar camada temporal** (`<camada>_tempo`, uma feição por ativo e instante, com o tempo ativado). Tudo é gravado em uma geodatabase separada.

Roteiro para quem tem a licença:

1. Anote a versão do ArcGIS Pro. Gere o cadastro sintético (`connectors/examples/cadastro_sintetico.py`), inicie a execução de `backend/examples/rede_sintetica.json` e rode `seguir`.
2. Adicione `YbyGIS.pyt` em um projeto e crie uma geodatabase de arquivo vazia.
3. Rode **Atualizar camada em um instante** para `nos`, `trechos` e `reservatorios` às 01:00, às 19:00 e de novo às 01:00. Esperado: 4, 5 e 2 feições, 0 sem resultado; nó `0017` com 29,7 e 24,7 mca; trecho `2` positivo e depois −4,8 L/s; reservatório `R-2` com 2,45 e 3,89 m. A terceira rodada repete a primeira.
4. Confira que `0017` e `17` continuam distintos em `trechos`.
5. Rode **Criar camada temporal** para `nos`, de 00:00 a 24:00: 388 feições e controle de tempo ativo.
6. Rode **Exportar cadastro** com uma classe de feições de geodatabase e use o resultado em `seguir`.
7. Confira na API que o número de execuções não mudou. Registre aqui versão, contagens, tempos e erros.

Pontos a observar: abertura de `main.<camada>` do GeoPackage pelo `arcpy`, e a leitura com o arquivo ainda sendo gravado (o conector só o
consolida em um arquivo único ao terminar).

## Limites

- O cadastro precisa estar em GeoPackage; os adaptadores exportam para esse formato.
- O conector não inicia a execução: envie `pedido.json` para `POST /runs`.
- Cada execução gera um arquivo. A tabela cresce com ativos × instantes; não foi medida com redes grandes.
- Alças e vértices dos trechos são usados só no desenho: o comprimento vem do campo informado.
