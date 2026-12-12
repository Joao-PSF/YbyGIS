import { useEffect, useMemo, useState } from 'react';
import { Download, LoaderCircle, Trash2, Upload } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { API_URL, ApiError, api } from '../lib/api';
import { confirmAction, toast } from '../store';
import { Help } from '../components/Help';
import { SeriesChart } from '../water/Chart';
import { Panel } from '../water/MoreDetail';
import { useWater } from '../water/store';
import { useStudy, type SimBody } from './study';
import { byId, compareScenarios, isHyd, useScenarios, type HydScenarioResult, type Scenario } from './scenarios';
import { DemandChart, HydIndicators, PeriodChart, alertCount, severityParts } from './HydIndicators';
import x from './results.module.scss';
import { COL, CmpCard, F, Flags, FlowNode, Kpi, Pipeline, StackBar, Tabs, networkFlows, num, reservoirFlows, servedTone } from './ResultsUI';
import { DEMO_MODEL, drawNetwork, hourLabel, periodLabel, legendRows, loadModel, series, useHyd, type HydModel, type LinkBy, type NodeBy } from './hydraulic';
import { mapRef } from '../map/controller';

const n = (v: number | null | undefined, d = 1) => (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));
const ETYPE: Record<string, string> = { Junction: 'Nó de demanda', Reservoir: 'Nível fixo (EPANET Reservoir)', Tank: 'Tanque (EPANET Tank)', Pipe: 'Tubulação', Pump: 'Bomba', Valve: 'Válvula' };

function useModel(id: string | null | undefined) {
  const m = useHyd((x) => (id ? x.models[id] : undefined));
  useEffect(() => {
    if (id && !m?.elements) loadModel(id).catch(() => null);
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  return m;
}

const assetName = (id?: string) => {
  const f = useStudy.getState().data?.assets.features.find((x) => x.properties?.id === id);
  return f ? String(f.properties?.name).replace(/ \(demonstrativ[oa]\)/, '') : id;
};

// ---------------------------------------------------------------- scenario editor (hydraulic method)

/** Model, event and execution sections of a hydraulic scenario. Asset states (on/off, availability, intensive) stay in the
 * shared "Ativos" list of the editor; here: pipes and valves, pumps, demand pattern. */
export function HydEditor({ p, setP }: { p: SimBody; setP: (f: (b: SimBody) => SimBody) => void }) {
  const m = useModel(p.model_id ?? DEMO_MODEL);
  const [filter, setFilter] = useState('');
  if (!m?.elements) return <span className={ui.faint}><LoaderCircle size={14} className="spin" /> Carregando o modelo hidráulico…</span>;
  const links = Object.entries(m.elements.links);
  const pipes = links.filter(([id, e]) => e.type !== 'Pump' && (!filter || id.toLowerCase().includes(filter.toLowerCase()) || (assetName(m.map?.[id]?.asset) ?? '').toLowerCase().includes(filter.toLowerCase())));
  const pumps = links.filter(([, e]) => e.type === 'Pump');
  const baseOpen = (id: string) => !String(m.elements!.links[id].initialStatus).toLowerCase().includes('closed');
  const isOpen = (id: string) => p.links?.[id]?.on ?? baseOpen(id);
  const setLink = (id: string, on: boolean) => setP((b) => {
    const next = { ...(b.links ?? {}) };
    if (on === baseOpen(id)) delete next[id];
    else next[id] = { on };
    return { ...b, links: next };
  });
  const S = m.summary;
  return (
    <>
      <strong style={{ fontSize: 13 }}>Modelo <Help title="Modelo hidráulico">{m.source} · {m.engine.source}. Para trocar ou importar outro modelo, use Dados › Modelos hidráulicos.</Help></strong>
      <div className={s.kv}><span>Rede</span><span>{m.name}{m.synthetic ? ' · DEMONSTRATIVA' : ''}</span></div>
      <div className={s.kv}><span>Elementos</span><span>{S.junctions} nós, {S.pipes} tubulações, {S.pumps} bombas, {S.valves} válvulas, {S.tanks} tanques, {S.reservoirs} níveis fixos</span></div>
      <div className={s.kv}><span>Período</span><span>{n(S.durationH, 0)} h · passo hidráulico {n(S.hydraulicStepMin, 0)} min · indicadores a cada 1 min (5 min em 7 e 30 dias; mapa: hora a hora)</span></div>
      <div className={s.kv}><span>Método</span><span>EPANET {m.engine.epanetVersion} · {S.headloss} · demanda dependente da pressão ({n(S.minimumPressure, 0)}–{n(S.requiredPressure, 0)} mca)</span></div>
      {!m.validation.ok && <div className={`${ui.notice} ${ui.warn}`}>Modelo com inconsistências: {m.validation.errors.join(' ')}</div>}
      <strong style={{ fontSize: 13 }}>Evento — rede <Help title="Tubulações, adutoras e registros">Marque para fechar uma tubulação ou adutora; registros normalmente fechados (como a interligação entre setores) podem ser abertos. Vale só para este cenário: o modelo e o cadastro não mudam.</Help></strong>
      <div className={w.form}>
        <label className={ui.field}><span>Variação da demanda (%)</span>
          <input className={ui.input} inputMode="decimal" value={p.demand_change_pct ?? 0} onChange={(e) => setP((b) => ({ ...b, demand_change_pct: Number(e.target.value.replace(',', '.')) || 0 }))} />
        </label>
        <label className={ui.field}><span>Padrão horário de consumo</span>
          <select className={ui.select} value={p.pattern ?? 'residencial'} onChange={(e) => setP((b) => ({ ...b, pattern: e.target.value as SimBody['pattern'] }))}>
            <option value="residencial">Residencial (picos manhã e noite)</option>
            <option value="pico_acentuado">Pico acentuado</option>
            <option value="plano">Plano (sem variação horária)</option>
          </select>
        </label>
      </div>
      <input className={ui.input} placeholder="Filtrar tubulações e válvulas…" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filtrar tubulações" />
      <div style={{ maxHeight: 180, overflow: 'auto', border: '1px solid var(--line)', borderRadius: 6, padding: 6 }}>
        {pipes.map(([id, e]) => (
          <label key={id} className={ui.row} style={{ gap: 6, fontSize: 12, padding: '2px 0' }}>
            <input type="checkbox" checked={isOpen(id)} onChange={(ev) => setLink(id, ev.target.checked)} />
            <span style={{ flex: 1 }}>{id}{m.map?.[id]?.asset ? ` · ${assetName(m.map[id].asset)}` : ''}</span>
            <span className={ui.faint}>{e.type === 'Valve' ? `${e.valveType}` : `${n(e.diameterMm as number, 0)} mm · ${n(e.lengthM as number, 0)} m`}{!baseOpen(id) ? ' · normalmente fechada' : ''}</span>
          </label>
        ))}
      </div>
      <span className={ui.faint} style={{ fontSize: 12 }}>Marcado = aberta no cenário.</span>
      {pumps.length > 0 && (
        <>
          <strong style={{ fontSize: 13 }}>Bombas — rotação relativa <Help title="Operação das bombas">1,0 = rotação nominal da curva. Desligar uma bomba é desligar o ativo dela na lista de ativos (captação ou poço).</Help></strong>
          {pumps.map(([id]) => (
            <label key={id} className={ui.row} style={{ gap: 6, fontSize: 12 }}>
              <span style={{ flex: 1 }}>{id}{m.map?.[id]?.asset ? ` · ${assetName(m.map[id].asset)}` : ''}</span>
              <input className={ui.input} style={{ width: 70, height: 28 }} inputMode="decimal" placeholder="1,0" value={p.pumps?.[id]?.speed ?? ''}
                onChange={(e) => setP((b) => ({ ...b, pumps: { ...(b.pumps ?? {}), [id]: { speed: e.target.value === '' ? null : Number(e.target.value.replace(',', '.')) } } }))} aria-label={`Rotação de ${id}`} />
            </label>
          ))}
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------- results (hydraulic)

/** Compact time control of the results window (always visible above the tabs): recolours the map, never reruns EPANET. */
export function Timeline({ hours, r }: { hours: number[]; r?: HydScenarioResult }) {
  const hour = useHyd((x) => Math.min(x.hour, hours.length - 1));
  const end = hours[hours.length - 1];
  const multi = end > 24;
  const jump = (h: number | null | undefined) => h != null && useHyd.setState({ hour: Math.max(0, hours.findIndex((x) => x >= Math.floor(h))) });
  const i = r?.indicators;
  const marks: [string, number | null | undefined][] = multi
    ? [['início', 0], ['1ª falha', i?.first.deficitH ?? i?.first.lowPressureH], ['pior instante', i?.critical.maxUnmetH ?? i?.critical.minPressureH], ['fim', end]]
    : [['00h', 0], ['06h', 6], ['12h', 12], ['18h', 18], ['1ª falha', i?.first.deficitH ?? i?.first.lowPressureH], ['pior', i?.critical.maxUnmetH]];
  const stepBy = multi ? 24 : 1;
  return (
    <div className={x.timeline}>
      <div className={x.timelineRow}>
        <strong style={{ fontSize: 13 }}>Instante no mapa</strong>
        <span style={{ fontSize: 13, fontVariantNumeric: 'tabular-nums' }}>{periodLabel(hours[hour], multi)}</span>
        <span className={x.note}>de {multi ? `${end / 24} dias` : '24 h'}</span>
        <span style={{ flex: 1 }} />
        <Help title="Linha do tempo">Mudar o instante só recolore o mapa com os resultados já calculados (o EPANET não é reexecutado). “1ª falha” e “pior instante” vêm dos indicadores do período.</Help>
      </div>
      <div className={x.timelineRow}>
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => useHyd.setState({ hour: Math.max(hour - stepBy, 0) })} aria-label={multi ? 'Voltar 1 dia' : 'Voltar 1 hora'} title={multi ? '−1 dia' : '−1 h'}>‹</button>
        <input type="range" min={0} max={hours.length - 1} step={1} value={hour} onChange={(e) => useHyd.setState({ hour: Number(e.target.value) })} aria-label="Instante exibido no mapa" />
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => useHyd.setState({ hour: Math.min(hour + stepBy, hours.length - 1) })} aria-label={multi ? 'Avançar 1 dia' : 'Avançar 1 hora'} title={multi ? '+1 dia' : '+1 h'}>›</button>
      </div>
      <div className={x.timelineRow}>
        {marks.filter(([, h]) => h != null).map(([l, h]) => <button key={l} className={`${ui.btn} ${ui.sm}`} aria-pressed={hours[hour] === Math.floor(h!)} onClick={() => jump(h)}>{l}</button>)}
      </div>
    </div>
  );
}

function Legend() {
  const { nodeBy, linkBy, limits, consumersAtHour } = useHyd();
  const num = (v: string, d: number) => (Number.isFinite(Number(v.replace(',', '.'))) ? Number(v.replace(',', '.')) : d);
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Cores no mapa</h3>
      <div className={w.form}>
        <label className={ui.field}><span>Nós</span>
          <select className={ui.select} value={nodeBy} onChange={(e) => useHyd.setState({ nodeBy: e.target.value as NodeBy })}>
            <option value="pressao">Pressão (mca)</option><option value="atendimento">Demanda atendida (%)</option>
          </select>
        </label>
        <label className={ui.field}><span>Tubulações</span>
          <select className={ui.select} value={linkBy} onChange={(e) => useHyd.setState({ linkBy: e.target.value as LinkBy })}>
            <option value="vazao">Vazão (L/s)</option><option value="velocidade">Velocidade (m/s)</option><option value="perda">Perda de carga (m/km)</option><option value="situacao">Situação operacional</option>
          </select>
        </label>
      </div>
      <div className={w.legend} style={{ flexDirection: 'column', alignItems: 'flex-start' }}>
        {[...legendRows(nodeBy, limits), ...legendRows(linkBy, limits)].map(([c, l]) => <span key={c + l}><i style={{ background: c }} /> {l}</span>)}
      </div>
      <details>
        <summary style={{ fontSize: 12, cursor: 'pointer' }}>Limites da legenda</summary>
        <div className={w.form}>
          <label className={ui.field}><span>Pressão mínima (mca)</span><input className={ui.input} defaultValue={limits.pLow} onBlur={(e) => useHyd.setState({ limits: { ...limits, pLow: num(e.target.value, 10) } })} /></label>
          <label className={ui.field}><span>Pressão elevada (mca)</span><input className={ui.input} defaultValue={limits.pHigh} onBlur={(e) => useHyd.setState({ limits: { ...limits, pHigh: num(e.target.value, 50) } })} /></label>
          <label className={ui.field}><span>Velocidade alta (m/s)</span><input className={ui.input} defaultValue={limits.vHigh} onBlur={(e) => useHyd.setState({ limits: { ...limits, vHigh: num(e.target.value, 2.5) } })} /></label>
          <label className={ui.field}><span>Perda de carga alta (m/km)</span><input className={ui.input} defaultValue={limits.hlHigh} onBlur={(e) => useHyd.setState({ limits: { ...limits, hlHigh: num(e.target.value, 5) } })} /></label>
        </div>
        <span className={ui.faint} style={{ fontSize: 12 }}>Os limites mudam só as cores; os alertas do cálculo usam 10 mca (NBR 12218) e 2,5 m/s.</span>
      </details>
      <label className={ui.row} style={{ gap: 6, fontSize: 12 }}>
        <input type="checkbox" checked={consumersAtHour} onChange={(e) => useHyd.setState({ consumersAtHour: e.target.checked })} />
        Matrículas pela condição do horário exibido (desmarcado: pior horário do dia)
      </label>
    </div>
  );
}

export type ResultTab = 'resumo' | 'ambiental' | 'hidraulica' | 'abastecimento';
const TABS: [ResultTab, string][] = [['resumo', 'Resumo'], ['ambiental', 'Ambiental'], ['hidraulica', 'Hidráulica'], ['abastecimento', 'Abastecimento']];

/** Headline of the result in plain words (from the stored indicators). */
function headline(r: HydScenarioResult, alerts: number | null, restricted: number) {
  const b = r.indicators?.balance;
  const served = b?.servedVolPct ?? r.totals.servedPct;
  const tail = [b && b.unmetM3 >= 1 ? `${F.m3(b.unmetM3)} m³ não atendidos` : null, alerts ? `${num(alerts)} matrículas em alerta` : null,
    restricted ? `captação restrita em ${restricted} dia(s)` : null].filter(Boolean).join(' · ');
  if (served >= 99.95 && !alerts) return { title: 'Abastecimento completo no período.', sub: `Pressão mínima ${F.p(r.totals.minPressure)} mca; nenhuma matrícula em alerta.` };
  if (served >= 99.5) return { title: 'Abastecimento quase completo.', sub: tail || 'Falhas pontuais de pressão.' };
  return { title: `${F.pct(served)}% da demanda atendida.`, sub: tail };
}

/** Results window body for an EPANET scenario: time control on top, then four tabs. */
export function HydResults({ sc, r, footer }: { sc: Scenario; r: HydScenarioResult; footer?: React.ReactNode }) {
  const [tab, setTab] = useState<ResultTab>('resumo');
  const hour = useHyd((x) => Math.min(x.hour, r.hours.length - 1));
  const assets = Object.entries(r.assets).map(([id, a]) => ({ ...a, id }));
  const sectors = assets.filter((a) => a.kind === 'setor');
  const t = r.totals;
  const ref = byId(sc.reference_id);
  const main = useMemo(() => Object.entries(r.links).filter(([id]) => /^(ADU|MAIN|SAIDA|REC|VR)/.test(id)), [r]);
  const [pick, setChart] = useState<string>(Object.keys(r.tanks)[0] ?? '');
  const chart = r.tanks[pick] ? pick : Object.keys(r.tanks)[0] ?? ''; // a tank of another result never reaches the chart
  const b = r.indicators?.balance;
  const st = r.reservoir?.indicators.storage;
  const run = r.reservoir?.days.filter((d) => d.simulated) ?? [];
  const restricted = r.reservoir ? run.filter((d) => d.volumeHm3 < r.reservoir!.refHm3).length : 0;
  const alerts = alertCount(r);
  const totalConsumers = r.consumerSeverity ? Object.values(r.consumerSeverity).reduce((a, v) => a + v, 0) : sectors.reduce((a, x) => a + (r.consumers[x.id]?.total ?? 0), 0);
  const tr = r.reservoir?.treatment;
  const captada = tr ? tr.rawM3 : b ? Object.values(b.sources).reduce((a, x) => a + x.withdrawnM3, 0) : null;
  const served = b?.servedVolPct ?? t.servedPct;
  const h = headline(r, alerts, restricted);
  const per = r.run.durationH > 24 ? `${r.run.durationH / 24} dias` : '24 h';
  const flowR = reservoirFlows(r.reservoir);
  const flowN = networkFlows(r);
  const sev = severityParts(r);
  return (
    <>
      <Timeline hours={r.hours} r={r} />
      <div className={ui.panelBody}>
        <Tabs tabs={TABS} value={tab} onChange={setTab} />
        <div className={x.body}>
          {tab === 'resumo' && (
            <>
              <div className={`${s.section} ${x.wide}`}>
                <Flags items={[['DEMONSTRATIVO · NÃO CALIBRADO'], ...(!r.run.valid ? [['RESULTADO NÃO VALIDADO', 'bad'] as [string, 'bad']] : []), ...(sc.status === 'desatualizado' ? [['DESATUALIZADO', 'muted'] as [string, 'muted']] : [])]}
                  help={<>Simulação hidráulica EPANET {r.run.epanetVersion} sobre rede hipotética: o modelo não foi calibrado com medições da rede real. Atendimento = volume entregue aos consumidores ÷ volume requerido, integrado a cada {num(r.run.reportStepMin)} min em {per} (não é média de percentuais horários); perdas reais à parte. {r.indicators?.mass ? `Verificação de massa do período: ${num(r.indicators.mass.gapPct, 2)}% (limite 3%).` : ''}</>} />
                {!r.run.valid && <div className={`${ui.notice} ${ui.warn}`} style={{ fontSize: 12 }}>RESULTADO NÃO VALIDADO: {r.run.seriousWarnings.join('; ') || `continuidade ${num(r.run.continuityMaxLs, 3)} L/s`}</div>}
                <div className={x.verdict} data-tone={servedTone(served)}><div><strong>{h.title}</strong><span>{h.sub}</span></div></div>
                <div className={x.kpis}>
                  <Kpi label="Demanda atendida" value={F.pct(served)} unit="%" tone={servedTone(served)} sub={`em ${per}`} help={r.indicators?.definitions.servedVolPct ?? 'Volume entregue ÷ volume requerido no período.'} />
                  <Kpi label="Água captada" value={F.m3(captada)} unit="m³" tone="water" sub={tr?.lossPct ? `água bruta; ${F.m3(tr.lossM3)} m³ perdidos no tratamento` : 'retirada do manancial'}
                    help={tr?.lossPct ? `Água bruta retirada do açude = ${F.m3(tr.producedM3)} m³ que o EPANET leva à ETA ÷ (1 − ${num(tr.lossPct)}% de perda no tratamento, hipótese do cenário). A rede EPANET começa na produção.` : 'Volume que saiu das fontes de nível fixo do modelo (captação) no período.'} />
                  <Kpi label="Água entregue" value={F.m3(b?.deliveredM3)} unit="m³" tone="good" sub="aos consumidores" />
                  <Kpi label="Perdas físicas" value={F.m3(b?.leakM3)} unit="m³" tone="bad" sub={b && captada ? `${F.pct((100 * b.leakM3) / (tr ? tr.producedM3 : captada))}% da água ${tr ? 'produzida' : 'captada'}` : undefined} help="Vazamentos da rede (perdas reais), modelados como demanda dependente da pressão; não incluem perda no tratamento." />
                  <Kpi label="Matrículas em alerta" value={alerts == null ? F.m3(r.explanation.affectedSectors.reduce((a, x) => a + x.consumers, 0)) : F.m3(alerts)} tone={alerts ? (alerts / Math.max(totalConsumers, 1) > 0.1 ? 'bad' : 'warn') : 'good'}
                    sub={`de ${F.m3(totalConsumers)}`} help="Matrículas cujo nó hidráulico associado teve pressão abaixo de 10 mca ou entrega menor que a demanda (atenção, crítica ou possível interrupção). Condição estimada, não medida no imóvel." />
                  <Kpi label="Manancial no fim" value={st ? F.hm3(st.finalHm3) : '—'} unit={st ? 'hm³' : undefined} tone={st ? 'water' : undefined} sub={st ? `${F.pct(st.finalPct)}% da capacidade` : 'sem balanço do manancial neste estudo'} />
                </div>
              </div>
              <div className={s.section}>
                <h3 className={x.subTitle}>Caminho da água</h3>
                <Pipeline h={r} />
                {sev && <><h3 className={x.subTitle}>Matrículas pela condição do nó</h3><StackBar parts={sev} /></>}
              </div>
              <div className={s.section}>
                <h3 className={x.subTitle}>Demanda requerida × atendida</h3>
                <DemandChart r={r} />
              </div>
              {ref?.totals && ref.id !== sc.id && (
                <div className={s.section}>
                  <h3 className={x.subTitle}>Comparado com “{ref.name}”</h3>
                  <div className={x.kpis}>
                    <CmpCard label="Atendimento" a={ref.totals.servedPct} b={t.servedPct} unit="%" d={1} better="up" main="b" />
                    {ref.totals.minPressure != null && <CmpCard label="Pressão mínima" a={ref.totals.minPressure} b={t.minPressure} unit="mca" d={1} better="up" main="b" />}
                  </div>
                  <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} style={{ alignSelf: 'flex-start' }} onClick={() => compareScenarios(ref.id, sc.id)}>Comparar no mapa</button>
                </div>
              )}
            </>
          )}
          {tab === 'ambiental' && (
            <>
              {(flowR || flowN) && (
                <div className={`${s.section} ${x.wide}`}>
                  <h3 className={x.subTitle}>Caminho da água no período <Help title="Diagrama">Largura proporcional ao volume (escala própria em cada etapa). Manancial → captação → tratamento → distribuição → consumidores. Resíduos e componentes não modelados aparecem escritos abaixo de cada etapa, nunca como fluxo inventado.</Help></h3>
                  <Pipeline h={r} />
                  <div className={x.pair}>{flowR && <FlowNode f={flowR} caption="Etapa 1 — açude." />}{flowN && <FlowNode f={flowN} caption="Etapa 2 — captação, tratamento e distribuição." />}</div>
                </div>
              )}
              <HydIndicators r={r} part="ambiental" />
              {r.explanation.environmental.length > 0 && (
                <div className={s.section}>
                  <h3 className={x.subTitle}>Recursos hídricos</h3>
                  {r.explanation.environmental.map((e) => <div key={e} className={w.small}>{e}</div>)}
                </div>
              )}
            </>
          )}
          {tab === 'hidraulica' && (
            <>
              <div className={s.section}>
                <div className={x.kpis}>
                  <Kpi label="Pressão mínima" value={t.minPressure != null && t.minPressure < 0 ? 'sem água' : F.p(t.minPressure)} unit={t.minPressure != null && t.minPressure < 0 ? undefined : 'mca'} tone={t.minPressure != null && t.minPressure < 10 ? 'bad' : 'good'}
                    sub={t.minPressure != null && t.minPressure < 0 ? `valor calculado ${F.p(t.minPressure)} mca` : 'mínimo exigido 10 mca'}
                    help={r.indicators?.physical ? `${r.indicators.physical.note}. Neste cenário: ${num(r.indicators.physical.negativePressureNodeH)} nó·h com pressão negativa; água entregue nesses instantes: ${F.m3(r.indicators.physical.deliveredAtNegativePressureM3)} m³.` : 'Pressão negativa calculada = rede esvaziada (sem água); não é um valor físico de pressão.'} />
                  <Kpi label="Nós abaixo de 10 mca" value={num(t.lowPressureNodes)} tone={t.lowPressureNodes ? 'warn' : 'good'} sub={`de ${num(r.model.junctions)} nós`} />
                  <Kpi label="Perdas reais" value={F.ls(t.leakLs)} unit="L/s" tone="bad" sub="média no período" />
                </div>
                <h3 className={x.subTitle}>Série no período</h3>
                <PeriodChart r={r} />
              </div>
              <HydIndicators r={r} part="hidraulica" />
              <div className={s.section}>
                <h3 className={x.subTitle}>Fontes, bombas e reservatórios</h3>
                <table className={`${ui.table} ${x.tableTight}`}>
                  <thead><tr><th>Ativo</th><th>Média (L/s)</th><th>Limite</th><th>{periodLabel(r.hours[hour], r.run.durationH > 24)}</th></tr></thead>
                  <tbody>{assets.filter((a) => a.kind !== 'setor').map((a) => {
                    const el = a.elements?.find((e) => r.links[e] && /^(FCV|PB)-/.test(e)) ?? a.elements?.find((e) => r.links[e]);
                    return (
                      <tr key={a.id} title={a.alerts.map((z) => z.label).join('\n')}><td>{a.name.replace(/ \(demonstrativ[oa]\)/, '')}{!a.on ? ' (desligado)' : ''}</td><td>{num(a.usedLs, 0)}</td>
                        <td>{a.availableLs != null ? num(a.availableLs, 0) : '—'}</td><td>{el ? num(Math.abs(r.links[el].q[hour]), 0) : '—'}</td></tr>
                    );
                  })}</tbody>
                </table>
                {Object.keys(r.tanks).length > 0 && (
                  <>
                    <div className={ui.segmented} role="group" aria-label="Reservatório">{Object.keys(r.tanks).map((k) => <button key={k} aria-pressed={chart === k} onClick={() => setChart(k)}>{k}</button>)}</div>
                    {chart && <SeriesChart kind="line" unit="m" color={COL.storage} label={`Nível ${chart}`} points={r.hours.map((hh, k) => [periodLabel(hh, r.run.durationH > 24), r.tanks[chart].level[k]] as [string, number])}
                      refLine={{ value: r.tanks[chart].minLevel, label: 'nível mínimo operacional' }} />}
                    {chart && <span className={x.note}>Nível de {chart}: {num(r.tanks[chart].level[0], 2)} → {num(r.tanks[chart].level.at(-1), 2)} m (máx. {num(r.tanks[chart].maxLevel, 1)} m) · volume agora {F.m3(r.tanks[chart].volume[hour])} m³</span>}
                  </>
                )}
                <table className={`${ui.table} ${x.tableTight}`}>
                  <thead><tr><th>Bomba</th><th>Vazão</th><th>Altura</th><th>Estado</th></tr></thead>
                  <tbody>{Object.entries(r.pumps).map(([id, p]) => (
                    <tr key={id}><td>{id}</td><td>{num(p.q[hour], 0)} L/s</td><td>{num(p.head[hour], 1)} m</td><td>{p.s[hour] ? 'ligada' : 'desligada'}</td></tr>
                  ))}</tbody>
                </table>
              </div>
              <div className={s.section}>
                <h3 className={x.subTitle}>Pressões por setor</h3>
                <table className={`${ui.table} ${x.tableTight}`}>
                  <thead><tr><th>Setor</th><th>P. mín. (mca)</th><th>Nós &lt; 10</th><th>Horas insuf.</th></tr></thead>
                  <tbody>{sectors.map((a) => (
                    <tr key={a.id} title={a.alerts.map((z) => z.label).join('\n')}><td>{a.name}</td><td className={(a.minPressure ?? 99) < 10 ? x.bad : undefined}>{F.p(a.minPressure)}</td>
                      <td>{a.lowPressureNodes?.length ?? 0}/{a.nodes?.length ?? 0}</td><td>{num(a.insufficientHours, 1)}</td></tr>
                  ))}</tbody>
                </table>
              </div>
              <div className={s.section}>
                <h3 className={x.subTitle}>Adutoras e troncos ({periodLabel(r.hours[hour], r.run.durationH > 24)})</h3>
                <table className={`${ui.table} ${x.tableTight}`}>
                  <thead><tr><th>Trecho</th><th>L/s</th><th>m/s</th><th>m/km</th></tr></thead>
                  <tbody>{main.map(([id, l]) => (
                    <tr key={id}><td><button className={s.linkish} onClick={() => useWater.setState({ selection: { kind: 'hyd', id, etype: 'Pipe', model: r.model.id } })}>{id}</button>{l.s[hour] === 0 ? ' (fechada)' : ''}</td>
                      <td>{num(Math.abs(l.q[hour]), 0)}</td><td>{num(Math.abs(l.v[hour]), 2)}</td><td>{num(Math.abs(l.hl?.[hour] ?? 0), 2)}</td></tr>
                  ))}</tbody>
                </table>
              </div>
              <Legend />
              <div className={s.section}>
                <details>
                  <summary className={x.subTitle} style={{ cursor: 'pointer' }}>Modelo e execução</summary>
                  <div className={s.kv}><span>Rede</span><span>{r.model.name} · {r.model.junctions} nós · {r.model.pipes} tubulações · {r.model.pumps} bombas · {r.model.tanks} tanques</span></div>
                  <div className={s.kv}><span>Motor</span><span>EPANET {r.run.epanetVersion} via WNTR {r.run.wntrVersion} · {num(r.run.elapsedS, 2)} s</span></div>
                  <div className={s.kv}><span>Demanda</span><span>{r.run.demandModel} · {num(r.run.minimumPressure, 0)}–{num(r.run.requiredPressure, 0)} mca · expoente {r.run.pressureExponent}</span></div>
                  <div className={s.kv}><span>Continuidade</span><span>máx. {num(r.run.continuityMaxLs, 4)} L/s por instante {r.run.valid ? '(válida)' : '(NÃO VÁLIDA)'}</span></div>
                  {r.indicators?.mass && <div className={s.kv}><span>Massa do período</span><span>{num(r.indicators.mass.gapPct, 2)}% (limite 3%)</span></div>}
                  <div className={s.kv}><span>Mudanças</span><span>{r.changes.length ? r.changes.join(' ') : 'nenhuma (operação de referência)'}</span></div>
                  {r.run.warnings.length > 0 && r.run.warnings.map((z) => <div key={z.text} className={w.small}>{z.text} — {z.count}×{/FCV .* cannot deliver/i.test(z.text) ? ' (outro elemento limita a vazão nesse instante; não é erro de convergência)' : ''}</div>)}
                </details>
              </div>
            </>
          )}
          {tab === 'abastecimento' && <HydIndicators r={r} part="abastecimento" />}
          {footer && <div className={`${s.section} ${x.wide}`}>{footer}</div>}
        </div>
      </div>
    </>
  );
}

// ---------------------------------------------------------------- element card

/** Card of one EPANET element: model parameters, YbyGIS association and, with a hydraulic scenario shown, its results. */
export function HydElementCard({ id, model }: { id: string; model: string }) {
  const m = useModel(model);
  const { activeId, visible, list } = useScenarios();
  const hour = useHyd((x) => x.hour);
  const sc = list.find((x) => x.id === activeId && visible[x.id] && isHyd(x.result));
  const r = sc && isHyd(sc.result) && sc.result.model.id === model ? sc.result : null;
  if (!m?.elements) return <Panel title={id}><div className={s.section}><LoaderCircle size={15} className="spin" /></div></Panel>;
  const e = m.elements.nodes[id] ?? m.elements.links[id];
  if (!e) return <Panel title={id}><div className={s.section}>Elemento não encontrado no modelo.</div></Panel>;
  const assoc = m.map?.[id] ?? {};
  const i = r ? Math.min(hour, r.hours.length - 1) : 0;
  const rows: [string, string][] = [];
  const P = e as Record<string, unknown>;
  const num = (k: string, unit: string, d = 1) => (P[k] != null ? rows.push([k, `${n(P[k] as number, d)} ${unit}`]) : null);
  if (e.type === 'Pipe') {
    rows.push(['De → para', `${P.from} → ${P.to}`]);
    num('lengthM', 'm', 0); num('diameterMm', 'mm', 0);
    rows.push(['Rugosidade', `C = ${n(P.roughness as number, 0)} (${P.roughnessModel})`], ['Estado inicial', String(P.initialStatus).toLowerCase().includes('closed') ? 'fechada' : 'aberta']);
  } else if (e.type === 'Pump') {
    rows.push(['De → para', `${P.from} → ${P.to}`], ['Curva (L/s : m)', ((P.curve as number[][] | null) ?? []).map(([q, h]) => `${n(q, 0)}:${n(h, 0)}`).join(' · ')], ['Rotação', n(P.speed as number, 2)]);
  } else if (e.type === 'Valve') {
    rows.push(['Tipo', String(P.valveType)], ['Ajuste', `${n(P.setting as number, 1)} ${P.settingUnit}`], ['De → para', `${P.from} → ${P.to}`]);
  } else if (e.type === 'Junction') {
    num('elevation', 'm'); num('baseDemandLs', 'L/s', 3);
    rows.push(['Padrão', String(P.pattern ?? '—')], ['Perdas reais (demanda contínua)', P.realLossLs ? `${n(P.realLossLs as number, 3)} L/s` : '—'], ...(P.emitterCoef ? [['Emissor', `C = ${n((P.emitterCoef as number) * 1000, 3)} L/s/√mca`] as [string, string]] : []), ['Pressão mín. / requerida (PDD)', `${n(P.minimumPressure as number, 0)} / ${n(P.requiredPressure as number, 0)} mca`]);
  } else if (e.type === 'Tank') {
    num('elevation', 'm (fundo)'); num('volumeM3', 'm³ úteis', 0);
    rows.push(['Níveis', `inicial ${n(P.initLevel as number, 2)} · mín. ${n(P.minLevel as number, 2)} · máx. ${n(P.maxLevel as number, 2)} m`], ['Diâmetro', `${n(P.diameterM as number, 1)} m`]);
  } else rows.push(['Carga fixa', `${n(P.head as number, 1)} m`]);
  const LABEL: Record<string, string> = { lengthM: 'Comprimento', diameterMm: 'Diâmetro', elevation: 'Cota', baseDemandLs: 'Demanda base', volumeM3: 'Volume' };
  const node = r?.nodes[id];
  const link = r?.links[id];
  const tank = r?.tanks[id];
  return (
    <Panel title={id} subtitle={<>{ETYPE[e.type] ?? e.type} · modelo EPANET{m.synthetic ? ' · DEMONSTRATIVO' : ''}</>}>
      <div className={s.section}>
        {m.synthetic && <div className={`${ui.notice} ${ui.warn}`} style={{ fontSize: 12 }}>Elemento da rede DEMONSTRATIVA <Help title="Rede demonstrativa" kind="sim">Posição, cota e dimensões hipotéticas, não levantamento.</Help></div>}
        {rows.map(([k, v]) => <div key={k} className={s.kv}><span>{LABEL[k] ?? k}</span><span>{v}</span></div>)}
        <div className={s.kv}><span>Vínculo no YbyGIS</span><span>{assoc.asset ? assetName(assoc.asset) : assoc.sector ? `nó do ${assetName(assoc.sector)}` : 'sem vínculo (elemento só do modelo)'}{assoc.link ? ` · conexão ${assoc.link}` : ''}</span></div>
        {(assoc.asset || assoc.sector) && (
          <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => {
            const f = useStudy.getState().data?.assets.features.find((x) => x.properties?.id === (assoc.asset ?? assoc.sector));
            if (f) useWater.setState({ selection: { kind: 'asset', props: { ...f.properties, layer: 'w-study-point' } } });
          }}>Abrir a ficha do ativo</button>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Resultado {r ? `— ${sc!.name}, ${hourLabel(r.hours[i])}` : ''}</h3>
        {!r && <span className={ui.faint}>Mostre um cenário hidráulico calculado (Camadas › Cenários) para ver vazões e pressões deste elemento.</span>}
        {node?.p && (
          <>
            <div className={s.kv}><span>Pressão</span><span>{n(node.p[i])} mca (carga {n(node.h[i])} m)</span></div>
            <div className={s.kv}><span>Demanda requerida / atendida</span><span>{n(node.req?.[i], 2)} / {n(node.dem?.[i], 2)} L/s</span></div>
            <div className={s.kv}><span>Déficit</span><span>{n(Math.max((node.req?.[i] ?? 0) - (node.dem?.[i] ?? 0), 0), 2)} L/s · perdas reais {n(node.leak?.[i], 2)} L/s</span></div>
            <SeriesChart kind="line" unit="mca" color="#16a34a" points={series(r!.hours, node.p)} />
          </>
        )}
        {tank && (
          <>
            <div className={s.kv}><span>Nível</span><span>{n(tank.level[i], 2)} m · {n(tank.volume[i], 0)} m³</span></div>
            <SeriesChart kind="line" unit="m" color="#0891b2" points={series(r!.hours, tank.level)} />
          </>
        )}
        {node?.q && <div className={s.kv}><span>Vazão fornecida</span><span>{n(node.q[i], 1)} L/s</span></div>}
        {link && (
          <>
            <div className={s.kv}><span>Vazão</span><span>{n(link.q[i], 1)} L/s{link.q[i] < 0 ? ' (sentido inverso ao do traçado)' : ''}</span></div>
            {e.type === 'Pipe' && <div className={s.kv}><span>Velocidade · perda de carga</span><span>{n(Math.abs(link.v[i]), 2)} m/s · {n(Math.abs(link.hl?.[i] ?? 0), 2)} m/km ({n(Math.abs(link.hl?.[i] ?? 0) * (P.lengthM as number) / 1000, 2)} m no trecho)</span></div>}
            {link.head && <div className={s.kv}><span>Altura manométrica</span><span>{n(link.head[i], 1)} m</span></div>}
            <div className={s.kv}><span>Estado</span><span>{link.s[i] === 0 ? 'fechado / desligado' : 'aberto / em operação'}</span></div>
            <SeriesChart kind="line" unit="L/s" color="#2563eb" points={series(r!.hours, link.q)} />
          </>
        )}
      </div>
    </Panel>
  );
}

/** For the AssetCard: EPANET elements that represent this asset, with a shortcut to their card. */
export function AssetHydElements({ assetId }: { assetId: string }) {
  const m = useModel(DEMO_MODEL);
  if (!m?.map) return null;
  const els = Object.entries(m.map).filter(([, v]) => v.asset === assetId || v.sector === assetId).map(([k]) => k);
  if (!els.length) return null;
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Modelo hidráulico (EPANET) <Help title="Vínculo estável">O vínculo é pelo identificador do elemento EPANET, não pelo nome. Ajuste em Dados › Modelos hidráulicos.</Help></h3>
      <div className={ui.row} style={{ gap: 4, flexWrap: 'wrap' }}>
        {els.slice(0, 24).map((e) => <button key={e} className={`${ui.btn} ${ui.sm}`} onClick={() => useWater.setState({ selection: { kind: 'hyd', id: e, etype: '', model: DEMO_MODEL } })}>{e}</button>)}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- consumer (PropertyCard)

interface ConsumerCondition {
  scenario: string; method?: string; note?: string; sector: { id: string; name: string; state: string; servedPct: number } | null;
  node?: { id: string; state: string; pressure: number[]; required: number[]; delivered: number[]; hours: number[]; minPressure: number; association?: string; assignedDemandLs?: number | null }
    & Partial<{ insufficientH: number; longestInsufficientH: number; interruptionH: number; minPressureH: number; unmetM3: number; requiredM3: number }>;
}
const STATE: Record<string, string> = { atendido: 'atendimento suficiente', atencao: 'atenção — pressão baixa ou falha curta', deficit: 'crítica — potencialmente afetada', sem_oferta: 'possível interrupção' };

export function ConsumerCondition({ lon, lat }: { lon: number; lat: number }) {
  const { activeId, visible, list } = useScenarios();
  const sc = list.find((x) => x.id === activeId && visible[x.id] && x.result);
  const [c, setC] = useState<ConsumerCondition | null>(null);
  const hour = useHyd((x) => x.hour);
  useEffect(() => {
    setC(null);
    if (sc) api<ConsumerCondition>(`/scenarios/${sc.id}/consumer?lon=${lon}&lat=${lat}`).then(setC, () => null);
  }, [sc?.id, sc?.runAt, lon, lat]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!sc || !c) return null;
  const i = c.node ? Math.min(hour, c.node.hours.length - 1) : 0;
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Cenário “{c.scenario}” <Help title="Condição estimada">{c.note}</Help></h3>
      {!c.sector && <span className={ui.faint}>{c.note}</span>}
      {c.sector && <div className={s.kv}><span>Setor</span><span>{c.sector.name} · {n(c.sector.servedPct)}% atendido</span></div>}
      {c.node ? (
        <>
          <div className={s.kv}><span>Ponto hidráulico associado</span><span>{c.node.id} · {STATE[c.node.state] ?? c.node.state}</span></div>
          <div className={s.kv}><span>Associação</span><span>{c.node.association ?? '—'}{c.node.assignedDemandLs != null ? ` · demanda atribuída ${n(c.node.assignedDemandLs, 3)} L/s` : ''}</span></div>
          <div className={s.kv}><span>Pressão estimada ({periodLabel(c.node.hours[i], c.node.hours.length > 25)})</span><span>{c.node.pressure[i] < 0 ? '< 0 (sem água)' : `${n(c.node.pressure[i])} mca`} · mínima {c.node.minPressure < 0 ? '< 0' : n(c.node.minPressure)} mca</span></div>
          {c.node.insufficientH != null && (
            <>
              <div className={s.kv}><span>Tempo com pressão ou entrega insuficiente</span><span>{n(c.node.insufficientH, 2)} h (maior contínuo {n(c.node.longestInsufficientH, 2)} h; interrupção {n(c.node.interruptionH, 2)} h)</span></div>
              <div className={s.kv}><span>Horário crítico · demanda não atendida</span><span>{periodLabel(c.node.minPressureH, c.node.hours.length > 25)} · {n(c.node.unmetM3, 0)} m³ de {n(c.node.requiredM3, 0)} m³ no nó</span></div>
            </>
          )}
          <SeriesChart kind="line" unit="mca" color="#16a34a" points={series(c.node.hours, c.node.pressure)} />
          <span className={ui.faint} style={{ fontSize: 12 }}>Condição estimada para o ponto da rede demonstrativa: não afirma que o imóvel está sem água.</span>
        </>
      ) : c.sector && <span className={ui.faint}>{STATE[c.sector.state] ?? c.sector.state} — condição estimada para o setor.</span>}
    </div>
  );
}

// ---------------------------------------------------------------- Dados › Modelos hidráulicos

const TEMPLATES: [string, string][] = [['nos', 'Nós'], ['tubulacoes', 'Tubulações'], ['bombas', 'Bombas'], ['reservatorios', 'Reservatórios'], ['padroes', 'Padrões de demanda'], ['vinculos', 'Vínculos (elemento ↔ ativo/setor)']];

export function HydModelsPanel() {
  const [models, setModels] = useState<HydModel[] | null>(null);
  const [open, setOpen] = useState<string | null>(DEMO_MODEL);
  const [busy, setBusy] = useState(false);
  const reload = () => api<{ models: HydModel[] }>(`/hydraulic/models?system=${DEMO_MODEL.replace('-demo', '')}`).then((r) => setModels(r.models), (e) => toast((e as Error).message, 'erro'));
  useEffect(() => void reload(), []);
  const m = useModel(open);
  async function importInp(form: HTMLFormElement) {
    const fd = new FormData(form);
    if (!(fd.get('file') as File)?.size) return toast('Escolha um arquivo .inp.', 'erro');
    setBusy(true);
    try {
      const out = await api<HydModel>('/hydraulic/models', { method: 'POST', body: fd, timeout: 60000 });
      toast(out.validation.ok ? 'Modelo importado e validado.' : 'Modelo importado com inconsistências: veja a validação.', out.validation.ok ? undefined : 'erro');
      form.reset();
      await reload();
      setOpen(out.id);
    } catch (e) {
      toast(e instanceof ApiError ? JSON.stringify(e.detail ?? e.message).slice(0, 300) : (e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  }
  async function importCsv(kind: string, file: File) {
    if (!m) return;
    const fd = new FormData();
    fd.append('file', file);
    fd.append('base_rev', String(m.rev));
    try {
      await api(`/hydraulic/models/${m.id}/csv/${kind}`, { method: 'POST', body: fd, timeout: 60000 });
      await loadModel(m.id, true);
      await reload();
      if (m.id === DEMO_MODEL) drawNetwork(mapRef.map);
      toast('Planilha aplicada ao modelo (validado antes de salvar). Cenários deste modelo ficam desatualizados.');
    } catch (e) {
      const d = e instanceof ApiError ? (e.detail as { errors?: string[]; message?: string } | string) : null;
      toast(typeof d === 'object' && d ? `${d.message ?? ''} ${(d.errors ?? []).slice(0, 4).join(' ')}` : (e as Error).message, 'erro');
    }
  }
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Modelos hidráulicos (EPANET) <Help title="Modelos hidráulicos">Um modelo EPANET 2.2 (.inp) por rede, guardado uma única vez no banco. Cada elemento pode ser vinculado a um ativo, conexão ou setor do YbyGIS pelo identificador. Cenários hidráulicos usam uma cópia em memória: o modelo e o cadastro não mudam ao simular.</Help></h3>
      {!models && <LoaderCircle size={14} className="spin" />}
      <div className={w.rows}>
        {models?.map((x) => (
          <button key={x.id} onClick={() => setOpen(x.id)} aria-pressed={open === x.id} style={open === x.id ? { borderColor: 'var(--accent)' } : undefined}>
            <span><strong>{x.name}</strong><br /><span className={ui.faint}>{x.summary.nodes} nós · {x.summary.links} trechos · {x.validation.ok ? 'válido' : `${x.validation.errors.length} erro(s)`}{x.synthetic ? ' · DEMONSTRATIVO' : ''} · {(x.inpBytes / 1024).toFixed(0)} KB</span></span>
          </button>
        ))}
      </div>
      {m && (
        <>
          <div className={s.kv}><span>Elementos</span><span>{m.summary.junctions} nós, {m.summary.reservoirs} níveis fixos, {m.summary.tanks} tanques, {m.summary.pipes} tubulações, {m.summary.pumps} bombas, {m.summary.valves} válvulas, {m.summary.patterns} padrões, {m.summary.controls} controles</span></div>
          <div className={s.kv}><span>Unidades e método</span><span>{m.summary.inpUnits} · {m.summary.headloss} · {m.summary.demandModel} {m.summary.minimumPressure}–{m.summary.requiredPressure} mca · {m.summary.durationH} h</span></div>
          <div className={s.kv}><span>Georreferência</span><span>{m.geographic ? 'coordenadas em graus (EPSG:4326)' : 'sem coordenadas geográficas: não aparece no mapa'}</span></div>
          <div className={s.kv}><span>Vínculos</span><span>{Object.keys(m.map ?? {}).length} elementos vinculados a ativos, conexões ou setores</span></div>
          <div className={`${ui.notice} ${m.validation.ok ? '' : ui.warn}`} style={{ fontSize: 12 }}>
            {m.validation.ok ? 'Validação: sem inconsistências impeditivas.' : `Validação: ${m.validation.errors.join(' ')}`}
            {m.validation.warnings.length > 0 && <><br />Avisos: {m.validation.warnings.slice(0, 5).join(' ')}</>}
          </div>
          <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
            <a className={`${ui.btn} ${ui.sm}`} href={`${API_URL}/hydraulic/models/${m.id}/inp`} download><Download size={14} /> Exportar .inp</a>
            {m.id !== DEMO_MODEL && (
              <button className={`${ui.btn} ${ui.sm}`} onClick={() => confirmAction('Excluir modelo hidráulico', `“${m.name}” será excluído. Cenários que o usam deixarão de poder ser reexecutados.`, 'Excluir', async () => {
                await api(`/hydraulic/models/${m.id}`, { method: 'DELETE' });
                setOpen(DEMO_MODEL);
                reload();
              })}><Trash2 size={14} /> Excluir</button>
            )}
          </div>
          <details>
            <summary style={{ fontSize: 13, cursor: 'pointer' }}>Planilhas (CSV) — modelos e importação</summary>
            <table className={ui.table} style={{ fontSize: 12 }}>
              <tbody>{TEMPLATES.map(([k, l]) => (
                <tr key={k}><td>{l}</td>
                  <td><a href={`${API_URL}/hydraulic/templates/${k}.csv`} download>modelo vazio</a> · <a href={`${API_URL}/hydraulic/templates/${k}.csv?mid=${m.id}`} download>valores atuais</a></td>
                  <td>{['nos', 'tubulacoes', 'padroes', 'vinculos'].includes(k) ? (
                    <label style={{ cursor: 'pointer', textDecoration: 'underline' }}>importar<input type="file" accept=".csv,text/csv" hidden onChange={(e) => e.target.files?.[0] && importCsv(k, e.target.files[0])} /></label>
                  ) : <span className={ui.faint}>pelo .inp</span>}</td></tr>
              ))}</tbody>
            </table>
            <span className={ui.faint} style={{ fontSize: 12 }}>Separador “;”. Pressões em mca (1 bar ≈ 10,2 mca), diâmetros em mm, comprimentos e cotas em m, vazões em L/s. Linhas são validadas antes de qualquer gravação.</span>
          </details>
          {m.map && (
            <details>
              <summary style={{ fontSize: 13, cursor: 'pointer' }}>Vínculos elemento ↔ YbyGIS</summary>
              <table className={ui.table} style={{ fontSize: 12 }}>
                <thead><tr><th>Elemento</th><th>Ativo / setor</th><th>Conexão</th></tr></thead>
                <tbody>{Object.entries(m.map).map(([el, v]) => <tr key={el}><td>{el}</td><td>{assetName(v.asset ?? v.sector) ?? '—'}{v.sector ? ' (setor)' : ''}</td><td>{v.link ?? '—'}</td></tr>)}</tbody>
              </table>
            </details>
          )}
        </>
      )}
      <form className={w.form} onSubmit={(e) => (e.preventDefault(), importInp(e.currentTarget))}>
        <strong className={w.full} style={{ fontSize: 13 }}>Importar arquivo EPANET (.inp)</strong>
        <label className={ui.field}><span>Nome</span><input className={ui.input} name="name" required placeholder="ex.: Rede setor Cohama" /></label>
        <label className={ui.field}><span>Coordenadas do arquivo</span>
          <select className={ui.select} name="crs" defaultValue="4326">
            <option value="4326">Graus (EPSG:4326)</option><option value="31983">UTM 23S SIRGAS 2000 (EPSG:31983)</option><option value="31984">UTM 24S SIRGAS 2000 (EPSG:31984)</option><option value="">Sem georreferência</option>
          </select>
        </label>
        <input type="hidden" name="system" value={DEMO_MODEL.replace('-demo', '')} />
        <label className={`${ui.field} ${w.full}`}><span>Arquivo .inp (até 2 MB)</span><input className={ui.input} type="file" name="file" accept=".inp" /></label>
        <button className={`${ui.btn} ${ui.sm}`} disabled={busy}>{busy ? <LoaderCircle size={14} className="spin" /> : <Upload size={14} />} Importar e validar</button>
      </form>
    </div>
  );
}
