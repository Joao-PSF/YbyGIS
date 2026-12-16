import { useEffect, useMemo, useState } from 'react';
import { Crosshair, LoaderCircle, MapPin, Pencil, Plus, Search, Trash2 } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api, ApiError } from '../lib/api';
import { fitGeometry, mapRef } from '../map/controller';
import { confirmAction, toast, useUI } from '../store';
import { Help } from '../components/Help';
import { useWater } from '../water/store';
import { KIND_LABEL } from './AssetCard';
import { currentSystem, loadStudyQuiet, openStudy, useStudy } from './study';
import { STUDY_MODEL, drawNetwork, loadModel, useHyd, type HydElement } from './hydraulic';

const n = (v: unknown, d = 1) => (typeof v !== 'number' || !Number.isFinite(v) ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));
const errText = (e: unknown) => {
  const d = e instanceof ApiError ? (e.detail as { message?: string; errors?: string[]; links?: string[]; hydraulicElements?: string[] } | string) : null;
  if (typeof d === 'string') return d;
  if (d) return [d.message, ...(d.errors ?? []), d.links?.length ? `conexões: ${d.links.join(', ')}` : '', d.hydraulicElements?.length ? `elementos: ${d.hydraulicElements.join(', ')}` : ''].filter(Boolean).join(' · ');
  return (e as Error).message;
};
/** One map click → lon/lat (crosshair cursor until then; Esc on the map keeps working). */
export function pickPoint(): Promise<[number, number]> {
  const map = mapRef.map;
  if (!map) return Promise.reject(new Error('Mapa indisponível.'));
  map.getCanvas().style.cursor = 'crosshair';
  toast('Clique no mapa para escolher a posição.');
  return new Promise((ok) => map.once('click', (e) => (map.getCanvas().style.cursor = '', ok([+e.lngLat.lng.toFixed(6), +e.lngLat.lat.toFixed(6)]))));
}

type Item = { id: string; name: string; group: string; sub: string; kind: 'asset' | 'hyd'; etype?: string; geom?: GeoJSON.Geometry; props?: Record<string, unknown> };
const GROUPS = ['Sistemas de abastecimento', 'Redes hidráulicas', 'Mananciais', 'Captações superficiais', 'Poços', 'Bombas', 'ETAs', 'Reservatórios e tanques', 'Adutoras', 'Tubulações', 'Válvulas', 'Nós hidráulicos', 'Setores', 'Matrículas'];
const BIZ: Record<string, string> = { manancial: 'Mananciais', captacao: 'Captações superficiais', poco: 'Poços', eta: 'ETAs', reservatorio: 'Reservatórios e tanques', setor: 'Setores', adutora: 'Adutoras', rede: 'Tubulações' };

/** Ativos › Cadastro: every registered entity and the EPANET elements that represent them; manual create/edit/delete.
 * Bulk import stays in Dados. */
export function AssetsCatalog() {
  const data = useStudy((x) => x.data);
  const m = useHyd((x) => x.models[STUDY_MODEL]);
  const [q, setQ] = useState('');
  const [openG, setOpenG] = useState<string | null>('Poços');
  const [form, setForm] = useState<string | null>(null);
  const [edit, setEdit] = useState<Item | null>(null);
  useEffect(() => {
    if (STUDY_MODEL && !m?.elements) loadModel(STUDY_MODEL).catch(() => null);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const items = useMemo(() => {
    const out: Item[] = [{ id: data?.system ?? currentSystem(), name: data?.name ?? 'Sistema', group: GROUPS[0], sub: 'sistema', kind: 'asset' }];
    if (m) out.push({ id: m.id, name: m.name, group: GROUPS[1], sub: `${m.summary.junctions} nós · ${m.summary.pipes} tubulações · rev. ${m.rev}`, kind: 'asset' });
    for (const f of data?.assets.features ?? []) {
      const p = f.properties as Record<string, unknown>;
      out.push({ id: String(p.id), name: String(p.name), group: BIZ[String(p.kind)] ?? 'Outros', sub: `${KIND_LABEL[String(p.kind)] ?? p.kind} · ${String(p.situacao ?? '')}${p.synthetic ? ' · demonstrativo' : ''}`, kind: 'asset', geom: f.geometry, props: p });
    }
    const geo = new Map((m?.geojson?.nodes.features ?? []).concat(m?.geojson?.links.features as never[] ?? []).map((f) => [String(f.properties?.id), f.geometry]));
    for (const [id, e] of Object.entries(m?.elements?.nodes ?? {})) {
      const g = e.type === 'Junction' ? 'Nós hidráulicos' : 'Reservatórios e tanques';
      out.push({ id, name: id, group: g, sub: `EPANET ${e.type}${m?.map?.[id]?.asset ? ` · ${m.map[id].asset}` : m?.map?.[id]?.sector ? ` · setor ${m.map[id].sector}` : ''}`, kind: 'hyd', etype: e.type, geom: geo.get(id) });
    }
    for (const [id, e] of Object.entries(m?.elements?.links ?? {})) {
      const role = (m?.map?.[id] as { role?: string } | undefined)?.role;
      const g = e.type === 'Pump' ? 'Bombas' : e.type === 'Valve' ? 'Válvulas' : role === 'adutora' ? 'Adutoras' : 'Tubulações';
      out.push({ id, name: id, group: g, sub: `EPANET ${e.type}${e.type === 'Pipe' ? ` · DN ${n(e.diameterMm, 0)} · ${n(e.lengthM, 0)} m` : e.type === 'Valve' ? ` · ${e.valveType}` : ''}`, kind: 'hyd', etype: e.type, geom: geo.get(id) });
    }
    return out;
  }, [data, m]);
  const ql = q.trim().toLowerCase();
  const shown = ql ? items.filter((x) => `${x.id} ${x.name} ${x.sub} ${x.group}`.toLowerCase().includes(ql)) : items;
  const locate = (x: Item) => {
    if (x.geom) fitGeometry(x.geom, 16);
    useWater.setState({ selection: x.kind === 'hyd' ? { kind: 'hyd', id: x.id, etype: x.etype!, model: STUDY_MODEL } : x.props ? { kind: 'asset', props: x.props } : null });
  };
  async function remove(x: Item) {
    try {
      const dep = x.kind === 'hyd' ? await api<{ links: string[]; controls: string[]; scenarios: string[] }>(`/hydraulic/models/${STUDY_MODEL}/elements/${encodeURIComponent(x.id)}/dependencies`)
        : await api<{ links: string[]; hydraulicElements: string[]; scenarios: string[] }>(`/system/assets/${x.id}/dependencies`);
      const blockers = [...(dep.links ?? []), ...((dep as { hydraulicElements?: string[] }).hydraulicElements ?? [])];
      if (blockers.length) return toast(`${x.name} tem dependências (${blockers.join(', ')}): remova-as antes ou desative o ativo (situação “desligado”).`, 'erro');
      confirmAction(`Excluir ${x.name}?`, `A exclusão é permanente${dep.scenarios.length ? `; cenários que o citam: ${dep.scenarios.join(', ')} (ficarão desatualizados)` : ''}. Para só tirar de operação, prefira desativar.`, 'Excluir', async () => {
        try {
          await api(x.kind === 'hyd' ? `/hydraulic/models/${STUDY_MODEL}/elements/${encodeURIComponent(x.id)}` : `/system/assets/${x.id}`, { method: 'DELETE' });
          await refresh(x.kind);
          toast(`${x.name} excluído.`);
        } catch (e) {
          toast(errText(e), 'erro');
        }
      });
    } catch (e) {
      toast(errText(e), 'erro');
    }
  }
  if (!data) return <span className={ui.faint}><LoaderCircle size={14} className="spin" /> Abrindo o estudo…</span>;
  return (
    <>
      <div className={s.section}>
        <div className={ui.row} style={{ gap: 6 }}>
          <label className={ui.row} style={{ flex: 1, gap: 4 }}><Search size={15} /><input className={ui.input} placeholder="Pesquisar por nome, tipo ou identificador" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Pesquisar ativos" /></label>
          <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} onClick={() => (setForm(form ? null : 'poco'), setEdit(null))} aria-expanded={!!form}><Plus size={14} /> Novo</button>
        </div>
        <span className={ui.faint} style={{ fontSize: 12 }}>
          <Help title="Elementos EPANET">Cadastro e edição manual, um elemento por vez. Importação em lote (CSV, XLSX, GeoJSON, INP) fica em Dados. Entidades do YbyGIS (captação, ETA, matrícula) não são elementos do EPANET: os elementos hidráulicos apenas apontam para elas. Nós (Junctions), níveis fixos (Reservoirs), tanques (Tanks), tubulações (Pipes), bombas (Pumps) e válvulas (Valves). Padrões, curvas e controles são configurações do modelo, editadas junto com o elemento (curva da bomba, controles por nível ou horário). Toda alteração é revalidada e testada no EPANET antes de gravar; cenários antigos passam a “desatualizado”.</Help></span>
        {form && <NewElement kind={form} setKind={setForm} onDone={() => setForm(null)} />}
        {edit && <EditElement item={edit} onDone={() => setEdit(null)} />}
      </div>
      <div className={s.section}>
        {GROUPS.map((g) => {
          const list = shown.filter((x) => x.group === g);
          if (g === 'Matrículas') return <MatriculasGroup key={g} open={openG === g || !!ql} toggle={() => setOpenG(openG === g ? null : g)} onNew={() => setForm('matricula')} />;
          if (!list.length) return null;
          const o = openG === g || !!ql;
          return (
            <div key={g}>
              <button className={s.accBtn} aria-expanded={o} onClick={() => setOpenG(o ? null : g)}><strong>{g}</strong> <span className={ui.faint}>{list.length}</span></button>
              {o && <div className={w.rows}>{list.map((x) => (
                <div key={x.kind + x.id} className={s.kv} style={{ alignItems: 'center' }}>
                  <span style={{ minWidth: 0 }}><strong style={{ fontSize: 13 }}>{x.name}</strong><br /><span className={ui.faint} style={{ fontSize: 11 }}>{x.id !== x.name ? `${x.id} · ` : ''}{x.sub}</span></span>
                  <span className={ui.row} style={{ gap: 2 }}>
                    {x.geom && <button className={ui.iconBtn} onClick={() => locate(x)} title="Localizar e abrir a ficha" aria-label={`Localizar ${x.name}`}><MapPin size={15} /></button>}
                    {(x.kind === 'hyd' || x.props) && <button className={ui.iconBtn} onClick={() => (x.kind === 'hyd' ? (setEdit(x), setForm(null)) : locate(x))} title="Editar" aria-label={`Editar ${x.name}`}><Pencil size={15} /></button>}
                    {(x.kind === 'hyd' || x.props) && <button className={ui.iconBtn} onClick={() => remove(x)} title="Excluir (verifica dependências)" aria-label={`Excluir ${x.name}`}><Trash2 size={15} /></button>}
                  </span>
                </div>
              ))}</div>}
            </div>
          );
        })}
      </div>
    </>
  );
}

async function refresh(kind: 'asset' | 'hyd') {
  if (kind === 'hyd') {
    await loadModel(STUDY_MODEL, true);
    drawNetwork(mapRef.map);
  }
  loadStudyQuiet();
}

function MatriculasGroup({ open, toggle, onNew }: { open: boolean; toggle: () => void; onNew: () => void }) {
  const ds = useStudy((x) => x.data?.consumers);
  const total = Object.values(ds ?? {}).reduce((t, c) => t + c.total, 0);
  return (
    <div>
      <button className={s.accBtn} aria-expanded={open} onClick={toggle}><strong>Matrículas</strong> <span className={ui.faint}>{n(total, 0)} nos setores</span></button>
      {open && (
        <div className={w.rows}>
          <span className={ui.faint} style={{ fontSize: 12 }}>Base DEMONSTRATIVA <Help title="Base de matrículas" kind="sim">Imóveis sintéticos junto às ruas (OpenStreetMap), ligados a setor e nó hidráulico. Pesquise uma matrícula na busca do mapa; clique num ponto para abrir a ficha.</Help></span>
          <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={onNew}><Plus size={14} /> Nova matrícula</button>
        </div>
      )}
    </div>
  );
}

const KINDS: [string, string][] = [
  ['poco', 'Poço (ativo)'], ['captacao', 'Captação superficial (ativo)'], ['eta', 'ETA (ativo)'], ['reservatorio', 'Reservatório (ativo)'],
  ['Junction', 'Nó hidráulico (EPANET)'], ['Tank', 'Tanque (EPANET)'], ['Reservoir', 'Nível fixo (EPANET)'], ['Pipe', 'Tubulação (EPANET)'], ['Pump', 'Bomba (EPANET)'], ['Valve', 'Válvula (EPANET)'],
  ['matricula', 'Matrícula'],
];
const FIELDS: Record<string, [string, string, string][]> = { // key, label, unit
  poco: [['capacidade_nominal_ls', 'Capacidade nominal', 'L/s'], ['capacidade_maxima_ls', 'Capacidade máxima', 'L/s'], ['profundidade_m', 'Profundidade', 'm'], ['nivel_estatico_m', 'Nível estático', 'm'], ['nivel_dinamico_m', 'Nível dinâmico', 'm']],
  captacao: [['capacidade_nominal_ls', 'Capacidade nominal', 'L/s'], ['vazao_outorgada_ls', 'Vazão outorgada', 'L/s']],
  eta: [['capacidade_nominal_ls', 'Capacidade de tratamento', 'L/s']],
  reservatorio: [['volume_m3', 'Volume', 'm³'], ['capacidade_transferencia_ls', 'Capacidade de transferência', 'L/s']],
  Junction: [['elevation', 'Cota', 'm'], ['base_demand_ls', 'Demanda base', 'L/s']],
  Tank: [['elevation', 'Cota do fundo', 'm'], ['init_level', 'Nível inicial', 'm'], ['min_level', 'Nível mínimo', 'm'], ['max_level', 'Nível máximo', 'm'], ['diameter_m', 'Diâmetro', 'm']],
  Reservoir: [['head', 'Carga (nível da água)', 'm']],
  Pipe: [['diameter_mm', 'Diâmetro', 'mm'], ['length_m', 'Comprimento (vazio = pelo traçado)', 'm'], ['roughness', 'Rugosidade Hazen-Williams C', '—']],
  Pump: [['speed', 'Rotação relativa', '×']],
  Valve: [['diameter_mm', 'Diâmetro', 'mm'], ['setting', 'Ajuste (FCV: L/s; PRV/PSV: mca)', '—']],
};

function NewElement({ kind, setKind, onDone }: { kind: string; setKind: (k: string) => void; onDone: () => void }) {
  const m = useHyd((x) => x.models[STUDY_MODEL]);
  const data = useStudy((x) => x.data);
  const [f, setF] = useState<Record<string, string>>({});
  const [xy, setXy] = useState<[number, number] | null>(null);
  const [busy, setBusy] = useState(false);
  const [sug, setSug] = useState<Suggest | null>(null);
  const bizKind = ['poco', 'captacao', 'eta', 'reservatorio'].includes(kind);
  const isLink = ['Pipe', 'Pump', 'Valve'].includes(kind);
  const nodes = Object.keys(m?.elements?.nodes ?? {});
  const tanks = Object.entries(m?.elements?.nodes ?? {}).filter(([, e]) => e.type === 'Tank').map(([k]) => k);
  const assets = (data?.assets.features ?? []).map((x) => x.properties as { id: string; name: string; kind: string });
  const set = (k: string, v: string) => setF((o) => ({ ...o, [k]: v }));
  const numF = (k: string) => (f[k]?.trim() ? Number(f[k].replace(',', '.')) : undefined);
  async function pick() {
    const p = await pickPoint();
    setXy(p);
    if (kind === 'matricula') setSug(await api<Suggest>(`/consumers/${currentSystem()}/suggest?lon=${p[0]}&lat=${p[1]}`));
  }
  async function save() {
    setBusy(true);
    try {
      if (kind === 'matricula') {
        if (!xy || !sug?.sector) throw new Error('Escolha no mapa um ponto dentro de um setor.');
        const r = await api<{ note: string; node: string }>(`/consumers/${currentSystem()}`, { method: 'POST', json: {
          matricula: f.matricula, lon: xy[0], lat: xy[1], cat: f.cat || 'RESIDENCIAL', situacao: f.situacao || 'ATIVA', economias: numF('economias') ?? 1,
          consumo: numF('consumo') ?? null, consumo_origem: f.consumo_origem || 'informado', setor_id: sug.sector.id, no_hidraulico: f.node || sug.nodes[0]?.id, confirmado: f.confirm === '1' } });
        toast(`Matrícula gravada (nó ${r.node}). ${r.note}`);
        const ds = (await import('../store')).useWorkspace.getState().datasets.find((d) => d.id === `${currentSystem()}-ruas`);
        if (ds?.remote) (await import('../lib/sync')).connect();
      } else if (bizKind) {
        if (!xy || !f.name) throw new Error('Informe o nome e escolha a localização no mapa.');
        const attrs: Record<string, unknown> = { situacao: f.situacao || 'em operação' };
        for (const [k] of FIELDS[kind]) if (f[k]) attrs[k] = f[k];
        await api('/system/assets', { method: 'POST', json: { kind, name: f.name, system: currentSystem(), geometry: { type: 'Point', coordinates: xy }, attrs } });
        await refresh('asset');
        toast(`${f.name} cadastrado. Para participar da simulação EPANET, crie os elementos hidráulicos (bomba, nó, tubulação) e associe-os a ele.`);
      } else {
        const props: Record<string, unknown> = {};
        for (const [k] of FIELDS[kind]) if (f[k]?.trim()) props[k] = numF(k);
        if (kind === 'Pump') props.curve = [[0, numF('h0')], [numF('qd'), numF('hd')], [numF('qm'), numF('hm')]];
        if (kind === 'Valve') props.valve_type = f.valve_type || 'FCV';
        if (isLink && f.status) props.status = f.status;
        const controls = kind === 'Pump' && f.ctl_tank ? [{ kind: 'nivel', tank: f.ctl_tank, op: '>', value: numF('ctl_off'), status: 'CLOSED' }, { kind: 'nivel', tank: f.ctl_tank, op: '<', value: numF('ctl_on'), status: 'OPEN' }] : [];
        await api(`/hydraulic/models/${STUDY_MODEL}/elements`, { method: 'POST', json: {
          etype: kind, id: f.id, coordinates: isLink ? null : xy, start: f.start, end: f.end, props, controls,
          connect_to: f.connect_to || null, connect_diameter_mm: numF('connect_diameter_mm') ?? 150, asset: f.asset || null, sector: f.sector || null, base_rev: m?.rev } });
        await refresh('hyd');
        toast(`${f.id} adicionado ao modelo (validado e testado no EPANET).`);
      }
      onDone();
    } catch (e) {
      toast(errText(e), 'erro');
    } finally {
      setBusy(false);
    }
  }
  const inp = (k: string, label: string, unit = '', ph = '') => (
    <label className={ui.field} key={k}><span>{label}{unit && unit !== '—' ? <span className={ui.faint}> ({unit})</span> : null}</span><input className={ui.input} value={f[k] ?? ''} placeholder={ph} onChange={(e) => set(k, e.target.value)} /></label>
  );
  return (
    <form className={w.form} onSubmit={(e) => (e.preventDefault(), save())}>
      <label className={`${ui.field} ${w.full}`}><span>Tipo</span>
        <select className={ui.select} value={kind} onChange={(e) => (setKind(e.target.value), setF({}), setSug(null))}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      </label>
      {bizKind && inp('name', 'Nome')}
      {!bizKind && kind !== 'matricula' && inp('id', 'Identificador EPANET', '', 'ex.: PB-P3 (sem espaços)')}
      {kind === 'matricula' && inp('matricula', 'Matrícula', '', 'ex.: IT-NOVA-001')}
      {!isLink && (
        <div className={`${ui.row} ${w.full}`} style={{ gap: 6 }}>
          <button type="button" className={`${ui.btn} ${ui.sm}`} onClick={pick}><Crosshair size={14} /> Escolher no mapa</button>
          <span className={ui.faint} style={{ fontSize: 12 }}>{xy ? `${xy[1].toFixed(5)}, ${xy[0].toFixed(5)}` : 'sem localização'}</span>
        </div>
      )}
      {isLink && (
        <>
          <label className={ui.field}><span>Nó inicial</span><select className={ui.select} value={f.start ?? ''} onChange={(e) => set('start', e.target.value)}><option value="">—</option>{nodes.map((x) => <option key={x}>{x}</option>)}</select></label>
          <label className={ui.field}><span>Nó final</span><select className={ui.select} value={f.end ?? ''} onChange={(e) => set('end', e.target.value)}><option value="">—</option>{nodes.map((x) => <option key={x}>{x}</option>)}</select></label>
          <label className={ui.field}><span>Estado operacional</span><select className={ui.select} value={f.status ?? 'OPEN'} onChange={(e) => set('status', e.target.value)}><option value="OPEN">aberto/ligado</option><option value="CLOSED">fechado/desligado</option></select></label>
        </>
      )}
      {['Junction', 'Tank', 'Reservoir'].includes(kind) && (
        <>
          <label className={ui.field}><span>Ligar ao nó (nova tubulação)</span><select className={ui.select} value={f.connect_to ?? ''} onChange={(e) => set('connect_to', e.target.value)}><option value="">—</option>{nodes.map((x) => <option key={x}>{x}</option>)}</select></label>
          {inp('connect_diameter_mm', 'Diâmetro da ligação', 'mm', '150')}
        </>
      )}
      {(FIELDS[kind] ?? []).map(([k, l, u]) => inp(k, l, u))}
      {kind === 'Valve' && <label className={ui.field}><span>Tipo de válvula</span><select className={ui.select} value={f.valve_type ?? 'FCV'} onChange={(e) => set('valve_type', e.target.value)}>{['FCV', 'PRV', 'PSV', 'TCV', 'PBV'].map((x) => <option key={x}>{x}</option>)}</select></label>}
      {kind === 'Pump' && (
        <>
          <strong className={w.full} style={{ fontSize: 12 }}>Curva (3 pontos: vazão L/s × altura m, altura decrescente)</strong>
          {inp('h0', 'Altura em vazão zero', 'm')}{inp('qd', 'Vazão de projeto', 'L/s')}{inp('hd', 'Altura de projeto', 'm')}{inp('qm', 'Vazão máxima', 'L/s')}{inp('hm', 'Altura na vazão máxima', 'm')}
          <strong className={w.full} style={{ fontSize: 12 }}>Controle por nível (opcional)</strong>
          <label className={ui.field}><span>Tanque</span><select className={ui.select} value={f.ctl_tank ?? ''} onChange={(e) => set('ctl_tank', e.target.value)}><option value="">sem controle</option>{tanks.map((x) => <option key={x}>{x}</option>)}</select></label>
          {f.ctl_tank && <>{inp('ctl_off', 'Desliga acima de', 'm')}{inp('ctl_on', 'Liga abaixo de', 'm')}</>}
        </>
      )}
      {!bizKind && kind !== 'matricula' && (
        <label className={`${ui.field} ${w.full}`}><span>Associar ao ativo / setor do YbyGIS</span>
          <select className={ui.select} value={f.asset || f.sector || ''} onChange={(e) => { const a = assets.find((x) => x.id === e.target.value); setF((o) => ({ ...o, asset: a && a.kind !== 'setor' ? a.id : '', sector: a?.kind === 'setor' ? a.id : '' })); }}>
            <option value="">— nenhum —</option>{assets.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
      )}
      {bizKind && <label className={ui.field}><span>Situação</span><select className={ui.select} value={f.situacao ?? 'em operação'} onChange={(e) => set('situacao', e.target.value)}>{['em operação', 'desligado', 'manutenção', 'operação restrita'].map((x) => <option key={x}>{x}</option>)}</select></label>}
      {kind === 'matricula' && (
        <>
          <label className={ui.field}><span>Categoria</span><select className={ui.select} value={f.cat ?? 'RESIDENCIAL'} onChange={(e) => set('cat', e.target.value)}>{['RESIDENCIAL', 'COMERCIAL', 'INDUSTRIAL', 'PUBLICO', 'SEM_DEFINICAO'].map((x) => <option key={x}>{x}</option>)}</select></label>
          <label className={ui.field}><span>Situação cadastral</span><select className={ui.select} value={f.situacao ?? 'ATIVA'} onChange={(e) => set('situacao', e.target.value)}>{['ATIVA', 'CORTADA', 'SUSPENSA', 'FACTÍVEL', 'POTENCIAL'].map((x) => <option key={x}>{x}</option>)}</select></label>
          {inp('consumo', 'Consumo', 'm³/mês')}
          <label className={ui.field}><span>Origem do consumo</span><select className={ui.select} value={f.consumo_origem ?? 'informado'} onChange={(e) => set('consumo_origem', e.target.value)}><option>informado</option><option>estimado</option></select></label>
          {inp('economias', 'Economias', '', '1')}
          {sug && (
            <div className={w.full}>
              {sug.sector ? (
                <>
                  <div className={s.kv}><span>Setor sugerido</span><span>{sug.sector.name}</span></div>
                  <label className={ui.field}><span>Nó hidráulico ({sug.method})</span>
                    <select className={ui.select} value={f.node ?? sug.nodes[0]?.id ?? ''} onChange={(e) => set('node', e.target.value)}>{sug.nodes.map((x) => <option key={x.id} value={x.id}>{x.id} · {x.distanceM} m</option>)}</select>
                  </label>
                  <span className={ui.faint} style={{ fontSize: 12 }}>Demanda hidráulica correspondente: {n((numF('consumo') ?? 0) / 2592, 4)} L/s (não altera o modelo EPANET). {sug.note}</span>
                  {(!sug.certain || (f.node && f.node !== sug.nodes[0]?.id)) && (
                    <label className={ui.row} style={{ gap: 6, fontSize: 12 }}><input type="checkbox" checked={f.confirm === '1'} onChange={(e) => set('confirm', e.target.checked ? '1' : '')} /> Confirmo a associação (incerta)</label>
                  )}
                </>
              ) : <div className={`${ui.notice} ${ui.warn}`}>{sug.note}</div>}
            </div>
          )}
        </>
      )}
      <div className={`${ui.row} ${w.full}`} style={{ gap: 6 }}>
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} disabled={busy}>{busy && <LoaderCircle size={14} className="spin" />} Salvar</button>
        <button type="button" className={`${ui.btn} ${ui.sm}`} onClick={onDone}>Cancelar</button>
      </div>
    </form>
  );
}
interface Suggest { sector: { id: string; name: string } | null; nodes: { id: string; distanceM: number }[]; method?: string; certain: boolean; note: string }

const EDIT_KEYS: Record<string, [string, string, (e: HydElement) => unknown][]> = {
  Junction: [['elevation', 'Cota (m)', (e) => e.elevation], ['base_demand_ls', 'Demanda base (L/s)', (e) => e.baseDemandLs]],
  Tank: [['elevation', 'Cota do fundo (m)', (e) => e.elevation], ['init_level', 'Nível inicial (m)', (e) => e.initLevel], ['min_level', 'Nível mínimo (m)', (e) => e.minLevel], ['max_level', 'Nível máximo (m)', (e) => e.maxLevel], ['diameter_m', 'Diâmetro (m)', (e) => e.diameterM]],
  Reservoir: [['head', 'Carga (m)', (e) => e.head]],
  Pipe: [['diameter_mm', 'Diâmetro (mm)', (e) => e.diameterMm], ['length_m', 'Comprimento (m)', (e) => e.lengthM], ['roughness', 'Rugosidade C', (e) => e.roughness]],
  Pump: [['speed', 'Rotação relativa (×)', (e) => e.speed]],
  Valve: [['setting', 'Ajuste', (e) => e.setting], ['diameter_mm', 'Diâmetro (mm)', (e) => e.diameterMm]],
};

function EditElement({ item, onDone }: { item: Item; onDone: () => void }) {
  const m = useHyd((x) => x.models[STUDY_MODEL]);
  const e = m?.elements?.nodes[item.id] ?? m?.elements?.links[item.id];
  const [f, setF] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  if (!e) return null;
  const keys = EDIT_KEYS[e.type] ?? [];
  const curve = e.type === 'Pump' ? (e.curve as [number, number][] | null) : null;
  async function save(move = false) {
    setBusy(true);
    try {
      const props: Record<string, unknown> = {};
      for (const [k] of keys) if (f[k]?.trim()) props[k] = Number(f[k].replace(',', '.'));
      if (f.status) props.status = f.status;
      if (f.curve) props.curve = f.curve.split(';').map((p) => p.split(/[x×]/).map((v) => Number(v.trim().replace(',', '.'))));
      const coordinates = move ? await pickPoint() : undefined;
      await api(`/hydraulic/models/${STUDY_MODEL}/elements/${encodeURIComponent(item.id)}`, { method: 'PATCH', json: { props, coordinates, base_rev: m?.rev } });
      await refresh('hyd');
      toast(`${item.id} atualizado (modelo revalidado).`);
      onDone();
    } catch (err) {
      toast(errText(err), 'erro');
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className={w.form} onSubmit={(ev) => (ev.preventDefault(), save())}>
      <strong className={w.full} style={{ fontSize: 13 }}>Editar {item.id} <span className={ui.faint}>EPANET {e.type}</span></strong>
      {keys.map(([k, l, get]) => (
        <label key={k} className={ui.field}><span>{l}</span><input className={ui.input} placeholder={String(n(get(e), 3))} value={f[k] ?? ''} onChange={(ev) => setF({ ...f, [k]: ev.target.value })} /></label>
      ))}
      {['Pipe', 'Pump', 'Valve'].includes(e.type) && (
        <label className={ui.field}><span>Estado inicial</span><select className={ui.select} value={f.status ?? ''} onChange={(ev) => setF({ ...f, status: ev.target.value })}>
          <option value="">{String(e.initialStatus)}</option><option value="OPEN">aberto/ligado</option><option value="CLOSED">fechado/desligado</option></select></label>
      )}
      {curve && (
        <label className={`${ui.field} ${w.full}`}><span>Curva (L/s × m; pontos separados por “;”)</span>
          <input className={ui.input} placeholder={curve.map(([q, h]) => `${q}×${h}`).join('; ')} value={f.curve ?? ''} onChange={(ev) => setF({ ...f, curve: ev.target.value })} /></label>
      )}
      <div className={`${ui.row} ${w.full}`} style={{ gap: 6, flexWrap: 'wrap' }}>
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} disabled={busy}>{busy && <LoaderCircle size={14} className="spin" />} Salvar</button>
        {m?.elements?.nodes[item.id] && <button type="button" className={`${ui.btn} ${ui.sm}`} disabled={busy} onClick={() => save(true)}><Crosshair size={14} /> Mover no mapa</button>}
        <button type="button" className={`${ui.btn} ${ui.sm}`} onClick={onDone}>Cancelar</button>
      </div>
      <span className={`${ui.faint} ${w.full}`} style={{ fontSize: 12 }}>Ativos de negócio (captação, poço, ETA…) editam atributos, localização e vulnerabilidade a inundação na própria ficha (lápis ao lado do nome).</span>
    </form>
  );
}

export const openAssets = () => useUI.setState({ page: 'mapa', panel: 'ops' });
