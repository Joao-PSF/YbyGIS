import { useEffect, useState } from 'react';
import { LoaderCircle } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api } from '../lib/api';
import { toast } from '../store';
import { Help } from '../components/Help';
import { SeriesChart } from '../water/Chart';
import type { SimBody } from './study';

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
type Hydro = NonNullable<SimBody['hydro']>;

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

const MODES: [string, string][] = [['', 'Sem condição hidrológica (capacidades da seção 4)'], ['historico', 'Histórico observado (série diária)'], ['cenario', 'Cenário manual de estiagem'], ['projecao', 'Projeção estatística (AR(1) mensal)']];

/** Simulation editor: hydrological condition of the intake, its daily availability and the conversion rule. */
export function HydroCondition({ p, set, dur }: { p: SimBody; set: (patch: Partial<SimBody>) => void; dur: number }) {
  const h = p.hydro;
  const [prof, setProf] = useState<HydroProfile | null>(null);
  const [ser, setSer] = useState<HydroSeries | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<HydroProfile>('/hydro/demo-captacao-0/profile').then(setProf, () => null);
  }, []);
  const up = (patch: Partial<Hydro>) => (setSer(null), set({ hydro: { ...(h ?? { asset: 'demo-captacao-0', mode: 'historico' }), ...patch } as Hydro }));
  const rule = h?.rule ?? { i_full: 1, i_min: 0.6, f_min: 0.5, max_share: 0.2 };
  const num = (v: string) => (v.trim() === '' ? undefined : Number(v.replace(',', '.')));
  async function preview() {
    if (!h) return;
    setBusy(true);
    try {
      setSer(await api<HydroSeries>('/hydro/series', { method: 'POST', json: { ...h, days: Math.max(1, dur / 24) } }));
    } catch (e) {
      toast((e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  }
  const field = (label: string, unit: string, v: number | undefined, f: (x: number | undefined) => void) => (
    <label className={ui.field}><span>{label} <span className={ui.faint}>({unit})</span></span><input className={ui.input} inputMode="decimal" value={v ?? ''} onChange={(e) => f(num(e.target.value))} /></label>
  );
  return (
    <>
      <strong style={{ fontSize: 13 }}>Condição hidrológica do manancial <Help title="Da hidrologia ao EPANET">Dados hidrológicos → condição do manancial (Q/Q95 da estação relacionada) → disponibilidade da captação pela regra-hipótese → limite da válvula de controle de vazão da captação no EPANET, um valor por dia. A capacidade nunca passa da capacidade operacional nem da outorga cadastradas. Trocar a fonte de dados não muda nenhum outro parâmetro do cenário.</Help></strong>
      <label className={ui.field}><span>Fonte da condição</span>
        <select className={ui.select} value={h?.mode ?? ''} onChange={(e) => (e.target.value ? up({ mode: e.target.value as Hydro['mode'] }) : (setSer(null), set({ hydro: null })))}>
          {MODES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      {h && prof?.gauge && <span className={ui.faint} style={{ fontSize: 12 }}>Estação {prof.gauge.code} {prof.gauge.name}: {prof.gauge.use}. Q95 da série: {n(prof.reference?.q95M3s, 1)} m³/s.</span>}
      {h?.mode === 'historico' && (
        <div className={w.form}>
          <label className={ui.field}><span>Primeiro dia</span><input className={ui.input} type="date" min={prof?.gauge?.from ?? undefined} max={prof?.gauge?.to ?? undefined} value={h.start ?? ''} onChange={(e) => up({ start: e.target.value })} /></label>
          <label className={ui.field}><span>Estiagens da série (menor média de 30 dias)</span>
            <select className={ui.select} value="" onChange={(e) => e.target.value && up({ start: e.target.value })}>
              <option value="">escolher…</option>
              {prof?.droughts?.map((d) => <option key={d.start} value={d.start}>{d.year}: desde {new Date(d.start + 'T12:00').toLocaleDateString('pt-BR')} · {n(d.meanM3s, 1)} m³/s</option>)}
            </select>
          </label>
        </div>
      )}
      {h?.mode === 'cenario' && (
        <div className={w.form}>
          {field('Condição inicial', '× Q95', h.start_index ?? 1.3, (v) => up({ start_index: v }))}
          {field('Condição mínima', '× Q95', h.min_index ?? 0.5, (v) => up({ min_index: v }))}
          {field('Dias de redução', 'dias', h.decline_days ?? 3, (v) => up({ decline_days: v }))}
          {field('Dias em vazão baixa', 'dias', h.low_days ?? 2, (v) => up({ low_days: v }))}
          {field('Dias de recuperação', 'dias', h.recovery_days ?? 2, (v) => up({ recovery_days: v }))}
          {field('Condição final', '× Q95', h.end_index ?? 1, (v) => up({ end_index: v }))}
        </div>
      )}
      {h?.mode === 'projecao' && <span className={ui.faint} style={{ fontSize: 12 }}>Médias mensais projetadas a partir do último mês armazenado (2023-05), validadas só retrospectivamente (Simulações › Previsibilidade).</span>}
      {h && (
        <details>
          <summary style={{ fontSize: 12, cursor: 'pointer' }}>Regra de disponibilidade (hipótese editável)</summary>
          <div className={w.form}>
            {field('Plena a partir de', '× Q95', rule.i_full, (v) => up({ rule: { ...rule, i_full: v ?? 1 } }))}
            {field('Mínima abaixo de', '× Q95', rule.i_min, (v) => up({ rule: { ...rule, i_min: v ?? 0.6 } }))}
            {field('Fração mínima', '0–1', rule.f_min, (v) => up({ rule: { ...rule, f_min: v ?? 0.5 } }))}
            {field('Retirada máxima', 'fração da vazão estimada', rule.max_share, (v) => up({ rule: { ...rule, max_share: v ?? 0.2 } }))}
          </div>
        </details>
      )}
      {h && <button type="button" className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={preview} disabled={busy}>{busy && <LoaderCircle size={14} className="spin" />} Ver disponibilidade considerada</button>}
      {ser && (
        <div className={w.rows} style={{ gap: 4 }}>
          <SeriesChart kind="bar" unit="L/s" color="#0891b2" points={ser.days.map((d) => [String(d.date), d.availabilityLs] as [string, number])} />
          <table className={ui.table} style={{ fontSize: 11 }}>
            <thead><tr><th>Dia</th><th style={{ textAlign: 'right' }}>Vazão estação</th><th style={{ textAlign: 'right' }}>Q/Q95</th><th style={{ textAlign: 'right' }}>Disponível</th><th>Limitado por</th></tr></thead>
            <tbody>{ser.days.slice(0, 10).map((d) => <tr key={d.day}><td>{d.date}</td><td style={{ textAlign: 'right' }}>{d.gaugeFlowM3s == null ? 'lacuna' : `${n(d.gaugeFlowM3s, 1)} m³/s`}</td><td style={{ textAlign: 'right' }}>{n(d.index, 2)}</td><td style={{ textAlign: 'right' }}>{n(d.availabilityLs, 0)} L/s</td><td>{d.limitedBy}</td></tr>)}</tbody>
          </table>
          {ser.days.length > 10 && <span className={ui.faint} style={{ fontSize: 11 }}>… mais {ser.days.length - 10} dia(s) no gráfico.</span>}
          <span className={ui.faint} style={{ fontSize: 12 }}>Confiabilidade: {ser.confidence}. {ser.gaps.length ? `Lacunas: ${ser.gaps.length} dia(s).` : ''} {ser.projection?.warning ?? ''}</span>
          {ser.notes.map((x) => <span key={x} className={ui.faint} style={{ fontSize: 11 }}>{x}</span>)}
        </div>
      )}
    </>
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
