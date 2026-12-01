/**
 * Building blocks of the results and comparison windows: number formats, KPI cards, before/after cards, tabs,
 * window size (normal / expanded / minimized) and the water-flow diagram. Display only: every number comes from
 * the stored result of the backend; nothing here computes hydraulics or invents a component to close a balance.
 */
import { useState } from 'react';
import { Maximize2, Minimize2, ChevronDown, ChevronUp } from 'lucide-react';
import ui from '../styles/ui.module.scss';
import r from './results.module.scss';
import { Help } from '../components/Help';
import type { HydScenarioResult } from './scenarios';
import type { ReservoirRes } from './ReservoirPanel';

// ---------------------------------------------------------------- numbers (pt-BR, fixed decimals per unit)

export const num = (v: number | null | undefined, d = 0) =>
  v == null || !Number.isFinite(v) ? '—' : v.toLocaleString('pt-BR', { minimumFractionDigits: d, maximumFractionDigits: d });
/** m³ without decimals, % with 1, hm³ with 3, mca and L/s with 1. */
export const F = { m3: (v?: number | null) => num(v, 0), pct: (v?: number | null) => num(v, 1), hm3: (v?: number | null) => num(v, 3), p: (v?: number | null) => num(v, 1), ls: (v?: number | null) => num(v, 1) };
export const signed = (v: number | null | undefined, d = 0) => (v == null || !Number.isFinite(v) ? '—' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${num(Math.abs(v), d)}`);

export type Tone = 'water' | 'good' | 'warn' | 'bad' | undefined;
export const servedTone = (p: number | null | undefined): Tone => (p == null ? undefined : p >= 99.5 ? 'good' : p >= 95 ? 'warn' : 'bad');

/** Colors of the water components (same meaning everywhere). */
export const COL = { intake: '#3b82f6', storage: '#38bdf8', delivered: '#22c55e', loss: '#ef4444', evap: '#94a3b8', other: '#8b95a5', release: '#7dd3fc', spill: '#64748b', export: '#a5b4fc', residual: '#cbd5e1', inflow: '#2dd4bf' };

// ---------------------------------------------------------------- cards

export function Kpi({ label, value, unit, sub, tone, help }: { label: string; value: string; unit?: string; sub?: React.ReactNode; tone?: Tone; help?: React.ReactNode }) {
  return (
    <div className={r.kpi} data-tone={tone}>
      <span className={r.kpiLabel}>{label}{help && <Help title={label}>{help}</Help>}</span>
      <span className={r.kpiValue} title={`${value}${unit ? ` ${unit}` : ''}`}>{value}{unit && <small>{unit}</small>}</span>
      {sub && <span className={r.kpiSub}>{sub}</span>}
    </div>
  );
}

/** Before → after with the difference; `better` says which direction is an improvement (colors the difference). */
export function CmpCard({ label, a, b, unit, d = 0, better, main, help }: {
  label: string; a: number | null | undefined; b: number | null | undefined; unit: string; d?: number; better: 'up' | 'down'; main?: 'diff' | 'b'; help?: React.ReactNode;
}) {
  const diff = a != null && b != null ? b - a : null;
  // below 0.1% of the base value the difference is not colored (operating noise, not an effect)
  const tiny = diff == null || Math.abs(diff) < Math.max(0.5 * 10 ** -d, 0.001 * Math.abs(a ?? 0));
  const good = !tiny && (better === 'up' ? diff! > 0 : diff! < 0);
  const tone: Tone = tiny ? undefined : good ? 'good' : 'bad';
  const du = unit === '%' ? 'p.p.' : unit;
  return (
    <div className={r.kpi} data-tone={tone}>
      <span className={r.kpiLabel}>{label}{help && <Help title={label}>{help}</Help>}</span>
      {main === 'b'
        ? <span className={r.kpiValue}>{num(b, d)}<small>{unit}</small></span>
        : <span className={r.kpiValue}>{signed(diff, d)}<small>{du}</small></span>}
      <span className={r.cmpLine}>{num(a, d)} → {num(b, d)} {unit}{main === 'b' && diff != null ? ` (${signed(diff, d)} ${du})` : ''}</span>
    </div>
  );
}

// ---------------------------------------------------------------- tabs and window size

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: [T, string][]; value: T; onChange: (t: T) => void }) {
  return (
    <div className={r.tabs} role="tablist">
      {tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={value === k} onClick={() => onChange(k)}>{l}</button>)}
    </div>
  );
}

export type WinMode = 'normal' | 'expanded' | 'min';
export function useWinMode() {
  const [mode, setMode] = useState<WinMode>('normal');
  return { mode, setMode, cls: mode === 'expanded' ? r.expanded : mode === 'min' ? r.minimized : '' };
}
export function WinButtons({ mode, setMode }: { mode: WinMode; setMode: (m: WinMode) => void }) {
  return (
    <>
      <button className={ui.iconBtn} onClick={() => setMode(mode === 'min' ? 'normal' : 'min')} aria-label={mode === 'min' ? 'Restaurar janela' : 'Minimizar janela'} title={mode === 'min' ? 'Restaurar' : 'Minimizar (ver o mapa)'}>
        {mode === 'min' ? <ChevronDown size={18} /> : <ChevronUp size={18} />}
      </button>
      <button className={ui.iconBtn} onClick={() => setMode(mode === 'expanded' ? 'normal' : 'expanded')} aria-label={mode === 'expanded' ? 'Reduzir janela' : 'Expandir janela'} title={mode === 'expanded' ? 'Voltar à janela lateral' : 'Visão expandida'}>
        {mode === 'expanded' ? <Minimize2 size={17} /> : <Maximize2 size={17} />}
      </button>
    </>
  );
}

/** One line for the essential warnings (always visible), details in the (?). */
export function Flags({ items, help }: { items: [string, ('bad' | 'muted')?][]; help: React.ReactNode }) {
  return (
    <div className={r.flag}>
      {items.map(([t, tone]) => <span key={t} className={r.chip} data-tone={tone}>{t}</span>)}
      <Help title="Sobre este resultado">{help}</Help>
    </div>
  );
}

/** Stacked horizontal bar of shares (e.g. consumers by severity) with a compact legend. */
export function StackBar({ parts, unit = '' }: { parts: [string, number, string][]; unit?: string }) {
  const tot = parts.reduce((t, p) => t + p[1], 0) || 1;
  return (
    <>
      <div className={r.stack} role="img" aria-label={parts.map(([l, v]) => `${l}: ${num(v)}`).join('; ')}>
        {parts.filter((p) => p[1] > 0).map(([l, v, c]) => <i key={l} style={{ width: `${(100 * v) / tot}%`, background: c }} title={`${l}: ${num(v)}`} />)}
      </div>
      <div className={r.legend}>{parts.map(([l, v, c]) => <span key={l}><i style={{ background: c }} />{l} {num(v, unit ? 1 : 0)}{unit && ` ${unit}`}</span>)}</div>
    </>
  );
}

// ---------------------------------------------------------------- water flow (Sankey-like, one node with its inputs and outputs)

export interface Flow { label: string; value: number; color: string; dashed?: boolean }
export interface FlowNodeData { title: string; node: string; inputs: Flow[]; outputs: Flow[]; missing: string[] }

const sumV = (xs: Flow[]) => xs.reduce((t, x) => t + Math.max(x.value, 0), 0);

/** Inputs → node → outputs, band widths proportional to volume; `max` fixes the scale (same scale for two scenarios). */
export function FlowNode({ f, max, caption }: { f: FlowNodeData; max?: number; caption?: string }) {
  const W = 400;
  const H = 150;
  const ins = f.inputs.filter((x) => x.value > 0.5);
  const outs = f.outputs.filter((x) => x.value > 0.5);
  const total = Math.max(sumV(ins), sumV(outs), 1e-9);
  const k = (H - 34) / Math.max(max ?? total, total);
  const slot = 28;
  const layout = (xs: Flow[]) => {
    const hs = xs.map((x) => Math.max(x.value * k, 1.5));
    const slots = hs.map((h) => Math.max(h + 6, slot));
    const tot = slots.reduce((a, b) => a + b, 0);
    let y = Math.max(4, (H - tot) / 2);
    let ny = 0;
    return xs.map((x, i) => {
      const it = { x, h: hs[i], y: y + (slots[i] - hs[i]) / 2, ny };
      y += slots[i];
      ny += hs[i];
      return it;
    });
  };
  const L = layout(ins);
  const R = layout(outs);
  const nodeH = Math.max(L.reduce((t, x) => t + x.h, 0), R.reduce((t, x) => t + x.h, 0));
  const ny0 = (H - nodeH) / 2;
  const nx = 196;
  const ribbon = (x0: number, y0: number, x1: number, y1: number, h: number) =>
    `M${x0},${y0} C${(x0 + x1) / 2},${y0} ${(x0 + x1) / 2},${y1} ${x1},${y1} L${x1},${y1 + h} C${(x0 + x1) / 2},${y1 + h} ${(x0 + x1) / 2},${y0 + h} ${x0},${y0 + h} Z`;
  const height = Math.max(H, ...[...L, ...R].map((it) => it.y + it.h + 12));
  return (
    <figure style={{ margin: 0 }}>
      <svg className={r.flow} viewBox={`0 0 ${W} ${height}`} role="img" aria-label={`${f.title}: entradas ${ins.map((x) => `${x.label} ${num(x.value)} m³`).join(', ')}; saídas ${outs.map((x) => `${x.label} ${num(x.value)} m³`).join(', ')}`}>
        {L.map((it) => <path key={it.x.label} d={ribbon(118, it.y, nx, ny0 + it.ny, it.h)} fill={it.x.color} opacity={0.35} />)}
        {R.map((it) => <path key={it.x.label} d={ribbon(nx + 10, ny0 + it.ny, 282, it.y, it.h)} fill={it.x.color} opacity={it.x.dashed ? 0.18 : 0.35} />)}
        <rect x={nx} y={ny0} width={10} height={nodeH} rx={2} fill="var(--text-muted)" />
        <text x={nx + 5} y={Math.max(ny0 - 4, 9)} textAnchor="middle" style={{ fontWeight: 700 }}>{f.node}</text>
        {L.map((it) => (
          <g key={it.x.label}>
            <rect x={114} y={it.y} width={4} height={it.h} fill={it.x.color} />
            <text x={110} y={it.y + it.h / 2 - 1} textAnchor="end">{it.x.label}</text>
            <text className={r.flowVal} x={110} y={it.y + it.h / 2 + 10} textAnchor="end">{num(it.x.value)} m³</text>
          </g>
        ))}
        {R.map((it) => (
          <g key={it.x.label}>
            <rect x={282} y={it.y} width={4} height={it.h} fill={it.x.color} />
            <text x={290} y={it.y + it.h / 2 - 1}>{it.x.label}</text>
            <text className={r.flowVal} x={290} y={it.y + it.h / 2 + 10}>{num(it.x.value)} m³ · {num((100 * it.x.value) / total, 1)}%</text>
          </g>
        ))}
      </svg>
      {(caption || f.missing.length > 0) && <figcaption className={r.note}>{caption}{caption && f.missing.length ? ' ' : ''}{f.missing.join(' ')}</figcaption>}
    </figure>
  );
}

/** Pedras Brancas during the hydraulic period (simulated days only): inflow and storage change in, every outflow out. */
export function reservoirFlows(res: ReservoirRes | undefined): FlowNodeData | null {
  const tl = res?.treatment?.lossPct ? res.treatment : null;
  const run = res?.days.filter((d) => d.simulated) ?? [];
  if (!res || !run.length) return null;
  const sum = (k: 'inflow' | 'supply' | 'evap' | 'other' | 'release' | 'spill') => run.reduce((t, d) => t + d[k], 0) * 1e6;
  const dV = (run[run.length - 1].volumeHm3 - res.indicators.storage.initialHm3) * 1e6;
  const inputs: Flow[] = [{ label: 'Afluência (hipót.)', value: sum('inflow'), color: COL.inflow }, { label: 'Volume do açude', value: -dV, color: COL.storage }];
  const outputs: Flow[] = [{ label: 'Captação', value: sum('supply'), color: COL.intake }, { label: 'Evaporação', value: sum('evap'), color: COL.evap },
    { label: 'Outros usos', value: sum('other'), color: COL.other }, { label: 'Liberações', value: sum('release'), color: COL.release },
    { label: 'Vertimento', value: sum('spill'), color: COL.spill }, { label: 'Ganho de volume', value: dV, color: COL.storage }];
  const resid = sumV(inputs) - sumV(outputs);
  const missing = [Math.abs(resid) >= 1 ? `Resíduo numérico do balanço: ${signed(resid)} m³.` : 'Resíduo numérico do balanço: < 1 m³.'];
  if (sum('inflow') <= 0.5) missing.push('Afluência: zero (hipótese do cenário; não há série observada).');
  if (tl) missing.push(`Captação = água bruta: ${num(tl.producedM3)} m³ chegam à rede e ${num(tl.lossM3)} m³ (${num(tl.lossPct)}%, hipótese) se perdem no tratamento.`);
  return { title: 'Açude no período', node: 'Açude', inputs, outputs, missing };
}

/** EPANET network during the period: sources (and tanks emptying) in; consumers, losses, other demand, tanks filling, residual out. */
export function networkFlows(h: HydScenarioResult): FlowNodeData | null {
  const b = h.indicators?.balance;
  if (!b) return null;
  const m = h.indicators?.mass;
  const srcs = Object.values(b.sources);
  const dt = m ? m.tanksDeltaM3 : Object.values(b.tanks).reduce((t, x) => t + x.volumeEndM3 - x.volumeStartM3, 0);
  const inputs: Flow[] = srcs.map((x) => ({ label: srcs.length > 1 ? x.name.replace(/ \(demonstrativ[oa]\)/, '').slice(0, 22) : h.reservoir?.treatment?.lossPct ? 'Água tratada' : 'Captação', value: x.withdrawnM3, color: COL.intake }));
  inputs.push({ label: 'Reservação (saída)', value: -dt, color: COL.storage });
  const outputs: Flow[] = [{ label: 'Consumidores', value: b.deliveredM3, color: COL.delivered }, { label: 'Perdas físicas', value: b.leakM3, color: COL.loss }];
  const missing: string[] = [];
  if (m) {
    const other = m.nodesM3 - b.deliveredM3 - b.leakM3;
    outputs.push({ label: 'Exportação/outros', value: other, color: COL.export });
  }
  outputs.push({ label: 'Reservação (entrada)', value: dt, color: COL.storage });
  const resid = sumV(inputs) - sumV(outputs);
  if (resid > 0) outputs.push({ label: 'Resíduo numérico', value: resid, color: COL.residual, dashed: true });
  else inputs.push({ label: 'Resíduo numérico', value: -resid, color: COL.residual });
  missing.push(m ? `Resíduo = diferença de massa do período (${num(m.gapPct, 2)}%; acima de 3% o resultado é invalidado).` : 'Sem verificação de massa neste resultado (executado antes dela): o resíduo inclui demandas fora dos setores.');
  const tr = h.reservoir?.treatment;
  missing.push(tr?.lossPct ? `Entrada = água tratada produzida; a perda no tratamento (${num(tr.lossM3)} m³, hipótese de ${num(tr.lossPct)}%) está na etapa do açude.` : 'Perda no tratamento (ETA): não modelada na rede.');
  return { title: 'Rede no período', node: 'Rede', inputs, outputs, missing };
}

export const flowMax = (...fs: (FlowNodeData | null)[]) => Math.max(...fs.map((f) => (f ? Math.max(sumV(f.inputs), sumV(f.outputs)) : 0)), 1e-9);

/** Manancial → Captação → Tratamento → Distribuição → Consumidores, as one line of numbers. */
export function Pipeline({ h }: { h: HydScenarioResult }) {
  const b = h.indicators?.balance;
  if (!b) return null;
  const cap = h.reservoir?.treatment ? h.reservoir.treatment.rawM3 : Object.values(b.sources).reduce((t, x) => t + x.withdrawnM3, 0);
  const st = h.reservoir?.indicators.storage;
  const arrow = <span aria-hidden>→</span>;
  return (
    <div className={r.pipeline}>
      <span>Manancial {st ? <b>{F.hm3(st.initialHm3)} → {F.hm3(st.finalHm3)} hm³</b> : <b>{Object.values(b.sources).length} fonte(s)</b>}</span>{arrow}
      <span>Captação <b>{F.m3(cap)} m³</b></span>{arrow}
      <span>Tratamento {h.reservoir?.treatment?.lossPct ? <b className={r.bad}>−{F.m3(h.reservoir.treatment.lossM3)} m³ (hipótese {num(h.reservoir.treatment.lossPct)}%)</b> : <b className={r.note}>perda não modelada</b>}</span>{arrow}
      <span>Distribuição <b className={r.bad}>−{F.m3(b.leakM3)} m³</b> perdas</span>{arrow}
      <span>Consumidores <b className={r.good}>{F.m3(b.deliveredM3)} m³</b></span>
    </div>
  );
}
