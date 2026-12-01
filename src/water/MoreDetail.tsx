import { useEffect, useRef, useState } from 'react';
import { CircleAlert, FileUp, LoaderCircle, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from './water.module.scss';
import { api } from '../lib/api';
import { mapRef } from '../map/controller';
import { toast } from '../store';
import { SeriesChart } from './Chart';
import { fmtDate, useWater } from './store';
import { useDraggable } from '../lib/useDraggable';
import { AssetCard } from '../modules/AssetCard';

const num = (v: unknown, d = 1) => (v == null || v === '' ? '—' : typeof v === 'number' ? v.toLocaleString('pt-BR', { maximumFractionDigits: d }) : String(v));

export function Panel({ title, subtitle, children, onClose }: { title: string; subtitle?: React.ReactNode; children: React.ReactNode; onClose?: () => void }) {
  const d = useDraggable<HTMLElement>('ficha');
  return (
    <section ref={d.ref} className={`${ui.panel} ${s.rightPanel}`} aria-label={title} style={{ maxHeight: 'calc(100% - 110px)', ...d.style }} onPointerDownCapture={d.front}>
      <header className={ui.panelHeader} {...d.handle}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 className={ui.panelTitle}>{title}</h2>
          {subtitle && <span className={ui.faint}>{subtitle}</span>}
        </div>
        <button className={ui.iconBtn} onClick={() => (onClose ? onClose() : useWater.setState({ selection: null }))} aria-label="Fechar"><X size={18} /></button>
      </header>
      <div className={ui.panelBody}>{children}</div>
    </section>
  );
}

export function Kv({ rows }: { rows: [string, React.ReactNode][] }) {
  return <div>{rows.filter(([, v]) => v !== undefined).map(([k, v]) => <div key={k} className={s.kv}><span>{k}</span><span>{v}</span></div>)}</div>;
}

function useGet<T>(path: string | null, deps: unknown[] = []) {
  const [st, set] = useState<{ data?: T; error?: string }>({});
  const load = () => path && api<T>(path, { timeout: 60000 }).then((data) => set({ data }), (e) => set({ error: (e as Error).message }));
  useEffect(() => {
    set({});
    load();
  }, [path, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps
  return { ...st, load };
}

interface Well {
  id: string; origin: string; name: string | null; municipality: string | null; uf: string | null; nature: string | null; situation: string | null; use: string | null;
  aquifer: string | null; depth_m: number | null; static_level_m: number | null; dynamic_level_m: number | null; specific_flow: number | null; test_flow_m3h: number | null;
  granted_flow_m3h: number | null; drilled_at: string | null; rimas: boolean; synthetic: boolean; extra: Record<string, unknown> | null; lon: number; lat: number;
  units: { name: string; domain: string; potential: string }[]; levels: { count: number; valid: number; first: string | null; last: string | null; lastValue: number | null; points: [string, number | null][] };
  note: string; sources: { id: string; institution: string; name: string; url: string | null }[];
}

export function WellPanel({ id }: { id: string }) {
  const [rev, setRev] = useState(0);
  const { data: wl, error } = useGet<Well>(`/ground/wells/${encodeURIComponent(id)}`, [rev]);
  const ref = useRef<HTMLInputElement>(null);
  async function upload(f: File) {
    const fd = new FormData();
    fd.append('file', f);
    try {
      const r = await api<{ rows: number; valid: number }>(`/ground/wells/${encodeURIComponent(id)}/levels`, { method: 'POST', body: fd });
      toast(`${r.rows} datas importadas (${r.valid} com nível).`);
      setRev((x) => x + 1);
    } catch (e) {
      toast((e as Error).message, 'erro');
    }
  }
  if (error) return <Panel title="Poço"><div className={s.section}><div className={`${ui.notice} ${ui.warn}`}>{error}</div></div></Panel>;
  if (!wl) return <Panel title="Poço"><div className={s.section}><LoaderCircle size={14} className="spin" /></div></Panel>;
  const origin = { siagas: 'SIAGAS (SGB)', rimas: 'RIMAS (SGB) — poço de monitoramento', proprio: 'Cadastro próprio' }[wl.origin] ?? wl.origin;
  const nature = wl.synthetic ? 'demonstrativo (gerado pelo YbyGIS, não é medição)'
    : wl.origin === 'rimas' ? 'observado — monitoramento contínuo do SGB'
    : wl.origin === 'siagas' ? 'observado — valores do cadastro, medidos uma vez na construção/teste do poço (sem monitoramento)'
    : 'informado pelo usuário (cadastro próprio)';
  return (
    <Panel title={wl.name || wl.id} subtitle={<>{origin}{wl.synthetic ? ' · DEMONSTRATIVO' : ''}</>}>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Identificação</h3>
        <Kv rows={[['Tipo de dado', nature], ['Código', wl.id], ['Município', [wl.municipality, wl.uf].filter(Boolean).join(' — ') || '—'], ['Coordenadas', `${num(wl.lat, 5)}, ${num(wl.lon, 5)}`],
          ['Natureza', wl.nature || '—'], ['Situação (cadastro)', wl.situation || 'não informada'], ['Uso da água', wl.use || '—'], ['Perfuração', fmtDate(wl.drilled_at)]]} />
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Construção e testes</h3>
        <Kv rows={[['Profundidade', wl.depth_m != null ? `${num(wl.depth_m)} m` : '—'], ['Nível estático', wl.static_level_m != null ? `${num(wl.static_level_m, 2)} m` : '—'],
          ['Nível dinâmico', wl.dynamic_level_m != null ? `${num(wl.dynamic_level_m, 2)} m` : '—'], ['Vazão específica', wl.specific_flow != null ? `${num(wl.specific_flow, 3)} m³/h/m` : '—'],
          ['Vazão de teste', wl.test_flow_m3h != null ? `${num(wl.test_flow_m3h, 2)} m³/h` : '—'], ['Vazão outorgada', wl.granted_flow_m3h != null ? `${num(wl.granted_flow_m3h, 2)} m³/h` : '—'],
          ...Object.entries(wl.extra ?? {}).map(([k, v]) => [k.replace(/^(num|str)_/, '').replace(/_/g, ' '), num(v, 3)] as [string, string])]} />
        <p className={w.small} style={{ margin: 0 }}>{wl.note}</p>
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Aquífero / domínio hidrogeológico</h3>
        {wl.aquifer && <Kv rows={[['Aquífero (cadastro)', wl.aquifer]]} />}
        {wl.units.map((u) => <Kv key={u.name} rows={[['Domínio (SGB, mapeamento regional)', `${u.name} — ${u.domain}`], ['Potencialidade', u.potential?.trim() || 'não informada']]} />)}
        {!wl.aquifer && !wl.units.length && <span className={ui.faint}>Não identificado.</span>}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Nível da água</h3>
        {wl.levels.valid ? (
          <>
            <SeriesChart points={wl.levels.points} unit="m" color="#f97316" kind="line" />
            <Kv rows={[['Último registro', `${num(wl.levels.lastValue, 2)} m em ${fmtDate(wl.levels.last)}`], ['Medições', `${wl.levels.valid} de ${wl.levels.count} datas`]]} />
          </>
        ) : (
          <div className={ui.notice}>Sem série de nível armazenada. O RIMAS não tem API pública: exporte a série no RIMASWeb (ou use o monitoramento próprio) e importe um CSV com colunas data e nível.</div>
        )}
        <input ref={ref} type="file" accept=".csv,.txt" hidden onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
        <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => ref.current?.click()}><FileUp size={15} /> Importar série de nível</button>
      </div>
      <div className={s.section}>
        {wl.sources.map((x) => <p key={x.id} className={w.small} style={{ margin: 0 }}><strong>{x.institution}</strong> — {x.url ? <a href={x.url} target="_blank" rel="noreferrer">{x.name}</a> : x.name}</p>)}
      </div>
    </Panel>
  );
}

interface Unit { id: number; name: string; domain: string; subdomain: string; potential: string; areaKm2: number; bbox: [number, number, number, number]; states: string[]; basins: { code: string; name: string; km2: number }[]; wells: { count: number; monitored: number; meanDepthM: number | null }; note: string }

export function UnitPanel({ id }: { id: number }) {
  const { data: u, error } = useGet<Unit>(`/ground/units/${id}`);
  const [bal, setBal] = useState<Balance | null>(null);
  const scope = `unit:${id}`;
  useEffect(() => {
    api<Balance>(`/ground/balance?scope=${scope}`).then(setBal, () => {});
  }, [scope]);
  if (error) return <Panel title="Unidade hidrogeológica"><div className={s.section}><div className={`${ui.notice} ${ui.warn}`}>{error}</div></div></Panel>;
  if (!u) return <Panel title="Unidade hidrogeológica"><div className={s.section}><LoaderCircle size={14} className="spin" /></div></Panel>;
  return (
    <Panel title={u.name} subtitle={<>Domínio hidrogeológico · SGB</>}>
      <div className={s.section}>
        <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => mapRef.map?.fitBounds(u.bbox, { padding: 40 })}>Extensão completa</button>
        <Kv rows={[['Domínio', u.domain], ['Subdomínio', u.subdomain || '—'], ['Potencialidade', u.potential?.trim() || 'não informada'], ['Área', `${Math.round(u.areaKm2).toLocaleString('pt-BR')} km²`],
          ['Estados', u.states.join(', ')], ['Poços cadastrados', `${u.wells.count.toLocaleString('pt-BR')} (${u.wells.monitored} monitorados)`],
          ['Profundidade média', u.wells.meanDepthM ? `${num(u.wells.meanDepthM)} m` : '—']]} />
        {u.basins.length > 0 && <p className={w.small} style={{ margin: 0 }}>Bacias (nível 2): {u.basins.map((b) => `${b.name} (${b.km2.toLocaleString('pt-BR')} km²)`).join(' · ')}</p>}
        <p className={w.small} style={{ margin: 0 }}>{u.note}</p>
      </div>
      {bal && <BalanceView scope={scope} bal={bal} onChange={setBal} />}
    </Panel>
  );
}

export interface Balance {
  components: { id: number; component: string; value: number; unit: string; reference: string; hypothetical: boolean }[];
  labels: Record<string, string>; note: string;
  result: { status: string; label: string; missing?: string[]; inflow?: number; outflow?: number; deltaStorage?: number; hypothetical: boolean; unit?: string };
}

export function BalanceView({ scope, bal, onChange }: { scope: string; bal: Balance; onChange: (b: Balance) => void }) {
  const [form, setForm] = useState({ component: 'recarga', value: '', reference: '', hypothetical: false });
  async function add() {
    const v = Number(form.value.replace(',', '.'));
    if (!Number.isFinite(v) || form.reference.trim().length < 3) return toast('Informe o valor e a referência do estudo (ou marque como hipotético).', 'erro');
    try {
      onChange(await api<Balance>('/ground/balance/components', { method: 'POST', json: { scope, component: form.component, value: v, reference: form.reference, hypothetical: form.hypothetical } }));
      setForm({ ...form, value: '', reference: '' });
    } catch (e) {
      toast((e as Error).message, 'erro');
    }
  }
  const r = bal.result;
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Disponibilidade e balanço subterrâneo</h3>
      <div className={r.status === 'calculado' ? ui.notice : `${ui.notice} ${ui.warn}`} style={{ flexDirection: 'column' }}>
        <strong>{r.label}{r.hypothetical ? ' — HIPOTÉTICO (inclui valores simulados)' : ''}</strong>
        {r.status === 'calculado' ? (
          <span>Entradas {num(r.inflow)} − saídas {num(r.outflow)} = ΔS {num(r.deltaStorage)} {r.unit}</span>
        ) : (
          <span>Faltam: {r.missing?.join(', ')}</span>
        )}
      </div>
      {bal.components.map((c) => (
        <div key={c.id} className={s.kv}><span>{bal.labels[c.component]}</span><span>{num(c.value, 2)} {c.unit}<br /><span className={ui.faint}>{c.hypothetical ? 'hipotético · ' : ''}{c.reference}</span></span></div>
      ))}
      <div className={w.form}>
        <label className={`${ui.field} ${w.full}`}><span>Componente</span>
          <select className={ui.select} value={form.component} onChange={(e) => setForm({ ...form, component: e.target.value })}>
            {Object.entries(bal.labels).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className={ui.field}><span>Valor (hm³/ano)</span><input className={ui.input} value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} /></label>
        <label className={ui.field}><span>Referência</span><input className={ui.input} value={form.reference} placeholder="estudo, autor, ano" onChange={(e) => setForm({ ...form, reference: e.target.value })} /></label>
        <label className={`${ui.row} ${w.full}`} style={{ gap: 6, fontSize: 13 }}><input type="checkbox" checked={form.hypothetical} onChange={(e) => setForm({ ...form, hypothetical: e.target.checked })} /> Valor hipotético (simulação)</label>
        <button className={`${ui.btn} ${ui.sm} ${w.full}`} onClick={add}>Adicionar componente</button>
      </div>
      <p className={w.small} style={{ margin: 0 }}>{bal.note}</p>
    </div>
  );
}

const ASSET_LABEL: Record<string, string> = { captacao: 'Captação', eta: 'Estação de tratamento', reservatorio: 'Reservatório', rede: 'Rede de distribuição', adutora: 'Adutora',
  setor: 'Setor de abastecimento', valvula: 'Válvula', hidrometro: 'Hidrômetro', vazamento: 'Ocorrência: vazamento', rompimento: 'Ocorrência: rompimento', manutencao: 'Ocorrência: manutenção',
  baixa_pressao: 'Ocorrência: baixa pressão', falta_agua: 'Ocorrência: falta de água', outro: 'Outro' };

export function AssetPanel({ props }: { props: Record<string, unknown> }) {
  // registered assets open their individual card; computed results (leak priority, priority areas) keep this view
  if (props.id && typeof props.layer === 'string' && /^w-(assets|study)/.test(props.layer)) return <AssetCard id={String(props.id)} />;
  const p = { ...props };
  const explain = typeof p.explain === 'string' ? JSON.parse(p.explain as string) : p.explain;
  const hidden = new Set(['layer', 'explain', 'unknown', 'id', 'synthetic', 'aviso', 'kind', 'name']);
  const title = (p.name as string) || ASSET_LABEL[p.kind as string] || 'Ativo';
  return (
    <Panel title={title} subtitle={<>{ASSET_LABEL[p.kind as string] ?? (p.score != null ? 'Prioridade de inspeção' : '')}{p.synthetic ? ' · DEMONSTRATIVO' : ''}</>}>
      {p.synthetic === true && <div className={s.section}><div className={`${ui.notice} ${ui.warn}`}><CircleAlert size={16} /> {String(p.aviso ?? 'Dado demonstrativo (simulado).')}</div></div>}
      <div className={s.section}>
        <Kv rows={Object.entries(p).filter(([k, v]) => !hidden.has(k) && v != null && v !== '').map(([k, v]) => [k.replace(/_/g, ' '), num(v, 2)])} />
        {explain && (
          <>
            <strong style={{ fontSize: 13 }}>Composição do escore (0-100 por critério)</strong>
            <Kv rows={Object.entries(explain as Record<string, number>).map(([k, v]) => [k, String(v)])} />
            {p.unknown && String(p.unknown) !== '[]' && <p className={w.small} style={{ margin: 0 }}>Critérios sem dado (fora do cálculo): {String(p.unknown)}</p>}
            <p className={w.small} style={{ margin: 0 }}>Prioridade de inspeção não é diagnóstico: o trecho não está necessariamente vazando.</p>
          </>
        )}
      </div>
    </Panel>
  );
}

interface Identify { available: boolean; label?: string; institution?: string; features?: Record<string, unknown>[]; note: string; error?: string; service?: string }

export function RemotePanel({ layer, lon, lat }: { layer: string; lon: number; lat: number }) {
  const { data, error } = useGet<Identify>(`/remote/${layer}/identify?lon=${lon}&lat=${lat}`);
  return (
    <Panel title={data?.label ?? 'Camada oficial'} subtitle={`${lat.toFixed(4)}, ${lon.toFixed(4)}`}>
      <div className={s.section}>
        {error ? <div className={`${ui.notice} ${ui.warn}`}>{error}</div> : !data ? <LoaderCircle size={14} className="spin" /> : !data.available ? (
          <div className={`${ui.notice} ${ui.warn}`}>{data.error}</div>
        ) : !data.features?.length ? (
          <div className={ui.notice}>Nenhuma feição da camada neste ponto (fora da área mapeada pela instituição).</div>
        ) : (
          data.features.map((f, i) => <Kv key={i} rows={Object.entries(f).slice(0, 18).map(([k, v]) => [k, num(v, 3)])} />)
        )}
        {data && <p className={w.small} style={{ margin: 0 }}><strong>{data.institution}</strong> — {data.note}</p>}
        {data?.service && <a className={w.small} href={data.service} target="_blank" rel="noreferrer">Serviço oficial</a>}
      </div>
    </Panel>
  );
}
