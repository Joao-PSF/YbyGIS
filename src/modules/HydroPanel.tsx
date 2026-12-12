import { useEffect, useState } from 'react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api } from '../lib/api';
import { Help } from '../components/Help';
import { SeriesChart } from '../water/Chart';

const n = (v: number | null | undefined, d = 1) => (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));

export interface HydroProfile {
  asset: { id: string; name: string; synthetic: boolean };
  source: { name: string | null; bho: { cobacia?: string; trecho?: { name?: string; areaUpstreamKm2?: number } } };
  limits: { key: string; label: string; ls: number | null; origin: string; missing: boolean }[];
  gauges: { code: number; name: string; river: string; distanceKm: number; relation: { kind: string; label: string }; areaRatio: number | null; from: string | null; to: string | null; usable: boolean; use: string }[];
  gauge: HydroProfile['gauges'][number] | null;
  reference: { station: number; q95M3s: number; q90M3s: number; medianM3s: number; days: number; label: string } | null;
  national: { q95M3s: number | null; note: string } | null;
  quality: string[]; method: string; droughts?: { year: number; start: string; meanM3s: number; window: number }[];
}
export interface HydroSeries {
  mode: string; station: number; q95M3s: number; baseLs: number; confidence: string; gaps: string[]; notes: string[];
  projection: { lastObserved: string; warning: string; months: { month: string; qM3s: number }[] } | null;
  days: { day: number; date: string; gaugeFlowM3s: number | null; index: number | null; intakeFlowEstM3s: number | null; fraction: number | null; availabilityLs: number; limitedBy: string; gap: boolean }[];
}

/** Availability card of a surface intake (asset card and simulation editor). */
export function IntakeAvailability({ assetId, compact = false }: { assetId: string; compact?: boolean }) {
  const [p, setP] = useState<HydroProfile | null>(null);
  useEffect(() => {
    api<HydroProfile>(`/hydro/${assetId}/profile`).then(setP, () => setP(null));
  }, [assetId]);
  if (!p) return null;
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Disponibilidade hídrica <Help title="Conceitos e método">{p.method}</Help></h3>
      <div className={s.kv}><span>Manancial</span><span>{p.source.name ?? '—'}{p.source.bho.trecho?.areaUpstreamKm2 ? ` · trecho BHO ${p.source.bho.trecho.name ?? ''}, ${n(p.source.bho.trecho.areaUpstreamKm2, 0)} km² a montante` : ''}</span></div>
      {p.limits.map((l) => (
        <div key={l.key} className={s.kv}><span>{l.label}</span><span>{l.ls != null ? `${n(l.ls, 0)} L/s · ` : ''}<span className={ui.faint}>{l.missing ? 'NÃO DISPONÍVEL — ' : ''}{l.origin}</span></span></div>
      ))}
      {p.gauge ? (
        <div className={s.kv}><span>Série vinculada</span><span>{p.gauge.code} {p.gauge.name} ({p.gauge.river}) · {p.gauge.relation.label} · área {n((p.gauge.areaRatio ?? 0) * 100, 1)}% da estação · {p.gauge.from} a {p.gauge.to} · <b>{p.gauge.use}</b></span></div>
      ) : <div className={`${ui.notice} ${ui.warn}`}>Nenhuma estação com relação hidrológica justificável: use cenários hidrológicos manuais.</div>}
      {p.reference && <div className={s.kv}><span>Vazão de referência (estação)</span><span>Q95 {n(p.reference.q95M3s, 1)} · Q90 {n(p.reference.q90M3s, 1)} · mediana {n(p.reference.medianM3s, 1)} m³/s <span className={ui.faint}>({p.reference.label})</span></span></div>}
      {p.national?.q95M3s != null && <div className={s.kv}><span>Q95 nacional (ANA)</span><span>{n(p.national.q95M3s, 1)} m³/s <span className={ui.faint}>{p.national.note}</span></span></div>}
      {!compact && <ul className={w.small} style={{ margin: 0, paddingLeft: 16 }}>{p.quality.map((q) => <li key={q}>{q}</li>)}</ul>}
    </div>
  );
}

export interface SourceStress {
  name: string; kind: string; meanLs: number; peakLs: number; volumeM3: number; capacityLs: number | null; authorizedLs: number | null; limitLs: number | null; utilizationPct: number | null;
  missing: string[]; hydro: { minLs: number; meanLs: number; limitedDays: number; station: number; mode: string; confidence: string; gaps: string[] } | null;
  classes: { code: string; label: string }[]; impact: string;
}

/** Results: how the run solicited each source (withdrawal, limits, hydrological condition, stress classes). */
export function SourcesResult({ sources, hydro }: { sources: Record<string, SourceStress>; hydro?: HydroSeries | null }) {
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Mananciais e captações <Help title="Classes de pressão sobre as fontes">Estresse operacional: fonte perto da capacidade cadastrada. Restrição hídrica: retirada limitada pela condição do manancial. Risco ambiental potencial: situação que pede avaliação (vazão remanescente, rebaixamento). Impacto ambiental quantificado: só com modelo e dados apropriados — não é calculado aqui.</Help></h3>
      {hydro && <SeriesChart kind="bar" unit="L/s" color="#0891b2" points={hydro.days.map((d) => [String(d.date), d.availabilityLs] as [string, number])} />}
      {hydro && <span className={ui.faint} style={{ fontSize: 12 }}>Disponibilidade da captação considerada, por dia ({hydro.mode === 'historico' ? 'histórico observado' : hydro.mode === 'cenario' ? 'cenário manual' : 'projeção estatística'}; {hydro.confidence}).</span>}
      <table className={ui.table} style={{ fontSize: 12 }}>
        <thead><tr><th>Fonte</th><th style={{ textAlign: 'right' }}>Média</th><th style={{ textAlign: 'right' }}>Pico</th><th style={{ textAlign: 'right' }}>Volume</th><th style={{ textAlign: 'right' }}>Limite</th><th style={{ textAlign: 'right' }}>Uso</th></tr></thead>
        <tbody>{Object.entries(sources).map(([id, x]) => (
          <tr key={id} title={[...x.classes.map((c) => c.label), x.missing.length ? `Sem: ${x.missing.join(', ')}` : ''].filter(Boolean).join('\n')}>
            <td>{x.name.replace(/ \(demonstrativ[oa]\)| \(projeto demonstrativo\)/, '')}</td><td style={{ textAlign: 'right' }}>{n(x.meanLs, 0)} L/s</td><td style={{ textAlign: 'right' }}>{n(x.peakLs, 0)}</td>
            <td style={{ textAlign: 'right' }}>{n(x.volumeM3, 0)} m³</td><td style={{ textAlign: 'right' }}>{n(x.limitLs, 0)}{x.hydro ? ` (hidro mín. ${n(x.hydro.minLs, 0)})` : ''}</td><td style={{ textAlign: 'right' }}>{x.utilizationPct == null ? '—' : `${n(x.utilizationPct, 0)}%`}</td></tr>
        ))}</tbody>
      </table>
      {Object.values(sources).flatMap((x) => x.classes.map((c) => <div key={x.name + c.label} className={w.small}><b>{x.name.split(' — ')[0]}:</b> {c.label}</div>))}
      {Object.values(sources).some((x) => x.missing.length) && <div className={w.small}>Dados ausentes: {Object.values(sources).filter((x) => x.missing.length).map((x) => `${x.name.split(' — ')[0]} (${x.missing.join(', ')})`).join('; ')}.</div>}
      <span className={ui.faint} style={{ fontSize: 11 }}>Impacto ambiental quantificado: não calculado (sem modelo do rio ou do aquífero); não se afirma dano ambiental nem rebaixamento.</span>
    </div>
  );
}
