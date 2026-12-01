import { useDraggable } from '../lib/useDraggable';
import { useEffect, useState } from 'react';
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, CircleAlert, Eye, EyeOff, FileUp, GripVertical, LoaderCircle, Map as MapIcon, Satellite, Trash2 } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { confirmAction, toast, useUI, useWorkspace } from '../store';
import { CATEGORIES } from '../lib/categories';
import { api } from '../lib/api';
import { CBERS_MIN_ZOOM, sceneDate, selectDate } from '../map/cbers';
import { fmtDay } from '../map/cbersSelect';
import type { CbersScene } from '../types';
import { fmtNum } from '../lib/geo';
import type { Dataset, GeoLayer } from '../types';
import { FEATURES } from '../lib/features';
import { resolvedGroups, syncWorkspaceOrder, useLayerTree, type GroupId, type LayerGroup } from '../map/layerTree';
import { monthLabel, useWater, type WaterLayer } from '../water/store';
import { remoteCatalog, type RemoteLayer } from '../water/layers';
import { Help } from './Help';
import { COLORS, LEGEND, byId, compareScenarios, deleteScenario, duplicateScenario, renameScenario, renderScenarios, runScenario, setCompareMode, setScenarioVisible, showScenario, useScenarios, type Scenario } from '../modules/scenarios';

const WATER_LABELS: Record<string, { label: string; note?: string }> = {
  intakes: { label: 'Captações de água', note: 'cadastro (próprio ou demonstrativo)' },
  wells: { label: 'Poços SIAGAS, RIMAS e próprios', note: 'SGB · a partir do zoom 7' },
  stations: { label: 'Estações fluviométricas', note: 'ANA · nível e vazão' },
  rainfall: { label: 'Estações pluviométricas', note: 'ANA · chuva' },
  rivers: { label: 'Rios e drenagens', note: 'ANA · BHO 2017 (exibição)' },
  ma: { label: 'Limite do Maranhão', note: 'IBGE' },
  basins: { label: 'Bacias hidrográficas', note: 'ANA · BHO 6' },
  units: { label: 'Aquíferos (domínios hidrogeológicos)', note: 'SGB' },
  drought: { label: 'Monitor de Secas', note: 'ANA' },
  study: { label: 'Estudo do sistema (grafo e simulação)', note: 'Sistema Italuís · demonstrativo' },
  hydnet: { label: 'Rede hidráulica (modelo EPANET)', note: 'Italuís · DEMONSTRATIVA, não é levantamento' },
  assets: { label: 'Captações, poços, ETAs e reservatórios', note: 'ativos operacionais' },
  network: { label: 'Redes, adutoras e conexões', note: 'ativos operacionais' },
  sectors: { label: 'Setores de abastecimento', note: 'ativos operacionais' },
  events: { label: 'Ocorrências operacionais', note: 'a partir do zoom 11' },
  leaks: { label: 'Prioridade de inspeção', note: 'resultado calculado em Operações' },
  priorities: { label: 'Mapa de prioridades', note: 'resultado calculado em Análises' },
};

interface Row { key: string; name: string; note?: string; visible: boolean; opacity: number; set: (p: { visible?: boolean; opacity?: number }) => void; ds?: Dataset; gl?: GeoLayer; water?: WaterLayer; remote?: RemoteLayer; scenario?: Scenario; diff?: boolean }

function useRows(): Record<string, Row | undefined> {
  const w = useWorkspace();
  const water = useWater();
  const [cat, setCat] = useState<RemoteLayer[]>(remoteCatalog);
  useEffect(() => {
    if (!cat.length) api<RemoteLayer[]>('/remote/layers').then(setCat, () => {});
  }, [cat.length]);
  const rows: Record<string, Row | undefined> = {
    zones: { key: 'zones', name: 'Zonas desenhadas', visible: w.zonesLayer.visible, opacity: w.zonesLayer.opacity, set: (p) => w.set({ zonesLayer: { ...w.zonesLayer, ...p } }) },
  };
  for (const ds of w.datasets)
    rows[`ds:${ds.id}`] = { key: `ds:${ds.id}`, name: ds.name, note: `${(ds.remote?.count ?? ds.records.length).toLocaleString('pt-BR')} matrículas${ds.source === 'exemplo' ? ' · demonstrativas' : ''}`, visible: ds.visible, opacity: ds.opacity, set: (p) => w.updateDataset(ds.id, p), ds };
  for (const gl of w.geoLayers)
    rows[`gl:${gl.id}`] = { key: `gl:${gl.id}`, name: gl.name, note: 'GeoJSON importado', visible: gl.visible, opacity: gl.opacity, set: (p) => w.updateGeoLayer(gl.id, p), gl };
  for (const [k, meta] of Object.entries(WATER_LABELS)) {
    const key = k as WaterLayer;
    const l = water.layers[key];
    const note = key === 'basins' ? `${meta.note} · nível ${water.level}` : key === 'drought' ? `${meta.note} · ${water.drought ? monthLabel(water.drought) : 'mês em Análises › Monitoramento'}` : meta.note;
    rows[`w:${k}`] = {
      key: `w:${k}`, name: meta.label, note, visible: l.visible, opacity: l.opacity, water: key,
      set: (p) => {
        if (p.visible !== undefined) water.toggle(key, p.visible);
        if (p.opacity !== undefined) water.opacity(key, p.opacity);
      },
    };
  }
  for (const c of cat)
    rows[`r:${c.id}`] = {
      key: `r:${c.id}`, name: c.label, note: `${c.institution} · serviço oficial remoto`, visible: !!water.remote[c.id], opacity: water.remoteOpacity[c.id] ?? 0.75, remote: c,
      set: (p) => useWater.setState((x) => ({
        remote: p.visible !== undefined ? { ...x.remote, [c.id]: p.visible } : x.remote,
        remoteOpacity: p.opacity !== undefined ? { ...x.remoteOpacity, [c.id]: p.opacity } : x.remoteOpacity,
      })),
    };
  const sc = useScenarios();
  for (const x of sc.list)
    rows[`s:${x.id}`] = {
      key: `s:${x.id}`, name: x.name, scenario: x,
      note: `${x.method === 'hidraulica' ? 'EPANET' : 'operacional'} · ${x.eventLabel} · ${x.status === 'aguardando' ? 'aguardando cálculo' : x.status === 'desatualizado' ? 'desatualizado' : `${(x.totals?.servedPct ?? 0).toLocaleString('pt-BR', { maximumFractionDigits: 1 })}% atendido`}`,
      visible: !sc.compare && sc.activeId === x.id && !!sc.visible[x.id], opacity: sc.opacity[x.id] ?? 1,
      set: (p) => {
        if (p.opacity !== undefined) {
          useScenarios.setState((y) => ({ opacity: { ...y.opacity, [x.id]: p.opacity! } }));
          renderScenarios();
        }
        if (p.visible !== undefined) setScenarioVisible(x.id, p.visible);
      },
    };
  if (sc.compare)
    rows['s:__diff'] = {
      key: 's:__diff', name: `Diferenças: ${byId(sc.compare.a)?.name} × ${byId(sc.compare.b)?.name}`, note: 'comparação ativa', diff: true,
      visible: sc.compare.mode === 'diff', opacity: 1, set: (p) => p.visible !== undefined && (p.visible ? setCompareMode('diff') : (useScenarios.setState({ compare: null }), renderScenarios())),
    };
  return rows;
}

/** Layer manager: groups and layers in drawing order (top first); dragging a row changes the real stacking on the map. */
export function LayersPanel() {
  const w = useWorkspace();
  const level = useWater((x) => x.level);
  const { groups: stored, setGroups, toggleGroup } = useLayerTree();
  const groups = resolvedGroups(stored);
  const rows = useRows();
  const [open, setOpen] = useState<string | null>(null);
  const [drag, setDrag] = useState<{ kind: 'item' | 'group'; key: string; group: GroupId } | null>(null);
  const [over, setOver] = useState<string | null>(null);

  function commit(next: LayerGroup[]) {
    setGroups(next);
    syncWorkspaceOrder();
  }
  function dropOnItem(dragged: string, target: string, group: GroupId) {
    if (dragged === target) return;
    commit(groups.map((g) => {
      if (g.id !== group) return g;
      const items = g.items.filter((i) => i !== dragged);
      items.splice(items.indexOf(target), 0, dragged);
      return { ...g, items };
    }));
  }
  function dropOnGroup(dragged: GroupId, target: GroupId) {
    if (dragged === target) return;
    const next = groups.filter((g) => g.id !== dragged);
    next.splice(next.findIndex((g) => g.id === target), 0, groups.find((g) => g.id === dragged)!);
    commit(next);
  }
  /** Pointer-based dragging (mouse, pen and touch): the row under the pointer is the drop target, within the same group. */
  function startDrag(e: React.PointerEvent<HTMLElement>, kind: 'item' | 'group', key: string, group: GroupId) {
    if (e.button !== 0) return;
    e.preventDefault();
    // listeners on the window: the drag keeps working when the pointer leaves the handle (capture is optional)
    const handle = window;
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      /* synthetic or already released pointer */
    }
    setDrag({ kind, key, group });
    let target: string | null = null;
    const move = (ev: PointerEvent) => {
      const el = document.elementFromPoint(ev.clientX, ev.clientY) as HTMLElement | null;
      const hit = kind === 'item' ? el?.closest<HTMLElement>(`[data-row-group="${group}"]`)?.dataset.rowKey : el?.closest<HTMLElement>('[data-group-key]')?.dataset.groupKey;
      target = hit ?? null;
      setOver(target);
    };
    const up = () => {
      handle.removeEventListener('pointermove', move);
      handle.removeEventListener('pointerup', up);
      handle.removeEventListener('pointercancel', cancel);
      if (target) (kind === 'item' ? dropOnItem(key, target, group) : dropOnGroup(key as GroupId, target as GroupId));
      end();
    };
    const cancel = () => {
      target = null;
      up();
    };
    handle.addEventListener('pointermove', move);
    handle.addEventListener('pointerup', up);
    handle.addEventListener('pointercancel', cancel);
  }
  function move(group: GroupId, key: string, dir: -1 | 1) {
    commit(groups.map((g) => {
      if (g.id !== group) return g;
      const items = g.items.filter((i) => rows[i]);
      const i = items.indexOf(key);
      const j = i + dir;
      if (j < 0 || j >= items.length) return g;
      [items[i], items[j]] = [items[j], items[i]];
      return { ...g, items: [...items, ...g.items.filter((x) => !rows[x])] };
    }));
  }
  const end = () => (setDrag(null), setOver(null));
  const win = useDraggable<HTMLElement>('painel-camadas');

  return (
    <section ref={win.ref} className={`${ui.panel} ${s.leftPanel}`} aria-label="Camadas" style={win.style}>
      <header className={ui.panelHeader} {...win.handle}>
        <h2 className={ui.panelTitle}>Camadas</h2>
        <button className={ui.iconBtn} onClick={() => useUI.setState({ panel: null })} aria-label="Fechar painel">
          <ChevronLeft size={18} />
        </button>
      </header>
      {FEATURES.cbers && (
        <div style={{ padding: '10px 16px', borderBottom: '1px solid var(--border)', display: 'flex', alignItems: 'center', gap: 10 }}>
          <span className={ui.muted} style={{ flex: 1, fontSize: 14, fontWeight: 600 }}>Mapa base</span>
          <div className={ui.segmented} role="group" aria-label="Mapa base">
            <button aria-pressed={w.basemap === 'ruas'} onClick={() => w.set({ basemap: 'ruas' })}><MapIcon size={15} /> Ruas</button>
            <button aria-pressed={w.basemap === 'satelite'} onClick={() => w.set({ basemap: 'satelite' })}><Satellite size={15} /> CBERS-4A — INPE</button>
          </div>
        </div>
      )}
      <div className={ui.panelBody}>
        {FEATURES.cbers && w.basemap === 'satelite' && <CbersInfo />}
        <p className={ui.faint} style={{ margin: '8px 16px 0', fontSize: 12 }}>A ordem abaixo é a ordem de desenho no mapa: a primeira camada fica por cima. Arraste pela alça para reordenar camadas e grupos.</p>
        {groups.map((g) => {
          const items = g.items.filter((i) => rows[i]);
          return (
            <div
              key={g.id}
              className={s.layerGroup}
              data-over={drag?.kind === 'group' && over === g.id}
              data-group-key={g.id}
            >
              <div className={s.layerGroupHead}>
                <span className={s.dragHandle} onPointerDown={(e) => startDrag(e, 'group', g.id, g.id)} title="Arraste para mudar a ordem do grupo" role="button" aria-label={`Mover grupo ${g.label}`}>
                  <GripVertical size={15} />
                </span>
                <button className={s.layerGroupToggle} onClick={() => toggleGroup(g.id)} aria-expanded={g.open}>
                  <ChevronRight size={15} style={{ transform: g.open ? 'rotate(90deg)' : undefined, transition: 'transform .15s' }} />
                  <span style={{ flex: 1, textAlign: 'left' }}>{g.label}</span>
                  <span className={ui.faint}>{items.filter((i) => rows[i]!.visible).length}/{items.length}</span>
                </button>
              </div>
              {g.open && (
                <ul className={s.list} style={{ paddingTop: 0 }}>
                  {!items.length && (
                    <li className={ui.faint} style={{ padding: '4px 12px 8px 40px', fontSize: 13 }}>
                      {g.id === 'consumidores' ? 'Nenhuma base de matrículas: importe em Dados.' : 'Nenhuma camada: importe em Dados.'}
                    </li>
                  )}
                  {items.map((key, i) => {
                    const r = rows[key]!;
                    return (
                      <li
                        key={key}
                        data-over={drag?.kind === 'item' && over === key}
                        data-dragging={drag?.key === key}
                        data-row-key={key}
                        data-row-group={g.id}
                        className={s.layerRow}
                      >
                        <div className={s.listItem}>
                          <span className={s.dragHandle} onPointerDown={(e) => startDrag(e, 'item', key, g.id)} title="Arraste para reordenar" role="button" aria-label={`Mover ${r.name}`}>
                            <GripVertical size={15} />
                          </span>
                          <button className={ui.iconBtn} onClick={() => r.set({ visible: !r.visible })} aria-label={r.visible ? `Ocultar ${r.name}` : `Mostrar ${r.name}`} title={r.visible ? 'Ocultar' : 'Mostrar'}>
                            {r.visible ? <Eye size={17} /> : <EyeOff size={17} />}
                          </button>
                          <button className={s.listMain} data-hidden={!r.visible}
                            onClick={() => (r.scenario ? (showScenario(r.scenario.id), setOpen(key)) : setOpen(open === key ? null : key))}
                            aria-expanded={open === key} title={r.scenario ? 'Mostrar no mapa e abrir os resultados' : 'Transparência, legenda e opções'}>
                            <span>{r.name}</span>
                            {r.note && <span className={ui.faint}>{r.scenario && <span className={s.badgeStatus} data-s={r.scenario.status}>{r.scenario.status === 'calculado' ? 'calculado' : r.scenario.status}</span>} {r.note}</span>}
                          </button>
                          {!r.scenario && !r.diff && <LayerInfo r={r} />}
                          <button className={ui.iconBtn} disabled={i === 0} onClick={() => move(g.id, key, -1)} aria-label={`Subir ${r.name}`} title="Subir"><ArrowUp size={15} /></button>
                          <button className={ui.iconBtn} disabled={i === items.length - 1} onClick={() => move(g.id, key, 1)} aria-label={`Descer ${r.name}`} title="Descer"><ArrowDown size={15} /></button>
                        </div>
                        {open === key && <RowOptions r={r} level={level} />}
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

function RowOptions({ r, level }: { r: Row; level: number }) {
  const w = useWorkspace();
  const ds = r.ds;
  const gl = r.gl;
  if (r.scenario) return <ScenarioOptions sc={r.scenario} r={r} />;
  return (
    <div className={s.layerExtra}>
      {r.water === 'drought' && <DroughtMonth />}
      {r.water === 'wells' && <WellTotals />}
      <label className={ui.field}>
        <span>Transparência · {Math.round((1 - r.opacity) * 100)}%</span>
        <input className={ui.range} type="range" min={0.1} max={1} step={0.05} value={r.opacity} onChange={(e) => r.set({ opacity: +e.target.value })} />
      </label>
      {r.water === 'basins' && (
        <label className={ui.field}>
          <span>Nível da BHO 6 desenhado</span>
          <select className={ui.select} value={level} onChange={(e) => useWater.setState({ level: +e.target.value as 1 | 2 | 3 | 4 })}>
            {[1, 2, 3, 4].map((l) => <option key={l} value={l}>Nível {l}</option>)}
          </select>
        </label>
      )}
      {ds && (
        <>
          <div className={ui.segmented} role="group" aria-label="Cor dos pontos">
            <button aria-pressed={ds.colorMode === 'categoria'} onClick={() => w.updateDataset(ds.id, { colorMode: 'categoria' })}>Por categoria</button>
            <button aria-pressed={ds.colorMode === 'unica'} onClick={() => w.updateDataset(ds.id, { colorMode: 'unica' })}>Cor única</button>
          </div>
          <div className={ui.segmented} role="group" aria-label="Exibição dos pontos">
            <button aria-pressed={(ds.display ?? 'agrupar') === 'agrupar'} onClick={() => w.updateDataset(ds.id, { display: 'agrupar' })} title="Agrupa as matrículas próximas em círculos numerados até o zoom 14">Agrupar</button>
            <button aria-pressed={ds.display === 'pontos'} onClick={() => w.updateDataset(ds.id, { display: 'pontos' })} title="Mostra cada matrícula como um ponto em qualquer zoom">Pontos individuais</button>
          </div>
          {ds.colorMode === 'unica' ? (
            <label className={ui.row}>
              <input type="color" value={ds.color} onChange={(e) => w.updateDataset(ds.id, { color: e.target.value })} aria-label="Cor dos pontos" />
              <span className={ui.muted}>Cor dos pontos</span>
            </label>
          ) : (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 14px' }}>
              {CATEGORIES.map((c) => (
                <span key={c.key} className={ui.row} style={{ gap: 6 }}>
                  <span className={ui.swatch} style={{ background: c.color, borderRadius: 99 }} />
                  {c.label}
                </span>
              ))}
            </div>
          )}
        </>
      )}
      {gl && (
        <label className={ui.row}>
          <input type="color" value={gl.color} onChange={(e) => w.updateGeoLayer(gl.id, { color: e.target.value })} aria-label="Cor da camada" />
          <span className={ui.muted}>Cor</span>
          <span style={{ flex: 1 }} />
          <button className={`${ui.btn} ${ui.sm} ${ui.ghost} ${ui.danger}`} onClick={() => confirmAction('Remover camada', `“${r.name}” será removida do projeto.`, 'Remover', () => w.removeGeoLayer(gl.id))}>
            <Trash2 size={15} /> Remover
          </button>
        </label>
      )}
    </div>
  );
}

/** What the satellite basemap is showing: always a CBERS-4A/WPM scene from INPE, or a message saying why not. */
function CbersInfo() {
  const c = useUI((u) => u.cbers);
  const server = useUI((u) => u.server);
  const box = { padding: '12px 16px', borderBottom: '1px solid var(--border)', display: 'flex', flexDirection: 'column', gap: 10 } as const;
  const note = (text: React.ReactNode, warn = false) => (
    <div style={box}>
      <div className={`${ui.notice} ${warn ? ui.warn : ''}`}>{text}</div>
    </div>
  );
  if (server === 'offline') return note('As imagens CBERS-4A são lidas pelo servidor YbyGIS, indisponível no momento.', true);
  if (c.status === 'aproxime') return note(`Aproxime o mapa (zoom ${CBERS_MIN_ZOOM} ou mais) para consultar as cenas CBERS-4A.`);
  if (c.status === 'consultando')
    return note(
      <>
        <LoaderCircle size={16} className="spin" /> Consultando o catálogo STAC do INPE…
      </>,
    );
  if (c.status === 'erro')
    return note(
      <>
        <CircleAlert size={16} /> {c.error}
      </>,
      true,
    );
  if (c.status === 'sem-cobertura') return note('Nenhuma cena CBERS-4A/WPM do INPE cobre esta área. Nenhuma outra imagem é usada no lugar.');
  if (c.status === 'fora-da-data')
    return note('A data escolhida não tem imagem nesta área. Use o histórico no mapa para escolher outra data ou a mais recente.', true);
  const sc = c.shown[0];
  if (!sc) return null;
  const chosen = c.selection.mode === 'data' ? c.selection : null;
  const sameDay = chosen ? (c.timeline.find((d) => d.date === chosen.date)?.scenes ?? []) : [];
  const rows: [string, string][] = [
    ['Aquisição', c.dates.map(fmtDay).join(' e ') + (c.dates.length > 1 ? ' (datas diferentes)' : '')],
    ['Seleção', chosen ? 'data escolhida' : 'mais recente disponível'],
    ['Cobertura da vista', `${Math.round(c.coverage * 100)}%`],
    ['Satélite', sc.platform],
    ['Sensor', sc.instrument],
    ['Resolução', `${sc.gsd} m · ${sc.product}`],
    ['Fonte', `${sc.source} — catálogo STAC (${sc.collection})`],
    ['Nuvens', sc.cloudCover == null ? 'não informado pelo INPE' : `${fmtNum(sc.cloudCover, 0)}%`],
  ];
  const coverageOf = (x: CbersScene) => x.bbox.map((v) => v.toFixed(3)).join(', ');
  return (
    <div style={box}>
      {sameDay.length > 1 && (
        <label className={ui.field}>
          <span>Cenas de {fmtDay(chosen!.date)} nesta área</span>
          <select className={ui.select} value={chosen!.sceneId ?? ''} onChange={(e) => selectDate(chosen!.date, e.target.value || undefined)}>
            <option value="">Todas (mosaico do mesmo dia)</option>
            {sameDay.map((x) => (
              <option key={x.id} value={x.id}>
                {x.id}
              </option>
            ))}
          </select>
        </label>
      )}
      <div>
        {rows.map(([k, v]) => (
          <div key={k} className={s.kv}>
            <span>{k}</span>
            <span style={{ overflowWrap: 'anywhere' }}>{v}</span>
          </div>
        ))}
        {c.shown.map((x) => (
          <div key={x.id} className={s.kv}>
            <span>Cena · {sceneDate(x)}</span>
            <span style={{ overflowWrap: 'anywhere' }} title={`Cobertura (O, S, L, N): ${coverageOf(x)}`}>
              {x.id}
              <br />
              <span className={ui.faint}>Cobertura O,S,L,N: {coverageOf(x)}</span>
            </span>
          </div>
        ))}
      </div>
      {c.progress && c.progress.done < c.progress.requested && (
        <span className={ui.faint}>
          <LoaderCircle size={13} className="spin" style={{ verticalAlign: -2 }} /> Lendo os blocos da imagem no INPE: {c.progress.done} de{' '}
          {c.progress.requested}. Uma prévia de baixa resolução aparece primeiro.
        </span>
      )}
      {c.tileErrors > 0 && (
        <div className={`${ui.notice} ${ui.warn}`}>
          <CircleAlert size={16} /> {c.tileErrors} bloco(s) da imagem não carregaram: o servidor do INPE está lento ou indisponível.
        </div>
      )}
      <span className={ui.faint}>O mesmo local não é fotografado todo dia: a data indica quando a cena foi adquirida. O contorno tracejado mostra a área de cada cena.</span>
    </div>
  );
}

/** Legend, source and metadata of a layer, in a [?] popover. */
const META: Record<string, { legend?: [string, string][]; source: string; about?: string }> = {
  'w:hydnet': { legend: [['#38bdf8', 'Tubulação / adutora'], ['#6b7280', 'Fechada (registro)'], ['#7c3aed', 'Bomba'], ['#f59e0b', 'Válvula (FCV: limite de vazão)'], ['#0891b2', 'Tanque (reservatório)'], ['#10b981', 'Nível fixo (rio, aquífero)'], ['#e2e8f0', 'Nó de demanda']],
    source: 'Modelo hidráulico EPANET 2.2 (Dados › Modelos hidráulicos). Rede DEMONSTRATIVA do estudo selecionado (Quixadá ou Italuís): traçado, cotas, bombas e consumos hipotéticos.',
    about: 'Clique numa tubulação, bomba, válvula ou nó para ver os parâmetros do EPANET e, com um cenário hidráulico ativo, os resultados do horário escolhido.' },
  'w:stations': { legend: [['#0ea5e9', 'Fluviométrica (nível e vazão)'], ['#ffffff', 'Anel branco: telemétrica'], ['#0ea5e980', 'Translúcida: fora de operação']],
    source: 'ANA — inventário HidroWeb (SNIRH).', about: 'Clique numa estação para ver a ficha, o último registro (com o estado atual/defasada) e as séries históricas. Telemetria é o modo de transmissão, não o tipo de medição.' },
  'w:rainfall': { legend: [['#a78bfa', 'Pluviométrica (chuva)']], source: 'ANA — inventário HidroWeb (SNIRH).' },
  'w:basins': { legend: [['#1f9ed1', 'Limite de ottobacia']], source: 'ANA — Base Hidrográfica Ottocodificada BHO 6 (v6.2.4).', about: 'Códigos ímpares são interbacias. Clique para ver extensão completa, área por estado e sub-bacias.' },
  'w:rivers': { legend: [['#3b82f6', 'Drenagem']], source: 'ANA — BHO 2017 (serviço Atlas 2020), só exibição, a partir do zoom 7.' },
  'w:drought': { legend: [['#ffff00', 'S0 — Seca fraca'], ['#fcd37f', 'S1 — Moderada'], ['#ffaa00', 'S2 — Grave'], ['#e60000', 'S3 — Extrema'], ['#730000', 'S4 — Excepcional']],
    source: 'ANA — Monitor de Secas (mapa mensal).', about: 'Condição observada no mês, não disponibilidade de água.' },
  'w:units': { legend: [['#b08968', 'Domínio hidrogeológico']], source: 'SGB — Domínios hidrogeológicos do Brasil.', about: 'Clique num domínio para ver a ficha e o balanço subterrâneo (só com componentes de estudos informados).' },
  'w:wells': { legend: [['#a16207', 'SIAGAS'], ['#f97316', 'RIMAS (monitoramento)'], ['#22d3ee', 'Cadastro próprio']], source: 'SGB — SIAGAS e RIMAS.',
    about: 'SIAGAS: valores medidos uma vez no cadastro do poço, não monitoramento. A camada pública do RIMAS não tem poços no MA.' },
  'w:intakes': { legend: [['#10b981', 'Captação de água']], source: 'Cadastro próprio ou demonstrativo.', about: 'Clique para o acompanhamento hídrico: bacia, estações relacionadas, seca e balanço hídrico da ANA.' },
  'w:ma': { legend: [['#f97316', 'Limite estadual']], source: 'IBGE — malha estadual.' },
  'w:study': { legend: [['#10b981', 'Captação'], ['#0ea5e9', 'Poço'], ['#7c3aed', 'ETA'], ['#0891b2', 'Reservatório'], ['#6366f1', 'Setor'], ['#2563eb', 'Conexão operacional']],
    source: 'Estudo demonstrativo do Sistema Italuís (YbyGIS).', about: 'Cadastro do sistema: os cenários aparecem no grupo Cenários de Simulação.' },
  'w:assets': { legend: [['#10b981', 'Captação'], ['#0ea5e9', 'Poço'], ['#7c3aed', 'ETA'], ['#0891b2', 'Reservatório'], ['#94a3b8', 'Outros']], source: 'Cadastro operacional (importado ou demonstrativo).' },
  'w:network': { legend: [['#2563eb', 'Adutora'], ['#60a5fa', 'Rede']], source: 'Cadastro operacional.', about: 'Clique num trecho para a ficha da adutora ou tubulação.' },
  'w:sectors': { legend: [['#6366f1', 'Setor de abastecimento']], source: 'Cadastro operacional.' },
  'w:events': { legend: [['#ef4444', 'Vazamento'], ['#b91c1c', 'Rompimento'], ['#f59e0b', 'Outras']], source: 'Ocorrências de campo (importadas ou demonstrativas).' },
  'w:leaks': { legend: [['#22c55e', 'Baixa'], ['#f59e0b', 'Média'], ['#dc2626', 'Alta prioridade']], source: 'Resultado calculado em Operações (não é diagnóstico de vazamento).' },
  'w:priorities': { legend: [['#22c55e', 'Baixa'], ['#dc2626', 'Alta']], source: 'Resultado calculado em Análises (ordenação, não índice validado).' },
  zones: { source: 'Zonas desenhadas no YbyGIS (PostGIS).' },
};

function LayerInfo({ r }: { r: Row }) {
  const m = META[r.key];
  const src = m?.source ?? (r.remote ? `${r.remote.institution} — ${r.remote.label}. ${r.remote.note}` : r.ds ? `Base de matrículas “${r.ds.name}” (${r.ds.origin ?? r.ds.source}).` : r.gl ? 'GeoJSON importado em Dados.' : null);
  if (!src && !m?.legend) return null;
  return (
    <Help title={r.name} label="Legenda e fonte">
      {m?.legend?.map(([c, l]) => <span key={l} className={s.legendRow}><i style={{ background: c, border: '1px solid var(--border)' }} />{l}</span>)}
      {m?.about && <span>{m.about}</span>}
      <span className={ui.faint}>Fonte: {src}</span>
    </Help>
  );
}

function DroughtMonth() {
  const drought = useWater((x) => x.drought);
  const [maps, setMaps] = useState<{ year: number; month: number; stored: boolean }[] | null>(null);
  useEffect(() => {
    api<{ maps: { year: number; month: number; stored: boolean }[] }>('/water/drought/maps').then((d) => setMaps(d.maps.filter((m) => m.stored)), () => setMaps([]));
  }, []);
  if (!maps) return null;
  if (!maps.length) return <span className={ui.faint}>Nenhum mapa do Monitor de Secas armazenado.</span>;
  const v = drought ? `${drought.year}-${drought.month}` : '';
  return (
    <label className={ui.field}>
      <span>Mês do Monitor de Secas</span>
      <select className={ui.select} value={v} onChange={(e) => {
        const [y, m] = e.target.value.split('-').map(Number);
        useWater.setState({ drought: e.target.value ? { year: y, month: m } : null });
        if (e.target.value) useWater.getState().toggle('drought', true);
      }}>
        <option value="">—</option>
        {maps.map((m) => <option key={`${m.year}-${m.month}`} value={`${m.year}-${m.month}`}>{monthLabel(m)}</option>)}
      </select>
    </label>
  );
}

function WellTotals() {
  const [t, setT] = useState<{ origin: string; uf: string | null; count: number; coverage: string }[] | null>(null);
  useEffect(() => {
    api<typeof t>('/ground/summary').then(setT, () => setT([]));
  }, []);
  if (!t?.length) return null;
  return (
    <table className={ui.table} style={{ fontSize: 12 }}>
      <thead><tr><th>Origem</th><th>UF</th><th style={{ textAlign: 'right' }}>Poços</th><th>Cobertura</th></tr></thead>
      <tbody>{t.map((x) => <tr key={x.origin + x.uf}><td>{x.origin.toUpperCase()}</td><td>{x.uf ?? '—'}</td><td style={{ textAlign: 'right' }}>{x.count.toLocaleString('pt-BR')}</td><td>{x.coverage}</td></tr>)}</tbody>
    </table>
  );
}

/** Actions of a scenario layer: results, parameters, run again, rename, duplicate, compare, delete. */
function ScenarioOptions({ sc, r }: { sc: Scenario; r: Row }) {
  const { list } = useScenarios();
  const [name, setName] = useState<string | null>(null);
  const [other, setOther] = useState('');
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      toast((e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  };
  const others = list.filter((x) => x.id !== sc.id && x.status !== 'aguardando');
  return (
    <div className={s.layerExtra}>
      {sc.status === 'aguardando' && <div className={ui.notice}>Aguardando cálculo: execute o cenário para ver os resultados.</div>}
      {sc.status === 'desatualizado' && <div className={`${ui.notice} ${ui.warn}`}>Resultado desatualizado{sc.staleReason ? ` (${sc.staleReason})` : ' (parâmetros alterados)'}: reexecute.</div>}
      {name !== null ? (
        <form className={ui.row} style={{ gap: 6 }} onSubmit={(e) => (e.preventDefault(), name.trim() && act(() => renameScenario(sc.id, name.trim())).then(() => setName(null)))}>
          <input className={ui.input} style={{ flex: 1 }} autoFocus value={name} onChange={(e) => setName(e.target.value)} aria-label="Nome do cenário" />
          <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} disabled={busy}>Salvar</button>
        </form>
      ) : null}
      <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} disabled={busy} onClick={() => act(() => runScenario(sc.id))}>{sc.status === 'aguardando' ? 'Executar' : 'Reexecutar'}</button>
        <button className={`${ui.btn} ${ui.sm}`} disabled={!sc.totals} onClick={() => showScenario(sc.id)}>Resultados</button>
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => (useScenarios.setState({ editing: sc.id }), useUI.setState({ panel: 'analise', analysisTab: 'simulacao' }))}>Parâmetros</button>
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => setName(sc.name)}>Renomear</button>
        <button className={`${ui.btn} ${ui.sm}`} disabled={busy} onClick={() => act(() => duplicateScenario(sc.id))}>Duplicar</button>
        <button className={`${ui.btn} ${ui.sm} ${ui.ghost} ${ui.danger}`} onClick={() => deleteScenario(sc.id)}><Trash2 size={14} /> Excluir</button>
      </div>
      {sc.totals && (
        <div className={ui.row} style={{ gap: 6 }}>
          <select className={ui.select} style={{ flex: 1 }} value={other} onChange={(e) => setOther(e.target.value)} aria-label="Comparar com">
            <option value="">Comparar com…</option>
            {others.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
          <button className={`${ui.btn} ${ui.sm}`} disabled={!other || busy} onClick={() => act(() => compareScenarios(other, sc.id))}>Comparar</button>
        </div>
      )}
      <label className={ui.field}>
        <span>Transparência · {Math.round((1 - r.opacity) * 100)}%</span>
        <input className={ui.range} type="range" min={0.1} max={1} step={0.05} value={r.opacity} onChange={(e) => r.set({ opacity: +e.target.value })} />
      </label>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
        {LEGEND.map(([c, l]) => <span key={l} className={s.legendRow}><i style={{ background: c }} />{l}</span>)}
        <span className={s.legendRow}><i style={{ background: COLORS.deficit, borderRadius: 99 }} />Matrículas potencialmente afetadas (agrupadas: afetadas/total)</span>
      </div>
    </div>
  );
}
