/**
 * Supply-system study (demonstration: Sistema Italuís). Opening it creates the study on the server when needed, draws
 * the assets, sectors and operational links, and switches to a clean layer combination focused on the system.
 * Simulation results live here (not in the asset register): a scenario never changes the registered values.
 */
import type { FeatureCollection, Feature, Polygon } from 'geojson';
import { create } from 'zustand';
import { api } from '../lib/api';
import { mapRef } from '../map/controller';
import { toast, useUI, useWorkspace } from '../store';
import { connect } from '../lib/sync';
import { showStudy } from '../water/layers';
import { useWater, type WaterLayer } from '../water/store';
import { drawNetwork, setModel } from './hydraulic';

export interface SysField { key: string; label: string; type: string; unit: string | null; tab: string; options?: string[] }
export interface SystemData {
  system: string; name: string; note: string; assets: FeatureCollection; links: FeatureCollection; bbox: [number, number, number, number] | null;
  consumers: Record<string, { total: number; byCategory: Record<string, number>; synthetic: number }>;
  fields: Record<string, SysField[]>; presets: { key: string; label: string; body: SimBody }[];
}
export interface Override { on?: boolean; capacity_ls?: number | null; intensive?: boolean; expansion_ls?: number | null }
export interface SimBody {
  label: string; drought_pct?: number; demand_change_pct?: number; real_loss_reduction_pct?: number; assets?: Record<string, Override>;
  /** operacional: simplified balance; hidraulica: EPANET 2.2 network (links/pumps are EPANET element ids) */
  method?: 'operacional' | 'hidraulica'; model_id?: string | null; pattern?: 'residencial' | 'plano' | 'pico_acentuado';
  links?: Record<string, { on?: boolean | null; capacity_ls?: number | null }>; pumps?: Record<string, { speed?: number | null }>;
  reservoir?: Record<string, unknown> | null;  // Quixadá: Pedras Brancas balance (backend reservoir.ReservoirIn)
  // hydraulic method: period and conditions (backend hyd_scenario.py)
  duration_h?: 24 | 72 | 168 | 720; ref_date?: string | null; weekend_factor?: number; day_factors?: number[]; tank_init?: Record<string, number>;
  events?: SimEvent[]; source_ramps?: { asset: string; end_ls: number }[]; condition?: 'tipico' | 'elevado'; peak_day_factor?: number;
  projection?: Projection | null;
  demand_basis?: 'cadastral' | 'efetiva';
  hydro?: { asset: string; mode: 'historico' | 'cenario' | 'projecao'; start?: string; start_index?: number; min_index?: number; decline_days?: number; low_days?: number;
    recovery_days?: number; end_index?: number; rule?: { i_full: number; i_min: number; f_min: number; max_share: number } } | null;
  flood?: { areas: { name: string; geometry: unknown; water_level_m?: number | null; depth_m?: number | null }[]; start_h: number; protection_extra_m: number; src?: string; level?: number; depth?: number } | null;
}
export interface SimEvent { t_h: number; action: 'off' | 'on' | 'capacity' | 'close' | 'open'; target: string; value?: number | null }
export interface Projection {
  horizon_months: number; origin: string; rate_pct?: number; rate_units_pct?: number; rate_per_unit_pct?: number; split_ratio?: number;
  sector_rates?: Record<string, number>; area: 'setores' | 'zona' | 'expansao'; zone_id?: string; zone_geometry?: unknown;
}
export interface AssetState {
  id: string; name: string; kind: string; on: boolean; notes: string[]; nominalLs?: number; availableLs?: number; capacityLs?: number | null; usedLs?: number;
  utilizationPct?: number | null; consumptionLs?: number; realLossRate?: number; requiredLs?: number; suppliedLs?: number; deficitLs?: number; servedPct?: number;
}
export interface SimResult {
  label: string; params: SimBody; assets: Record<string, AssetState>; links: { id: string; flowLs: number; capacityLs: number | null; utilizationPct: number | null }[];
  totals: { requiredLs: number; suppliedLs: number; deficitLs: number; sourcesAvailableLs: number; servedPct: number };
  explanation: { summary: string[]; affectedSectors: { id: string; name: string; deficitLs: number; servedPct: number; consumers: number }[]; assumptions: string[]; environmental: string[] };
  consumers: SystemData['consumers']; note: string;
}

interface StudyState {
  data: SystemData | null;
  results: Record<string, SimResult>;
  shown: string | null; // result drawn on the map
  set: (p: Partial<StudyState>) => void;
}
export const useStudy = create<StudyState>()((set) => ({ data: null, results: {}, shown: null, set: (p) => set(p) }));

/** Assets + sectors + links of the study as one collection, with the state of a simulation result when given. */
export function studyFeatures(d: SystemData, r?: SimResult | null): FeatureCollection {
  const flows = new Map(r?.links.map((l) => [l.id, l]) ?? []);
  const assets: Feature[] = d.assets.features.map((f) => {
    const id = String(f.properties?.id);
    const st = r?.assets[id];
    const label = st
      ? st.kind === 'setor' ? `${f.properties?.name} · ${Math.round(st.servedPct ?? 100)}% atendido`
        : st.on ? `${f.properties?.name}${st.usedLs != null ? ` · ${Math.round(st.usedLs)} L/s` : ''}` : `${f.properties?.name} · desligado`
      : undefined;
    return { ...f, properties: { ...f.properties, ...(st ? { on: st.on, servedPct: st.kind === 'setor' ? st.servedPct : undefined, intensive: st.notes.some((n) => n.startsWith('regime intensivo')), label } : {}) } };
  });
  const links: Feature[] = d.links.features.map((f) => {
    const l = flows.get(String(f.properties?.id));
    return { ...f, properties: { ...f.properties, role: 'link', ...(l ? { flowLs: l.flowLs, utilizationPct: l.utilizationPct } : {}) } };
  });
  // one label point per sector (a polygon label would repeat in every tile it crosses)
  const labels: Feature[] = assets.filter((f) => f.geometry?.type === 'Polygon').map((f) => {
    const ring = (f.geometry as Polygon).coordinates[0];
    const xs = ring.map((c) => c[0]);
    const ys = ring.map((c) => c[1]);
    return { type: 'Feature', geometry: { type: 'Point', coordinates: [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2] }, properties: { ...f.properties, role: 'label' } };
  });
  return { type: 'FeatureCollection', features: [...assets, ...links, ...labels] };
}

/** Layers on while studying the system; secondary layers off so the system reads clearly. */
const FOCUS_ON: WaterLayer[] = ['study', 'hydnet', 'intakes', 'stations', 'basins', 'rivers'];
const FOCUS_OFF: WaterLayer[] = ['assets', 'network', 'sectors', 'events', 'leaks', 'priorities', 'wells', 'drought'];

export const STUDY_DATASET = 'italuis-ruas';
export const STUDIES: Record<string, { label: string; dataset: string; model: string }> = {
  quixada: { label: 'Quixadá (CE)', dataset: 'quixada-ruas', model: 'quixada-demo' },
  italuis: { label: 'Italuís (MA)', dataset: 'italuis-ruas', model: 'italuis-demo' },
};
/** The study in use: Quixadá is the main one; the choice is remembered in this browser. */
export const currentSystem = (): string => useStudy.getState().data?.system ?? (typeof localStorage !== 'undefined' ? localStorage.getItem('ybygis-study') : null) ?? 'quixada';

export async function openStudy(system = currentSystem(), opt: { panel?: boolean } = {}) {
  try {
    // italuis is created (once) on demand; other systems come from imported assets and relations
    const d = STUDIES[system] ? await api<SystemData>(`/system/${system}`, { method: 'POST', timeout: 120000 }) : await api<SystemData>(`/system/${system}`);
    const changed = useStudy.getState().data?.system !== d.system;
    localStorage.setItem('ybygis-study', d.system);
    setModel(d.system);
    useStudy.setState({ data: d, results: {}, shown: null });
    if (changed) void import('./scenarios').then((m) => (m.useScenarios.setState({ activeId: null, editing: null, compare: null }), m.loadScenarios(d.system)));
    // the street-based synthetic base replaces, in the study, the older random one (hidden, never deleted)
    const ws = useWorkspace.getState();
    const own = Object.values(STUDIES).map((x) => x.dataset);
    for (const ds of ws.datasets) if (ds.source === 'exemplo' && !own.includes(ds.id) && ds.visible) ws.updateDataset(ds.id, { visible: false });
    if (!ws.datasets.some((x) => x.id === STUDIES[d.system]?.dataset)) void connect();
    const w = useWater.getState();
    FOCUS_ON.forEach((l) => w.toggle(l, true));
    FOCUS_OFF.forEach((l) => w.toggle(l, false));
    useWater.setState((x) => ({ opsRev: x.opsRev + 1, intakesRev: x.intakesRev + 1 }));
    // on the first opening the study can arrive before the map: draw (and frame) as soon as the map is ready
    const draw = () => (showStudy(mapRef.map, studyFeatures(d)), drawNetwork(mapRef.map), d.bbox && fitStudy(d.bbox));
    if (useUI.getState().mapReady && mapRef.map) draw();
    else {
      const off = useUI.subscribe((u) => u.mapReady && (off(), draw()));
    }
    useUI.setState(opt.panel === false ? { page: 'mapa' } : { page: 'mapa', panel: 'analise', analysisTab: 'simulacao' });
    return d;
  } catch (e) {
    toast(`Estudo indisponível: ${(e as Error).message}`, 'erro');
    return null;
  }
}

export async function simulate(key: string, body: SimBody, system = currentSystem()) {
  const r = await api<SimResult>(`/system/${system}/simulate`, { method: 'POST', json: body });
  const st = useStudy.getState();
  useStudy.setState({ results: { ...st.results, [key]: r }, shown: key });
  if (st.data) showStudy(mapRef.map, studyFeatures(st.data, r));
  return r;
}

export function showResult(key: string | null) {
  const st = useStudy.getState();
  useStudy.setState({ shown: key });
  if (st.data) showStudy(mapRef.map, studyFeatures(st.data, key ? st.results[key] : null));
}

/** On start: draw the study when it is already registered (no creation, no layer changes). */
export function loadStudyQuiet(system = currentSystem()) {
  setModel(system);
  api<SystemData>(`/system/${system}`).then((d) => {
    useStudy.setState({ data: d }); // also refreshes after an asset is created or edited
    // draw what is current when the map is ready (a simulation may have run meanwhile)
    const draw = () => (showResult(useStudy.getState().shown), drawNetwork(mapRef.map));
    if (useUI.getState().mapReady) draw();
    else {
      const off = useUI.subscribe((u) => u.mapReady && (off(), draw()));
    }
  }, () => {});
}

/** Frames the system in the part of the map left free by the side menu and the panels (never more padding than map). */
export function fitStudy(b: [number, number, number, number]) {
  const map = mapRef.map;
  if (!map) return;
  const { clientWidth: w, clientHeight: h } = map.getContainer();
  const menu = document.querySelector('nav[aria-label="Navegação principal"]')?.getBoundingClientRect().right ?? 0;
  const left = Math.min(menu + 440, w * 0.55);
  const right = Math.min(w > 1100 ? 420 : 40, Math.max(20, w - left - 160));
  map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: { top: Math.min(80, h * 0.15), bottom: Math.min(60, h * 0.1), left, right }, duration: 900, maxZoom: 12 });
}
