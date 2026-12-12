import { useEffect, useState } from 'react';
import { LoaderCircle } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api } from '../lib/api';
import { Help } from '../components/Help';

interface Metric { n: number; nse: number | null; rmse: number; mae: number; biasPct: number | null }
interface Split { from: string; to: string; months: number; ar1: Metric | null; climatology: Metric | null; persistence: Metric | null }
export interface Forecast {
  station: number; stationName: string | null; river: string | null; variable: string; unit: string; horizonMonths: number;
  series: { from: string; to: string; months: number; yearsWithoutCompleteMonths: number[] };
  rows: { month: string; observed: number; ar1: number | null; climatology: number; persistence: number | null; split: 'treino' | 'validacao' | 'teste' }[];
  splits: Record<'treino' | 'validacao' | 'teste', Split>; chosenModel: 'ar1' | 'climatology';
  verdict: { enough: boolean; testNse: number | null; skillVsClimatology: number; text: string }; method: string; limitations: string[]; source: string;
}
export let lastForecast: Forecast | null = null;
const f2 = (v: number | null | undefined, d = 2) => (v == null ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d, minimumFractionDigits: d }));
const MODEL: Record<string, string> = { ar1: 'AR(1) sazonal', climatology: 'Climatologia', persistence: 'Persistência' };
const SPLIT: Record<string, string> = { treino: 'Treino', validacao: 'Validação', teste: 'Teste' };

/** Simulações › Previsibilidade: retrospective validation of the monthly model on the Açude Pedras Brancas volume (Quixadá/CE). */
export function ForecastView() {
  const [h, setH] = useState(1);
  const [d, setD] = useState<Forecast | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setD(null);
    setError(null);
    api<Forecast>(`/analysis/forecast/pedras-brancas?horizon=${h}`, { timeout: 60000 }).then((x) => ((lastForecast = x), setD(x)), (e) => setError((e as Error).message));
  }, [h]);
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Previsibilidade do Açude Pedras Brancas <span className={ui.faint}>validação retrospectiva</span>{' '}
          <Help title="Série usada" kind="sim">Volume médio mensal do Açude Pedras Brancas (Quixadá/CE, manancial da sede), série diária da ANA — SAR. Cada mês é previsto só com dados até o mês de origem, sem informação futura.</Help></h3>
        <div className={ui.segmented} role="group" aria-label="Horizonte">
          {[1, 2, 3].map((x) => <button key={x} aria-pressed={h === x} onClick={() => setH(x)}>{x} {x > 1 ? 'meses' : 'mês'} à frente</button>)}
        </div>
      </div>
      {error && <div className={s.section}><div className={`${ui.notice} ${ui.warn}`}>{error}</div></div>}
      {!d && !error && <div className={s.section}><span className={ui.faint}><LoaderCircle size={14} className="spin" /> Calculando a validação…</span></div>}
      {d && (
        <>
          <div className={s.section}>
            <div className={`${ui.notice} ${d.verdict.enough && d.chosenModel === 'ar1' ? '' : ui.warn}`}>{d.verdict.text}</div>
            <Chart d={d} />
            <div className={s.kv}><span>Série usada</span><span>{d.series.from} a {d.series.to} · {d.series.months} meses completos</span></div>
            {(['treino', 'validacao', 'teste'] as const).map((k) => <div key={k} className={s.kv}><span>{SPLIT[k]}</span><span>{d.splits[k].from} a {d.splits[k].to} ({d.splits[k].months} meses)</span></div>)}
            <div className={s.kv}><span>Modelo escolhido na validação</span><span>{MODEL[d.chosenModel]}</span></div>
          </div>
          <div className={s.section}>
            <table className={ui.table} style={{ fontSize: 12 }}>
              <thead><tr><th>Período · modelo</th><th style={{ textAlign: 'right' }}>NSE</th><th style={{ textAlign: 'right' }}>RMSE ({d.unit})</th><th style={{ textAlign: 'right' }}>Viés</th></tr></thead>
              <tbody>
                {(['validacao', 'teste'] as const).flatMap((k) => (['ar1', 'climatology', 'persistence'] as const).map((m) => {
                  const x = d.splits[k][m];
                  return <tr key={k + m} style={{ fontWeight: k === 'teste' && m === d.chosenModel ? 700 : undefined }}><td>{SPLIT[k]} · {MODEL[m]}</td><td style={{ textAlign: 'right' }}>{f2(x?.nse)}</td><td style={{ textAlign: 'right' }}>{f2(x?.rmse, 0)}</td><td style={{ textAlign: 'right' }}>{x?.biasPct == null ? '—' : `${f2(x.biasPct, 1)}%`}</td></tr>;
                }))}
              </tbody>
            </table>
            <p className={w.small} style={{ margin: 0 }}>NSE: 1 é perfeito; 0 equivale a prever a média; negativo é pior que a média. Teste nunca usado para escolher o modelo.</p>
          </div>
          <div className={s.section}>
            <details>
              <summary className={w.small}>Método</summary>
              <p className={w.small} style={{ whiteSpace: 'pre-wrap' }}>{d.method}</p>
            </details>
            <strong style={{ fontSize: 13 }}>Limitações</strong>
            <ul className={w.small} style={{ margin: 0, paddingLeft: 18 }}>{d.limitations.map((x) => <li key={x}>{x}</li>)}</ul>
            <p className={w.small} style={{ margin: 0 }}>Fonte: {d.source}.</p>
          </div>
        </>
      )}
    </>
  );
}

/** Observed vs predicted monthly values over validation and test (SVG, no chart library). */
function Chart({ d }: { d: Forecast }) {
  const rows = d.rows.filter((r) => r.split !== 'treino');
  const W = 360;
  const H = 170;
  const pad = { l: 34, r: 6, t: 8, b: 18 };
  const max = Math.max(...rows.map((r) => Math.max(r.observed, r.ar1 ?? 0, r.climatology)));
  const x = (i: number) => pad.l + (i / (rows.length - 1)) * (W - pad.l - pad.r);
  const y = (v: number) => H - pad.b - (v / max) * (H - pad.t - pad.b);
  const path = (k: 'observed' | 'ar1' | 'climatology') => rows.map((r, i) => (r[k] == null ? '' : `${i && rows[i - 1][k] != null ? 'L' : 'M'}${x(i).toFixed(1)},${y(r[k] as number).toFixed(1)}`)).join('');
  const testStart = rows.findIndex((r) => r.split === 'teste');
  return (
    <figure style={{ margin: 0 }}>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Valores observados e previstos">
        <rect x={x(testStart)} y={pad.t} width={W - pad.r - x(testStart)} height={H - pad.t - pad.b} fill="var(--accent-soft)" opacity={0.5} />
        <text x={x(testStart) + 4} y={pad.t + 10} fontSize={9} fill="var(--text-muted)">teste</text>
        <text x={pad.l + 4} y={pad.t + 10} fontSize={9} fill="var(--text-muted)">validação</text>
        {[0, 0.5, 1].map((f) => <g key={f}><line x1={pad.l} x2={W - pad.r} y1={y(max * f)} y2={y(max * f)} stroke="var(--border)" /><text x={2} y={y(max * f) + 3} fontSize={9} fill="var(--text-muted)">{Math.round(max * f)}</text></g>)}
        <path d={path('climatology')} fill="none" stroke="#94a3b8" strokeWidth={1} strokeDasharray="3 2" />
        <path d={path('observed')} fill="none" stroke="#0f172a" strokeWidth={1.2} />
        <path d={path('ar1')} fill="none" stroke="#2563eb" strokeWidth={1.2} />
        <text x={pad.l} y={H - 4} fontSize={9} fill="var(--text-muted)">{rows[0].month}</text>
        <text x={W - pad.r} y={H - 4} fontSize={9} fill="var(--text-muted)" textAnchor="end">{rows[rows.length - 1].month}</text>
      </svg>
      <figcaption className={w.legend}>
        <span><i style={{ background: '#0f172a' }} /> observado</span>
        <span><i style={{ background: '#2563eb' }} /> AR(1) previsto</span>
        <span><i style={{ background: '#94a3b8' }} /> climatologia</span>
        <span>{d.unit}</span>
      </figcaption>
    </figure>
  );
}
