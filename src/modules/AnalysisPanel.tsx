import { useEffect, useState } from 'react';
import { ChartNoAxesCombined, FileDown, LoaderCircle, Printer, X } from 'lucide-react';
import type { FeatureCollection } from 'geojson';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api } from '../lib/api';
import { download } from '../components/DataPage';
import { fitGeometry, mapRef } from '../map/controller';
import { toast, useUI } from '../store';
import { showResult } from '../water/layers';
import { useWater } from '../water/store';
import { ZonePicker } from './OpsPanel';
import { buildReport } from './report';
import { lastScenarios } from './Assistant';
import { SystemSim } from './SystemSim';
import { ForecastView } from './ForecastView';
import { AguasBody } from '../water/AguasPanel';
import { useDraggable } from '../lib/useDraggable';
import { Projections } from './Projections';

type Tab = 'monitoramento' | 'previsao' | 'simulacao' | 'projecoes' | 'abastecimento' | 'prioridades';
/** Small values (< 10) keep one decimal so 1,7 L/s does not show as 2; `|| 0` turns -0 into 0. */
const fmt = (v: number | null | undefined, d?: number) => {
  if (v == null || !Number.isFinite(v)) return '—';
  const k = d ?? (Math.abs(v) < 10 ? 1 : 0);
  return (Number(v.toFixed(k)) || 0).toLocaleString('pt-BR', { maximumFractionDigits: k });
};

export interface Supply {
  intake?: { name: string; synthetic: boolean; lon: number; lat: number };
  water?: { basins: { code: string; name: string; level: number }[]; stations: { code: number; name: string; relation: { kind: string; validated?: boolean; validation?: string }; series: Record<string, { last: string; lastValue: number; staleness: { state: string; days: number } }> }[];
    drought: { atIntake: { year: number; month: number; category: string | null; label: string | null }[] }; diagnosis: { summary: string[]; alerts: { text: string }[]; gaps: string[]; disclaimer: string };
    upstream: { segmentAreaKm2?: number; validation?: { validated: boolean; label: string } };
    availability?: { available: boolean; note?: string; q95M3s?: number; demandAccM3s?: number; balancePct?: number; classe?: string; river?: string | null; matched?: boolean; validation?: string } };
  sector?: { name: string; synthetic: boolean; attrs: Record<string, unknown> };
  demand?: { properties: number; consumptionLs: number | null; consumptionM3Month: number | null; competencia: string | null; note: string; synthetic?: boolean; scope?: string };
  groundwater?: { count: number; monitored: number; medianDepthM: number | null; units: { name: string; domain: string }[] };
  officialLayers?: Record<string, { available: boolean; features?: Record<string, unknown>[]; label?: string }>;
  losses: { leakEvents: number; leakEventsLastYear: number; synthetic: boolean; lossIndexPct: number | null };
  suggested: { demandLs: number | null; lossIndexPct: number | null; realLossFraction: number | null; capturedLs: number | null; referenceLs?: number | null; referenceBasis?: string | null; origin: string };
  gaps: string[];
}
export interface ScenarioResult {
  params: Record<string, unknown>; label: string; conclusions: string[]; hypotheses: string[];
  current: Record<string, number>; scenario: Record<string, number>; effects: { waterSavedLs: number; billedGainLs: number; note: string };
}

const TABS: [Tab, string][] = [['simulacao', 'Cenários'], ['projecoes', 'Projeções'], ['previsao', 'Previsibilidade'], ['monitoramento', 'Monitoramento'], ['abastecimento', 'Abastecimento'], ['prioridades', 'Prioridades']];

export function AnalysisPanel() {
  const tab = useUI((u) => u.analysisTab);
  const setTab = (t: Tab) => useUI.setState({ analysisTab: t });
  const drag = useDraggable<HTMLElement>('painel-simulacoes');
  return (
    <section ref={drag.ref} className={`${ui.panel} ${s.leftPanel}`} aria-label="Simulações" style={{ width: 420, ...drag.style }}>
      <header className={ui.panelHeader} {...drag.handle}>
        <ChartNoAxesCombined size={18} color="var(--accent)" />
        <h2 className={ui.panelTitle}>Simulações</h2>
        <button className={ui.iconBtn} onClick={() => useUI.setState({ panel: null })} aria-label="Fechar"><X size={18} /></button>
      </header>
      <div style={{ padding: '10px 12px 0' }}>
        <div className={ui.segmented} role="tablist" style={{ width: '100%', flexWrap: 'wrap' }}>
          {TABS.map(([k, l]) => <button key={k} role="tab" aria-pressed={tab === k} onClick={() => setTab(k)} style={{ flex: '1 0 18%', justifyContent: 'center', padding: '0 4px', fontSize: 13 }}>{l}</button>)}
        </div>
      </div>
      <div className={ui.panelBody}>
        {tab === 'simulacao' ? <SystemSim /> : tab === 'projecoes' ? <Projections /> : tab === 'previsao' ? <ForecastView /> : tab === 'monitoramento' ? <AguasBody /> : tab === 'abastecimento' ? <SupplyView /> : <Priorities />}
      </div>
    </section>
  );
}

const PARAMS: [string, string][] = [
  ['demandLs', 'Demanda atual — consumo autorizado (L/s)'], ['growthPct', 'Crescimento da demanda (%)'], ['lossIndexPct', 'Índice de perdas (% do produzido)'],
  ['realLossFraction', 'Parcela física das perdas (0-1)'], ['lossReductionPct', 'Redução hipotética de perdas (%)'], ['capacityLs', 'Capacidade de produção (L/s)'],
  ['capturedLs', 'Vazão captada (L/s)'], ['referenceLs', 'Disponibilidade de referência (L/s)'], ['tariffM3', 'Tarifa média (R$/m³)'],
];

function SupplyView() {
  const [intakes, setIntakes] = useState<{ id: string; name: string; synthetic: boolean }[]>([]);
  const [sectors, setSectors] = useState<{ id: string; name: string }[]>([]);
  const [sel, setSel] = useState({ intake: '', zone: '', sector: '' });
  const [sup, setSup] = useState<Supply | null>(null);
  const [busy, setBusy] = useState(false);
  const [params, setParams] = useState<Record<string, string>>({ growthPct: '20', lossIndexPct: '40', realLossFraction: '0.6', lossReductionPct: '0', reduce: 'ambas', referenceBasis: '' });
  const [a, setA] = useState<ScenarioResult | null>(null);
  const [b, setB] = useState<ScenarioResult | null>(null);
  const rev = useWater((x) => x.opsRev + x.intakesRev);
  useEffect(() => {
    api<typeof intakes>('/water/intakes').then(setIntakes, () => {});
    api<FeatureCollection>('/ops/assets?kind=setor').then((fc) => setSectors(fc.features.map((f) => ({ id: String(f.properties?.id), name: String(f.properties?.name) }))), () => {});
  }, [rev]);
  async function load(chosen = sel): Promise<Record<string, string> | null> {
    if (!chosen.intake && !chosen.zone && !chosen.sector) return (toast('Escolha uma captação, uma zona ou um setor.', 'erro'), null);
    setBusy(true);
    try {
      const q = new URLSearchParams(Object.entries(chosen).filter(([, v]) => v));
      const r = await api<Supply>(`/analysis/supply?${q}`, { timeout: 180000 });
      setSup(r);
      const g = r.suggested;
      const next = { ...params, ...(g.demandLs != null ? { demandLs: String(g.demandLs) } : {}), ...(g.lossIndexPct != null ? { lossIndexPct: String(g.lossIndexPct) } : {}),
        ...(g.realLossFraction != null ? { realLossFraction: String(g.realLossFraction) } : {}), ...(g.capturedLs != null ? { capturedLs: String(g.capturedLs) } : {}),
        ...(g.referenceLs != null ? { referenceLs: String(Math.round(g.referenceLs)), referenceBasis: g.referenceBasis ?? '' } : {}) };
      setParams(next);
      return next;
    } catch (e) {
      toast((e as Error).message, 'erro');
      return null;
    } finally {
      setBusy(false);
    }
  }
  /** One click: synthetic operations scenario + official water data around it, every layer on, scenarios A and B. */
  async function demo() {
    setBusy(true);
    try {
      await api('/ops/demo', { method: 'POST' });
      const fc = await api<FeatureCollection>('/ops/assets?kind=setor');
      const sector = fc.features.find((f) => f.properties?.synthetic)?.properties?.id;
      const chosen = { intake: 'demo-captacao-itapecuru', sector: sector ? String(sector) : '', zone: '' };
      setSel(chosen);
      const t = useWater.getState().toggle;
      (['basins', 'rivers', 'stations', 'drought', 'intakes', 'wells', 'units', 'assets', 'events'] as const).forEach((l) => t(l, true));
      useWater.setState((x) => ({ opsRev: x.opsRev + 1, intakesRev: x.intakesRev + 1 }));
      const p = await load(chosen);
      if (!p) return;
      await run('A', { ...p, lossReductionPct: '0', reduce: 'ambas' });
      const pb = { ...p, lossReductionPct: '25', reduce: 'reais' };
      setParams(pb);
      await run('B', pb);
    } catch (e) {
      toast((e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  }
  async function run(slot: 'A' | 'B', p = params) {
    const json: Record<string, unknown> = { reduce: p.reduce, referenceBasis: p.referenceBasis || undefined };
    for (const [k] of PARAMS) if (p[k]?.trim()) json[k] = Number(p[k].replace(',', '.'));
    if (!json.demandLs) return toast('Informe a demanda atual.', 'erro');
    try {
      const r = await api<ScenarioResult>('/analysis/scenario', { method: 'POST', json });
      (slot === 'A' ? setA : setB)(r);
      lastScenarios[slot === 'A' ? 'a' : 'b'] = r as never;
    } catch (e) {
      toast((e as Error).message, 'erro');
    }
  }
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Análise Integrada de Abastecimento</h3>
        <label className={ui.field}><span>Captação</span>
          <select className={ui.select} value={sel.intake} onChange={(e) => setSel({ ...sel, intake: e.target.value })}>
            <option value="">—</option>
            {intakes.map((i) => <option key={i.id} value={i.id}>{i.name}{i.synthetic ? ' (demonstrativa)' : ''}</option>)}
          </select>
        </label>
        <label className={ui.field}><span>Setor de abastecimento</span>
          <select className={ui.select} value={sel.sector} onChange={(e) => setSel({ ...sel, sector: e.target.value })}>
            <option value="">—</option>
            {sectors.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        </label>
        <ZonePicker value={sel.zone} onChange={(zone) => setSel({ ...sel, zone })} label="Área atendida (zona)" />
        <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
          <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} onClick={() => load()} disabled={busy}>
            {busy ? <LoaderCircle size={15} className="spin" /> : null} Reunir informações
          </button>
          <button className={`${ui.btn} ${ui.sm}`} onClick={demo} disabled={busy} title="Cria (uma vez) o cenário operacional sintético e calcula os cenários A e B">
            Demonstração integrada
          </button>
        </div>
        <p className={w.small} style={{ margin: 0 }}>Na demonstração, captação, setor, rede, ocorrências, perdas e imóveis são SINTÉTICOS (rotulados); bacia, estações, séries, seca, balanço da ANA, aquíferos e poços são dados oficiais.</p>
        {!intakes.length && <p className={w.small}>Sem captações: cadastre uma em Águas › Captações ou crie o cenário demonstrativo em Operações.</p>}
      </div>
      {sup && <SupplySummary sup={sup} />}
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Cenários <span className={ui.faint}>parâmetros demonstrativos</span></h3>
        <div className={w.form}>
          {PARAMS.map(([k, label]) => (
            <label key={k} className={ui.field}><span>{label}</span><input className={ui.input} value={params[k] ?? ''} onChange={(e) => setParams({ ...params, [k]: e.target.value })} /></label>
          ))}
          <label className={ui.field}><span>Reduzir perdas</span>
            <select className={ui.select} value={params.reduce} onChange={(e) => setParams({ ...params, reduce: e.target.value })}>
              <option value="ambas">reais e aparentes</option><option value="reais">só reais (físicas)</option><option value="aparentes">só aparentes</option>
            </select>
          </label>
          <label className={`${ui.field} ${w.full}`}><span>Base da disponibilidade de referência</span><input className={ui.input} value={params.referenceBasis} placeholder="ex.: Q95 do estudo X (2020)" onChange={(e) => setParams({ ...params, referenceBasis: e.target.value })} /></label>
        </div>
        <div className={ui.row} style={{ gap: 6 }}>
          <button className={`${ui.btn} ${ui.sm}`} onClick={() => run('A')}>Calcular cenário A</button>
          <button className={`${ui.btn} ${ui.sm}`} onClick={() => run('B')}>Calcular cenário B</button>
        </div>
        {sup?.suggested && <p className={w.small} style={{ margin: 0 }}>{sup.suggested.origin}</p>}
      </div>
      {(a || b) && <ScenarioCompare a={a} b={b} />}
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Relatório</h3>
        <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
          <button className={`${ui.btn} ${ui.sm}`} onClick={() => buildReport({ supply: sup, a, b })}><Printer size={15} /> Relatório (HTML imprimível / PDF)</button>
          <button className={`${ui.btn} ${ui.sm}`} disabled={!a && !b} onClick={() => download('cenarios.csv', scenarioCsv(a, b), 'text/csv')}><FileDown size={15} /> Cenários (CSV)</button>
        </div>
      </div>
    </>
  );
}

function SupplySummary({ sup }: { sup: Supply }) {
  const flow = sup.water?.stations.find((x) => x.series.vazao);
  const dr = sup.water?.drought.atIntake[0];
  return (
    <div className={s.section}>
      <strong style={{ fontSize: 14 }}>Fonte e área atendida</strong>
      <div>
        {sup.intake && <div className={s.kv}><span>Captação</span><span>{sup.intake.name}{sup.intake.synthetic ? ' (demonstrativa)' : ''}</span></div>}
        {sup.water?.basins.length ? <div className={s.kv}><span>Bacia</span><span>{sup.water.basins.filter((b) => b.level <= 3).map((b) => b.name).join(' › ')}</span></div> : null}
        {sup.water?.upstream?.segmentAreaKm2 && <div className={s.kv}><span>Área a montante (BHO6)</span><span>{fmt(sup.water.upstream.segmentAreaKm2)} km² · {sup.water.upstream.validation?.validated ? 'validada' : 'não validada'}</span></div>}
        {sup.water?.availability?.available && <div className={s.kv}><span>Balanço hídrico ANA (atual)</span><span>Q95 {fmt(sup.water.availability.q95M3s, 1)} m³/s · demanda {fmt(sup.water.availability.demandAccM3s, 2)} m³/s · {fmt(sup.water.availability.balancePct, 1)}% ({sup.water.availability.classe}){sup.water.availability.matched ? '' : ' · trecho não validado'}</span></div>}
        {flow && <div className={s.kv}><span>Última vazão relacionada</span><span>{fmt(flow.series.vazao.lastValue, 1)} m³/s em {flow.series.vazao.last.split('-').reverse().join('/')} ({flow.series.vazao.staleness.state}; {flow.relation.kind}, {flow.relation.validated ? 'relação validada' : 'relação não validada'})</span></div>}
        {dr && <div className={s.kv}><span>Seca no ponto</span><span>{dr.category ?? '—'} · {String(dr.month).padStart(2, '0')}/{dr.year}</span></div>}
        {sup.groundwater && <div className={s.kv}><span>Poços a 20 km</span><span>{fmt(sup.groundwater.count)} ({sup.groundwater.monitored} monitorados){sup.groundwater.medianDepthM ? ` · mediana ${fmt(sup.groundwater.medianDepthM)} m` : ''}</span></div>}
        {sup.groundwater?.units[0] && <div className={s.kv}><span>Domínio hidrogeológico</span><span>{sup.groundwater.units[0].name}</span></div>}
        {sup.sector && <div className={s.kv}><span>Setor</span><span>{sup.sector.name}{sup.sector.synthetic ? ' (demonstrativo)' : ''}</span></div>}
        {sup.demand && <div className={s.kv}><span>Demanda {sup.demand.scope === 'setor' ? 'do setor' : 'da zona'}</span><span>{fmt(sup.demand.consumptionM3Month)} m³/mês ≈ {fmt(sup.demand.consumptionLs, 1)} L/s · {fmt(sup.demand.properties)} imóveis{sup.demand.synthetic ? ' (demonstrativos)' : ''}</span></div>}
        <div className={s.kv}><span>Ocorrências de perdas</span><span>{fmt(sup.losses.leakEvents)} ({fmt(sup.losses.leakEventsLastYear)} no último ano){sup.losses.synthetic ? ' · demonstrativas' : ''}</span></div>
        {sup.losses.lossIndexPct != null && <div className={s.kv}><span>Índice de perdas (setor)</span><span>{sup.losses.lossIndexPct}%{sup.sector?.synthetic ? ' (demonstrativo)' : ''}</span></div>}
      </div>
      {sup.water?.diagnosis.alerts.slice(0, 4).map((x, i) => <div key={i} className={w.alert}>{x.text}</div>)}
      <strong style={{ fontSize: 13 }}>Lacunas</strong>
      <ul className={w.small} style={{ margin: 0, paddingLeft: 18 }}>{sup.gaps.map((g) => <li key={g}>{g}</li>)}</ul>
    </div>
  );
}

function ScenarioCompare({ a, b }: { a: ScenarioResult | null; b: ScenarioResult | null }) {
  const rows: [string, string, number | undefined][] = [['Consumo', 'consumptionLs', undefined], ['Produção necessária', 'productionLs', undefined], ['Perdas reais', 'realLossesLs', undefined], ['Perdas aparentes', 'apparentLossesLs', undefined],
    ['Volume faturado', 'billedLs', undefined], ['Uso da capacidade (%)', 'capacityUsePct', undefined], ['Uso da disponibilidade (%)', 'referenceUsePct', 2]];
  return (
    <div className={s.section}>
      <strong style={{ fontSize: 14 }}>{(a ?? b)!.label}</strong>
      <table className={ui.table} style={{ fontSize: 13 }}>
        <thead><tr><th>L/s</th><th>Atual</th>{a && <th>Cenário A</th>}{b && <th>Cenário B</th>}</tr></thead>
        <tbody>
          {rows.map(([l, k, d]) => (
            <tr key={k}><td>{l}</td><td>{fmt((a ?? b)!.current[k], d)}</td>{a && <td>{fmt(a.scenario[k], d)}</td>}{b && <td>{fmt(b.scenario[k], d)}</td>}</tr>
          ))}
          <tr><td>Água evitada</td><td>—</td>{a && <td>{fmt(a.effects.waterSavedLs)}</td>}{b && <td>{fmt(b.effects.waterSavedLs)}</td>}</tr>
          <tr><td>Ganho faturado</td><td>—</td>{a && <td>{fmt(a.effects.billedGainLs)}</td>}{b && <td>{fmt(b.effects.billedGainLs)}</td>}</tr>
        </tbody>
      </table>
      {[a, b].map((x, i) => x && (
        <div key={i}>
          <strong style={{ fontSize: 13 }}>Cenário {i ? 'B' : 'A'} — conclusões condicionais</strong>
          <ul className={w.small} style={{ margin: 0, paddingLeft: 18 }}>{x.conclusions.map((c) => <li key={c}>{c}</li>)}</ul>
          <details className={w.small}><summary>Hipóteses</summary><ul>{x.hypotheses.map((h) => <li key={h}>{h}</li>)}</ul></details>
        </div>
      ))}
      <p className={w.small} style={{ margin: 0 }}>{(a ?? b)!.effects.note}</p>
    </div>
  );
}

export function scenarioCsv(a: ScenarioResult | null, b: ScenarioResult | null) {
  const keys = ['consumptionLs', 'productionLs', 'realLossesLs', 'apparentLossesLs', 'billedLs', 'capacityUsePct', 'referenceUsePct'];
  const lines = [['indicador', 'atual', 'cenario_a', 'cenario_b'].join(';')];
  for (const k of keys) lines.push([k, (a ?? b)?.current[k], a?.scenario[k], b?.scenario[k]].map((v) => (v == null ? '' : String(typeof v === 'number' ? v.toFixed(2) : v))).join(';'));
  lines.push(['parametros_a', JSON.stringify(a?.params ?? {})].join(';'), ['parametros_b', JSON.stringify(b?.params ?? {})].join(';'));
  return lines.join('\n');
}

interface PrioArea { type: string; id: string; name: string; geometry: string; score: number; indicators: Record<string, number>; leakEvents: number; consumptionM3: number; stationsWithSeries50km: number; droughtS1plus: number | null }

function Priorities() {
  const [wts, setW] = useState({ drought: 0.3, dataGap: 0.2, leaks: 0.3, demand: 0.2 });
  const [res, setRes] = useState<{ areas: PrioArea[]; method: string; warning: string } | null>(null);
  async function run() {
    const r = await api<{ areas: PrioArea[]; method: string; warning: string }>('/analysis/priorities', { method: 'POST', json: wts, timeout: 120000 });
    setRes(r);
    showResult(mapRef.map, 'w-prio', { type: 'FeatureCollection', features: r.areas.map((x) => ({ type: 'Feature', geometry: JSON.parse(x.geometry), properties: { name: x.name, score: x.score, type: x.type } })) });
    useWater.getState().toggle('priorities', true);
  }
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Áreas que precisam de acompanhamento</h3>
        {(Object.keys(wts) as (keyof typeof wts)[]).map((k) => (
          <label key={k} className={ui.field}>
            <span>Peso — {{ drought: 'seca S1+ na área', dataGap: 'falta de estação com série (50 km)', leaks: 'ocorrências de perdas', demand: 'demanda (consumo)' }[k]}: {wts[k]}</span>
            <input className={ui.range} type="range" min={0} max={1} step={0.05} value={wts[k]} onChange={(e) => setW({ ...wts, [k]: +e.target.value })} />
          </label>
        ))}
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} style={{ alignSelf: 'flex-start' }} onClick={run}>Calcular</button>
      </div>
      {res && (
        <div className={s.section}>
          <div className={`${ui.notice} ${ui.warn}`}>{res.warning}</div>
          <table className={ui.table} style={{ fontSize: 12 }}>
            <thead><tr><th>Área</th><th>Escore</th><th>Seca</th><th>Dados</th><th>Perdas</th><th>Demanda</th></tr></thead>
            <tbody>{res.areas.map((x) => (
              <tr key={x.id} style={{ cursor: 'pointer' }} onClick={() => fitGeometry(JSON.parse(x.geometry), 15)}>
                <td>{x.name}<br /><span className={ui.faint}>{x.type}</span></td><td><strong>{x.score}</strong></td>
                <td>{fmt(100 * x.indicators.drought)}%</td><td>{x.indicators.dataGap ? 'sem série' : `${x.stationsWithSeries50km} est.`}</td><td>{x.leakEvents}</td><td>{fmt(x.consumptionM3)} m³</td>
              </tr>
            ))}</tbody>
          </table>
          <p className={w.small}>{res.method}</p>
          <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => download('prioridades.geojson', JSON.stringify({ type: 'FeatureCollection', features: res.areas.map((x) => ({ type: 'Feature', geometry: JSON.parse(x.geometry), properties: { ...x, geometry: undefined } })) }), 'application/geo+json')}>
            <FileDown size={15} /> Exportar GeoJSON
          </button>
        </div>
      )}
    </>
  );
}
