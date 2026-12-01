import { useEffect, useRef, useState } from 'react';
import { HydElementCard } from '../modules/HydraulicView';
import { CircleAlert, Download, FileUp, Hexagon, LoaderCircle, Maximize2, RefreshCw, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from './water.module.scss';
import { api } from '../lib/api';
import { fitGeometry, mapRef } from '../map/controller';
import { toast, useWorkspace } from '../store';
import { SeriesChart } from './Chart';
import { selectBasin, type Basin } from './AguasPanel';
import { showSelection } from './layers';
import { DROUGHT, fmtDate, monthLabel, useWater } from './store';
import { AssetPanel, RemotePanel, UnitPanel, WellPanel } from './MoreDetail';
import { useDraggable } from '../lib/useDraggable';

type Shares = Record<string, { km2: number; pct: number }>;
interface Source { id: string; institution: string; name: string; url: string | null; version: string | null; collected_at: string | null; notes: string | null }
interface Diagnosis { summary: string[]; evidence: string[]; alerts: { rule: string; text: string }[]; gaps: string[]; disclaimer: string }
interface SeriesInfo { unit: string; first: string | null; last: string | null; lastConsistent: string | null; lastValue: number | null; lastValueConsistency: string | null; lastValueStatus: string | null; valid: number; staleness: { state: string; days: number | null; limitDays: number }; label: string; imports: { source: string; origin: string; at: string }[] }

const VAR = { cota: { label: 'Nível (cota)', color: '#38bdf8', kind: 'line' as const }, vazao: { label: 'Vazão', color: '#22c55e', kind: 'line' as const }, chuva: { label: 'Chuva', color: '#a78bfa', kind: 'bar' as const } };
const km2 = (v: number) => `${Math.round(v).toLocaleString('pt-BR')} km²`;
const num = (v: number | null | undefined, d = 1) => (v == null ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d, minimumFractionDigits: d }));

export function WaterDetail() {
  const sel = useWater((x) => x.selection);
  if (!sel) return null;
  if (sel.kind === 'basin') return <BasinPanel key={sel.code} code={sel.code} />;
  if (sel.kind === 'station') return <StationPanel key={sel.code} code={sel.code} />;
  if (sel.kind === 'well') return <WellPanel key={sel.id} id={sel.id} />;
  if (sel.kind === 'unit') return <UnitPanel key={sel.id} id={sel.id} />;
  if (sel.kind === 'asset') return <AssetPanel props={sel.props} />;
  if (sel.kind === 'hyd') return <HydElementCard key={`${sel.model}:${sel.id}`} id={sel.id} model={sel.model} />;
  if (sel.kind === 'remote') return <RemotePanel key={`${sel.layer}${sel.lon}${sel.lat}`} {...sel} />;
  return <IntakePanel key={sel.id} id={sel.id} />;
}

function Frame({ title, subtitle, children, onClose }: { title: string; subtitle: React.ReactNode; children: React.ReactNode; onClose?: () => void }) {
  const d = useDraggable<HTMLElement>('ficha');
  return (
    <section ref={d.ref} className={`${ui.panel} ${s.rightPanel}`} aria-label={title} style={{ maxHeight: 'calc(100% - 110px)', ...d.style }} onPointerDownCapture={d.front}>
      <header className={ui.panelHeader} {...d.handle}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 className={ui.panelTitle} style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{title}</h2>
          <span className={ui.faint}>{subtitle}</span>
        </div>
        <button className={ui.iconBtn} onClick={() => { useWater.setState({ selection: null }); showSelection(mapRef.map, []); onClose?.(); }} aria-label="Fechar">
          <X size={18} />
        </button>
      </header>
      <div className={ui.panelBody}>{children}</div>
    </section>
  );
}

function useLoad<T>(path: string, deps: unknown[] = []) {
  const [state, set] = useState<{ data?: T; error?: string }>({});
  const reload = () => api<T>(path, { timeout: 120000 }).then((data) => set({ data }), (e) => set({ error: (e as Error).message }));
  useEffect(() => {
    set({});
    reload();
  }, [path, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps
  return { ...state, reload };
}

function Loading({ text }: { text: string }) {
  return (
    <div className={s.section}>
      <span className={ui.faint}><LoaderCircle size={14} className="spin" /> {text}</span>
    </div>
  );
}

function Failed({ error }: { error: string }) {
  return (
    <div className={s.section}>
      <div className={`${ui.notice} ${ui.warn}`}><CircleAlert size={16} /> {error}</div>
    </div>
  );
}

function Sources({ list }: { list: Source[] }) {
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Fontes</h3>
      {list.map((x) => (
        <p key={x.id} className={w.small} style={{ margin: 0 }}>
          <strong>{x.institution}</strong> — {x.url ? <a href={x.url} target="_blank" rel="noreferrer">{x.name}</a> : x.name}
          {x.version ? ` · versão ${x.version}` : ''}{x.collected_at ? ` · coletado em ${fmtDate(x.collected_at)}` : ''}
        </p>
      ))}
    </div>
  );
}

function SharesBar({ classes }: { classes: Shares }) {
  return (
    <>
      <div className={w.shares} aria-hidden>
        {DROUGHT.filter((d) => classes[d.key]).map((d) => (
          <span key={d.key} style={{ width: `${classes[d.key].pct}%`, background: d.key === 'SI' ? 'var(--surface-3)' : d.color }} title={`${d.label}: ${classes[d.key].pct}%`} />
        ))}
      </div>
      <div className={w.legend}>
        {DROUGHT.filter((d) => classes[d.key]).map((d) => (
          <span key={d.key}><i style={{ background: d.key === 'SI' ? 'var(--surface-3)' : d.color }} /> {d.key} {num(classes[d.key].pct, 0)}%</span>
        ))}
      </div>
    </>
  );
}

function DiagnosisView({ d }: { d: Diagnosis }) {
  return (
    <>
      {d.summary.map((t) => <p key={t} style={{ margin: 0 }}>{t}</p>)}
      {d.evidence.length > 0 && (
        <>
          <strong style={{ fontSize: 13 }}>Evidências</strong>
          <ul className={w.small} style={{ margin: 0, paddingLeft: 18 }}>{d.evidence.map((t) => <li key={t}>{t}</li>)}</ul>
        </>
      )}
      {d.alerts.length > 0 && (
        <>
          <strong style={{ fontSize: 13 }}>Situações que exigem atenção</strong>
          {d.alerts.map((a, i) => (
            <div key={i} className={w.alert} title={`Regra: ${a.rule}`}><CircleAlert size={15} color="#f59e0b" style={{ flex: 'none' }} /> {a.text}</div>
          ))}
        </>
      )}
      <strong style={{ fontSize: 13 }}>Dados ainda necessários</strong>
      <ul className={w.small} style={{ margin: 0, paddingLeft: 18 }}>{d.gaps.map((t) => <li key={t}>{t}</li>)}</ul>
      <div className={ui.notice}>{d.disclaimer}</div>
    </>
  );
}

// ---------------------------------------------------------------- basin

interface BasinDetail extends Basin {
  hierarchy: { parents: Basin[]; children: Basin[] };
  stateAreas: { uf: string; km2: number }[];
  rivers: { stored: number; main: { name: string; areaUpstreamKm2: number }[] };
  stations: { kind: string; n: number; vazao: number; telem: number; with_series: number }[];
  intakes: { id: string; name: string; municipality: string | null; synthetic: boolean }[];
  bbox: [number, number, number, number];
  drought: { latest: { year: number; month: number; classes: Shares } | null; history: { year: number; month: number; classes: Shares }[] };
  sources: Source[];
  note: string;
}

function BasinPanel({ code }: { code: string }) {
  const { data: b, error } = useLoad<BasinDetail>(`/water/basins/${code}`);
  const [diag, setDiag] = useState<Diagnosis | 'loading' | null>(null);
  const [cmp, setCmp] = useState(1);
  useEffect(() => {
    api<{ geometry: GeoJSON.Geometry }>(`/water/basins/${code}/geojson`).then((f) => showSelection(mapRef.map, [{ geometry: f.geometry, role: 'basin' }]), () => {});
  }, [code]);
  async function makeZone() {
    const f = await api<{ geometry: GeoJSON.MultiPolygon }>(`/water/basins/${code}/geojson`);
    // zones are single polygons: the largest part of the official geometry (the copy is the user's, the BHO6 unit stays)
    const parts = f.geometry.coordinates.map((c) => ({ c, n: c[0].length })).sort((a, z) => z.n - a.n);
    const id = useWorkspace.getState().addZone({ type: 'Polygon', coordinates: parts[0].c });
    useWorkspace.getState().updateZone(id, { name: `Estudo — ${b?.name ?? code} (BHO6 ${code})` });
    toast('Zona de estudo criada a partir da geometria oficial. Ela é uma cópia editável; a ottobacia da BHO6 não muda.');
  }
  if (error) return <Frame title={`Ottobacia ${code}`} subtitle="BHO 6"><Failed error={error} /></Frame>;
  if (!b) return <Frame title={`Ottobacia ${code}`} subtitle="BHO 6"><Loading text="Consultando a bacia…" /></Frame>;
  const prev = b.drought.history[cmp];
  return (
    <Frame title={b.name} subtitle={<>Ottobacia {b.code} · nível {b.level} da BHO 6 · {km2(b.areaKm2)}</>}>
      <div className={s.section}>
        <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
          <button className={`${ui.btn} ${ui.sm}`} onClick={() => mapRef.map?.fitBounds(b.bbox, { padding: 40 })}><Maximize2 size={15} /> Extensão completa</button>
          <button className={`${ui.btn} ${ui.sm}`} onClick={makeZone}><Hexagon size={15} /> Criar zona de estudo</button>
        </div>
        {b.hierarchy.parents.length > 0 && (
          <div className={w.small}>
            Hierarquia:{' '}
            {b.hierarchy.parents.map((p) => (
              <span key={p.code}><a href="#" onClick={(e) => (e.preventDefault(), selectBasin(p.code))}>{p.code}</a> › </span>
            ))}
            <strong>{b.code}</strong>
          </div>
        )}
        <div>
          <div className={s.kv}><span>Unidade</span><span>Ottobacia nível {b.level} (Otto Pfafstetter)</span></div>
          <div className={s.kv}><span>Área (oficial)</span><span>{km2(b.areaKm2)}</span></div>
          <div className={s.kv}><span>No Maranhão</span><span>{num(b.maShare * 100, 1)}%</span></div>
          <div className={s.kv}><span>Estados</span><span style={{ textAlign: 'right' }}>{b.stateAreas.filter((x) => x.km2 >= 1).map((x) => `${x.uf} ${x.km2.toLocaleString('pt-BR')} km²`).join(' · ')}</span></div>
        </div>
        <p className={w.small} style={{ margin: 0 }}>{b.note} Estados com menos de 200 km² de sobreposição podem ser diferenças entre as bases do IBGE e da BHO.</p>
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Hidrografia</h3>
        {b.rivers.stored ? (
          <div>
            {b.rivers.main.map((r) => <div key={r.name} className={s.kv}><span>{r.name}</span><span>{km2(r.areaUpstreamKm2)} a montante</span></div>)}
            <p className={w.small}>{b.rivers.stored.toLocaleString('pt-BR')} trechos BHO 6 armazenados (os menores ficam de fora por escala).</p>
          </div>
        ) : (
          <div className={ui.notice}>Trechos de drenagem ainda não importados para esta bacia.</div>
        )}
        {b.hierarchy.children.length > 0 && (
          <>
            <strong style={{ fontSize: 13 }}>Sub-bacias (nível {b.level + 1})</strong>
            <div className={w.rows}>
              {b.hierarchy.children.map((c) => (
                <button key={c.code} onClick={() => selectBasin(c.code)}>
                  <span>{c.name}<br /><span className={ui.faint}>{c.code} · {km2(c.areaKm2)} · {c.states.join(', ')}</span></span>
                </button>
              ))}
            </div>
          </>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Monitoramento</h3>
        {b.stations.length ? (
          <div className={w.stats}>
            <div><span>Fluviométricas</span><strong>{b.stations.find((x) => x.kind === 'fluviometrica')?.n ?? 0}</strong></div>
            <div><span>Pluviométricas</span><strong>{b.stations.find((x) => x.kind === 'pluviometrica')?.n ?? 0}</strong></div>
            <div><span>Com série salva</span><strong>{b.stations.reduce((a, x) => a + x.with_series, 0)}</strong></div>
            <div><span>Medem vazão</span><strong>{b.stations.reduce((a, x) => a + x.vazao, 0)}</strong></div>
            <div><span>Telemétricas</span><strong>{b.stations.reduce((a, x) => a + x.telem, 0)}</strong></div>
          </div>
        ) : (
          <div className={ui.notice}>Nenhuma estação do inventário importado nesta bacia.</div>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Secas <span className={ui.faint}>Monitor de Secas</span></h3>
        {b.drought.latest ? (
          <>
            <span style={{ fontSize: 14 }}>Área da bacia por classe em <strong>{monthLabel(b.drought.latest)}</strong>:</span>
            <SharesBar classes={b.drought.latest.classes} />
            {b.drought.history.length > 1 && (
              <>
                <label className={ui.field}>
                  <span>Comparar com</span>
                  <select className={ui.select} value={cmp} onChange={(e) => setCmp(+e.target.value)}>
                    {b.drought.history.slice(1).map((h, i) => <option key={i + 1} value={i + 1}>{monthLabel(h)}</option>)}
                  </select>
                </label>
                {prev && <SharesBar classes={prev.classes} />}
              </>
            )}
            <p className={w.small} style={{ margin: 0 }}>Percentual da área (geodésica) em cada classe; a bacia não recebe uma classe única. Condição observada, não disponibilidade hídrica.</p>
          </>
        ) : (
          <div className={ui.notice}>Nenhum mapa de seca armazenado. Abra Águas › Secas para carregar o mês mais recente.</div>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Captações</h3>
        {b.intakes.length ? (
          <div className={w.rows}>
            {b.intakes.map((i) => (
              <button key={i.id} onClick={() => useWater.setState({ selection: { kind: 'intake', id: i.id } })}>
                <span>{i.name}<br /><span className={ui.faint}>{i.municipality ?? ''}</span></span>
                {i.synthetic && <span className={w.chip} data-tone="warn">demonstração</span>}
              </button>
            ))}
          </div>
        ) : (
          <span className={ui.faint}>Nenhuma captação cadastrada nesta bacia.</span>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Diagnóstico da bacia</h3>
        {!diag ? (
          <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => { setDiag('loading'); api<Diagnosis>(`/water/basins/${code}/diagnosis`, { timeout: 120000 }).then(setDiag, (e) => (toast((e as Error).message, 'erro'), setDiag(null))); }}>
            Gerar diagnóstico
          </button>
        ) : diag === 'loading' ? (
          <span className={ui.faint}><LoaderCircle size={14} className="spin" /> Reunindo as evidências…</span>
        ) : (
          <DiagnosisView d={diag} />
        )}
      </div>
      <Sources list={b.sources} />
    </Frame>
  );
}

// ---------------------------------------------------------------- station

interface StationDetail {
  code: number; name: string; kind: string; operating: boolean | null; measures: Record<string, { since: string | null; until: string | null }>;
  river: string | null; subbasin: string | null; uf: string | null; municipality: string | null; drainageKm2: number | null;
  operator: string | null; responsible: string | null; inventoryUpdatedAt: string | null; lon: number; lat: number; basins: Basin[];
  series: Record<string, SeriesInfo>; availability: Record<string, { github: boolean; hidroWebService: boolean; inventory: boolean }>;
  staleLimitDays: number; sources: Source[];
}
interface SeriesResp {
  points: [string, number | null][]; unit: string; start: string; end: string; note: string; method: string;
  stats: { days: number; valid: number; missing_pct: number; mean: number | null; minimum: number | null; maximum: number | null; range: number | null; trend_per_year: number | null; consistentDays: number } | null;
  previousYears: { year: number; mean: number }[]; previousMean: number | null;
}

const MEASURE_LABEL: Record<string, string> = { nivel: 'Nível (régua/registrador)', vazao: 'Medição de descarga (vazão)', chuva: 'Chuva', telemetria: 'Telemetria (transmissão)', qualidade: 'Qualidade da água' };

function StationPanel({ code }: { code: number }) {
  const [rev, setRev] = useState(0);
  const { data: st, error } = useLoad<StationDetail>(`/water/stations/${code}`, [rev]);
  const vars = st ? (Object.keys(VAR) as (keyof typeof VAR)[]).filter((v) => st.series[v] || st.availability[v].inventory || st.availability[v].github) : [];
  const [variable, setVariable] = useState<keyof typeof VAR | null>(null);
  const [period, setPeriod] = useState<'30d' | '90d' | '12m' | '5a' | 'custom'>('12m');
  const [range, setRange] = useState({ start: '', end: '' });
  const [busy, setBusy] = useState(false);
  const v = variable && vars.includes(variable) ? variable : vars.find((x) => st?.series[x]) ?? vars[0] ?? null;
  const fileRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (st) mapRef.map?.easeTo({ center: [st.lon, st.lat], zoom: Math.max(mapRef.map.getZoom(), 9) });
  }, [st?.code]); // eslint-disable-line react-hooks/exhaustive-deps
  async function fetchSeries(variable: string) {
    setBusy(true);
    try {
      const r = await api<{ rows: number; first: string; last: string; source: string }>(`/water/stations/${code}/series/fetch?variable=${variable}`, { method: 'POST', timeout: 180000 });
      toast(`${r.rows.toLocaleString('pt-BR')} dias importados (${fmtDate(r.first)} a ${fmtDate(r.last)}).`);
      setRev((x) => x + 1);
    } catch (e) {
      toast((e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  }
  async function importFile(f: File) {
    const fd = new FormData();
    fd.append('file', f);
    try {
      const r = await api<{ rows: number; stations: number[] }>('/water/series/import', { method: 'POST', body: fd, timeout: 120000 });
      if (!r.stations.includes(code)) toast(`O arquivo é da estação ${r.stations.join(', ')}, não da ${code}. A série foi salva para aquela estação.`, 'erro');
      else toast(`${r.rows.toLocaleString('pt-BR')} dias importados do arquivo.`);
      setRev((x) => x + 1);
    } catch (e) {
      toast((e as Error).message, 'erro');
    }
  }
  if (error) return <Frame title={`Estação ${code}`} subtitle="Inventário ANA"><Failed error={error} /></Frame>;
  if (!st) return <Frame title={`Estação ${code}`} subtitle="Inventário ANA"><Loading text="Consultando a estação…" /></Frame>;
  const finest = st.basins[st.basins.length - 1];
  return (
    <Frame title={st.name} subtitle={<>Estação {st.code} · {st.kind === 'fluviometrica' ? 'fluviométrica' : 'pluviométrica'}{st.operating === false ? ' · fora de operação' : ''}</>}>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Identificação</h3>
        <div>
          <div className={s.kv}><span>Código</span><span>{st.code}</span></div>
          <div className={s.kv}><span>Localização</span><span>{num(st.lat, 4)}, {num(st.lon, 4)}</span></div>
          <div className={s.kv}><span>Município</span><span>{[st.municipality, st.uf].filter(Boolean).join(' — ') || '—'}</span></div>
          <div className={s.kv}><span>Rio (cadastro)</span><span>{st.river || '—'}</span></div>
          <div className={s.kv}><span>Bacia (BHO 6)</span><span>{finest ? <a href="#" onClick={(e) => (e.preventDefault(), selectBasin(finest.code))}>{finest.name} · {finest.code}</a> : 'fora das bacias importadas'}</span></div>
          {st.drainageKm2 != null && <div className={s.kv}><span>Área de drenagem</span><span>{km2(st.drainageKm2)}</span></div>}
          <div className={s.kv}><span>Operadora</span><span>{st.operator || st.responsible || '—'}</span></div>
        </div>
        <div className={w.chips}>
          {Object.entries(st.measures).map(([k, m]) => (
            <span key={k} className={w.chip} data-tone="info" title={`Desde ${fmtDate(m.since)}${m.until ? ` até ${fmtDate(m.until)}` : ''}`}>{MEASURE_LABEL[k] ?? k}</span>
          ))}
          {!Object.keys(st.measures).length && <span className={ui.faint}>Nenhuma capacidade ativa informada no inventário.</span>}
        </div>
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Monitoramento <span className={ui.faint}>limite de atualização: {st.staleLimitDays} dias</span></h3>
        {(Object.keys(VAR) as (keyof typeof VAR)[]).map((k) => {
          const x = st.series[k];
          if (!x) return null;
          const stale = x.staleness.state === 'defasada';
          return (
            <div key={k} className={s.kv}>
              <span>{VAR[k].label}</span>
              <span>
                {num(x.lastValue, k === 'chuva' ? 1 : k === 'cota' ? 0 : 2)} {x.unit} em {fmtDate(x.last)}
                <br />
                <span className={w.chip} data-tone={stale ? 'warn' : 'ok'}>{stale ? `defasada · há ${x.staleness.days} dias` : `recente · há ${x.staleness.days} dias`}</span>{' '}
                <span className={ui.faint}>dado {x.lastValueConsistency}</span>
              </span>
            </div>
          );
        })}
        {!Object.keys(st.series).length && <div className={ui.notice}>Nenhuma série armazenada para esta estação.</div>}
        <p className={w.small} style={{ margin: 0 }}>"Último registro" é a data da medição mais recente armazenada, não a condição atual do rio.</p>
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Séries históricas</h3>
        {vars.length ? (
          <div className={ui.segmented} role="group" aria-label="Variável">
            {vars.map((x) => <button key={x} aria-pressed={v === x} onClick={() => setVariable(x)}>{VAR[x].label}</button>)}
          </div>
        ) : (
          <span className={ui.faint}>O inventário não indica nível, vazão nem chuva para esta estação.</span>
        )}
        {v && !st.series[v] && (
          <div className={ui.notice} style={{ flexDirection: 'column' }}>
            <span>Série de {VAR[v].label.toLowerCase()} ainda não armazenada.</span>
            <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
              {(st.availability[v].github || st.availability[v].hidroWebService) && (
                <button className={`${ui.btn} ${ui.sm}`} disabled={busy} onClick={() => fetchSeries(v)}>
                  {busy ? <LoaderCircle size={15} className="spin" /> : <Download size={15} />} Consultar fonte oficial (ANA)
                </button>
              )}
              <button className={`${ui.btn} ${ui.sm}`} onClick={() => fileRef.current?.click()}><FileUp size={15} /> Importar arquivo HidroWeb</button>
            </div>
          </div>
        )}
        <input ref={fileRef} type="file" accept=".csv,.txt" hidden onChange={(e) => e.target.files?.[0] && importFile(e.target.files[0])} />
        {v && st.series[v] && (
          <>
            <div className={ui.segmented} role="group" aria-label="Período">
              {(['30d', '90d', '12m', '5a', 'custom'] as const).map((p) => (
                <button key={p} aria-pressed={period === p} onClick={() => setPeriod(p)}>{{ '30d': '30 dias', '90d': '90 dias', '12m': '12 meses', '5a': '5 anos', custom: 'Intervalo' }[p]}</button>
              ))}
            </div>
            {period === 'custom' && (
              <div className={ui.row} style={{ gap: 6 }}>
                <input className={ui.input} type="date" value={range.start} onChange={(e) => setRange({ ...range, start: e.target.value })} aria-label="Início" />
                <input className={ui.input} type="date" value={range.end} onChange={(e) => setRange({ ...range, end: e.target.value })} aria-label="Fim" />
              </div>
            )}
            <Series code={code} variable={v} period={period} range={range} rev={rev} />
            <button className={`${ui.btn} ${ui.sm} ${ui.ghost}`} style={{ alignSelf: 'flex-start' }} disabled={busy} onClick={() => fetchSeries(v)} title="Busca novamente na fonte oficial; registros existentes são atualizados, não duplicados">
              <RefreshCw size={14} /> Atualizar da fonte oficial
            </button>
            <span className={ui.faint}>Fonte: {st.series[v].imports[0]?.source ?? '—'} · importado em {fmtDate(st.series[v].imports[0]?.at)}</span>
          </>
        )}
      </div>
      <Sources list={st.sources} />
    </Frame>
  );
}

function Series({ code, variable, period, range, rev }: { code: number; variable: keyof typeof VAR; period: string; range: { start: string; end: string }; rev: number }) {
  const q = period === 'custom' ? (range.start && range.end ? `&start=${range.start}&end=${range.end}` : null) : '';
  const { data, error } = useLoad<SeriesResp>(q === null ? '' : `/water/stations/${code}/series?variable=${variable}&period=${period}${q}`, [rev]);
  if (q === null) return <span className={ui.faint}>Escolha o início e o fim do intervalo.</span>;
  if (error) return <Failed error={error} />;
  if (!data) return <span className={ui.faint}><LoaderCircle size={14} className="spin" /> Carregando a série…</span>;
  if (!data.stats) return <span className={ui.faint}>Sem valores no período.</span>;
  const st = data.stats;
  const dev = st.mean != null && data.previousMean ? (100 * (st.mean - data.previousMean)) / data.previousMean : null;
  return (
    <>
      <SeriesChart points={data.points} unit={data.unit} color={VAR[variable].color} kind={VAR[variable].kind} />
      <span className={ui.faint}>{data.note}</span>
      <div className={w.stats}>
        <div><span>Média</span><strong>{num(st.mean)} {data.unit}</strong></div>
        <div><span>Mínimo</span><strong>{num(st.minimum)}</strong></div>
        <div><span>Máximo</span><strong>{num(st.maximum)}</strong></div>
        <div><span>Variação</span><strong>{num(st.range)}</strong></div>
        <div><span>Dias válidos</span><strong>{st.valid} / {st.days}</strong></div>
        <div><span>Ausentes</span><strong>{num(st.missing_pct)}%</strong></div>
        <div><span>Consistidos</span><strong>{st.consistentDays}</strong></div>
        <div title="Reta de mínimos quadrados; só para 3 anos ou mais"><span>Tendência</span><strong>{st.trend_per_year == null ? 'não calculada' : `${num(st.trend_per_year)}/ano`}</strong></div>
        <div title="Média da mesma janela em anos anteriores com 80% de dias válidos"><span>Anos anteriores</span><strong>{data.previousYears.length ? `${num(data.previousMean)} (${data.previousYears.length})` : '—'}</strong></div>
      </div>
      {dev != null && (
        <span style={{ fontSize: 14 }}>
          A média do período está <strong>{num(Math.abs(dev), 0)}% {dev < 0 ? 'abaixo' : 'acima'}</strong> da média da mesma janela em {data.previousYears.length} anos anteriores.
        </span>
      )}
      <details className={w.small}><summary>Método e limitações</summary>{data.method}</details>
    </>
  );
}

// ---------------------------------------------------------------- intake: acompanhamento hídrico

interface Assessment {
  intake: { id: string; name: string; municipality: string | null; uf: string | null; lon: number | null; lat: number | null; waterBody: string | null; supplySystem: string | null; synthetic: boolean; source: string | null; flowCapturedM3s: number | null; flowGrantedM3s: number | null; kind: string | null; status: string | null; notes: string | null };
  location?: { basins: Basin[]; bho: { cobacia: string; level: number; trecho: { name: string | null; areaUpstreamKm2: number; distanceM: number } | null } | null; upstream: { available: boolean; segmentAreaKm2?: number; segmentName?: string; segmentDistanceM?: number; storedUpstreamBasins?: { code: string }[]; storedUpstreamKm2?: number; geometry?: GeoJSON.Geometry | null; note: string; validation?: { validated: boolean; label: string } } };
  availability?: { available: boolean; note?: string; scenario?: string; river?: string | null; ugrh?: string; q95M3s?: number; demandAccM3s?: number; balancePct?: number; classe?: string; matched?: boolean; validation?: string };
  stations?: { code: number; name: string; kind: string; distanceKm: number; river: string | null; sharedBasin: Basin | null; relation: { kind: string; label: string; sameCourse?: boolean; validated?: boolean; validation?: string }; series: Record<string, SeriesInfo> }[];
  drought?: { atIntake: { year: number; month: number; category: string | null; label: string | null }[]; basin: Basin | null; basinShares: { latest: { year: number; month: number; classes: Shares } | null } | null };
  operational?: { flowCapturedM3s: number | null; flowGrantedM3s: number | null; supplySystem: string | null; note: string };
  diagnosis: Diagnosis;
  sources?: Source[];
}

const RELATION_TONE: Record<string, string> = { montante: 'ok', jusante: 'ok', 'mesma-ottobacia': 'info', 'outro-ramo': 'warn', indeterminada: 'warn' };
const RELATION_SHORT: Record<string, string> = { montante: 'a montante', jusante: 'a jusante', 'mesma-ottobacia': 'mesma ottobacia', 'outro-ramo': 'outro ramo', indeterminada: 'indeterminada' };

function IntakePanel({ id }: { id: string }) {
  const { data: a, error } = useLoad<Assessment>(`/water/intakes/${id}/assessment`);
  useEffect(() => {
    if (!a?.location) return;
    const parts: { geometry: GeoJSON.Geometry; role: 'basin' | 'upstream' }[] = [];
    if (a.location.upstream.geometry) parts.push({ geometry: a.location.upstream.geometry, role: 'upstream' });
    showSelection(mapRef.map, parts);
    if (a.intake.lon != null) mapRef.map?.easeTo({ center: [a.intake.lon, a.intake.lat!], zoom: Math.max(mapRef.map.getZoom(), 8) });
  }, [a]);
  async function remove() {
    await api(`/water/intakes/${id}`, { method: 'DELETE' });
    useWater.setState((x) => ({ selection: null, intakesRev: x.intakesRev + 1 }));
    showSelection(mapRef.map, []);
  }
  if (error) return <Frame title="Acompanhamento hídrico" subtitle="Captação"><Failed error={error} /></Frame>;
  if (!a) return <Frame title="Acompanhamento hídrico" subtitle="Captação"><Loading text="Localizando a captação na BHO 6 e reunindo estações, séries e secas (até 1 minuto na primeira vez)…" /></Frame>;
  const it = a.intake;
  const up = a.location?.upstream;
  const lastDrought = a.drought?.atIntake[0];
  return (
    <Frame title="Acompanhamento hídrico" subtitle={<>{it.name}{it.synthetic ? ' · DEMONSTRAÇÃO' : ''}</>}>
      {it.synthetic && (
        <div className={s.section}>
          <div className={`${ui.notice} ${ui.warn}`}>Captação de demonstração com cadastro sintético. Bacias, estações, séries e secas mostradas são dados oficiais.</div>
        </div>
      )}
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Localização</h3>
        <div>
          <div className={s.kv}><span>Captação</span><span>{it.name}</span></div>
          <div className={s.kv}><span>Município</span><span>{[it.municipality, it.uf].filter(Boolean).join(' — ') || '—'}</span></div>
          <div className={s.kv}><span>Coordenadas</span><span>{it.lat != null ? `${num(it.lat, 5)}, ${num(it.lon, 5)}` : 'não informadas'}</span></div>
          <div className={s.kv}><span>Manancial (cadastro)</span><span>{it.waterBody || '—'}</span></div>
          {a.location?.bho?.trecho && (
            <div className={s.kv}><span>Trecho BHO 6 mais próximo</span><span>{a.location.bho.trecho.name ?? 'sem nome'} · {a.location.bho.trecho.distanceM} m</span></div>
          )}
          {a.location?.basins.map((b) => (
            <div key={b.code} className={s.kv}><span>Nível {b.level}</span><span><a href="#" onClick={(e) => (e.preventDefault(), selectBasin(b.code))}>{b.name} · {b.code}</a></span></div>
          ))}
          {a.location?.bho?.cobacia && <div className={s.kv}><span>Ottobacia elementar</span><span>{a.location.bho.cobacia} (nível {a.location.bho.level})</span></div>}
          <div className={s.kv}><span>Sistema</span><span>{it.supplySystem || '—'}</span></div>
        </div>
      </div>
      {up && (
        <div className={s.section}>
          <h3 className={s.sectionTitle}>Área de contribuição a montante</h3>
          {up.available ? (
            <>
              {up.segmentAreaKm2 != null && <div className={s.kv}><span>Área a montante do trecho (BHO 6)</span><span>{km2(up.segmentAreaKm2)}</span></div>}
              {up.validation && <div className={s.kv}><span>Validação</span><span className={w.chip} data-tone={up.validation.validated ? 'ok' : 'warn'} title={up.validation.label}>{up.validation.validated ? 'validada' : 'não validada'}</span></div>}
              {up.validation && <p className={w.small} style={{ margin: 0 }}>{up.validation.label}</p>}
              <div className={s.kv}><span>Ottobacias armazenadas que drenam para cá</span><span>{up.storedUpstreamBasins?.length ?? 0} · {km2(up.storedUpstreamKm2 ?? 0)}</span></div>
              {up.geometry && <span className={w.chip} data-tone="ok">Em verde no mapa</span>}
            </>
          ) : null}
          <p className={w.small} style={{ margin: 0 }}>{up.note}</p>
        </div>
      )}
      {a.availability && (
        <div className={s.section}>
          <h3 className={s.sectionTitle}>Disponibilidade hídrica <span className={ui.faint}>ANA · balanço quantitativo</span></h3>
          {a.availability.available ? (
            <>
              <div className={s.kv}><span>Microbacia (BHO 2017)</span><span>{a.availability.river ?? 'curso sem nome'} · {a.availability.ugrh}</span></div>
              <div className={s.kv}><span>Q95 (oferta)</span><span>{num(a.availability.q95M3s ?? 0, 2)} m³/s</span></div>
              <div className={s.kv}><span>Demanda acumulada (2020)</span><span>{num(a.availability.demandAccM3s ?? 0, 2)} m³/s</span></div>
              <div className={s.kv}><span>Comprometimento</span><span>{num(a.availability.balancePct ?? 0, 1)}% · {a.availability.classe}</span></div>
              <div className={s.kv}><span>Trecho</span><span className={w.chip} data-tone={a.availability.matched ? 'ok' : 'warn'}>{a.availability.matched ? 'mesmo rio' : 'não validado'}</span></div>
              <p className={w.small} style={{ margin: 0 }}>{a.availability.validation}. Estimativa nacional (escala 1:1.000.000; a ANA não a recomenda para análises locais), não medição nem outorga.</p>
            </>
          ) : <p className={w.small} style={{ margin: 0 }}>{a.availability.note}</p>}
        </div>
      )}
      {a.stations && (
        <div className={s.section}>
          <h3 className={s.sectionTitle}>Estações relevantes <span className={ui.faint}>{a.stations.length} mais próximas</span></h3>
          <p className={w.small} style={{ margin: 0 }}>A relação vem da topologia da BHO 6 (código de Otto Pfafstetter), nunca só da distância.</p>
          <div className={w.rows}>
            {a.stations.map((st) => {
              const q = st.series.vazao ?? st.series.cota;
              return (
                <button key={st.code} onClick={() => useWater.setState({ selection: { kind: 'station', code: st.code } })} title={`${st.relation.label}${st.relation.validation ? `
${st.relation.validation}` : ''}`}>
                  <span>
                    <strong>{st.name}</strong> <span className={ui.faint}>{st.code} · {st.distanceKm} km · {st.kind === 'fluviometrica' ? 'fluviométrica' : 'pluviométrica'}</span>
                    <br />
                    <span className={ui.faint}>{q ? `${st.series.vazao ? 'Vazão' : 'Cota'}: ${num(q.lastValue, 1)} ${q.unit} em ${fmtDate(q.last)} (${q.staleness.state})` : 'sem série armazenada'}</span>
                  </span>
                  <span className={w.chip} data-tone={st.relation.validated === false && ['montante', 'jusante'].includes(st.relation.kind) ? 'warn' : RELATION_TONE[st.relation.kind]}>
                    {RELATION_SHORT[st.relation.kind]}{st.relation.validated === false && ['montante', 'jusante'].includes(st.relation.kind) ? ' · não validada' : ''}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}
      {a.drought && (
        <div className={s.section}>
          <h3 className={s.sectionTitle}>Situação de seca <span className={ui.faint}>Monitor de Secas · ANA</span></h3>
          {lastDrought ? (
            <>
              <div className={s.kv}><span>No ponto da captação</span><span>{lastDrought.category ? `${lastDrought.category} — ${lastDrought.label}` : 'fora do mapa'} · {monthLabel(lastDrought)}</span></div>
              {a.drought.atIntake.length > 1 && (
                <div className={s.kv}><span>Evolução</span><span>{a.drought.atIntake.slice().reverse().map((h) => `${String(h.month).padStart(2, '0')}/${h.year}: ${h.category ?? '—'}`).join(' → ')}</span></div>
              )}
              {a.drought.basinShares?.latest && a.drought.basin && (
                <>
                  <span style={{ fontSize: 14 }}>Na {a.drought.basin.name} ({a.drought.basin.code}):</span>
                  <SharesBar classes={a.drought.basinShares.latest.classes} />
                </>
              )}
            </>
          ) : (
            <div className={ui.notice}>Nenhum mapa de seca armazenado.</div>
          )}
        </div>
      )}
      {a.operational && (
        <div className={s.section}>
          <h3 className={s.sectionTitle}>Dados operacionais</h3>
          <div className={s.kv}><span>Vazão captada (informada)</span><span>{a.operational.flowCapturedM3s != null ? `${num(a.operational.flowCapturedM3s, 3)} m³/s` : 'não cadastrada'}</span></div>
          <div className={s.kv}><span>Vazão outorgada (autorizada)</span><span>{a.operational.flowGrantedM3s != null ? `${num(a.operational.flowGrantedM3s, 3)} m³/s` : 'não cadastrada'}</span></div>
          <p className={w.small} style={{ margin: 0 }}>{a.operational.note}</p>
        </div>
      )}
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Diagnóstico informativo</h3>
        <DiagnosisView d={a.diagnosis} />
      </div>
      {a.sources && <Sources list={a.sources} />}
      <div className={s.section}>
        <span className={ui.faint}>Fonte do cadastro: {it.source || '—'}</span>
        <button className={`${ui.btn} ${ui.sm} ${ui.ghost} ${ui.danger}`} style={{ alignSelf: 'flex-start' }} onClick={remove}>Excluir captação</button>
      </div>
    </Frame>
  );
}
