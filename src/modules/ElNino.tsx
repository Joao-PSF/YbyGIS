/**
 * El Niño 2027 — Segurança Hídrica em Quixadá. Reads the precomputed 365-day runs (A reference, B strong El Niño,
 * C El Niño with mitigation) from /api/elnino: timeline (day / week / month, play), reservoir and supply charts, sector
 * classes on the map, comparison of the three scenarios and the decision questions (B vs C). Nothing is recalculated in
 * the browser: the numbers are the backend's (a new run can be started from here).
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, LoaderCircle, Pause, Play, RotateCcw } from 'lucide-react';
import type { GeoJSONSource, Map as MlMap } from 'maplibre-gl';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import r from './results.module.scss';
import { api } from '../lib/api';
import { mapRef } from '../map/controller';
import { toast, useUI } from '../store';
import { Help } from '../components/Help';
import { SeriesChart } from '../water/Chart';
import { Kpi, num } from './ResultsUI';

type Key = 'B' | 'C';
type Cls = 'adequado' | 'restricao' | 'comprometido' | 'interrupcao' | 'sem_dados';
interface Sec { reqM3: number; dlvM3: number; servedPct: number; intH: number; lowH: number; pMin: number; pMean: number; supplyH: number; cls: Cls; connections: number; population: number }
interface Day {
  date: string; volumeHm3: number; pct: number; cota: number; inflowHm3: number; evapHm3: number; withdrawQxHm3: number; otherHm3: number; residualHm3: number;
  allowedLs: number; withdrawLs: number; state: string; allocationState: string; reqM3: number; dlvM3: number; deficitM3: number; servedPct: number;
  sectors: Record<string, Sec>; valid: boolean; consumptionFactor: number; lossFactor: number;
}
interface Ind {
  water: { initialHm3: number; finalHm3: number; finalPct: number; minHm3: number; minDate: string; inflowHm3: number; evapHm3: number; withdrawQxHm3: number; otherHm3: number; residualHm3: number;
    states: [string, string][]; firstAlert: string | null; firstSeca: string | null; firstSecaSevera: string | null; firstPumpAlert: string | null; operationalHm3: number };
  supply: { requiredM3: number; deliveredM3: number; deficitM3: number; servedPct: number; firstDeficit: string | null; firstInterruption: string | null; worstWeekStart: string | null;
    worstWeekServedPct: number | null; populationAffected: number; invalidMonths: number[]; maxMassGapPct: number; recovery: { firstBadDay: string; lastBadDay: string; recoveredOn: string | null } | null;
    sectors: Record<string, { servedPct: number; interruptionH: number; lowPressureH: number; daysInterrupted: number; daysCompromised: number; pMin: number; population: number; connections: number; firstInterruption: string | null }> };
}
interface Measure { id: string; name: string; start: string; rampDays: number; effect: string; limits: string; who: string; cost: string }
interface Ext { until: string; events: Record<'seca_severa' | 'pumpAlert' | 'empty' | 'quixadaCut', string | null>; meanQuixadaLs: number; nature: string }
interface ScenarioSum { name: string; climate: { monthly: number[]; label: string; basis: string; nature: string }; indicators: Ind; extension: Ext; measures: Measure[];
  initial: { volumeHm3: number; pct: number; cota: number; method: string; nature: string; from: { date: string; volumeHm3: number; source: string }; check: string };
  months: { month: number; state: string; allocationState: string; massGapPct: number; valid: boolean; allocation: { quixadaLs: number; totalLs: number; multipleUsesCutPct: number } }[] }
interface Overview {
  meta: { generatedAt: string; comparisonBC: { volumePreservedHm3: number; requiredReductionM3: number; withdrawalReductionHm3: number; otherUsesReductionHm3: number; interruptionHoursAvoided: number;
    deficitAvoidedM3: number; autonomyGainDays: Record<string, number | null>; eventsB: Ext['events']; eventsC: Ext['events']; note: string };
    sources: { id: string; name: string; url: string; period: string; units: string; nature: string; use: string }[];
    stressSecaSevera?: Partial<Record<Key, { month: string; quixadaLs: number; volumeHm3: number; servedPct: number; deficitM3: number; valid: boolean; massGapPct: number;
      sectors: Record<string, { servedPct: number; intHPerDay: number; lowHPerDay: number }>; nature: string } | null>>;
    plan: { VM1: number[]; VM2: number[]; VM3: number[]; releaseLs: Record<string, number>; capacityHm3: number; pumpAlertHm3: number } };
  sectors: Record<string, { id: string; name: string; bbox: [number, number, number, number] }>; scenarios: Record<Key, ScenarioSum>; job: { running: boolean; progress: string | null; error: string | null };
}

export const CLS: Record<Cls, [string, string]> = {
  adequado: ['#16a34a', 'Abastecimento adequado'], restricao: ['#eab308', 'Restrição ou risco'], comprometido: ['#f97316', 'Abastecimento comprometido'],
  interrupcao: ['#dc2626', 'Interrupção'], sem_dados: ['#94a3b8', 'Dados insuficientes'],
};
const STATE: Record<string, [string, string]> = { normal: ['Normal', '#16a34a'], alerta: ['Alerta', '#eab308'], seca: ['Seca', '#f97316'], seca_severa: ['Seca severa', '#dc2626'] };
const KEYS: Key[] = ['B', 'C'];
const KCOL: Record<Key, string> = { B: '#dc2626', C: '#16a34a' };
const SHORT: Record<Key, string> = { B: 'Sem mitigação', C: 'Com mitigação' };
type Gran = 'dia' | 'semana' | 'mes';
const d2 = (iso: string | null | undefined) => (iso ? iso.split('-').reverse().join('/') : '—');

/** Same thresholds as elnino.classify, on the period means (hours per day). */
function classify(served: number, intH: number, lowH: number, valid: boolean): Cls {
  if (!valid) return 'sem_dados';
  if (intH >= 6 || served < 50) return 'interrupcao';
  if (served < 95 || intH > 0.25) return 'comprometido';
  if (served < 99 || lowH >= 2) return 'restricao';
  return 'adequado';
}

function range(days: Day[], i: number, g: Gran): [number, number] {
  if (g === 'dia') return [i, i];
  if (g === 'semana') { const a = i - (i % 7); return [a, Math.min(a + 6, days.length - 1)]; }
  const m = days[i].date.slice(0, 7);
  const a = days.findIndex((d) => d.date.startsWith(m));
  let b = a;
  while (b + 1 < days.length && days[b + 1].date.startsWith(m)) b++;
  return [a, b];
}

function period(days: Day[], [a, b]: [number, number]) {
  const xs = days.slice(a, b + 1);
  const n = xs.length;
  const sec: Record<string, Sec & { cls: Cls; daysInt: number }> = {};
  for (const k of Object.keys(xs[0].sectors)) {
    const v = xs.map((d) => d.sectors[k]);
    const req = v.reduce((t, x) => t + x.reqM3, 0);
    const dlv = v.reduce((t, x) => t + x.dlvM3, 0);
    const served = req ? (100 * dlv) / req : 100;
    const intH = v.reduce((t, x) => t + x.intH, 0) / n;
    const lowH = v.reduce((t, x) => t + x.lowH, 0) / n;
    sec[k] = { ...v[0], reqM3: req, dlvM3: dlv, servedPct: served, intH, lowH, supplyH: 24 - intH, pMin: Math.min(...v.map((x) => x.pMin)), pMean: v.reduce((t, x) => t + x.pMean, 0) / n,
      cls: classify(served, intH, lowH, xs.every((d) => d.valid)), daysInt: v.filter((x) => x.cls === 'interrupcao').length };
  }
  const req = xs.reduce((t, d) => t + d.reqM3, 0);
  const dlv = xs.reduce((t, d) => t + d.dlvM3, 0);
  return { sec, servedPct: req ? (100 * dlv) / req : 100, last: xs[n - 1], first: xs[0], n, deficit: req - dlv };
}

let playTimer: ReturnType<typeof setInterval> | null = null;

export function ElNinoView() {
  const [ov, setOv] = useState<Overview | null>(null);
  const [full, setFull] = useState<Partial<Record<Key, Day[]>>>({});
  const [key, setKey] = useState<Key>('B');
  const [i, setI] = useState(0);
  const [g, setG] = useState<Gran>('dia');
  const [playing, setPlaying] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const reload = (tries = 3): Promise<unknown> => api<Overview>('/elnino').then(setOv, (e) => (tries > 0 ? new Promise((ok) => setTimeout(ok, 2000)).then(() => reload(tries - 1)) : setErr((e as Error).message)));
  useEffect(() => { void reload(); }, []);
  useEffect(() => {
    if (!ov) return;
    let alive = true;
    const get = (k: Key, tries: number): unknown => api<{ days: Day[] }>(`/elnino/${k}`).then(
      (x) => alive && setFull((f) => ({ ...f, [k]: x.days })),
      (e) => (alive && tries > 0 ? setTimeout(() => get(k, tries - 1), 2000) : alive && setErr((e as Error).message)));
    for (const k of KEYS) if (!full[k]) get(k, 3);
    return () => { alive = false; };
  }, [ov]); // eslint-disable-line react-hooks/exhaustive-deps
  const days = full[key];
  const step = g === 'dia' ? 1 : g === 'semana' ? 7 : 30;
  useEffect(() => {
    if (playTimer) clearInterval(playTimer);
    if (playing && days) playTimer = setInterval(() => setI((x) => { const n = x + step; if (n >= days.length) { setPlaying(false); return days.length - 1; } return n; }), 450);
    return () => { if (playTimer) clearInterval(playTimer); };
  }, [playing, step, days]);

  const rg = useMemo(() => (days ? range(days, Math.min(i, days.length - 1), g) : null), [days, i, g]);
  const per = useMemo(() => (days && rg ? period(days, rg) : null), [days, rg]);
  useSectorLayer(ov, per?.sec ?? null);

  if (err) return <div className={`${ui.notice} ${ui.warn}`}>El Niño 2027 indisponível: {err}</div>;
  if (!ov || !days || !per || !rg) return <div className={ui.row} style={{ gap: 6 }}><LoaderCircle size={16} className="spin" /> Carregando a simulação de 365 dias…</div>;

  const sc = ov.scenarios[key];
  const ind = sc.indicators;
  const cmp: Key = key === 'B' ? 'C' : 'B';
  const cmpDays = full[cmp];
  const plan = ov.meta.plan;
  const pts = (f: (d: Day) => number | null) => days.map((d) => [d.date, f(d)] as [string, number | null]);
  const sec2 = (f: (d: Day) => number | null) => (cmpDays ? { values: cmpDays.map(f), color: KCOL[cmp as Key], label: SHORT[cmp], dashed: true } : undefined);
  const cum = (xs: Day[]) => { let t = 0; return xs.map((d) => (t += d.deficitM3)); };
  const cumA = cum(days);
  const cumB = cmpDays ? cum(cmpDays) : null;
  const affected = (d: Day) => Object.values(d.sectors).filter((x) => x.cls === 'interrupcao' || x.cls === 'comprometido').reduce((t, x) => t + x.population, 0);
  const crit = days.map((d) => d.state === 'seca' || d.state === 'seca_severa');
  const markers = events(days, ind);
  const cur = days[Math.min(i, days.length - 1)];
  const alloc = sc.months[Number(cur.date.slice(5, 7)) - 1].allocation;
  const st = STATE[cur.state];

  return (
    <div className={s.section} style={{ gap: 10 }}>
      <div>
        <h3 className={s.sectionTitle} style={{ marginBottom: 2 }}>El Niño 2027 — Segurança Hídrica em Quixadá{' '}
          <Help title="Sobre a simulação" kind="sim">01/01 a 31/12/2027 · balanço diário do Açude Pedras Brancas + EPANET (instantes de 1 min, mês a mês, níveis preservados) · El Niño forte é <b>cenário hipotético de estresse</b>, não previsão.</Help></h3>
      </div>
      <div className={`${ui.notice}`} style={{ fontSize: 12, display: 'block' }}>
        Resultados <b>PRÉ-CALCULADOS</b> em {ov.meta.generatedAt.replace('T', ' ')} (modo demonstração).{' '}
        <button className={`${ui.btn} ${ui.sm}`} disabled={ov.job.running} onClick={() => api('/elnino/run', { method: 'POST' }).then(() => { toast('Simulação de 365 dias iniciada (≈ 5 min).'); poll(reload, () => { setFull({}); }); }, (e) => toast((e as Error).message, 'erro'))}>
          {ov.job.running ? <><LoaderCircle size={14} className="spin" /> {ov.job.progress ?? 'executando'}</> : <><RotateCcw size={14} /> Executar novamente</>}
        </button>
        {ov.job.error && <span style={{ color: 'var(--danger)' }}> Erro: {ov.job.error}</span>}
      </div>

      <div className={ui.segmented} role="tablist" style={{ width: '100%' }}>
        {KEYS.map((k) => <button key={k} aria-pressed={key === k} onClick={() => setKey(k)} style={{ flex: 1, justifyContent: 'center', fontSize: 12 }}>{ov.scenarios[k].name}</button>)}
      </div>
      <span className={ui.faint} style={{ fontSize: 11 }}>Linha tracejada nos gráficos: {ov.scenarios[cmp].name.toLowerCase()}.</span>

      {/* timeline */}
      <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 8, display: 'grid', gap: 6 }}>
        <div className={ui.row} style={{ gap: 6, justifyContent: 'space-between', flexWrap: 'wrap' }}>
          <div className={ui.row} style={{ gap: 4 }}>
            <button className={ui.iconBtn} aria-label="Recuar" onClick={() => setI((x) => Math.max(x - step, 0))}><ChevronLeft size={16} /></button>
            <button className={ui.iconBtn} aria-label={playing ? 'Pausar' : 'Reproduzir'} onClick={() => (i >= days.length - 1 && setI(0), setPlaying(!playing))}>{playing ? <Pause size={16} /> : <Play size={16} />}</button>
            <button className={ui.iconBtn} aria-label="Avançar" onClick={() => setI((x) => Math.min(x + step, days.length - 1))}><ChevronRight size={16} /></button>
            <b style={{ fontSize: 13 }}>{g === 'dia' ? d2(per.first.date) : `${d2(per.first.date)} – ${d2(per.last.date)}`}</b>
          </div>
          <div className={ui.segmented}>{(['dia', 'semana', 'mes'] as Gran[]).map((x) => <button key={x} aria-pressed={g === x} onClick={() => setG(x)} style={{ fontSize: 12, padding: '0 8px' }}>{x === 'mes' ? 'mês' : x}</button>)}</div>
        </div>
        <input type="range" min={0} max={days.length - 1} value={i} onChange={(e) => setI(Number(e.target.value))} aria-label="Dia de 2027" style={{ width: '100%' }} />
        <div style={{ position: 'relative', height: 14 }}>
          {days.map((d, k) => (k === 0 || d.state !== days[k - 1].state) && <span key={k} title={`${d2(d.date)}: estado ${STATE[d.state][0]}`} style={{ position: 'absolute', left: `${(100 * k) / days.length}%`, width: `${(100 * (days.findIndex((x, j) => j > k && x.state !== d.state) === -1 ? days.length - k : days.findIndex((x, j) => j > k && x.state !== d.state) - k)) / days.length}%`, top: 0, height: 5, background: STATE[d.state][1] }} />)}
          {markers.map((m) => <button key={m.label} title={`${d2(m.date)} — ${m.label}`} onClick={() => setI(m.idx)} style={{ position: 'absolute', left: `calc(${(100 * m.idx) / days.length}% - 4px)`, top: 6, width: 8, height: 8, borderRadius: 4, border: 0, padding: 0, background: m.color, cursor: 'pointer' }} />)}
        </div>
        <span className={ui.faint} style={{ fontSize: 11 }}>Faixa: estado de seca do plano (verde normal, amarelo alerta, laranja seca, vermelho seca severa). Pontos: eventos — clique para ir à data.</span>
      </div>

      <div className={r.kpis}>
        <Kpi label="Açude Pedras Brancas" value={num(cur.volumeHm3, 1)} unit="hm³" sub={`${num(cur.pct, 1)}% de ${plan.capacityHm3} hm³ · cota ${num(cur.cota, 2)} m`} tone={cur.state === 'normal' ? 'good' : cur.state === 'alerta' ? 'warn' : 'bad'}
          help={<>Volume simulado no fim do dia (balanço diário). Percentual sobre {plan.capacityHm3} hm³ (capacidade da batimetria de 2015 usada pelo Plano de Secas). Volume inicial de 01/01/2027 ESTIMADO a partir da observação de {d2(sc.initial.from.date)}.</>} />
        <Kpi label="Estado do plano" value={st[0]} sub={`alocação ${alloc.totalLs} L/s · Quixadá ${num(alloc.quixadaLs, 1)} L/s · usos múltiplos −${num(alloc.multipleUsesCutPct, 0)}%`} tone={cur.state === 'normal' ? 'good' : cur.state === 'alerta' ? 'warn' : 'bad'}
          help={<>Estado mensal pelas curvas guia do Plano de Gestão Proativa de Secas (VM1–VM3, Fig. 5.5): {STATE[cur.state][0]} no mês. Vazões máximas: Normal 415, Alerta 290, Seca 220, Seca severa 137 L/s; o abastecimento humano (165 L/s, Quixadá 140) tem prioridade.{cur.allocationState !== cur.state ? ` Alocação antecipada ao estado ${STATE[cur.allocationState][0]} (mitigação).` : ''}</>} />
        <Kpi label="Atendimento no período" value={num(per.servedPct, 1)} unit="%" sub={`déficit ${num(per.deficit, 0)} m³ · captado ${num(cur.withdrawLs, 1)} L/s`} tone={per.servedPct >= 99.5 ? 'good' : per.servedPct >= 95 ? 'warn' : 'bad'}
          help="Volume entregue ÷ volume requerido pelos consumidores (sem perdas), no período selecionado. Em 2027 o plano preserva os 140 L/s de Quixadá até a seca severa; o déficit vem da capacidade do sistema (veja Apoio à decisão). A demanda requerida inclui as perdas aparentes (água consumida e não faturada) e nunca é reduzida. Um setor pode ter interrupções com um percentual alto: veja a tabela de setores." />
        <Kpi label="Déficit acumulado" value={num(cumA[rg[1]], 0)} unit="m³" sub={`até ${d2(per.last.date)}`} tone={cumA[rg[1]] > 0 ? 'warn' : 'good'} />
      </div>

      <div style={{ overflowX: 'auto' }}><table className={ui.table} style={{ fontSize: 12 }}>
        <thead><tr><th>Setor</th><th>Situação</th><th>Atend.</th><th>Abast. h/dia</th><th>Interr. h/dia</th><th>Pressão &lt; 10 h/dia</th><th>P mín</th><th>Pop.</th></tr></thead>
        <tbody>{Object.entries(per.sec).map(([k, x]) => (
          <tr key={k}><td>{ov.sectors[k]?.name.split(' (')[0] ?? k}</td>
            <td><span style={{ display: 'inline-block', width: 10, height: 10, borderRadius: 2, background: CLS[x.cls][0], marginRight: 4 }} />{CLS[x.cls][1]}</td>
            <td>{num(x.servedPct, 1)}%</td><td>{num(x.supplyH, 1)}</td><td>{num(x.intH, 1)}</td><td>{num(x.lowH, 1)}</td><td>{x.pMin < 0 ? 'sem água' : `${num(x.pMin, 1)} mca`}</td><td>{num(x.population, 0)}</td></tr>))}</tbody>
      </table></div>
      <span className={ui.faint} style={{ fontSize: 11 }}>Classes: interrupção = ≥ 6 h/dia sem água ou &lt; 50% atendido; comprometido = &lt; 95% ou alguma interrupção; restrição = &lt; 99% ou ≥ 2 h/dia abaixo de 10 mca. Setores e matrículas são DEMONSTRATIVOS (rede inferida, não cadastro oficial); população = ligações × 2,36 hab./ligação (SINISA 2024).</span>

      <strong style={{ fontSize: 13 }}>Evolução em 2027</strong>
      <SeriesChart points={pts((d) => d.volumeHm3)} unit="hm³" color={KCOL[key]} kind="line" label={`Volume — ${SHORT[key].toLowerCase()}`} second={sec2((d) => d.volumeHm3)}
        refLine={{ value: plan.pumpAlertHm3, label: `alerta de bombeamento (${plan.pumpAlertHm3} hm³)` }} highlight={{ on: crit, label: 'estado seca ou seca severa' }} />
      <SeriesChart points={pts((d) => d.servedPct)} unit="% atendido" color={KCOL[key]} kind="line" label={`Atendimento diário — ${SHORT[key].toLowerCase()}`} second={sec2((d) => d.servedPct)} />
      <SeriesChart points={days.map((d, k) => [d.date, cumA[k]])} unit="m³ (déficit acumulado)" color={KCOL[key]} kind="line" label={`Déficit acumulado — ${SHORT[key].toLowerCase()}`}
        second={cumB ? { values: cumB, color: KCOL[cmp], label: SHORT[cmp], dashed: true } : undefined} />
      <SeriesChart points={pts((d) => 24 - Object.values(d.sectors).reduce((t, x) => t + x.intH * x.reqM3, 0) / Math.max(Object.values(d.sectors).reduce((t, x) => t + x.reqM3, 0), 1))} unit="h/dia com água (média ponderada)" color={KCOL[key]} kind="line"
        label={`Continuidade — ${SHORT[key].toLowerCase()}`} second={sec2((d) => 24 - Object.values(d.sectors).reduce((t, x) => t + x.intH * x.reqM3, 0) / Math.max(Object.values(d.sectors).reduce((t, x) => t + x.reqM3, 0), 1))} />
      <SeriesChart points={pts(affected)} unit="hab. em setores comprometidos" color={KCOL[key]} kind="bar" label={`População potencialmente afetada — ${SHORT[key].toLowerCase()}`} />

      <Compare ov={ov} />
      <Decision ov={ov} />
      <Sources ov={ov} sc={sc} />
    </div>
  );
}

function events(days: Day[], ind: Ind) {
  const at = (d: string | null) => (d ? days.findIndex((x) => x.date === d) : -1);
  const out: { label: string; date: string; idx: number; color: string }[] = [];
  const add = (label: string, d: string | null, color: string) => { const k = at(d); if (k >= 0) out.push({ label, date: d!, idx: k, color }); };
  add('Entrada em alerta', ind.water.firstAlert, '#eab308');
  add('Estado de seca', ind.water.firstSeca, '#f97316');
  add('Seca severa', ind.water.firstSecaSevera, '#dc2626');
  add('Primeiro déficit (< 99,5%)', ind.supply.firstDeficit, '#7c3aed');
  add('Primeira interrupção', ind.supply.firstInterruption, '#111827');
  add(`Volume < 11 hm³ (alerta de bombeamento)`, ind.water.firstPumpAlert, '#be123c');
  return out;
}

function poll(reload: () => Promise<unknown>, done: () => void) {
  const t = setInterval(async () => {
    const o = await api<{ job: { running: boolean } }>('/elnino').catch(() => null);
    if (o && !o.job.running) { clearInterval(t); done(); await reload(); toast('Simulação El Niño 2027 atualizada.'); }
  }, 8000);
}

function Compare({ ov }: { ov: Overview }) {
  const rows: [string, (x: ScenarioSum) => string][] = [
    ['Volume final (31/12)', (x) => `${num(x.indicators.water.finalHm3, 1)} hm³ (${num(x.indicators.water.finalPct, 1)}%)`],
    ['Volume mínimo', (x) => `${num(x.indicators.water.minHm3, 1)} hm³`],
    ['Afluência no ano', (x) => `${num(x.indicators.water.inflowHm3, 1)} hm³`],
    ['Evaporação', (x) => `${num(x.indicators.water.evapHm3, 1)} hm³`],
    ['Retirada Quixadá', (x) => `${num(x.indicators.water.withdrawQxHm3, 2)} hm³`],
    ['Outros usos alocados', (x) => `${num(x.indicators.water.otherHm3, 1)} hm³`],
    ['Entrada em alerta', (x) => d2(x.indicators.water.firstAlert)],
    ['Estado de seca', (x) => d2(x.indicators.water.firstSeca)],
    ['Seca severa', (x) => d2(x.indicators.water.firstSecaSevera) + (x.indicators.water.firstSecaSevera ? '' : ' (não em 2027)')],
    ['Atendimento volumétrico', (x) => `${num(x.indicators.supply.servedPct, 2)}%`],
    ['Déficit no ano', (x) => `${num(x.indicators.supply.deficitM3, 0)} m³`],
    ['Primeiro déficit', (x) => d2(x.indicators.supply.firstDeficit)],
    ['Primeira interrupção', (x) => d2(x.indicators.supply.firstInterruption)],
    ['Horas de interrupção (soma dos setores)', (x) => num(Object.values(x.indicators.supply.sectors).reduce((t, s) => t + s.interruptionH, 0), 0)],
    ['Pior semana', (x) => `${d2(x.indicators.supply.worstWeekStart)} (${num(x.indicators.supply.worstWeekServedPct, 1)}%)`],
    ['Seca severa (extensão condicional)', (x) => d2(x.extension.events.seca_severa)],
    ['Volume < 11 hm³ (extensão)', (x) => d2(x.extension.events.pumpAlert)],
    ['Açude vazio (extensão)', (x) => x.extension.events.empty ? d2(x.extension.events.empty) : `não até ${d2(x.extension.until)}`],
  ];
  return (
    <>
      <strong style={{ fontSize: 13 }}>Comparação dos cenários <Help title="Comparação">Mesmo clima (El Niño forte, análogo 2016), mesmas condições iniciais (volume estimado de 01/01/2027) e mesma rede; os dois cenários diferem só nas medidas de mitigação. A extensão após 2027 repete o clima do cenário a cada ano, só com o balanço (sem EPANET): é condicional, não previsão.</Help></strong>
      <div style={{ overflowX: 'auto' }}>
        <table className={ui.table} style={{ fontSize: 12 }}>
          <thead><tr><th /><th>Sem mitigação</th><th>Com mitigação</th></tr></thead>
          <tbody>{rows.map(([l, f]) => <tr key={l}><td>{l}</td>{KEYS.map((k) => <td key={k}>{f(ov.scenarios[k])}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </>
  );
}

function Decision({ ov }: { ov: Overview }) {
  const b = ov.scenarios.B;
  const c = ov.scenarios.C;
  const cm = ov.meta.comparisonBC;
  const ib = b.indicators;
  const worst = Object.entries(ib.supply.sectors).sort((x, y) => (y[1].interruptionH + y[1].lowPressureH / 4) - (x[1].interruptionH + x[1].lowPressureH / 4));
  const daysB = (k: string) => cm.autonomyGainDays[k];
  const compromised = ib.supply.firstDeficit || ib.supply.firstInterruption;
  const st = ov.meta.stressSecaSevera?.B;
  const qa: [string, React.ReactNode][] = [
    ['Por que o atendimento não despenca em 2027 se o açude cai tanto?', <>O El Niño consome a <b>reserva</b>: o açude cai de {num(ib.water.initialHm3, 1)} para {num(ib.water.finalHm3, 1)} hm³ (em 2016, ano análogo, caiu de 60,7 para 30,7 hm³) e o plano entra em Seca em {d2(ib.water.firstSeca)}, cortando os usos concorrentes. Mas, pelo Plano de Secas, o abastecimento humano só é reduzido na <b>seca severa</b> (−9%), que em 2027 não ocorre: Quixadá mantém 140 L/s de água bruta. O déficit de {num(100 - ib.supply.servedPct, 1)}% é da <b>capacidade do sistema</b>: 140 L/s brutos − 3% de água de processo da ETA = 135,8 L/s úteis para uma demanda de 138 L/s, com bombeamento intermitente e reservação pequena nos picos. {st ? <>Na seca severa ({st.month.split('-').reverse().join('/')}, Quixadá limitada a {num(st.quixadaLs, 1)} L/s) o atendimento cai para <b>{num(st.servedPct, 1)}%</b>; </> : ''}com afluência zero o ano todo, a seca severa chega em julho/2027 e o atendimento anual cai para ~93%. A captação flutuante só fica limitada abaixo de ~11 hm³ (hipótese documentada), volume não atingido em 2027.</>],
    ['Quando o sistema entra em alerta?', ib.water.firstAlert ? <>Em {d2(ib.water.firstAlert)} (estado Alerta do plano). {ib.water.firstSeca && <>Estado de Seca em {d2(ib.water.firstSeca)}.</>}</> : 'Não entra em alerta em 2027.'],
    ['Quando o abastecimento começa a ser comprometido?', compromised ? <>Primeiro déficit diário em {d2(ib.supply.firstDeficit)}; {ib.supply.firstInterruption ? <>primeiro dia classificado como interrupção em {d2(ib.supply.firstInterruption)}</> : <>nenhum dia chega à classe interrupção (≥ 6 h sem água); as faltas são de poucas horas, nos picos</>}.</> : 'Não há déficit simulado em 2027.'],
    ['O Dia Zero ocorre em 2027?', b.extension.events.empty ? <>Não em 2027. Na extensão condicional (mesmo clima repetido), o açude esvaziaria em {d2(b.extension.events.empty)}.</> : <>Não. O açude não esvazia em 2027 nem na extensão condicional até {d2(b.extension.until)} — nenhuma data de Dia Zero é apresentada.</>],
    ['Quais regiões são mais vulneráveis?', <>{worst.map(([k, x]) => `${ov.sectors[k]?.name.split(' (')[0]}: ${num(x.interruptionH, 0)} h sem água, ${num(x.lowPressureH, 0)} h abaixo de 10 mca`).join(' · ')}. As horas sem água são iguais nos quatro setores porque todos dependem do mesmo reservatório da cidade (R-QXD): quando ele esvazia, falta água em todos ao mesmo tempo. O Setor Norte, mais alto, soma ainda as horas de baixa pressão.</>],
    ['Qual a principal causa?', cause(ov)],
    ['Quais intervenções reduzem os impactos e quando começar?', <ul style={{ margin: 0, paddingLeft: 16 }}>{c.measures.map((m) => <li key={m.id}><b>{m.name}</b> — início {d2(m.start)}{m.rampDays ? `, efeito progressivo em ${m.rampDays} dias` : ''}. {m.effect} <i>Limitação:</i> {m.limits} <i>Responsável potencial:</i> {m.who}. <i>Custo:</i> {m.cost}</li>)}</ul>],
    ['Quanto volume pode ser preservado?', <>{num(cm.volumePreservedHm3, 2)} hm³ a mais no açude em 31/12/2027 (com − sem mitigação); retirada de Quixadá −{num(cm.withdrawalReductionHm3, 3)} hm³; usos múltiplos −{num(cm.otherUsesReductionHm3, 2)} hm³; água requerida −{num(cm.requiredReductionM3, 0)} m³.</>],
    ['Quantos dias de autonomia podem ser ganhos?', <>{(['seca_severa', 'pumpAlert', 'empty'] as const).map((k) => `${k === 'seca_severa' ? 'seca severa' : k === 'pumpAlert' ? 'volume < 11 hm³' : 'açude vazio'}: ${daysB(k) == null ? 'sem data no horizonte' : `${daysB(k)! > 0 ? '+' : ''}${daysB(k)} dias`}`).join(' · ')} (extensão condicional).</>],
    ['E se a seca severa chegar (teste adicional)?', stressText(ov)],
    ['Quantas horas de desabastecimento podem ser evitadas?', <>{num(cm.interruptionHoursAvoided, 0)} h (soma dos setores, 2027); déficit evitado {num(cm.deficitAvoidedM3, 0)} m³.</>],
  ];
  return (
    <>
      <strong style={{ fontSize: 13 }}>Apoio à decisão — sem × com mitigação <Help title="Como ler">{cm.note} Os números vêm das simulações; o modelo não calcula custos, qualidade da água nem falhas aleatórias.</Help></strong>
      <div style={{ display: 'grid', gap: 6 }}>{qa.map(([q, a]) => <div key={q} style={{ fontSize: 12 }}><b>{q}</b><div>{a}</div></div>)}</div>
    </>
  );
}

function stressText(ov: Overview): React.ReactNode {
  const st = ov.meta.stressSecaSevera;
  if (!st) return 'Teste não calculado.';
  return <>{(['B', 'C'] as Key[]).map((k) => {
    const x = st[k];
    if (!x) return <div key={k}>{SHORT[k]}: não atinge seca severa no horizonte.</div>;
    return <div key={k}>{SHORT[k]}, {x.month.split('-').reverse().join('/')} ({num(x.volumeHm3, 1)} hm³, Quixadá limitado a {num(x.quixadaLs, 1)} L/s pelo plano): atendimento {num(x.servedPct, 1)}%, déficit {num(x.deficitM3, 0)} m³ no mês;{' '}
      {Object.entries(x.sectors).map(([n, v]) => `${(ov.sectors[n]?.name ?? n).split(' (')[0]} ${num(v.intHPerDay, 1)} h/dia sem água`).join(' · ')}{x.valid ? '' : ' — execução INVÁLIDA (verificação de massa)'}.</div>;
  })}<span className={ui.faint}>{st.B?.nature ?? st.C?.nature}</span></>;
}

function cause(ov: Overview): React.ReactNode {
  const b = ov.scenarios.B;
  const cut = b.months.filter((m) => m.allocation.quixadaLs < 139.5);
  const ss = b.indicators.water.firstSecaSevera;
  if (cut.length) return <>Restrição da alocação para Quixadá ({cut.map((m) => m.month).join(', ')}/2027: {num(cut[0].allocation.quixadaLs, 1)} L/s, estado seca severa){ss ? ` desde ${d2(ss)}` : ''}, somada à capacidade da adução e da reservação.</>;
  return <>Em 2027 a alocação do plano mantém 140 L/s para Quixadá (prioridade humana); as falhas simuladas vêm da <b>capacidade hidráulica</b>: a captação opera no limite da demanda (≈ 138 L/s) com bombeamento intermitente, a reservação da cidade (≈ 1 120 m³) esvazia nos picos e o Setor Norte (cotas mais altas) fica abaixo de 10 mca. A estiagem reduz o volume e antecipa os estados do plano, com corte nos usos múltiplos.</>;
}

function Sources({ ov, sc }: { ov: Overview; sc: ScenarioSum }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button className={`${ui.btn} ${ui.sm}`} onClick={() => setOpen(!open)}>{open ? 'Ocultar' : 'Ver'} fontes, premissas e limitações</button>
      {open && (
        <div style={{ fontSize: 12, display: 'grid', gap: 6, marginTop: 6 }}>
          <div><b>Clima do cenário:</b> {sc.climate.label} — {sc.climate.basis} ({sc.climate.nature}). Afluência mensal (hm³): {sc.climate.monthly.map((x) => num(x, 1)).join(' · ')}.</div>
          <div><b>Condição inicial:</b> {num(sc.initial.volumeHm3, 2)} hm³ em 01/01/2027 ({sc.initial.nature}) — {sc.initial.method}; ponto de partida {num(sc.initial.from.volumeHm3, 2)} hm³ em {d2(sc.initial.from.date)} ({sc.initial.from.source}). {sc.initial.check}.</div>
          <div><b>Validade das execuções:</b> {sc.months.map((m) => `${m.month}: ${m.valid ? 'ok' : 'inválido'} (massa ${num(m.massGapPct, 2)}%)`).join(' · ')}</div>
          <table className={ui.table}><thead><tr><th>Fonte</th><th>Período</th><th>Natureza</th><th>Uso</th></tr></thead>
            <tbody>{ov.meta.sources.map((x) => <tr key={x.id}><td><a href={x.url} target="_blank" rel="noreferrer">{x.name}</a></td><td>{x.period}</td><td>{x.nature}</td><td>{x.use}</td></tr>)}</tbody></table>
          <div><b>Limitações:</b> integração Ribasim não implementada (balanço e alocação em Python, documentados); evaporação equivalente constante (sem sazonalidade medida); afluências derivadas do SAR, sem série FUNCEME de chuva; saída não alocada (~288 L/s) DERIVADA do ajuste das estações secas; rede, setores e matrículas DEMONSTRATIVOS; sem validação com registros de continuidade da CAGECE; modelo PRELIMINAR, não calibrado.</div>
        </div>
      )}
    </div>
  );
}

/** Sector polygons of the study colored by the class of the selected period. */
function useSectorLayer(ov: Overview | null, sec: Record<string, Sec & { cls: Cls }> | null) {
  const mapReady = useUI((u) => u.mapReady);
  const added = useRef(false);
  useEffect(() => () => {
    const map = mapRef.map;
    if (map && added.current) for (const id of ['elnino-sec-line', 'elnino-sec-fill']) if (map.getLayer(id)) map.removeLayer(id);
    if (map?.getSource('elnino-sec')) map.removeSource('elnino-sec');
    added.current = false;
  }, []);
  useEffect(() => {
    const map = mapRef.map as MlMap | null;
    if (!map || !mapReady || !ov || !sec) return;
    const feats = Object.entries(ov.sectors).map(([k, v]) => {
      const [a, b, c, d] = v.bbox;
      const cls = sec[k]?.cls ?? 'sem_dados';
      return { type: 'Feature' as const, geometry: { type: 'Polygon' as const, coordinates: [[[a, b], [c, b], [c, d], [a, d], [a, b]]] },
        properties: { key: k, cls, color: CLS[cls][0], label: `${v.name}: ${CLS[cls][1]}` } };
    });
    const fc = { type: 'FeatureCollection' as const, features: feats };
    const src = map.getSource('elnino-sec') as GeoJSONSource | undefined;
    if (src) src.setData(fc as never);
    else {
      map.addSource('elnino-sec', { type: 'geojson', data: fc as never });
      map.addLayer({ id: 'elnino-sec-fill', type: 'fill', source: 'elnino-sec', paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 0.42 } });
      map.addLayer({ id: 'elnino-sec-line', type: 'line', source: 'elnino-sec', paint: { 'line-color': ['get', 'color'], 'line-width': 2.5 } });
      added.current = true;
    }
  }, [ov, sec, mapReady]);
}
