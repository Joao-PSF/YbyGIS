import { useEffect, useRef, useState } from 'react';
import { Factory, FileUp, LoaderCircle, X } from 'lucide-react';
import type { FeatureCollection } from 'geojson';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api } from '../lib/api';
import { fitGeometry, mapRef } from '../map/controller';
import { toast, useUI, useWorkspace } from '../store';
import { showResult } from '../water/layers';
import { useWater } from '../water/store';
import { useDraggable } from '../lib/useDraggable';
import { AssetsCatalog } from './AssetsPanel';

type Tab = 'cadastro' | 'perdas' | 'comercial';
const fmt = (v: number | null | undefined, d = 0) => (v == null ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));

export function OpsPanel() {
  const [tab, setTab] = useState<Tab>('cadastro');
  const drag = useDraggable<HTMLElement>('painel-ativos');
  return (
    <section ref={drag.ref} className={`${ui.panel} ${s.leftPanel}`} aria-label="Ativos" style={{ width: 420, ...drag.style }}>
      <header className={ui.panelHeader} {...drag.handle}>
        <Factory size={18} color="var(--accent)" />
        <h2 className={ui.panelTitle}>Ativos</h2>
        <button className={ui.iconBtn} onClick={() => useUI.setState({ panel: null })} aria-label="Fechar"><X size={18} /></button>
      </header>
      <div style={{ padding: '10px 12px 0' }}>
        <div className={ui.segmented} style={{ width: '100%' }}>
          {([['cadastro', 'Cadastro'], ['perdas', 'Perdas físicas'], ['comercial', 'Comercial']] as [Tab, string][]).map(([k, l]) => (
            <button key={k} aria-pressed={tab === k} onClick={() => setTab(k)} style={{ flex: 1, justifyContent: 'center', padding: '0 4px' }}>{l}</button>
          ))}
        </div>
      </div>
      <div className={ui.panelBody}>
        {tab === 'cadastro' ? <><AssetsCatalog /><Infra /></> : tab === 'perdas' ? <Leaks /> : <Commercial />}
      </div>
    </section>
  );
}

export function ZonePicker({ value, onChange, label = 'Zona' }: { value: string; onChange: (id: string) => void; label?: string }) {
  const zones = useWorkspace((x) => x.zones);
  return (
    <label className={ui.field}>
      <span>{label}</span>
      <select className={ui.select} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">Escolha uma zona…</option>
        {zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
      </select>
    </label>
  );
}

function Infra() {
  const [fc, setFc] = useState<FeatureCollection | null>(null);
  const rev = useWater((x) => x.opsRev);
  useEffect(() => {
    api<FeatureCollection>('/ops/assets').then(setFc, () => setFc(null));
  }, [rev]);
  async function demo() {
    const r = await api<{ created: boolean; note: string }>('/ops/demo', { method: 'POST' });
    toast(r.created ? 'Cenário demonstrativo criado (dados simulados, identificados como tal).' : r.note);
    useWater.setState((x) => ({ opsRev: x.opsRev + 1, intakesRev: x.intakesRev + 1 }));
    mapRef.map?.fitBounds([[-44.32, -2.96], [-44.2, -2.48]], { padding: 60 });
  }
  const counts: Record<string, number> = {};
  for (const f of fc?.features ?? []) counts[String(f.properties?.kind)] = (counts[String(f.properties?.kind)] ?? 0) + 1;
  const synthetic = (fc?.features ?? []).some((f) => f.properties?.synthetic);
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Camadas de ativos</h3>
        {fc && fc.features.length ? (
          <div className={w.stats}>{Object.entries(counts).map(([k, n]) => <div key={k}><span>{k}</span><strong>{n}</strong></div>)}</div>
        ) : (
          <div className={ui.notice}>Nenhum ativo cadastrado.</div>
        )}
        {synthetic && <div className={`${ui.notice} ${ui.warn}`}>Inclui o cenário DEMONSTRATIVO (dados simulados).</div>}
        <label className={ui.row} style={{ gap: 8, fontSize: 14 }}><input type="checkbox" checked={useWater((x) => x.layers.assets.visible)} onChange={() => useWater.getState().toggle('assets')} /> Mostrar ativos</label>
        <label className={ui.row} style={{ gap: 8, fontSize: 14 }}><input type="checkbox" checked={useWater((x) => x.layers.events.visible)} onChange={() => useWater.getState().toggle('events')} /> Mostrar ocorrências (zoom 11+)</label>
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Importar ativos, redes, setores, relações e ocorrências</h3>
        <p className={w.small}>Todas as importações por arquivo ficam em Dados › Bases Operacionais, com modelo CSV/XLSX e validação antes de gravar. Clique num ativo no mapa para ver e editar a ficha individual.</p>
        <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => useUI.setState({ page: 'dados' })}><FileUp size={15} /> Importar em Dados</button>
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Cenário de demonstração</h3>
        <p className={w.small}>Cria uma captação no Rio Itapecuru (Rosário), ETA, adutora, reservatório, um setor sobre o Cohama, rede e ocorrências — tudo SIMULADO e marcado como demonstrativo. Bacia, estações, séries e secas continuam oficiais.</p>
        <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={demo}>Criar cenário demonstrativo</button>
      </div>
    </>
  );
}


interface LeakResult extends FeatureCollection { method: string; warning: string }

function Leaks() {
  const [w8, setW8] = useState({ events_weight: 0.4, recurrence_weight: 0.2, age_weight: 0.2, material_weight: 0.1, pressure_weight: 0.1, radius_m: 30, years: 3 });
  const [res, setRes] = useState<LeakResult | null>(null);
  const [busy, setBusy] = useState(false);
  async function run() {
    setBusy(true);
    try {
      const r = await api<LeakResult>('/ops/leak-priority', { method: 'POST', json: w8 });
      setRes(r);
      showResult(mapRef.map, 'w-leaks', r);
      useWater.getState().toggle('leaks', true);
    } catch (e) {
      toast((e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  }
  const slider = (k: keyof typeof w8, label: string, max = 1, step = 0.05) => (
    <label className={ui.field} key={k}>
      <span>{label}: {w8[k]}</span>
      <input className={ui.range} type="range" min={0} max={max} step={step} value={w8[k]} onChange={(e) => setW8({ ...w8, [k]: +e.target.value })} />
    </label>
  );
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Prioridade de inspeção da rede</h3>
        {slider('events_weight', 'Peso: ocorrências de vazamento')}
        {slider('recurrence_weight', 'Peso: reincidência (2 ou mais)')}
        {slider('age_weight', 'Peso: idade da tubulação')}
        {slider('material_weight', 'Peso: material')}
        {slider('pressure_weight', 'Peso: pressão alta (≥ 40 mca)')}
        {slider('radius_m', 'Raio de associação (m)', 200, 5)}
        {slider('years', 'Janela de ocorrências (anos)', 10, 1)}
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} style={{ alignSelf: 'flex-start' }} onClick={run} disabled={busy}>{busy ? <LoaderCircle size={15} className="spin" /> : null} Calcular prioridades</button>
      </div>
      {res && (
        <div className={s.section}>
          <div className={`${ui.notice} ${ui.warn}`}>{res.warning}</div>
          <div className={w.rows}>
            {res.features.slice(0, 12).map((f) => (
              <button key={String(f.properties?.id)} onClick={() => (fitGeometry(f.geometry, 16), useWater.setState({ selection: { kind: 'asset', props: f.properties ?? {} } }))}>
                <span>{String(f.properties?.name)}<br /><span className={ui.faint}>{f.properties?.events} ocorrência(s) · {f.properties?.eventsPerKm}/km{f.properties?.synthetic ? ' · demonstrativo' : ''}</span></span>
                <span className={w.chip} data-tone={Number(f.properties?.score) >= 60 ? 'warn' : undefined}>{String(f.properties?.score)}</span>
              </button>
            ))}
          </div>
          <p className={w.small}>{res.method}</p>
        </div>
      )}
    </>
  );
}

interface Commercial { byCategory: { cat: string; n: number; eco: number; con: number | null; fat: number | null }[]; flags: Record<string, number>; rules: Record<string, string>; note: string }

function Commercial() {
  const [zone, setZone] = useState('');
  const [c, setC] = useState<Commercial | null>(null);
  const [cmp, setCmp] = useState('');
  const [c2, setC2] = useState<Commercial | null>(null);
  const [gaps, setGaps] = useState<number | null>(null);
  useEffect(() => {
    api<Commercial>(`/ops/commercial${zone ? `?zone=${zone}` : ''}`).then(setC, () => setC(null));
  }, [zone]);
  useEffect(() => {
    if (cmp) api<Commercial>(`/ops/commercial?zone=${cmp}`).then(setC2, () => setC2(null));
    else setC2(null);
  }, [cmp]);
  async function coverage() {
    if (!zone) return toast('Escolha uma zona.', 'erro');
    const fc = await api<FeatureCollection & { note: string }>(`/ops/coverage-gaps?zone=${zone}`);
    showResult(mapRef.map, 'w-prio', { ...fc, features: fc.features.map((f) => ({ ...f, properties: { ...f.properties, score: f.properties?.nearNetwork ? 80 : 30, name: 'Célula sem cadastro' } })) });
    useWater.getState().toggle('priorities', true);
    setGaps(fc.features.length);
    toast(fc.note);
  }
  const total = (x: Commercial | null) => x?.flags.total ?? 0;
  return (
    <>
      <div className={s.section}>
        <ZonePicker value={zone} onChange={setZone} label="Zona (vazio = todo o cadastro)" />
        {c && (
          <>
            <table className={ui.table} style={{ fontSize: 13 }}>
              <thead><tr><th>Categoria</th><th>Imóveis</th><th>Economias</th><th>Consumo m³</th></tr></thead>
              <tbody>{c.byCategory.map((r) => <tr key={r.cat}><td>{r.cat}</td><td>{fmt(r.n)}</td><td>{fmt(r.eco)}</td><td>{fmt(r.con)}</td></tr>)}</tbody>
            </table>
            <strong style={{ fontSize: 13 }}>Sinais para revisão (perdas aparentes)</strong>
            {Object.entries(c.rules).map(([k, rule]) => (
              <div key={k} className={s.kv} title={rule}><span>{rule}</span><span>{fmt(c.flags[k])}</span></div>
            ))}
            <p className={w.small} style={{ margin: 0 }}>{c.note}</p>
          </>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Comparar zonas</h3>
        <ZonePicker value={cmp} onChange={setCmp} label="Comparar com" />
        {c && c2 && (
          <table className={ui.table} style={{ fontSize: 13 }}>
            <thead><tr><th></th><th>Zona A</th><th>Zona B</th></tr></thead>
            <tbody>
              <tr><td>Imóveis</td><td>{fmt(total(c))}</td><td>{fmt(total(c2))}</td></tr>
              {(['ativo_sem_consumo', 'sem_categoria', 'cortadas_suspensas', 'consumo_atipico'] as const).map((k) => (
                <tr key={k}><td>{k.replace(/_/g, ' ')}</td><td>{fmt(c.flags[k])} ({fmt(100 * c.flags[k] / (total(c) || 1), 1)}%)</td><td>{fmt(c2.flags[k])} ({fmt(100 * c2.flags[k] / (total(c2) || 1), 1)}%)</td></tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Cobertura cadastral</h3>
        <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={coverage}>Mostrar células sem imóvel cadastrado</button>
        {gaps != null && <span className={ui.faint}>{gaps} célula(s) de 150 m sem imóvel; em laranja, a menos de 100 m da rede cadastrada.</span>}
        <p className={w.small} style={{ margin: 0 }}>Fachadas: abra a ficha de um imóvel no mapa para vincular fotos e registrar a classificação (manual).</p>
      </div>
    </>
  );
}

interface Expansion {
  zone: { name: string; areaKm2: number }; note: string;
  observed: { properties: number; economies: number; consumptionM3: number | null; residential: number; networkKm: number; facadesNewBuildings: number; label: string };
  projection: { newConnections: number; newEconomies: number; demandLs: number; demandM3Month: number; basis: string; label: string } | null;
}

export function Expansion() {
  const [zone, setZone] = useState('');
  const [p, setP] = useState({ newBuildings: '', householdsEstimate: '', targetCoverage: '0.95', economiesPerConnection: '1.1', personsPerEconomy: '3', perCapitaLDay: '150' });
  const [r, setR] = useState<Expansion | null>(null);
  async function run() {
    if (!zone) return toast('Escolha uma zona.', 'erro');
    const n = (v: string) => (v.trim() ? Number(v.replace(',', '.')) : undefined);
    try {
      setR(await api<Expansion>('/ops/expansion', { method: 'POST', json: { zone, newBuildings: n(p.newBuildings), householdsEstimate: n(p.householdsEstimate), targetCoverage: n(p.targetCoverage),
        economiesPerConnection: n(p.economiesPerConnection), personsPerEconomy: n(p.personsPerEconomy), perCapitaLDay: n(p.perCapitaLDay) } }));
    } catch (e) {
      toast((e as Error).message, 'erro');
    }
  }
  const field = (k: keyof typeof p, label: string) => (
    <label className={ui.field} key={k}><span>{label}</span><input className={ui.input} value={p[k]} onChange={(e) => setP({ ...p, [k]: e.target.value })} /></label>
  );
  return (
    <>
      <div className={s.section}>
        <ZonePicker value={zone} onChange={setZone} />
        <div className={w.form}>
          {field('newBuildings', 'Edificações novas (contadas)')}
          {field('householdsEstimate', 'Domicílios estimados (ex.: IBGE)')}
          {field('targetCoverage', 'Cobertura-alvo (0-1)')}
          {field('economiesPerConnection', 'Economias por ligação')}
          {field('personsPerEconomy', 'Pessoas por economia')}
          {field('perCapitaLDay', 'Consumo per capita (L/hab·dia)')}
        </div>
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} style={{ alignSelf: 'flex-start' }} onClick={run}>Calcular</button>
      </div>
      {r && (
        <div className={s.section}>
          <strong style={{ fontSize: 13 }}>{r.observed.label}</strong>
          <div className={w.stats}>
            <div><span>Imóveis</span><strong>{fmt(r.observed.properties)}</strong></div>
            <div><span>Economias</span><strong>{fmt(r.observed.economies)}</strong></div>
            <div><span>Consumo (m³)</span><strong>{fmt(r.observed.consumptionM3)}</strong></div>
            <div><span>Rede na zona</span><strong>{fmt(r.observed.networkKm, 2)} km</strong></div>
            <div><span>Área</span><strong>{fmt(r.zone.areaKm2, 2)} km²</strong></div>
            <div><span>Fachadas "em obra"</span><strong>{fmt(r.observed.facadesNewBuildings)}</strong></div>
          </div>
          {r.projection ? (
            <>
              <strong style={{ fontSize: 13 }}>{r.projection.label}</strong>
              <div className={w.stats}>
                <div><span>Novas ligações</span><strong>{fmt(r.projection.newConnections)}</strong></div>
                <div><span>Novas economias</span><strong>{fmt(r.projection.newEconomies)}</strong></div>
                <div><span>Demanda adicional</span><strong>{fmt(r.projection.demandLs, 2)} L/s</strong></div>
              </div>
              <span className={ui.faint}>Base: {r.projection.basis}. ≈ {fmt(r.projection.demandM3Month)} m³/mês.</span>
            </>
          ) : (
            <div className={ui.notice}>Informe edificações novas ou domicílios estimados para projetar.</div>
          )}
          <p className={w.small} style={{ margin: 0 }}>{r.note}</p>
        </div>
      )}
    </>
  );
}
