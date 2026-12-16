/** Results of the run on screen, under the map: time, indicators of the period, comparison and export. Nothing here calculates. */
import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Download, Eye, EyeOff, Maximize, Pause, Play } from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import s from './sim.module.scss';
import ui from '../styles/ui.module.scss';
import { toast } from '../store';
import { Help } from '../components/Help';
import { CLASSES, fitNetwork } from './mapLayer';
import {
  activeRun, exportUrl, fmtAt, getComparison, getSummary, goTo, lastMs, ms, setBase, setVariable, showRun, useSim, VARIABLES,
  type CompareSummary, type Indicator, type MapVariable, type Period, type Run, type Summary, type SummaryRow,
} from './store';

const num = (v: number | null | undefined, d: number) => (v == null ? '—' : v.toLocaleString('pt-BR', { minimumFractionDigits: d, maximumFractionDigits: d }));
/** Difference with its sign; a rounded zero has none. */
const delta = (v: number | null | undefined, d: number) => {
  if (v == null) return '—';
  const t = num(Math.abs(v), d);
  return `${/[1-9]/.test(t) ? (v > 0 ? '+' : '−') : ''}${t}`;
};
const ROWS: [Indicator, string, string, number, string][] = [
  ['stored_volume', 'Volume nos reservatórios (fim)', 'm³', 0, 'Soma dos reservatórios do modelo no último instante do período. Mananciais de nível fixo não têm volume.'],
  ['withdrawn_volume', 'Captação', 'm³', 0, 'Volume que saiu dos mananciais no período.'],
  ['requested_volume', 'Volume solicitado', 'm³', 0, 'Demanda dos nós no período.'],
  ['served_volume', 'Volume entregue', 'm³', 0, 'Volume recebido pelos nós no período.'],
  ['deficit_volume', 'Déficit', 'm³', 0, 'Solicitado − entregue.'],
  ['service', 'Atendimento volumétrico', '%', 1, 'Entregue ÷ solicitado.'],
  ['minimum_pressure', 'Pressão mínima simulada', 'mca', 1, 'Menor pressão entre todos os nós e instantes do período.'],
  ['interruption', 'Interrupção equivalente', 'h', 1, 'Horas em que cada nó recebeu menos de 5% do solicitado, ponderadas pelo volume solicitado. Abrange todos os nós com demanda.'],
];
const DEFAULTS: Indicator[] = ['stored_volume', 'withdrawn_volume', 'served_volume', 'deficit_volume', 'service'];
const PERIODS: [Period, string][] = [['day', 'Dia'], ['week', 'Semana'], ['month', 'Mês'], ['total', 'Total']];
const WARNING: Record<string, string> = {
  different_period: 'Períodos diferentes', different_interval: 'Intervalos de saída diferentes', different_system: 'Sistemas diferentes', different_model_revision: 'Revisões diferentes do modelo',
  incomplete_series: 'Série incompleta',
};
/** The period that holds an instant: an instant closes the interval behind it. */
const rowAt = <T extends { since: string; until: string }>(rows: T[], at: number) => rows.find((r) => at > ms(r.since) && at <= ms(r.until)) ?? rows[0];

export function SimDock() {
  const run = useSim(activeRun);
  const { project, dock, tab, period, at, baseId, altId, onMap } = useSim(useShallow((x) => ({ project: x.project, dock: x.dock, tab: x.tab, period: x.period, at: x.at, baseId: x.baseId, altId: x.altId, onMap: x.onMap })));
  if (!run) return null;
  const closed = run.state === 'completed' || run.state === 'cancelled' || run.state === 'failed';
  const notices: string[] = [];
  if (run.state === 'failed') notices.push(`Falha na execução: ${run.errors?.[0]?.message ?? 'sem detalhe'}`);
  if (run.partial && closed) notices.push(`Série incompleta: até ${run.last_confirmed_at ? fmtAt(ms(run.last_confirmed_at), run.start) : '—'}`);
  if (run.totals?.intervals_outside_tolerance) notices.push(`Balanço fora da tolerância em ${run.totals.intervals_outside_tolerance} intervalo(s)`);
  if (run.engine?.settings.demand_model === 'DDA') notices.push('Demanda fixa (DDA): déficit e atendimento não são calculados');
  if (project?.input_hash && project.input_hash !== run.input_hash) notices.push('As entradas atuais do projeto são diferentes das desta execução');
  return (
    <section className={s.dock} aria-label="Resultados da simulação">
      <header className={s.dockHead}>
        <div role="tablist" className={ui.segmented}>
          {([['resultados', 'Resultados'], ['comparacao', 'Comparação']] as const).map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} aria-pressed={tab === k} onClick={() => useSim.setState({ tab: k, dock: true })}>{l}</button>)}
        </div>
        <strong className={s.runName} title={run.run_id}>{run.scenario_id}</strong>
        {!!run.last_confirmed_at && <Timeline run={run} at={at} />}
        <button className={ui.iconBtn} onClick={fitNetwork} title="Enquadrar a rede" aria-label="Enquadrar a rede"><Maximize size={16} /></button>
        <button className={ui.iconBtn} onClick={() => useSim.setState({ onMap: !onMap })} aria-pressed={onMap} title={onMap ? 'Ocultar o resultado no mapa' : 'Mostrar o resultado no mapa'} aria-label="Resultado no mapa">{onMap ? <Eye size={17} /> : <EyeOff size={17} />}</button>
        <button className={ui.iconBtn} onClick={() => useSim.setState({ dock: !dock })} aria-expanded={dock} aria-label={dock ? 'Recolher resultados' : 'Expandir resultados'}>{dock ? <ChevronDown size={18} /> : <ChevronUp size={18} />}</button>
      </header>
      {dock && (
        <div className={s.dockBody}>
          <div className={s.controls}>
            <div className={ui.segmented} aria-label="Período dos indicadores">{PERIODS.map(([k, l]) => <button key={k} aria-pressed={period === k} onClick={() => useSim.setState({ period: k })}>{l}</button>)}</div>
            {tab === 'resultados' && <><Legend k="nodeVar" /><Legend k="linkVar" /></>}
          </div>
          {notices.map((n) => <span key={n} className={s.flag} role="status">{n}</span>)}
          {tab === 'resultados' ? <Results key={run.run_id} run={run} period={period} at={at} /> : <Compare key={`${baseId}${altId}`} period={period} at={at} />}
        </div>
      )}
    </section>
  );
}

function Timeline({ run, at }: { run: Run; at: number }) {
  const [play, setPlay] = useState(false);
  const a = ms(run.start);
  const end = lastMs(run);
  const step = run.interval_s * 1000;
  useEffect(() => {
    if (!play) return;
    if (at >= end) return setPlay(false);
    const t = window.setTimeout(() => goTo(useSim.getState().at + step), 350);
    return () => clearTimeout(t);
  }, [play, at, end, step]);
  return (
    <div className={s.timeline}>
      <button className={ui.iconBtn} onClick={() => goTo(at - step)} disabled={at <= a} aria-label="Instante anterior"><ChevronLeft size={17} /></button>
      <button className={ui.iconBtn} onClick={() => (!play && at >= end && goTo(a), setPlay(!play))} aria-label={play ? 'Pausar' : 'Reproduzir'}>{play ? <Pause size={16} /> : <Play size={16} />}</button>
      <button className={ui.iconBtn} onClick={() => goTo(at + step)} disabled={at >= end} aria-label="Próximo instante"><ChevronRight size={17} /></button>
      <input className={ui.range} type="range" min={a} max={Math.max(end, a + step)} step={step} value={at} disabled={end <= a} onChange={(e) => goTo(+e.target.value)} aria-label="Instante simulado" aria-valuetext={fmtAt(at, run.start)} />
      <output>{fmtAt(at, run.start)}</output>
    </div>
  );
}

function Legend({ k }: { k: 'nodeVar' | 'linkVar' }) {
  const v = useSim((x) => x[k]);
  const kind = k === 'nodeVar' ? 'node' : 'link';
  return (
    <div className={s.legend}>
      <select className={ui.select} value={v} onChange={(e) => setVariable(k, e.target.value as MapVariable)} aria-label={kind === 'node' ? 'Cor dos nós' : 'Cor dos trechos'}>
        {Object.entries(VARIABLES).filter(([, x]) => x.kind === kind).map(([id, x]) => <option key={id} value={id}>{kind === 'node' ? 'Nós' : 'Trechos'}: {x.label}{x.unit && ` (${x.unit})`}</option>)}
      </select>
      {CLASSES[v].map(([, c, l]) => <span key={l}><i style={{ background: c }} />{l}</span>)}
    </div>
  );
}

const interval = (r: { since: string; until: string }, start: string) => `${fmtAt(ms(r.since), start)} – ${fmtAt(ms(r.until), start)}`;

function Results({ run, period, at }: { run: Run; period: Period; at: number }) {
  const [sum, setSum] = useState<Summary | null>(null);
  const [all, setAll] = useState(false);
  // while the run advances the summary follows, at most every few seconds
  const part = run.state === 'running' ? Math.floor(Date.now() / 4000) : run.last_confirmed_at;
  useEffect(() => {
    if (!run.last_confirmed_at) return;
    let on = true;
    getSummary(run.run_id, period).then((x) => on && setSum(x), (e: Error) => toast(e.message, 'erro'));
    return () => void (on = false);
  }, [run.run_id, period, part, run.last_confirmed_at !== null]);
  if (!sum?.rows.length) return <span className={ui.faint}>{run.last_confirmed_at ? 'Carregando indicadores…' : 'Nenhum instante calculado ainda.'}</span>;
  const r = rowAt(sum.rows, at);
  const shown = ROWS.filter(([k]) => all || DEFAULTS.includes(k));
  return (
    <>
      <span className={s.ref}>{interval(r, run.start)}</span>
      <div className={s.cards}>
        {shown.map(([k, l, u, d, h]) => (
          <div key={k} className={s.card}>
            <span>{l}<Help title={l}>{h}</Help></span>
            <strong>{num(r[k], d)}{r[k] != null && <small> {u}</small>}</strong>
            {k === 'minimum_pressure' && r.minimum_pressure_at && <button className={s.link} onClick={() => (useSim.setState({ selected: { kind: 'node', id: r.minimum_pressure_at!.element_id } }), goTo(ms(r.minimum_pressure_at!.simulated_at)))}>{r.minimum_pressure_at.element_id} · {fmtAt(ms(r.minimum_pressure_at.simulated_at), run.start)}</button>}
            {k === 'interruption' && r.interrupted_nodes != null && <span>{r.interrupted_nodes} de {r.demand_nodes} nós</span>}
          </div>
        ))}
      </div>
      <div className={s.actions}>
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => setAll(!all)} aria-expanded={all}>{all ? 'Menos indicadores' : 'Pressão, interrupção e demanda'}</button>
        <PeriodTable rows={sum.rows} at={at} run={run} />
        <Export run={run} row={r} />
      </div>
    </>
  );
}

function PeriodTable({ rows, at, run }: { rows: SummaryRow[]; at: number; run: Run }) {
  if (rows.length < 2) return null;
  const now = rowAt(rows, at);
  return (
    <details className={s.table}>
      <summary>Tabela por período ({rows.length})</summary>
      <div><table className={ui.table}>
        <thead><tr><th>Período</th>{ROWS.map(([k, l, u]) => <th key={k}>{l} ({u})</th>)}</tr></thead>
        <tbody>{rows.slice(0, 400).map((r) => <tr key={r.since} data-now={r === now}><td><button className={s.link} onClick={() => goTo(ms(r.until))}>{interval(r, run.start)}</button></td>{ROWS.map(([k, , , d]) => <td key={k}>{num(r[k], d)}</td>)}</tr>)}</tbody>
      </table></div>
    </details>
  );
}

function Export({ run, row }: { run: Run; row: SummaryRow }) {
  const { nodeVar, linkVar } = useSim(useShallow((x) => ({ nodeVar: x.nodeVar, linkVar: x.linkVar })));
  const first = ms(row.since) === ms(run.start) ? row.since : new Date(ms(row.since) + 1000).toISOString(); // an instant on the border closes the period before
  return (
    <details className={s.table}>
      <summary><Download size={14} /> Exportar CSV</summary>
      <div className={s.actions}>
        <a className={`${ui.btn} ${ui.sm}`} href={exportUrl(run.run_id, [nodeVar, linkVar], first, row.until)} download>Variáveis do mapa no período</a>
        <a className={`${ui.btn} ${ui.sm}`} href={exportUrl(run.run_id, ['requested_volume', 'served_volume', 'withdrawn_volume', 'stored_volume'], first, row.until)} download>Volumes no período</a>
        <a className={`${ui.btn} ${ui.sm}`} href={exportUrl(run.run_id, [])} download>Execução completa</a>
      </div>
    </details>
  );
}

function Compare({ period, at }: { period: Period; at: number }) {
  const { runs, baseId, altId, activeId } = useSim(useShallow((x) => ({ runs: x.runs, baseId: x.baseId, altId: x.altId, activeId: x.activeId })));
  const [c, setC] = useState<CompareSummary | null>(null);
  const [error, setError] = useState('');
  const alt = altId ?? (activeId !== baseId ? activeId : null);
  const base = runs.find((r) => r.run_id === baseId);
  const altRun = runs.find((r) => r.run_id === alt);
  const usable = useMemo(() => runs.filter((r) => r.last_confirmed_at), [runs]);
  const state = `${base?.last_confirmed_at}${altRun?.state === 'running' ? Math.floor(Date.now() / 4000) : altRun?.last_confirmed_at}`;
  useEffect(() => {
    if (!base || !altRun?.last_confirmed_at || base === altRun) return setC(null);
    let on = true;
    getComparison(base.run_id, altRun.run_id, period).then((x) => on && (setC(x), setError('')), (e: Error) => on && setError(e.message));
    return () => void (on = false);
  }, [base?.run_id, altRun?.run_id, period, state]);
  const label = (r: Run) => `${r.scenario_id} · ${new Date(r.created_at).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })}`;
  const pick = (title: string, value: string, onChange: (id: string) => void, not?: string) => (
    <label className={s.pick}><span>{title}</span>
      <select className={ui.select} value={value} onChange={(e) => onChange(e.target.value)}><option value="">escolha…</option>{usable.filter((r) => r.run_id !== not).map((r) => <option key={r.run_id} value={r.run_id}>{label(r)}</option>)}</select>
      {value && <button className={`${ui.btn} ${ui.sm}`} aria-pressed={value === activeId} onClick={() => showRun(value)}>{value === activeId ? 'no mapa' : 'ver no mapa'}</button>}
    </label>
  );
  const row = c ? rowAt(c.rows, at) : null;
  return (
    <>
      <div className={s.actions}>
        {pick('Base', baseId ?? '', (id) => setBase(id || null))}
        {pick('Alternativa', alt ?? '', (id) => useSim.setState({ altId: id || null }), baseId ?? undefined)}
      </div>
      {!base && <span className={ui.faint}>Escolha a execução base.</span>}
      {error && <span className={s.flag} role="alert">{error}</span>}
      {c && row && base && (
        <>
          {c.warnings.map((w) => <span key={w} className={s.flag} role="status">{WARNING[w] ?? w}</span>)}
          {!row.aligned && <span className={s.flag} role="status">Este período não coincide nas duas execuções</span>}
          <span className={s.ref}>{interval(row, base.start)}</span>
          <div className={s.compare}>
            <table className={ui.table}>
              <thead><tr><th>Indicador</th><th>Base</th><th>Alternativa</th><th>Δ (alternativa − base)</th></tr></thead>
              <tbody>{ROWS.map(([k, l, u, d, h]) => (
                <tr key={k}><td>{l} ({u}) <Help title={l}>{h}</Help></td><td>{num(row.values[k].base, d)}</td><td>{num(row.values[k].alternative, d)}</td><td>{delta(row.values[k].difference, k === 'service' ? 2 : d)} {row.values[k].difference != null ? (u === '%' ? 'p.p.' : u) : ''}</td></tr>
              ))}</tbody>
            </table>
            <div>
              <strong>Entradas diferentes</strong>
              {c.input_differences.length ? <ul className={s.issues}>{c.input_differences.slice(0, 30).map((x) => <li key={x.field}><code>{x.field}</code>: {show(x.base)} → {show(x.alternative)}</li>)}{c.input_differences.length > 30 && <li>e mais {c.input_differences.length - 30}</li>}</ul> : <p className={ui.faint}>Nenhuma.</p>}
            </div>
          </div>
        </>
      )}
    </>
  );
}
const show = (v: unknown) => (v == null ? 'valor do modelo' : typeof v === 'object' ? JSON.stringify(v).slice(0, 80) : String(v));
