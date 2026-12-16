/**
 * Register of the project on the map: assets, sectors and operational links kept in PostGIS. Scenarios live apart:
 * a scenario never changes the registered values.
 */
import type { FeatureCollection, Feature, Polygon } from 'geojson';
import { create } from 'zustand';
import { api } from '../lib/api';
import { mapRef } from '../map/controller';
import { useUI } from '../store';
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
  reservoir?: Record<string, unknown> | null;  // balance of the registered reservoir (backend reservoir.ReservoirIn)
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
  sector_rates?: Record<string, number>; area: 'setores' | 'zona'; zone_id?: string; zone_geometry?: unknown;
}
export interface AssetState {
  id: string; name: string; kind: string; on: boolean; notes: string[]; nominalLs?: number; availableLs?: number; capacityLs?: number | null; usedLs?: number;
  utilizationPct?: number | null; consumptionLs?: number; realLossRate?: number; requiredLs?: number; suppliedLs?: number; deficitLs?: number; servedPct?: number;
}
export interface SimResult {
  label: string; params: SimBody; assets: Record<string, AssetState>; links: { id: string; flowLs: number; capacityLs: number | null; utilizationPct: number | null }[];
  totals: { requiredLs: number; suppliedLs: number; deficitLs: number; sourcesAvailableLs: number; servedPct: number };
  explanation: { affectedSectors: { id: string; name: string; deficitLs: number; servedPct: number; consumers: number }[]; assumptions: string[] };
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
const FOCUS_ON: WaterLayer[] = ['study', 'hydnet', 'intakes'];
const FOCUS_OFF: WaterLayer[] = ['assets', 'network', 'sectors', 'events', 'leaks', 'priorities', 'wells', 'drought'];

/** The project in use; '' before one is chosen. */
export const currentSystem = (): string => useStudy.getState().data?.system ?? localStorage.getItem('ybygis-project') ?? '';

const onMap = (draw: () => void) => {
  if (useUI.getState().mapReady && mapRef.map) return draw();
  const off = useUI.subscribe((u) => u.mapReady && (off(), draw()));
};

/** Draws the register of a project. False when it has none (the project may exist only in the simulation engine). */
export async function openStudy(system: string): Promise<boolean> {
  const { useScenarios, loadScenarios } = await import('./scenarios');
  useScenarios.setState({ list: [], activeId: null, editing: null, compare: null });
  useStudy.setState({ data: null, results: {}, shown: null });
  const [d] = await Promise.all([api<SystemData>(`/system/${encodeURIComponent(system)}`).catch(() => null), setModel(system)]);
  onMap(() => (showStudy(mapRef.map, d ? studyFeatures(d) : { type: 'FeatureCollection', features: [] }), void drawNetwork(mapRef.map)));
  if (!d) return false;
  useStudy.setState({ data: d });
  void loadScenarios(d.system);
  const w = useWater.getState();
  FOCUS_ON.forEach((l) => w.toggle(l, true));
  FOCUS_OFF.forEach((l) => w.toggle(l, false));
  useWater.setState((x) => ({ opsRev: x.opsRev + 1, intakesRev: x.intakesRev + 1 }));
  return true;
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

/** Refreshes the drawing after an asset is created or edited (no layer changes). */
export function loadStudyQuiet(system = currentSystem()) {
  if (!system) return;
  void setModel(system);
  api<SystemData>(`/system/${encodeURIComponent(system)}`).then((d) => {
    useStudy.setState({ data: d });
    // what is current when the map is ready (a simulation may have run meanwhile)
    onMap(() => (showResult(useStudy.getState().shown), void drawNetwork(mapRef.map)));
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
