/**
 * Printable report of an integrated analysis: a self-contained HTML page (map snapshot, indicators, scenarios, sources,
 * hypotheses and limitations) opened in a new tab; "Imprimir" saves it as PDF with the browser.
 */
import { mapRef } from '../map/controller';
import { toast } from '../store';
import type { ScenarioResult, Supply } from './AnalysisPanel';
import { api } from '../lib/api';
import { lastForecast } from './ForecastView';

interface IntakeAssessment {
  location?: { basins?: { code: string; name: string; level: number }[]; upstream?: { segmentAreaKm2?: number; validation?: { label: string } } };
  stations?: { code: number; name: string; series: Record<string, { last: string; lastValue: number; staleness: { state: string; days: number } }> }[];
  drought?: { atIntake?: { year: number; month: number; category: string | null; label: string | null }[] };
  availability?: { available: boolean; note?: string; q95M3s?: number; demandAccM3s?: number; balancePct?: number; classe?: string; validation?: string };
}

const esc = (v: unknown) => String(v ?? '—').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!);
/** Small values (< 10) keep one decimal so 1,7 L/s does not show as 2; `|| 0` turns -0 into 0. */
const n = (v: number | null | undefined, d?: number) => {
  if (v == null || !Number.isFinite(v)) return '—';
  const k = d ?? (Math.abs(v) < 10 ? 1 : 0);
  return (Number(v.toFixed(k)) || 0).toLocaleString('pt-BR', { maximumFractionDigits: k });
};

function snapshot(): Promise<string | null> {
  const map = mapRef.map;
  if (!map) return Promise.resolve(null);
  return new Promise((resolve) => {
    map.once('render', () => {
      try {
        resolve(map.getCanvas().toDataURL('image/png'));
      } catch {
        resolve(null); // a remote layer without CORS taints the canvas: the report goes without the picture
      }
    });
    map.triggerRepaint();
  });
}

export async function buildReport({ supply, a, b }: { supply: Supply | null; a: ScenarioResult | null; b: ScenarioResult | null }) {
  const img = await snapshot();
  const now = new Date();
  const rows = (pairs: [string, unknown][]) => pairs.filter(([, v]) => v != null && v !== '').map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`).join('');
  const syn = supply?.intake?.synthetic || supply?.sector?.synthetic || supply?.losses.synthetic || supply?.demand?.synthetic;
  const dr = supply?.water?.drought.atIntake[0];
  const flow = supply?.water?.stations.find((x) => x.series.vazao);
  const sc = (x: ScenarioResult | null, label: string) => x ? `
    <h3>${label}</h3>
    <table><tr><th></th><th>Atual</th><th>Cenário</th></tr>
      ${[['Consumo (L/s)', 'consumptionLs'], ['Produção necessária (L/s)', 'productionLs'], ['Perdas reais (L/s)', 'realLossesLs'], ['Perdas aparentes (L/s)', 'apparentLossesLs'],
         ['Faturado (L/s)', 'billedLs'], ['Uso da capacidade (%)', 'capacityUsePct'], ['Uso da disponibilidade (%)', 'referenceUsePct']]
        .map(([l, k]) => `<tr><th>${l}</th><td>${n(x.current[k])}</td><td>${n(x.scenario[k])}</td></tr>`).join('')}
    </table>
    <p><strong>Conclusões condicionais</strong></p><ul>${x.conclusions.map((c) => `<li>${esc(c)}</li>`).join('')}</ul>
    <p><strong>Hipóteses</strong></p><ul>${x.hypotheses.map((c) => `<li>${esc(c)}</li>`).join('')}</ul>` : '';
  const html = `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>YbyGIS — Relatório de análise integrada</title>
<style>
  body { font: 14px/1.5 system-ui, sans-serif; color: #1a1e24; max-width: 900px; margin: 24px auto; padding: 0 24px; }
  h1 { font-size: 22px; margin: 0 } h2 { font-size: 17px; border-bottom: 2px solid #2f7cf6; padding-bottom: 4px; margin-top: 28px } h3 { font-size: 15px }
  table { border-collapse: collapse; width: 100%; margin: 8px 0 } th, td { border: 1px solid #d5d9e0; padding: 5px 8px; text-align: left; vertical-align: top } th { background: #f3f5f8; width: 40% }
  .warn { background: #fff4e5; border: 1px solid #f5b971; padding: 8px 12px; border-radius: 6px } img { width: 100%; border: 1px solid #d5d9e0; border-radius: 6px }
  .muted { color: #5b6573; font-size: 12px } @media print { .noprint { display: none } }
</style></head><body>
<p class="noprint"><button onclick="print()">Imprimir / salvar PDF</button></p>
<h1>YbyGIS — Análise integrada de abastecimento</h1>
<p class="muted">Gerado em ${now.toLocaleString('pt-BR')} · protótipo de portfólio (não é produto oficial de órgão ou concessionária).</p>
${syn ? '<p class="warn"><strong>DEMONSTRATIVO:</strong> parte dos dados operacionais (captação, setor, perdas, imóveis) é simulada e está identificada como tal. Bacias, estações, séries, secas, balanço hídrico da ANA, aquíferos e poços são dados oficiais.</p>' : ''}
<h2>Área estudada</h2>
${img ? `<img src="${img}" alt="Mapa da área estudada">` : '<p class="muted">Mapa não incluído (camada remota sem permissão de captura).</p>'}
<table>${rows([
  ['Captação', supply?.intake?.name], ['Bacia (BHO 6)', supply?.water?.basins.filter((x) => x.level <= 3).map((x) => `${x.name} (${x.code})`).join(' › ')],
  ['Área a montante do trecho (BHO 6)', supply?.water?.upstream?.segmentAreaKm2 ? `${n(supply.water.upstream.segmentAreaKm2)} km² — ${supply.water.upstream.validation?.label ?? 'não validada'}` : null],
  ['Setor', supply?.sector?.name], [`Demanda ${supply?.demand?.scope === 'setor' ? 'do setor' : 'da zona'}`, supply?.demand ? `${n(supply.demand.consumptionM3Month)} m³/mês (${n(supply.demand.consumptionLs, 1)} L/s), competência ${supply.demand.competencia ?? '—'}${supply.demand.synthetic ? ' — imóveis demonstrativos' : ''}` : null],
])}</table>
<h2>Indicadores</h2>
<table>${rows([
  ['Última vazão relacionada', flow ? `${n(flow.series.vazao.lastValue, 1)} m³/s em ${flow.series.vazao.last} — estação ${flow.code} ${flow.name} (${flow.relation.kind}, ${flow.relation.validated ? 'relação validada' : 'relação não validada'}); ${flow.series.vazao.staleness.state}, há ${flow.series.vazao.staleness.days} dias` : null],
  ['Balanço hídrico quantitativo ANA (atual)', supply?.water?.availability?.available ? `Q95 ${n(supply.water.availability.q95M3s, 2)} m³/s, demanda acumulada ${n(supply.water.availability.demandAccM3s, 2)} m³/s, ${n(supply.water.availability.balancePct, 1)}% (${supply.water.availability.classe}) — ${supply.water.availability.validation}; escala 1:1.000.000` : supply?.water?.availability?.note],
  ['Monitor de Secas no ponto', dr ? `${dr.category ?? '—'} (${dr.label ?? ''}), ${String(dr.month).padStart(2, '0')}/${dr.year}` : null],
  ['Poços a 20 km (SIAGAS/RIMAS)', supply?.groundwater ? `${n(supply.groundwater.count)}, ${supply.groundwater.monitored} monitorados, mediana de profundidade ${n(supply.groundwater.medianDepthM)} m` : null],
  ['Domínio hidrogeológico (SGB)', supply?.groundwater?.units[0]?.name],
  ['Ocorrências de perdas', supply ? `${supply.losses.leakEvents} (${supply.losses.leakEventsLastYear} no último ano)${supply.losses.synthetic ? ' — demonstrativas' : ''}` : null],
])}</table>
${supply?.water ? `<h3>Diagnóstico informativo</h3><ul>${supply.water.diagnosis.summary.map((s) => `<li>${esc(s)}</li>`).join('')}</ul>
<p><strong>Situações que exigem atenção</strong></p><ul>${supply.water.diagnosis.alerts.map((x) => `<li>${esc(x.text)}</li>`).join('') || '<li>nenhuma pela regras aplicadas</li>'}</ul>` : ''}
<h2>Cenários</h2>
${sc(a, 'Cenário A')}${sc(b, 'Cenário B')}${!a && !b ? '<p class="muted">Nenhum cenário calculado.</p>' : ''}
<h2>Limitações e dados ausentes</h2>
<ul>${[...(supply?.gaps ?? []), ...(supply?.water?.diagnosis.gaps ?? [])].map((g) => `<li>${esc(g)}</li>`).join('')}</ul>
<p>${esc(supply?.water?.diagnosis.disclaimer ?? 'As conclusões dependem dos parâmetros informados e não constituem avaliação oficial de disponibilidade hídrica.')}</p>
<h2>Recomendações de acompanhamento</h2>
<ul><li>Atualizar as séries de vazão com o HidroWebService ou arquivos recentes do HidroWeb antes de qualquer decisão.</li>
<li>Confirmar a disponibilidade de referência (Q95 nacional da ANA, em escala 1:1.000.000) com estudo local ou a vazão outorgável do órgão gestor.</li>
<li>Confirmar os índices de perdas e a separação entre perdas reais e aparentes com macromedição.</li>
<li>Acompanhar o Monitor de Secas mensalmente na bacia.</li></ul>
<h2>Fontes</h2>
<ul><li>ANA — BHO 6 (v6.2.4), HidroWeb (inventário e séries convencionais), Monitor de Secas, demanda por município (2017), BHO 2017 (visualização).</li>
<li>ANA — Balanço Hídrico Quantitativo por microbacia (base do Conjuntura dos Recursos Hídricos).</li>
<li>SGB — SIAGAS, RIMAS, domínios e mapa hidrogeológico, suscetibilidade a inundação e setores de risco.</li><li>IBGE — limites estaduais. INPE — CBERS-4A (imagens).</li></ul>
</body></html>`;
  const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
  const win = window.open(url, '_blank');
  if (!win) toast('O navegador bloqueou a nova aba do relatório: permita pop-ups para este endereço.', 'erro');
}

/** Report of one saved scenario (the selected layer), optionally compared with another: 8 sections, pt-BR. */
export async function buildScenarioReport(id: string, compareWith?: string) {
  const { byId, fetchScenario, showScenario, LEGEND, COLORS } = await import('./scenarios');
  const { describeChanges } = await import('./SystemSim');
  const { useStudy } = await import('./study');
  if (!byId(id)?.result) await fetchScenario(id);
  if (compareWith && !byId(compareWith)?.result) await fetchScenario(compareWith);
  const sc = byId(id);
  const data = useStudy.getState().data;
  if (!sc?.result || !data) return toast('Execute o cenário antes de gerar o relatório.', 'erro');
  await showScenario(id); // the picture is the scenario layer itself
  await new Promise((r) => setTimeout(r, 600));
  const img = await snapshot();
  const fc = lastForecast;
  const r = sc.result;
  const ref = compareWith ? byId(compareWith) : null;
  const cmp = ref?.result ? await api<{ sectors: { name: string; servedA: number; servedB: number; deltaPts: number; change: string }[]; delta: { servedPts: number; deficitLs: number; affectedConsumers: number }; environment?: import('./ReservoirPanel').EnvCmp | null; warnings?: string[] }>(`/scenarios/compare?a=${ref.id}&b=${sc.id}`) : null;
  const intake = data.assets.features.find((f) => f.properties?.intake_id)?.properties?.intake_id as string | undefined;
  const a = intake ? await api<IntakeAssessment>(`/water/intakes/${intake}/assessment`, { timeout: 90000 }).catch(() => null) : null;
  const t = (head: string[], body: string[][]) => `<table><tr>${head.map((h) => `<th>${esc(h)}</th>`).join('')}</tr>${body.map((x) => `<tr>${x.map((c) => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</table>`;
  const { isHyd, useScenarios } = await import('./scenarios');
  if (isHyd(r)) return hydReport({ sc, r, ref, cmp, img, a, fc, t, data, all: useScenarios.getState().list.filter((x) => x.method === 'hidraulica' && x.totals) });
  const assets = Object.values(r.assets);
  const sectors = assets.filter((x) => x.kind === 'setor');
  const affected = r.explanation.affectedSectors;
  const affectedConsumers = affected.reduce((s, x) => s + x.consumers, 0);
  const totalConsumers = sectors.reduce((s, x) => s + (r.consumers[x.id]?.total ?? 0), 0);
  const changes = describeChanges(sc, data.assets.features.map((f) => f.properties as { id: string; name: string }));
  const T = r.totals;
  const flow = a?.stations?.find((x) => x.series?.vazao);
  const bal = a?.availability;
  const dr = a?.drought?.atIntake?.[0];
  const nameOf = (x: string) => String(data.assets.features.find((f) => f.properties?.id === x)?.properties?.name ?? x);
  const exec = affected.length
    ? `No cenário “${sc.name}”, ${affected.length} setor(es) ficam com déficit: faltam ${n(T.deficitLs)} L/s, e ${n(T.servedPct)}% da necessidade é atendida. ${n(affectedConsumers)} de ${n(totalConsumers)} matrículas ficam potencialmente afetadas.`
    : `No cenário “${sc.name}”, a oferta atende toda a necessidade dos setores (${n(T.suppliedLs)} de ${n(T.requiredLs)} L/s).`;
  const legend = LEGEND.map(([c, l]) => `<span class="lg"><i style="background:${c}"></i>${esc(l)}</span>`).join('') + `<span class="lg"><i style="background:${COLORS.deficit};border-radius:99px"></i>Matrículas potencialmente afetadas</span>`;
  const html = `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>YbyGIS — ${esc(sc.name)}</title>
<style>
  body { font: 14px/1.5 system-ui, sans-serif; color: #1a1e24; max-width: 960px; margin: 24px auto; padding: 0 24px; }
  h1 { font-size: 22px; margin: 0 } h2 { font-size: 17px; border-bottom: 2px solid #2f7cf6; padding-bottom: 4px; margin-top: 28px } h3 { font-size: 15px }
  table { border-collapse: collapse; width: 100%; margin: 8px 0; font-size: 13px } th, td { border: 1px solid #d5d9e0; padding: 5px 8px; text-align: left; vertical-align: top } th { background: #f3f5f8 }
  .warn { background: #fff4e5; border: 1px solid #f5b971; padding: 8px 12px; border-radius: 6px } img { width: 100%; border: 1px solid #d5d9e0; border-radius: 6px }
  .muted { color: #5b6573; font-size: 12px } .lg { display: inline-flex; align-items: center; gap: 6px; margin: 2px 14px 2px 0; font-size: 12px } .lg i { width: 12px; height: 12px; border-radius: 3px; display: inline-block }
  .tag { font-size: 11px; font-weight: 700; padding: 1px 6px; border-radius: 4px; background: #eef2ff } @media print { .noprint { display: none } }
</style></head><body>
<p class="noprint"><button onclick="print()">Imprimir / salvar PDF</button></p>
<h1>YbyGIS — ${esc(sc.name)}</h1>
<p class="muted">Gerado em ${new Date().toLocaleString('pt-BR')} · cenário executado em ${new Date(sc.runAt!).toLocaleString('pt-BR')} · ${esc(data.name)} · protótipo HackBrasil.</p>
<p class="warn"><strong>DEMONSTRATIVO:</strong> capacidades, demandas, perdas, conexões e matrículas do estudo são simuladas. Dados hidrológicos oficiais (ANA, SGB, IBGE). Simulação hipotética — não é previsão nem medição.</p>
<h2>1. Resumo executivo</h2>
<p>${esc(exec)}</p>
${cmp && ref ? `<p>Comparado com “${esc(ref.name)}”: atendimento ${cmp.delta.servedPts >= 0 ? '+' : ''}${n(cmp.delta.servedPts, 1)} p.p., déficit ${n(cmp.delta.deficitLs)} L/s, matrículas potencialmente afetadas ${cmp.delta.affectedConsumers >= 0 ? '+' : ''}${n(cmp.delta.affectedConsumers)}.</p>` : ''}
<h2>2. Sistema analisado</h2>
${img ? `<img src="${img}" alt="Mapa da camada do cenário">` : '<p class="muted">Mapa não incluído (camada remota sem permissão de captura).</p>'}
<p>${legend}</p>
${t(['Ativo', 'Tipo', 'Estado no cenário', 'Em uso (L/s)'], assets.filter((x) => x.kind !== 'setor').map((x) => [x.name, x.kind, x.on ? 'ligado' : 'desligado', n(x.usedLs)]))}
<h2>3. Condições hidrológicas <span class="tag">observação</span> <span class="tag">previsão estatística</span></h2>
${t(['Indicador', 'Valor'], [
    ['Bacia (BHO 6)', a?.location?.basins?.filter((x) => x.level <= 3).map((x) => `${x.name} (${x.code})`).join(' › ') ?? '—'],
    ['Última vazão observada', flow ? `${n(flow.series.vazao.lastValue, 1)} m³/s em ${flow.series.vazao.last} — estação ${flow.code} ${flow.name} (DADO DEFASADO: há ${flow.series.vazao.staleness.days} dias)` : '—'],
    ['Monitor de Secas no ponto (observação)', dr ? `${dr.category ?? '—'} (${dr.label ?? ''}), ${String(dr.month).padStart(2, '0')}/${dr.year}` : '—'],
    ['Balanço hídrico ANA (estimativa nacional, 1:1.000.000)', bal?.available ? `Q95 ${n(bal.q95M3s, 2)} m³/s · demanda acumulada ${n(bal.demandAccM3s, 2)} m³/s · ${n(bal.balancePct, 1)}% (${bal.classe})` : (bal?.note ?? '—')],
    ['Previsibilidade (validação retrospectiva)', fc ? `${fc.verdict.text} Série ${fc.series.from} a ${fc.series.to}; não é previsão para a data atual.` : 'não consultada nesta sessão (Análises › Previsão)'],
  ])}
<h2>4. Evento simulado <span class="tag">simulação hipotética</span></h2>
<p>${esc(sc.eventLabel)}: ${esc(changes.join('; ') || 'nenhuma alteração do cadastro')}.</p>
<h2>5. Resultados do abastecimento</h2>
${t(['Oferta disponível', 'Necessidade', 'Entregue', 'Déficit', 'Atendido'], [[`${n(T.sourcesAvailableLs)} L/s`, `${n(T.requiredLs)} L/s`, `${n(T.suppliedLs)} L/s`, `${n(T.deficitLs)} L/s`, `${n(T.servedPct, 1)}%`]])}
${t(['Setor', 'Necessidade (L/s)', 'Entregue (L/s)', 'Atendido', 'Situação', 'Matrículas'], sectors.map((x) => [x.name, n(x.requiredLs), n(x.suppliedLs), `${n(x.servedPct)}%`, x.state === 'sem_oferta' ? 'possível interrupção' : x.state === 'deficit' ? 'déficit' : 'atendido', n(r.consumers[x.id]?.total)]))}
<p>Matrículas potencialmente afetadas: <strong>${n(affectedConsumers)} de ${n(totalConsumers)}</strong>. “Potencialmente afetada” significa que o setor recebe menos do que precisa; o abastecimento de cada imóvel não é modelado.</p>
<h2>6. Impactos territoriais e ambientais</h2>
${t(['Ativo / conexão', 'Alerta'], [...assets.flatMap((x) => x.alerts.map((al) => [x.name, al.label])), ...r.links.flatMap((l) => l.alerts.map((al) => [`${nameOf(l.source)} → ${nameOf(l.target)}`, al.label]))])}
<p class="muted">Pressão operacional não é impacto ambiental comprovado: efeitos sobre o aquífero e a vazão remanescente do rio exigem estudo hidrogeológico e consulta à outorga.</p>
<h2>7. Comparação entre cenários</h2>
${cmp?.warnings?.length ? `<p class="warn"><strong>Comparabilidade:</strong> ${cmp.warnings.map(esc).join(' ')}</p>` : ''}
${cmp && ref ? t(['Setor', `“${ref.name}”`, `“${sc.name}”`, 'Variação'], cmp.sectors.map((x) => [x.name, `${n(x.servedA)}%`, `${n(x.servedB)}%`, `${x.change} (${x.deltaPts >= 0 ? '+' : ''}${n(x.deltaPts, 1)} p.p.)`])) : '<p class="muted">Sem cenário de comparação (escolha um cenário de referência ou use Comparar).</p>'}
<h2>8. Conclusões, premissas e limitações</h2>
<ul>${r.explanation.assumptions.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
<ul>${r.explanation.environmental.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
<p class="muted">Fontes: ANA (BHO 6, HidroWeb, Monitor de Secas, Balanço Hídrico Quantitativo), SGB (SIAGAS, domínios hidrogeológicos), IBGE; rede, ativos e matrículas do estudo: demonstrativos ou sintéticos (YbyGIS).</p>
</body></html>`;
  const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
  const win = window.open(url, '_blank');
  if (!win) toast('O navegador bloqueou a nova aba do relatório: permita pop-ups para este endereço.', 'erro');
}

type HydArgs = {
  sc: import('./scenarios').Scenario; r: import('./scenarios').HydScenarioResult; ref: import('./scenarios').Scenario | null;
  cmp: { sectors: { name: string; servedA: number; servedB: number; deltaPts: number; change: string }[]; delta: { servedPts: number; deficitLs: number; affectedConsumers: number }; environment?: import('./ReservoirPanel').EnvCmp | null; warnings?: string[] } | null;
  img: string | null; a: IntakeAssessment | null; fc: typeof lastForecast; t: (h: string[], b: string[][]) => string; data: { name: string };
  all: import('./scenarios').Scenario[];
};

/** Hydraulic (EPANET) report: model, operating conditions, pressures, flows, levels, territory, comparison, validation, limits. */
async function hydReport({ sc, r, ref, cmp, img, a, fc, t, data, all }: HydArgs) {
  const check = await api<{ ok: boolean; network: string; instants: number; toolkit: { maxHeadDiffM: number; maxFlowDiffLs: number }; wntrSimulator: { maxHeadDiffM: number; maxFlowDiffLs: number } }>('/hydraulic/engine/check').catch(() => null);
  const T = r.totals;
  const assets = Object.entries(r.assets).map(([id, x]) => ({ ...x, id }));
  const sectors = assets.filter((x) => x.kind === 'setor');
  const affected = r.explanation.affectedSectors;
  const affectedConsumers = affected.reduce((s, x) => s + x.consumers, 0);
  const totalConsumers = sectors.reduce((s, x) => s + (r.consumers[x.id]?.total ?? 0), 0);
  const hh = (h: number) => `${String(Math.floor(h)).padStart(2, '0')}:00`;
  const peak = r.hours.indexOf(19) >= 0 ? r.hours.indexOf(19) : Math.floor(r.hours.length * 0.8);
  const main = Object.entries(r.links).filter(([id]) => /^(ADU|MAIN|SAIDA|REC|VR)/.test(id));
  const flow = a?.stations?.find((x) => x.series?.vazao);
  const per = r.run.durationH > 24 ? `${r.run.durationH / 24} dias` : '24 h';
  const I = r.indicators;
  const ph = (h: number | null | undefined) => (h == null ? '—' : r.run.durationH > 24 ? `dia ${Math.floor(h / 24) + 1}, ${hh(h % 24)}` : hh(h));
  const pmin = (v: number | null | undefined) => (v != null && v < 0 ? '< 0 mca (rede sem água)' : `${n(v)} mca`);
  const exec = affected.length
    ? `No cenário “${sc.name}”, ${n(I?.balance.servedVolPct ?? T.servedPct, 1)}% do volume demandado pelos consumidores é entregue em ${per} (déficit médio de ${n(T.deficitLs)} L/s). ${T.lowPressureNodes} nó(s) ficam abaixo de 10 mca em algum horário (pressão mínima ${pmin(T.minPressure)}) e ${n(affectedConsumers, 0)} de ${n(totalConsumers, 0)} matrículas ficam potencialmente afetadas.`
    : `No cenário “${sc.name}”, a rede atende toda a demanda em ${per}, com pressão mínima de ${n(T.minPressure)} mca.`;
  const lvl = Object.entries(r.tanks).map(([id, k]) => [id, `${n(k.level[0], 2)} m`, `${n(Math.min(...k.level), 2)} m`, `${n(k.level.at(-1), 2)} m`, `${n(k.minLevel, 1)}–${n(k.maxLevel, 1)} m`]);
  const context = flow
    ? `última vazão ${n(flow.series.vazao.lastValue, 1)} m³/s em ${esc(flow.series.vazao.last)} (estação ${flow.code}, DADO DEFASADO há ${flow.series.vazao.staleness.days} dias)`
    : 'sem série consultada';
  const html = `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>YbyGIS — ${esc(sc.name)} (EPANET)</title>
<style>
  body { font: 14px/1.5 system-ui, sans-serif; color: #1a1e24; max-width: 960px; margin: 24px auto; padding: 0 24px; }
  h1 { font-size: 22px; margin: 0 } h2 { font-size: 17px; border-bottom: 2px solid #2f7cf6; padding-bottom: 4px; margin-top: 28px }
  table { border-collapse: collapse; width: 100%; margin: 8px 0; font-size: 13px } th, td { border: 1px solid #d5d9e0; padding: 5px 8px; text-align: left; vertical-align: top } th { background: #f3f5f8 }
  .warn { background: #fff4e5; border: 1px solid #f5b971; padding: 8px 12px; border-radius: 6px } img { width: 100%; border: 1px solid #d5d9e0; border-radius: 6px }
  .muted { color: #5b6573; font-size: 12px } .tag { font-size: 11px; font-weight: 700; padding: 1px 6px; border-radius: 4px; background: #eef2ff } @media print { .noprint { display: none } }
</style></head><body>
<p class="noprint"><button onclick="print()">Imprimir / salvar PDF</button></p>
<h1>YbyGIS — ${esc(sc.name)}</h1>
<p class="muted">Simulação hidráulica (EPANET ${esc(r.run.epanetVersion)}) · gerado em ${new Date().toLocaleString('pt-BR')} · executado em ${new Date(sc.runAt!).toLocaleString('pt-BR')} · ${esc(data.name)} · protótipo HackBrasil.</p>
<p class="warn"><strong>SIMULAÇÃO HIDRÁULICA DEMONSTRATIVA — MODELO NÃO CALIBRADO:</strong> topologia, cotas, bombas, tubulações e consumos são hipotéticos, desenhados sobre ${esc(data.name)}; não representam a infraestrutura real nem foram calibrados com medições de campo. O EPANET é um motor consolidado e foi verificado nesta instalação; isso não equivale a calibrar a rede.</p>
<p class="muted">Natureza dos dados: <span class="tag">observado</span> medição oficial (ANA SAR) · <span class="tag">declarado</span> informado pelo prestador (SINISA) · <span class="tag">derivado</span> calculado a partir de dados observados · <span class="tag">hipótese</span> parâmetro operacional assumido · <span class="tag">simulado</span> resultado do modelo · <span class="tag">sintético</span> gerado pelo YbyGIS (matrículas).</p>
${r.run.valid ? '' : `<p class="warn"><strong>RESULTADO NÃO VALIDADO:</strong> ${esc(r.run.seriousWarnings.join('; '))}</p>`}
<h2>1. Resumo executivo <span class="tag">simulação hipotética</span></h2>
<p>Sistema: ${esc(data.name)}. Evento: ${esc(sc.eventLabel)}. ${esc(exec)}</p>
${cmp && ref ? `<p>Comparado com “${esc(ref.name)}”: atendimento ${cmp.delta.servedPts >= 0 ? '+' : ''}${n(cmp.delta.servedPts, 1)} p.p., matrículas potencialmente afetadas ${cmp.delta.affectedConsumers >= 0 ? '+' : ''}${n(cmp.delta.affectedConsumers, 0)}.</p>` : ''}
<h2>2. Modelo hidráulico</h2>
${t(['Item', 'Valor'], [['Rede', r.model.name], ['Nós (junções) do modelo', `${r.model.junctions}${I?.duration.consumerNodes != null ? ` — ${I.duration.consumerNodes} de consumo nos setores; os demais são exportação, ETA e passagem` : ''}`], ['Tubulações e adutoras', String(r.model.pipes)], ['Bombas', String(r.model.pumps)], ['Válvulas', String(r.model.valves)],
    ['Tanques (reservatórios com nível variável)', String(r.model.tanks)], ['Níveis fixos (rio, aquíferos)', String(r.model.reservoirs)],
    ['Período', `${n(r.run.durationH, 0)} h · passo hidráulico ${n(r.run.hydraulicStepMin, 0)} min · resultados calculados a cada ${n(r.run.computedStepMin ?? 15, 0)} min · mapa hora a hora`],
    ['Motor', `EPANET ${r.run.epanetVersion} (US EPA) via WNTR ${r.run.wntrVersion}, ${r.run.simulator}`], ['Perda de carga', r.run.headloss],
    ['Demanda', `${r.run.demandModel}: sem entrega abaixo de ${n(r.run.minimumPressure, 0)} mca, plena a partir de ${n(r.run.requiredPressure, 0)} mca (expoente ${r.run.pressureExponent})`]])}
<h2>3. Condições operacionais <span class="tag">simulação hipotética</span></h2>
<ul>${(r.changes.length ? r.changes : ['Operação de referência: todos os ativos no estado cadastrado.']).map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
${t(['Ativo', 'Situação', 'Média em uso (L/s)', 'Limite operacional (L/s)'], assets.filter((x) => x.kind !== 'setor').map((x) => [x.name, x.on ? 'em operação' : 'fora de operação', n(x.usedLs), x.availableLs != null ? n(x.availableLs) : '—']))}
<p class="muted">Contexto hidrológico <span class="tag">observação</span>: ${context}${fc ? ` · <span class="tag">previsão estatística</span> ${esc(fc.verdict.text)}` : ''}. A condição hidrológica não é entrada do EPANET: a disponibilidade da captação é uma hipótese operacional explícita do cenário.</p>
<h2>4. Resultados hidráulicos</h2>
${img ? `<img src="${img}" alt="Mapa hidráulico do cenário">` : '<p class="muted">Mapa não incluído.</p>'}
${t(['Indicador', 'Valor'], [['Demanda requerida (média do período)', `${n(T.requiredLs)} L/s`], ['Demanda atendida (média do período)', `${n(T.suppliedLs)} L/s`], ['Déficit de atendimento', `${n(T.deficitLs)} L/s (${n(100 - T.servedPct, 1)}%)`],
    ['Perdas reais (vazamentos, média)', `${n(T.leakLs)} L/s`], ['Pressão mínima nos nós de consumo', pmin(T.minPressure)], ['Nós abaixo de 10 mca em algum horário', String(T.lowPressureNodes)], ['Horas com atendimento insuficiente (média por nó de consumo)', `${n(I?.duration.nodeInsufficientMeanH ?? T.insufficientHours, 2)} h`]])}
${I ? `<p><strong>Indicadores do período (${per}, calculados a cada ${I.definitions.stepMin} min)</strong> — ${esc(I.definitions.servedVolPct)}; insuficiente = ${esc(I.definitions.insufficient)}.</p>
${t(['Indicador', 'Valor'], [['Atendimento volumétrico', `${n(I.balance.servedVolPct, 2)}% (${n(I.balance.deliveredM3, 0)} de ${n(I.balance.requiredM3, 0)} m³)`], ['Volume não atendido', `${n(I.balance.unmetM3, 0)} m³`],
    ['Perdas reais (à parte)', `${n(I.balance.leakM3, 0)} m³`], ['Primeira pressão insuficiente', ph(I.first.lowPressureH)], ['Primeira demanda não atendida', ph(I.first.deficitH)],
    ['Primeiro ativo indisponível', I.first.unavailable ? `${I.first.unavailable.name} — ${ph(I.first.unavailable.t_h)} (${I.first.unavailable.cause})` : '—'],
    ['Maior demanda não atendida instantânea', `${n(I.critical.maxUnmetLs)} L/s — ${ph(I.critical.maxUnmetH)}`], ['Mais nós em condição crítica', `${I.critical.maxCriticalNodes} — ${ph(I.critical.maxCriticalNodesH)}`],
    ['Duração insuficiente por nó (média / máxima)', `${n(I.duration.nodeInsufficientMeanH, 2)} h / ${n(I.duration.nodeInsufficientMaxH, 2)} h`], ['Maior duração contínua', `${n(I.duration.longestContinuousH, 2)} h`],
    ...Object.values(I.balance.sources).map((x) => [r.reservoir ? 'Vazão da captação no EPANET (entra na ETA)' : `Volume retirado — ${x.name}`, `${n(x.withdrawnM3, 0)} m³${r.reservoir?.treatment?.lossPct ? ' (= água tratada produzida; ver 5b para a água bruta)' : ''}`]),
    ...(I.duration.interruptionH != null ? [['Condição média por nó de consumo', `interrupção (entrega < 5%) ${n(I.duration.interruptionH, 1)} h · entrega parcial ${n(I.duration.partialH, 1)} h · só pressão baixa ${n(I.duration.lowPressureOnlyH, 1)} h`]] : []),
    ...(I.physical ? [['Pressão negativa calculada', `${n(I.physical.negativePressureNodeH, 0)} nó·h; água entregue nesses instantes: ${n(I.physical.deliveredAtNegativePressureM3, 0)} m³ (rede esvaziada)`]] : []),
    ...Object.entries(I.balance.tanks).map(([k, x]) => [`Tanque ${k}`, `${n(x.volumeStartM3, 0)} → ${n(x.volumeEndM3, 0)} m³; começa a baixar ${ph(x.firstFallH)}; nível mínimo ${ph(x.firstEmptyH)}`])])}
${I.daily.length > 1 ? t(['Dia', 'Atendido (volume)', 'Não atendido (m³)', 'Pressão mín. (mca)', 'Horas insuficientes'], I.daily.map((d) => [String(d.day), `${n(d.servedVolPct, 1)}%`, n(d.requiredM3 - d.deliveredM3, 0), pmin(d.minPressure), n(d.insufficientH, 2)])) : ''}` : ''}
${r.sources ? `<p><strong>Mananciais e captações</strong> <span class="tag">pressão sobre as fontes</span></p>${t(['Fonte', 'Média (L/s)', 'Pico (L/s)', 'Volume (m³)', 'Limite (L/s)', 'Uso', 'Classes'], Object.values(r.sources).map((x) => [x.name, n(x.meanLs), n(x.peakLs), n(x.volumeM3, 0), `${n(x.limitLs, 0)}${x.hydro ? ` (hidrológico mín. ${n(x.hydro.minLs, 0)})` : ''}`, x.utilizationPct == null ? '—' : `${n(x.utilizationPct, 0)}%`, x.classes.map((c) => c.label).join('; ') || '—']))}
${r.hydro ? `<p>Condição hidrológica: ${esc(r.hydro.mode === 'historico' ? 'histórico observado' : r.hydro.mode === 'cenario' ? 'cenário manual' : 'projeção estatística')} — estação ${r.hydro.station}, Q95 ${n(r.hydro.q95M3s, 1)} m³/s; ${esc(r.hydro.confidence)}. ${r.hydro.gaps.length ? `Lacunas: ${r.hydro.gaps.length} dia(s).` : ''} ${esc(r.hydro.projection?.warning ?? '')}</p>${t(['Dia', 'Vazão na estação (m³/s)', 'Q/Q95', 'Disponível (L/s)', 'Limitado por'], r.hydro.days.slice(0, 31).map((d) => [String(d.date), d.gaugeFlowM3s == null ? 'lacuna' : n(d.gaugeFlowM3s, 1), n(d.index, 2), n(d.availabilityLs, 0), d.limitedBy]))}<p class="muted">${r.hydro.notes.map(esc).join(' ')}</p>` : ''}
<p class="muted">Impacto ambiental quantificado: não calculado (sem modelo do rio ou do aquífero); não se afirma dano ambiental nem rebaixamento. A resposta da rede é simulada sobre infraestrutura DEMONSTRATIVA, mesmo quando a série de vazão é real.</p>` : ''}
${r.consumerSeverity ? `<p>Matrículas pelo nó hidráulico associado: ${n(r.consumerSeverity.atendido, 0)} sem problema, ${n(r.consumerSeverity.atencao, 0)} em atenção, ${n(r.consumerSeverity.deficit, 0)} críticas, ${n(r.consumerSeverity.sem_oferta, 0)} com possível interrupção${r.consumerSeverity.somente_setor ? `, ${n(r.consumerSeverity.somente_setor, 0)} associadas só ao setor (potencialmente afetadas)` : ''}. Condição estimada do ponto da rede, não medição no imóvel.</p>` : ''}
${r.projection ? `<p><strong>Projeção de demanda — ${esc(r.projection.kind)}</strong></p>${t(['Setor', 'Hoje (L/s)', 'Projetada (L/s)', 'Adicional', 'Matrículas'], Object.values(r.projection.sectors).map((x) => [x.name, n(x.baseLs), n(x.projectedLs), `+${n(x.addedLs)} L/s (${n(x.growthPct, 1)}%, ${n(x.annualRatePct, 2)}% a.a.)`, `${n(x.consumersBase, 0)} → ${n(x.consumersProjected, 0)}`]))}` : ''}
${r.flood ? `<p><strong>Inundação — exposição de ativos</strong> <span class="tag">DEMONSTRATIVO</span></p>${t(['Ativo', 'Área', 'Lâmina sobre o terreno', 'Situação', 'Motivo'], r.flood.assets.map((x) => [x.name, x.area, x.depthM == null ? '—' : `${n(x.depthM, 2)} m`, x.state, x.reason]))}<p class="muted">${esc(r.flood.note)} Sobreposição não indica contaminação: alerta de exposição e necessidade de investigação.</p>` : ''}
<p><strong>Vazões e velocidades às ${hh(r.hours[peak])} (pico de consumo)</strong></p>
${t(['Trecho', 'Vazão (L/s)', 'Velocidade (m/s)', 'Perda de carga (m/km)', 'Estado'], main.map(([id, l]) => [id, n(Math.abs(l.q[peak])), n(Math.abs(l.v[peak]), 2), n(Math.abs(l.hl?.[peak] ?? 0), 2), l.s[peak] ? 'aberta' : 'fechada']))}
<p><strong>Níveis dos reservatórios</strong></p>
${t(['Tanque', 'Início', 'Mínimo', 'Fim do período', 'Faixa operacional'], lvl)}
<p><strong>Bombas às ${hh(r.hours[peak])}</strong></p>
${t(['Bomba', 'Vazão (L/s)', 'Altura (m)', 'Estado'], Object.entries(r.pumps).map(([id, p]) => [id, n(p.q[peak]), n(p.head[peak], 1), p.s[peak] ? 'ligada' : 'desligada']))}
<h2>5. Impacto territorial</h2>
${I ? t(['Setor', 'Volume atendido', 'Não atendido', 'Horas insuficientes', 'Maior contínua', '1ª falha'], Object.values(I.sectors).map((x) => [x.name, `${n(x.servedVolPct, 1)}%`, `${n(x.unmetM3, 0)} m³`, `${n(x.insufficientH, 2)} h`, `${n(x.longestInsufficientH, 2)} h`, ph(x.firstInsufficientH)])) : ''}
${t(['Setor', 'Atendido (volume)', 'Pressão mínima', 'Nós < 10 mca', 'Horas com pressão insuficiente', 'Matrículas'], sectors.map((x) => [x.name, `${n(x.servedPct, 1)}%`, pmin(x.minPressure), `${x.lowPressureNodes?.length ?? 0} de ${x.nodes?.length ?? 0}`, n(x.lowPressureHours, 2), n(r.consumers[x.id]?.total, 0)]))}
<p>Matrículas potencialmente afetadas: <strong>${n(affectedConsumers, 0)} de ${n(totalConsumers, 0)}</strong>. Cada matrícula é associada ao seu setor (polígono) e, dentro dele, ao nó de demanda mais próximo pela malha viária; a severidade considera duração e volume não atendido; “potencialmente afetada” é a condição estimada desse ponto em algum horário, não uma medição no imóvel.</p>
${r.reservoir ? (() => { const R = r.reservoir!; const I = R.indicators; const S = I.storage; const lvl: Record<string, string> = { ok: 'dentro dos parâmetros analisados', atencao: 'atenção', restricao: 'restrição relevante', insuficiente: 'dados insuficientes' };
  return `<h2>5b. Balanço hídrico e segurança hídrica — ${esc(R.name)} <span class="tag">observado + derivado + simulado</span></h2>
<p><strong>Dados utilizados:</strong> volume inicial ${esc(R.origin)}; capacidade 434,04 hm³ <span class="tag">observado</span> (ANA SAR); evaporação equivalente ${n(R.rates.evapMmDay)} mm/dia e outras saídas ${n(R.rates.otherHm3d, 4)} hm³/dia <span class="tag">derivado</span> da série SAR (componentes não separáveis); afluência <span class="tag">hipótese</span>; referência operacional de ${n(R.refHm3)} hm³ <span class="tag">hipótese</span> demonstrativa; perda no tratamento ${n(R.treatment?.lossPct ?? Number(R.params?.treatment_loss_pct ?? 0), 0)}% <span class="tag">hipótese</span> (o SINISA não a declara). Demanda e produção: SINISA 2024 <span class="tag">declarado</span>. ${esc(R.coupling)}</p>
${R.treatment ? t(['Água no período', 'Volume (m³)', 'Natureza'], [['Água bruta retirada do açude', n(R.treatment.rawM3, 0), 'simulado (balanço)'], ['Perda no tratamento', n(R.treatment.lossM3, 0), `hipótese de ${n(R.treatment.lossPct, 0)}%`], ['Água tratada produzida (entra na rede EPANET)', n(R.treatment.producedM3, 0), 'simulado (EPANET)']]) : ''}
${t(['Componente do período simulado', 'Volume (hm³)'], [['Volume inicial', n(S.initialHm3, 3)], ['Entradas (afluência, hipótese)', n(S.inflowHm3, 4)], ['Evaporação (derivada)', n(S.evapHm3, 4)],
  ['Água bruta retirada para abastecimento (EPANET ÷ perda no tratamento)', n(S.supplyHm3, 4)], ['Outros usos', n(S.otherHm3, 4)], ['Liberações a jusante', n(S.releaseHm3, 4)], ['Vertimento', n(S.spillHm3, 4)],
  ['Volume final', `${n(S.finalHm3, 3)} (${n(S.finalPct, 1)}%)`], ['Variação', n(S.deltaHm3, 4)], ['Margem acima da referência (outros usos)', n(S.remainingAboveRefHm3, 3)]])}
<p><strong>Autonomia:</strong> ${esc(I.autonomy.text)} (${esc(I.autonomy.nature)}).</p>
${t(['Alerta', 'Classe', 'Método'], I.alerts.map((x) => [x.text, lvl[x.level] ?? x.level, x.method + (x.demonstrative ? ' — parâmetro demonstrativo' : '')]))}
<p><strong>Conclusão ambiental:</strong> foram retirados ${n(S.supplyHm3 * 1e6, 0)} m³ de água bruta no período; o armazenamento variou ${n(S.deltaHm3, 3)} hm³. A redução efetiva de captação só pode ser afirmada na comparação com outro cenário (seção 6). Outros usos: ${esc(I.otherUses.note)} Nenhum efeito ecológico foi calculado (peixes, habitats, qualidade da água, aquíferos): os resultados são pressões hídricas simuladas sobre infraestrutura demonstrativa, não impactos ambientais comprovados.</p>`; })() : ''}
<h2>6. Comparação</h2>
${all.length > 1 ? t(['Cenário', 'Atendido', 'Déficit (L/s)', 'Pressão mín. (mca)', 'Nós < 10 mca', 'Horas insuficientes', 'Perdas reais (L/s)'], all.map((x) => [x.name, `${n(x.totals!.servedPct, 1)}%`, n(x.totals!.deficitLs), pmin(x.totals!.minPressure), String(x.totals!.lowPressureNodes ?? '—'), `${n(x.totals!.insufficientHours, 2)} h`, n(x.totals!.leakLs)])) + '<p class="muted">Cada linha é o último resultado salvo do cenário, com os parâmetros dele: só compare linhas com as mesmas condições iniciais (ver “Parâmetros diferentes” na comparação).</p>' : '<p class="muted">Execute outros cenários hidráulicos (operação normal, crise, mitigação) para compará-los aqui.</p>'}
${cmp && ref ? t(['Setor', `“${ref.name}”`, `“${sc.name}”`, 'Variação'], cmp.sectors.map((x) => [x.name, `${n(x.servedA, 1)}%`, `${n(x.servedB, 1)}%`, `${x.change} (${x.deltaPts >= 0 ? '+' : ''}${n(x.deltaPts, 1)} p.p.)`])) : ''}
${cmp?.environment ? (() => { const e = cmp.environment!; return `<p><strong>Segurança hídrica — “${esc(ref?.name ?? 'base')}” × “${esc(sc.name)}”</strong></p>${t(['Indicador', 'Base', 'Alternativa'], [['Água bruta retirada (m³)', n(e.withdrawalA_m3, 0), n(e.withdrawalB_m3, 0)], ['Perdas físicas (m³)', n(e.leakA_m3, 0), n(e.leakB_m3, 0)], ['Água entregue (m³)', n(e.deliveredA_m3, 0), n(e.deliveredB_m3, 0)], ['Armazenamento final (hm³)', n(e.storageFinalA_hm3, 3), n(e.storageFinalB_hm3, 3)]])}
<p>Economia potencial (perdas): ${n(e.potentialSavingM3, 0)} m³ · economia efetiva de captação: ${n(e.effectiveSavingM3, 0)} m³ · diferença de armazenamento: ${n(e.storageBenefitHm3, 4)} hm³. <strong>${esc(e.verdict)}.</strong>${e.notComparable.length ? ` Ressalvas: ${esc(e.notComparable.join('; '))}.` : ''}</p>`; })() : ''}
<h2>7. Validação</h2>
${t(['Verificação', 'Resultado'], [
    ['Versão do motor', `EPANET ${r.run.epanetVersion} · WNTR ${r.run.wntrVersion} · ${r.run.simulator}`],
    ['Convergência numérica', r.run.seriousWarnings.length ? `avisos graves: ${r.run.seriousWarnings.join('; ')}` : 'o solver convergiu sem avisos de desequilíbrio, desconexão ou pressão negativa'],
    ['Conservação de massa no período', I?.mass ? `fontes ${n(I.mass.sourcesM3, 0)} m³ − variação dos tanques ${n(I.mass.tanksDeltaM3, 0)} m³ × água tomada pelos nós ${n(I.mass.nodesM3, 0)} m³: erro ${n(I.mass.nodesM3 - (I.mass.sourcesM3 - I.mass.tanksDeltaM3), 0)} m³ (${n(I.mass.gapPct, 2)}%; acima de 3% o resultado é invalidado)` : 'não verificada (resultado anterior à verificação)'],
    ['Validade física', I?.physical && I.physical.negativePressureNodeH > 0 ? `pressões negativas calculadas por ${n(I.physical.negativePressureNodeH, 0)} nó·h: trechos esvaziados, que o EPANET não representa (sem ar nem escoamento parcialmente cheio); entrega nesses instantes ${n(I.physical.deliveredAtNegativePressureM3, 0)} m³. Leia como “sem água”, não como valor de pressão.` : 'sem pressões negativas'],
    ...(r.reservoir?.couplingPasses ? [['Acoplamento açude × EPANET', r.reservoir.couplingPasses.map((x, k) => `execução ${k + 1}: restrição no dia ${x.restrictionDay ?? '—'}, cruzamento da referência no dia ${x.crossingDay ?? '—'}`).join('; ') + (r.reservoir.couplingConsistent ? ' (consistente)' : ' (SEM ponto fixo)')]] : []),
    ['Continuidade (Σ vazões de todos os nós, cada instante)', `máx. ${n(r.run.continuityMaxLs, 4)} L/s`],
    ['Avisos operacionais do EPANET', r.run.warnings.map((x) => `${x.text} (${x.count}×)`).join('; ') || 'nenhum'],
    ['Rede de referência Net1 (US EPA), executada agora', check ? `${check.ok ? 'aprovada' : 'REPROVADA'}: diferença máx. de carga ${check.toolkit.maxHeadDiffM.toExponential(1)} m e de vazão ${check.toolkit.maxFlowDiffLs.toExponential(1)} L/s contra o toolkit EPANET chamado diretamente; ${check.wntrSimulator.maxHeadDiffM} m contra o solver independente do WNTR` : 'não executada'],
    ['Testes automatizados do projeto (pytest tests/test_hydraulics.py)', 'Net1 × toolkit e × WNTRSimulator; validade e tamanho do modelo; ida e volta do .inp; 24 h com balanço de massa e de volume dos tanques; vazamento dentro da demanda do EPANET; PDD abaixo da pressão requerida; falha, estiagem e mitigação; fechamento de tubulação e aumento de demanda; modelo inválido bloqueado; cenários como camadas e associação das matrículas'],
  ])}
<h2>8. Limitações</h2>
<ul>${r.explanation.assumptions.map((x) => `<li>${esc(x)}</li>`).join('')}
<li>Volumes e percentuais são integrados nos instantes calculados (${n(r.run.reportStepMin, 0)} min); manobras de controle entre dois instantes não são resolvidas além disso.</li>
<li>Qualidade da água, transientes hidráulicos, energia e custos não são calculados.</li></ul>
<ul>${r.explanation.environmental.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
<p class="muted">Fontes: US EPA (EPANET 2.2, rede Net1), WNTR (Sandia/EPA); ${r.reservoir ? 'ANA SAR (armazenamento do açude, observado), SINISA 2024 (dados declarados pelo prestador)' : 'ANA e SGB para o contexto hidrológico'}; rede, ativos e matrículas de ${esc(data.name)}: demonstrativos ou sintéticos (YbyGIS).</p>
</body></html>`;
  const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
  if (!window.open(url, '_blank')) toast('O navegador bloqueou a nova aba do relatório: permita pop-ups para este endereço.', 'erro');
}
