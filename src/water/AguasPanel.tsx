import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, CircleAlert, Droplets, FileUp, LoaderCircle, MapPin, Plus, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from './water.module.scss';
import { api, ApiError } from '../lib/api';
import { parseNum } from '../lib/importer';
import { fitGeometry, mapRef } from '../map/controller';
import { toast, useUI } from '../store';
import { DROUGHT, monthLabel, useWater, type WaterTab } from './store';
import { Help } from '../components/Help';
import { SeriesChart } from './Chart';

export interface Basin { code: string; level: number; areaKm2: number; states: string[]; maShare: number; mainRiver: string | null; name: string }
interface DroughtMap { id: number; year: number; month: number; name: string; stored: boolean; publishedAt: string | null; report: string | null }
export interface Intake { id: string; name: string; municipality: string | null; uf: string | null; lon: number | null; lat: number | null; synthetic: boolean; waterBody: string | null }
interface Overview { basins: Record<string, number>; rivers: number; stations: Record<string, number>; stationsWithSeries: number; drought: { published: number; stored: number }; intakes: number; hidroWebService: boolean }

const fmtKm2 = (v: number) => `${Math.round(v).toLocaleString('pt-BR')} km²`;
const LEVELS = [
  { level: 1, label: 'N1', hint: 'Nível 1: grandes regiões hidrográficas (Tocantins-Araguaia)' },
  { level: 2, label: 'N2', hint: 'Nível 2: bacias (Parnaíba, Mearim, Itapecuru-Munim…)' },
  { level: 3, label: 'N3', hint: 'Nível 3: sub-bacias' },
  { level: 4, label: 'N4', hint: 'Nível 4: ottobacias (detalhe do Maranhão)' },
] as const;

/** Hydrological monitoring (former Águas module): hydrography, stations, drought, groundwater and intakes over the
 * same map. Its layers live in Camadas › Recursos Hídricos; this is the consultation part, inside Análises Integradas. */
export function AguasBody() {
  const { tab, set } = useWater();
  const server = useUI((u) => u.server);
  const [ov, setOv] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<Overview>('/water/overview').then(setOv, (e) => setError(e instanceof ApiError ? e.message : 'Servidor YbyGIS indisponível.'));
  }, [server]);
  // Bacias, Estações and Aquíferos are hidden: the stored base covers the Parnaíba region (MA/PI), not the Jaguaribe/Banabuiú
  const tabs: { key: WaterTab; label: string }[] = [
    { key: 'acude', label: 'Açude Pedras Brancas' },
    { key: 'secas', label: 'Secas' },
    { key: 'captacoes', label: 'Captações' },
  ];
  const current: WaterTab = tabs.some((t) => t.key === tab) ? tab : 'acude';
  return (
    <>
      <div style={{ padding: '10px 12px 0' }}>
        <div className={ui.segmented} role="tablist" style={{ width: '100%', flexWrap: 'wrap' }}>
          {tabs.map((t) => (
            <button key={t.key} role="tab" aria-pressed={current === t.key} onClick={() => set({ tab: t.key })} style={{ flex: 1, justifyContent: 'center', padding: '0 6px' }}>
              {t.label}
            </button>
          ))}
        </div>
      </div>
      {error || server === 'offline' ? (
        <div className={s.section}>
          <div className={`${ui.notice} ${ui.warn}`}>
            <CircleAlert size={16} /> O monitoramento lê os dados oficiais pelo servidor YbyGIS, que está indisponível.
          </div>
        </div>
      ) : current === 'acude' ? (
        <Reservoir />
      ) : current === 'secas' ? (
        <Drought />
      ) : (
        <Intakes />
      )}
    </>
  );
}

interface Monitor {
  last: { date: string; volumeHm3: number; cota: number; pctPlan: number; source: string };
  informed: { date: string; volumeHm3: number; pct: number; cota: number; source: string };
  state: { state: string; basis: string; curves: { VM1: number; VM2: number; VM3: number }; releaseLs: number };
  monthly: { month: string; volumeHm3: number; pct: number; VM1: number; VM2: number; VM3: number }[];
  capacityHm3: number; pumpAlertHm3: number; note: string;
}
const STATE: Record<string, [string, string]> = { normal: ['Normal', 'good'], alerta: ['Alerta', 'warn'], seca: ['Seca', 'bad'], seca_severa: ['Seca severa', 'bad'] };

/** Monitoramento › Açude: the source of Quixadá against the drought plan's guide curves (local ANA SAR series). */
function Reservoir() {
  const [m, setM] = useState<Monitor | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api<Monitor>('/elnino/monitor').then(setM, (e) => setErr((e as Error).message)); }, []);
  if (err) return <div className={s.section}><div className={`${ui.notice} ${ui.warn}`}>{err}</div></div>;
  if (!m) return <div className={s.section}><span className={ui.faint}><LoaderCircle size={14} className="spin" /> Carregando…</span></div>;
  const st = STATE[m.state.state];
  const d2 = (iso: string) => iso.split('-').reverse().join('/');
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Açude Pedras Brancas — Quixadá/CE{' '}
        <Help title="Fontes" kind="sim">Série diária ANA — SAR ({m.last.source}). Valor de {d2(m.informed.date)}: {m.informed.source}. Estado pelas curvas guia do Plano de Gestão Proativa de Secas (COGERH 2025). {m.note}</Help></h3>
      <div className={s.kv}><span>Última medição ANA SAR</span><span>{m.last.volumeHm3.toLocaleString('pt-BR')} hm³ ({m.last.pctPlan.toLocaleString('pt-BR')}%) · cota {m.last.cota.toLocaleString('pt-BR')} m · {d2(m.last.date)}</span></div>
      <div className={s.kv}><span>Valor informado (COGERH)</span><span>{m.informed.volumeHm3.toLocaleString('pt-BR')} hm³ ({m.informed.pct.toLocaleString('pt-BR')}%) · cota {m.informed.cota.toLocaleString('pt-BR')} m · {d2(m.informed.date)}</span></div>
      <div className={`${ui.notice} ${st[1] === 'good' ? '' : ui.warn}`}>Estado do plano no mês: <b>{st[0]}</b> (curvas: VM1 {m.state.curves.VM1}%, VM2 {m.state.curves.VM2}%, VM3 {m.state.curves.VM3}%) · liberação máxima {m.state.releaseLs} L/s · alerta de bombeamento em {m.pumpAlertHm3} hm³.</div>
      <SeriesChart points={m.monthly.map((x) => [`${x.month}-01`, x.pct])} unit="% de 456 hm³ (média mensal)" color="#38bdf8" kind="line" label="Volume"
        second={{ values: m.monthly.map((x) => x.VM1), color: '#eab308', label: 'VM1 (alerta abaixo)', dashed: true }} refLine={{ value: m.monthly[m.monthly.length - 1].VM3, label: `VM3 do mês atual (${m.monthly[m.monthly.length - 1].VM3}%) — seca severa abaixo` }} />
    </div>
  );
}

function LayerToggle({ layer, label }: { layer: Parameters<ReturnType<typeof useWater.getState>['toggle']>[0]; label: string }) {
  const on = useWater((x) => x.layers[layer].visible);
  return (
    <label className={ui.row} style={{ gap: 8, fontSize: 14 }}>
      <input type="checkbox" checked={on} onChange={() => useWater.getState().toggle(layer)} /> {label}
    </label>
  );
}

function Hydrography({ ov }: { ov: Overview | null }) {
  const level = useWater((x) => x.level);
  const [basins, setBasins] = useState<Basin[] | null>(null);
  useEffect(() => {
    api<Basin[]>('/water/basins').then((all) => setBasins(all.filter((b) => b.level <= 2)), () => setBasins([]));
  }, []);
  // level 1 (Tocantins-Araguaia) and the level-2 basins with a real share of Maranhão, largest share of the state first
  const ma = (basins ?? []).filter((b) => (b.level === 1 || !b.code.startsWith('6')) && b.maShare > 0.005).sort((a, b) => b.maShare * b.areaKm2 - a.maShare * a.areaKm2);
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>
          Camadas <span className={ui.faint}>BHO 6 · ANA</span>
        </h3>
        <LayerToggle layer="basins" label="Bacias e ottobacias" />
        <LayerToggle layer="rivers" label={ov && !ov.rivers ? 'Rios e drenagens (ANA BHO 2017, visualização)' : 'Rios e drenagens (BHO 6)'} />
        <LayerToggle layer="ma" label="Limite do Maranhão (IBGE)" />
        <div>
          <span className={ui.faint} style={{ display: 'block', marginBottom: 6 }}>Nível de Otto Pfafstetter</span>
          <div className={ui.segmented} role="group" aria-label="Nível das bacias">
            {LEVELS.map((l) => (
              <button key={l.level} title={l.hint} aria-pressed={level === l.level} onClick={() => useWater.getState().set({ level: l.level })}>
                {l.label}
              </button>
            ))}
          </div>
          <p className={w.small} style={{ margin: '6px 0 0' }}>{LEVELS.find((l) => l.level === level)?.hint}</p>
        </div>
        {ov && !ov.rivers && (
          <div className={ui.notice}>
            Os trechos da BHO 6 vêm de um serviço da ANA que estava fora do ar. A drenagem é desenhada pelo serviço oficial da BHO 2017 (Atlas Águas), só para visualização: seus códigos de trecho diferem da BHO 6 e não entram nas relações de montante e jusante, que usam somente a BHO 6.
          </div>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>
          Bacias associadas ao Maranhão <span className={ui.faint}>nível 2 · extensão completa</span>
        </h3>
        {!basins ? (
          <span className={ui.faint}>
            <LoaderCircle size={14} className="spin" /> Carregando…
          </span>
        ) : (
          <div className={w.rows}>
            {ma.map((b) => (
              <button key={b.code} onClick={() => selectBasin(b.code)} title={`Ottobacia ${b.code}`}>
                <span>
                  <strong>{b.name}</strong>
                  <br />
                  <span className={ui.faint}>
                    {b.code} · nível {b.level} · {fmtKm2(b.areaKm2)} · {b.states.join(', ')}
                  </span>
                </span>
                <span className={w.chip} data-tone={b.maShare < 0.99 ? 'info' : undefined} title="Parte da bacia dentro do Maranhão">
                  MA {Math.round(b.maShare * 100)}%
                </span>
              </button>
            ))}
          </div>
        )}
        <p className={w.small}>Nenhuma bacia é recortada na divisa: o mapa mostra a área completa, inclusive em outros estados.</p>
      </div>
    </>
  );
}

export async function selectBasin(code: string) {
  useWater.setState({ selection: { kind: 'basin', code } });
  useUI.setState({ selectedZoneIds: [], selectedProperty: null });
  try {
    const f = await api<{ geometry: GeoJSON.Geometry }>(`/water/basins/${code}/geojson`);
    fitGeometry(f.geometry, 11);
  } catch {
    /* the panel reports the error */
  }
}

function Stations({ ov }: { ov: Overview | null }) {
  const [busy, setBusy] = useState(false);
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>
          Estações hidrológicas <span className={ui.faint}>inventário ANA</span>
        </h3>
        <LayerToggle layer="stations" label="Mostrar estações" />
        <div className={w.legend}>
          <span><i style={{ background: '#0ea5e9' }} /> Fluviométrica (nível, vazão)</span>
          <span><i style={{ background: '#a78bfa' }} /> Pluviométrica (chuva)</span>
          <span><i style={{ background: 'transparent', borderColor: '#fff', borderWidth: 2 }} /> Anel branco: telemétrica</span>
          <span><i style={{ background: '#0ea5e9', opacity: 0.45 }} /> Translúcida: fora de operação</span>
        </div>
        <p className={w.small}>
          Telemetria é o modo de transmissão, não o tipo de medição. Clique em uma estação para ver a ficha, a última medição e a série histórica.
        </p>
        {ov && (
          <div className={w.stats}>
            <div><span>Fluviométricas</span><strong>{(ov.stations.fluviometrica ?? 0).toLocaleString('pt-BR')}</strong></div>
            <div><span>Pluviométricas</span><strong>{(ov.stations.pluviometrica ?? 0).toLocaleString('pt-BR')}</strong></div>
            <div><span>Com série salva</span><strong>{ov.stationsWithSeries}</strong></div>
          </div>
        )}
        {ov && !Object.keys(ov.stations).length && (
          <div className={ui.notice}>Inventário de estações ainda não importado (serviço do SNIRH indisponível durante a importação).</div>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Séries hidrológicas</h3>
        <p className={w.small}>Arquivos do HidroWeb e séries de monitoramento próprio são importados em Dados › Recursos Hídricos.</p>
        <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => useUI.setState({ page: 'dados' })}><FileUp size={15} /> Importar em Dados</button>
        <p className={w.small}>
          {ov?.hidroWebService ? 'HidroWebService configurado: as séries são consultadas pela API oficial.' : 'HidroWebService (API oficial) não configurado: exige credenciais da ANA no servidor.'}
        </p>
      </div>
    </>
  );
}

function Drought() {
  const drought = useWater((x) => x.drought);
  const visible = useWater((x) => x.layers.drought.visible);
  const [maps, setMaps] = useState<DroughtMap[] | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () => api<{ maps: DroughtMap[] }>('/water/drought/maps').then((d) => setMaps(d.maps), () => setMaps([]));
  useEffect(() => {
    load();
  }, []);
  // default: the most recent month actually published (not the current month)
  useEffect(() => {
    if (maps?.length && !drought) choose(maps[0]);
  }, [maps]); // eslint-disable-line react-hooks/exhaustive-deps
  async function choose(m: DroughtMap) {
    if (!m.stored) {
      setBusy(true);
      try {
        await api(`/water/drought/maps/${m.year}/${m.month}/import`, { method: 'POST', timeout: 180000 });
        await load();
      } catch (e) {
        toast(`Mapa de ${monthLabel(m)} indisponível: ${(e as Error).message}`, 'erro');
        setBusy(false);
        return;
      }
      setBusy(false);
    }
    useWater.setState({ drought: { year: m.year, month: m.month } });
    useWater.getState().toggle('drought', true);
  }
  const i = maps?.findIndex((m) => drought && m.year === drought.year && m.month === drought.month) ?? -1;
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>
        Monitor de Secas <span className={ui.faint}>ANA · mensal</span>
      </h3>
      <LayerToggle layer="drought" label="Mostrar severidade da seca" />
      {!maps ? (
        <span className={ui.faint}><LoaderCircle size={14} className="spin" /> Consultando os mapas publicados…</span>
      ) : !maps.length ? (
        <div className={ui.notice}>Catálogo do Monitor de Secas indisponível.</div>
      ) : (
        <>
          <div className={ui.row} style={{ gap: 6 }}>
            <button className={ui.iconBtn} disabled={i >= maps.length - 1 || busy} onClick={() => choose(maps[i + 1])} aria-label="Mês anterior">
              <ChevronLeft size={16} />
            </button>
            <select className={ui.select} value={i} disabled={busy} onChange={(e) => choose(maps[+e.target.value])} aria-label="Mês do mapa de seca">
              {maps.map((m, k) => (
                <option key={m.id} value={k}>
                  {monthLabel(m)}{k === 0 ? ' — mais recente publicado' : ''}{m.stored ? '' : ' (baixar)'}
                </option>
              ))}
            </select>
            <button className={ui.iconBtn} disabled={i <= 0 || busy} onClick={() => choose(maps[i - 1])} aria-label="Mês seguinte">
              <ChevronRight size={16} />
            </button>
            {busy && <LoaderCircle size={15} className="spin" />}
          </div>
          {i > 0 && (
            <button className={`${ui.btn} ${ui.sm}`} onClick={() => choose(maps[0])} style={{ alignSelf: 'flex-start' }}>
              Voltar ao mais recente ({monthLabel(maps[0])})
            </button>
          )}
          <div className={w.legend}>
            {DROUGHT.map((d) => (
              <span key={d.key}><i style={{ background: d.key === 'SI' ? 'transparent' : d.color }} /> {d.label}</span>
            ))}
          </div>
          <p className={w.small}>
            {maps.length} meses publicados (de {monthLabel(maps[maps.length - 1])} a {monthLabel(maps[0])}); {maps.filter((m) => m.stored).length} armazenados. Meses
            anteriores são baixados quando escolhidos. A linha do tempo é independente das datas das imagens CBERS-4A.
          </p>
          {!visible && <p className={w.small}>A camada está oculta.</p>}
          <div className={ui.notice}>
            O Monitor de Secas mostra a condição observada de seca. Não indica vazão disponível, volume armazenado nem risco de desabastecimento.
          </div>
          {maps[i]?.report && (
            <a className={w.small} href={maps[i].report!} target="_blank" rel="noreferrer">Relatório oficial do mês (PDF)</a>
          )}
        </>
      )}
    </div>
  );
}

function Intakes() {
  const [list, setList] = useState<Intake[] | null>(null);
  const [form, setForm] = useState<null | { name: string; lat: string; lon: string; waterBody: string; municipality: string; supplySystem: string; flowCaptured: string; flowGranted: string; source: string }>(null);
  const placing = useWater((x) => x.placing);
  const rev = useWater((x) => x.intakesRev);
  useEffect(() => {
    api<Intake[]>('/water/intakes').then(setList, () => setList([]));
  }, [rev]);
  useEffect(() => {
    const onPlace = (e: Event) => {
      const [lon, lat] = (e as CustomEvent<[number, number]>).detail;
      setForm((f) => (f ? { ...f, lat: lat.toFixed(6), lon: lon.toFixed(6) } : f));
    };
    window.addEventListener('ybygis:intake-place', onPlace);
    return () => window.removeEventListener('ybygis:intake-place', onPlace);
  }, []);
  const blank = { name: '', lat: '', lon: '', waterBody: '', municipality: '', supplySystem: '', flowCaptured: '', flowGranted: '', source: '' };
  async function save() {
    if (!form) return;
    const n = (v: string) => (v.trim() ? parseNum(v) : null);
    const lat = n(form.lat);
    const lon = n(form.lon);
    if (!form.name.trim()) return toast('Informe o nome da captação.', 'erro');
    if ((lat == null) !== (lon == null)) return toast('Informe latitude e longitude, ou deixe as duas em branco.', 'erro');
    try {
      const it = await api<Intake>('/water/intakes', {
        method: 'POST',
        json: { name: form.name.trim(), lat, lon, waterBody: form.waterBody || null, municipality: form.municipality || null, supplySystem: form.supplySystem || null,
          flowCapturedM3s: n(form.flowCaptured), flowGrantedM3s: n(form.flowGranted), source: form.source || 'Cadastro manual no YbyGIS', uf: null },
      });
      setForm(null);
      useWater.setState((x) => ({ intakesRev: x.intakesRev + 1, selection: { kind: 'intake', id: it.id } }));
    } catch (e) {
      toast(`Captação não salva: ${(e as Error).message}`, 'erro');
    }
  }
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Captações de água</h3>
        <LayerToggle layer="intakes" label="Mostrar captações" />
        <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
          <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} onClick={() => setForm(form ? null : blank)}>
            <Plus size={15} /> Nova captação
          </button>
          <button className={`${ui.btn} ${ui.sm}`} onClick={() => useUI.setState({ page: 'dados' })}><FileUp size={15} /> Importar em Dados</button>
        </div>
        {form && (
          <div className={w.form}>
            <label className={`${ui.field} ${w.full}`}><span>Nome *</span><input className={ui.input} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label className={ui.field}><span>Latitude</span><input className={ui.input} value={form.lat} onChange={(e) => setForm({ ...form, lat: e.target.value })} placeholder="-3,63" /></label>
            <label className={ui.field}><span>Longitude</span><input className={ui.input} value={form.lon} onChange={(e) => setForm({ ...form, lon: e.target.value })} placeholder="-44,38" /></label>
            <button className={`${ui.btn} ${ui.sm} ${w.full}`} aria-pressed={placing} onClick={() => useWater.setState({ placing: !placing })}>
              <MapPin size={15} /> {placing ? 'Clique no mapa para posicionar…' : 'Marcar no mapa'}
            </button>
            <label className={ui.field}><span>Manancial / rio</span><input className={ui.input} value={form.waterBody} onChange={(e) => setForm({ ...form, waterBody: e.target.value })} /></label>
            <label className={ui.field}><span>Município</span><input className={ui.input} value={form.municipality} onChange={(e) => setForm({ ...form, municipality: e.target.value })} /></label>
            <label className={`${ui.field} ${w.full}`}><span>Sistema de abastecimento</span><input className={ui.input} value={form.supplySystem} onChange={(e) => setForm({ ...form, supplySystem: e.target.value })} /></label>
            <label className={ui.field}><span>Vazão captada (m³/s)</span><input className={ui.input} value={form.flowCaptured} onChange={(e) => setForm({ ...form, flowCaptured: e.target.value })} /></label>
            <label className={ui.field}><span>Vazão outorgada (m³/s)</span><input className={ui.input} value={form.flowGranted} onChange={(e) => setForm({ ...form, flowGranted: e.target.value })} /></label>
            <label className={`${ui.field} ${w.full}`}><span>Fonte da informação</span><input className={ui.input} value={form.source} onChange={(e) => setForm({ ...form, source: e.target.value })} /></label>
            <div className={`${ui.row} ${w.full}`} style={{ gap: 6, justifyContent: 'flex-end' }}>
              <button className={`${ui.btn} ${ui.sm} ${ui.ghost}`} onClick={() => setForm(null)}>Cancelar</button>
              <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} onClick={save}>Salvar</button>
            </div>
          </div>
        )}
        <p className={w.small}>Sem coordenadas, a captação é salva mas não aparece no mapa: nenhuma posição é inventada.</p>
      </div>
      <div className={s.section}>
        {!list ? (
          <span className={ui.faint}><LoaderCircle size={14} className="spin" /> Carregando…</span>
        ) : !list.length ? (
          <div className={ui.notice}>Nenhuma captação cadastrada.</div>
        ) : (
          <div className={w.rows}>
            {list.map((it) => (
              <button
                key={it.id}
                onClick={() => {
                  useWater.setState({ selection: { kind: 'intake', id: it.id } });
                  if (it.lon != null && it.lat != null) mapRef.map?.flyTo({ center: [it.lon, it.lat], zoom: 11 });
                }}
              >
                <span>
                  <strong>{it.name}</strong>
                  <br />
                  <span className={ui.faint}>{[it.waterBody, it.municipality, it.uf].filter(Boolean).join(' · ') || 'sem detalhes'}</span>
                </span>
                {it.synthetic && <span className={w.chip} data-tone="warn">demonstração</span>}
                {it.lon == null && <span className={w.chip}>sem localização</span>}
              </button>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
