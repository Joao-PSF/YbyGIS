import { useMemo, useState } from 'react';
import w from './water.module.scss';
import { fmtDate as isoDate } from './store';

/** Daily series come as ISO dates; others bring the label ready. */
const fmtDate = (x: string) => (/^\d{4}-/.test(x) ? isoDate(x) : x);

const W = 340;
const H = 150;
const PAD = { l: 44, r: 8, t: 10, b: 22 };

/**
 * Daily series as a line, one variable and one unit per chart. Days without a value break the line and are
 * shaded, so a gap is never drawn as a value (or as zero).
 */
export interface ChartExtra {
  /** second series on the same axis (e.g. required vs delivered), same length as points */
  second?: { values: (number | null)[]; color: string; label: string; dashed?: boolean };
  /** legend name of the main series (shown with `second` or `refLine`) */
  label?: string;
  /** horizontal reference (e.g. operational minimum) */
  refLine?: { value: number; label: string };
  /** indices to shade (e.g. restricted or critical days), with the legend text */
  highlight?: { on: boolean[]; label: string; color?: string };
  /** false: empty values are outside the main series (e.g. shown by `second`), not missing measurements */
  gaps?: boolean;
}

export function SeriesChart({ points, unit, color, kind, second, label, refLine, highlight, gaps = true }: { points: [string, number | null][]; unit: string; color: string; kind: 'line' | 'bar' } & ChartExtra) {
  const [hover, setHover] = useState<number | null>(null);
  const g = useMemo(() => {
    const vals = [...points.map((p) => p[1]), ...(second?.values ?? []), ...(refLine ? [refLine.value] : [])].filter((v): v is number => v != null && Number.isFinite(v));
    if (!vals.length) return null;
    let lo = Math.min(...vals);
    let hi = Math.max(...vals);
    if (kind === 'bar') lo = 0;
    if (hi === lo) hi = lo + 1;
    const n = points.length;
    const x = (i: number) => PAD.l + ((W - PAD.l - PAD.r) * i) / Math.max(n - 1, 1);
    const y = (v: number) => PAD.t + (H - PAD.t - PAD.b) * (1 - (v - lo) / (hi - lo));
    const paths: string[] = [];
    let cur = '';
    const gaps: [number, number][] = [];
    let gapStart: number | null = null;
    points.forEach(([, v], i) => {
      if (v == null) {
        if (cur) paths.push(cur);
        cur = '';
        if (gapStart == null) gapStart = i;
      } else {
        cur += `${cur ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
        if (gapStart != null) gaps.push([gapStart, i - 1]);
        gapStart = null;
      }
    });
    if (cur) paths.push(cur);
    if (gapStart != null) gaps.push([gapStart, n - 1]);
    const ticks = [lo, (lo + hi) / 2, hi];
    let p2 = '';
    second?.values.forEach((v, i) => { if (v != null) p2 += `${p2 && second.values[i - 1] != null ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; });
    return { lo, hi, x, y, paths, gaps, ticks, n, p2 };
  }, [points, kind, second, refLine]);

  if (!g) return <div className={w.chartEmpty}>Sem valores no período</div>;
  const step = (W - PAD.l - PAD.r) / Math.max(g.n - 1, 1);
  const span = g.hi - g.lo;
  const fmt = (v: number) => v.toFixed(span < 0.5 ? 3 : Math.abs(v) >= 100 ? 0 : 1).replace('.', ','); // a small change must not read as the same number
  const h = hover != null ? points[hover] : null;
  const pick = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    setHover(Math.max(0, Math.min(g.n - 1, Math.round((px - PAD.l) / step))));
  };
  return (
    <div className={w.chart}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Série diária em ${unit}`}
        onPointerLeave={() => setHover(null)}
        onPointerMove={pick}
        onPointerDown={pick}
      >
        {highlight?.on.map((on, i) => (on ? <rect key={`h${i}`} x={g.x(i) - step / 2} y={PAD.t} width={Math.max(step, 1)} height={H - PAD.t - PAD.b} fill={highlight.color ?? 'var(--danger)'} opacity={0.14} /> : null))}
        {gaps && g.gaps.map(([a, b]) => (
          <rect key={a} className={w.gap} x={g.x(a) - step / 2} y={PAD.t} width={Math.max(step * (b - a + 1), 1)} height={H - PAD.t - PAD.b} />
        ))}
        {g.ticks.map((t) => (
          <g key={t}>
            <line className={w.grid} x1={PAD.l} x2={W - PAD.r} y1={g.y(t)} y2={g.y(t)} />
            <text className={w.axis} x={PAD.l - 4} y={g.y(t) + 3} textAnchor="end">
              {fmt(t)}
            </text>
          </g>
        ))}
        {kind === 'bar'
          ? points.map(([, v], i) => (v != null && v > 0 ? <rect key={i} x={g.x(i) - Math.max(step * 0.4, 0.5)} y={g.y(v)} width={Math.max(step * 0.8, 1)} height={g.y(0) - g.y(v)} fill={color} /> : null))
          : g.paths.map((d, i) => <path key={i} d={d} fill="none" stroke={color} strokeWidth={1.6} />)}
        {g.p2 && <path d={g.p2} fill="none" stroke={second!.color} strokeWidth={1.4} strokeDasharray={second!.dashed ? '4 3' : undefined} />}
        {refLine && <line x1={PAD.l} x2={W - PAD.r} y1={g.y(refLine.value)} y2={g.y(refLine.value)} stroke="var(--warning)" strokeDasharray="3 3" strokeWidth={1} />}
        <text className={w.axis} x={PAD.l} y={H - 6}>
          {fmtDate(points[0][0])}
        </text>
        <text className={w.axis} x={W - PAD.r} y={H - 6} textAnchor="end">
          {fmtDate(points[points.length - 1][0])}
        </text>
        <text className={w.axis} x={4} y={PAD.t + 2}>
          {unit}
        </text>
        {hover != null && <line className={w.cursor} x1={g.x(hover)} x2={g.x(hover)} y1={PAD.t} y2={H - PAD.b} />}
      </svg>
      <div className={w.chartHover} aria-live="polite">
        {h ? `${fmtDate(h[0])}: ${h[1] == null ? (gaps ? 'sem medição' : second && second.values[hover!] != null ? '' : '—') : `${label ? `${label} ` : ''}${fmt(h[1])} ${unit}`}${second && second.values[hover!] != null ? ` · ${second.label} ${fmt(second.values[hover!]!)} ${unit}` : ''}` : gaps && points.some((p) => p[1] == null) ? 'Passe o mouse sobre o gráfico. Faixas cinza: dias sem medição.' : 'Passe o mouse ou toque no gráfico.'}
      </div>
      {(second || refLine || highlight?.on.some(Boolean)) && (
        <div className={w.chartLegend}>
          <span><i style={{ background: color }} />{label ?? unit}</span>
          {second && <span><i style={{ background: second.color }} />{second.label}</span>}
          {refLine && <span><i style={{ background: 'var(--warning)' }} />{refLine.label}</span>}
          {highlight?.on.some(Boolean) && <span><i style={{ background: highlight.color ?? 'var(--danger)', opacity: 0.4 }} />{highlight.label}</span>}
        </div>
      )}
    </div>
  );
}
