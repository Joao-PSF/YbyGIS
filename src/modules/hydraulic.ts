/**
 * Detailed hydraulic simulation (EPANET 2.2 via WNTR, on the server). This module keeps the hydraulic model geometry,
 * the hour shown on the map and the colouring rules, and draws an EPANET result for one hour from the stored hourly
 * series: moving the timeline only re-colours (setData), it never runs the simulation again.
 * Units as returned by the API: L/s, mca, m/s, m/km, m.
 */
import type * as maplibregl from 'maplibre-gl';
import type { Feature, FeatureCollection, LineString, Point } from 'geojson';
import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { api } from '../lib/api';

export interface HydElement { type: string; [k: string]: unknown }
export interface HydModel {
  id: string; system: string; name: string; synthetic: boolean; source: string | null; rev: number; updatedAt: string; inpBytes: number; geographic: boolean;
  summary: { nodes: number; junctions: number; reservoirs: number; tanks: number; links: number; pipes: number; pumps: number; valves: number; patterns: number; controls: number;
    durationH: number; hydraulicStepMin: number; reportStepMin: number; headloss: string; demandModel: string; minimumPressure: number; requiredPressure: number; pressureExponent: number; inpUnits: string };
  validation: { ok: boolean; errors: string[]; warnings: string[] };
  engine: { engine: string; epanetVersion: string; wntrVersion: string; simulator: string; source: string };
  map?: Record<string, { asset?: string; link?: string; sector?: string; note?: string }>;
  geojson?: { nodes: FeatureCollection<Point>; links: FeatureCollection<LineString> } | null;
  elements?: { nodes: Record<string, HydElement>; links: Record<string, HydElement> };
  patterns?: Record<string, number[]>;
}
export interface HydNode { p?: number[]; h: number[]; req?: number[]; dem?: number[]; leak?: number[]; q?: number[] }
export interface HydLink { q: number[]; s: number[]; v: number[]; hl?: number[]; head?: number[] }
export interface HydRun {
  engine: string; epanetVersion: string; wntrVersion: string; simulator: string; elapsedS: number; totalS?: number; valid: boolean; continuityMaxLs: number;
  seriousWarnings: string[]; warnings: { text: string; count: number }[]; negativePressureNodes: string[]; demandModel: string; minimumPressure: number; requiredPressure: number;
  pressureExponent: number; emitterExponent: number; headloss: string; durationH: number; hydraulicStepMin: number; reportStepMin: number; computedStepMin?: number;
}
export interface HydResultPart {
  method: 'hidraulica'; hours: number[]; times: number[]; nodes: Record<string, HydNode>; links: Record<string, HydLink>;
  tanks: Record<string, { level: number[]; volume: number[]; maxLevel: number; minLevel: number; netInflowLs: number[] }>;
  pumps: Record<string, { q: number[]; head: number[]; s: number[] }>; run: HydRun; changes: string[];
  model: HydModel['summary'] & { id: string; name: string; rev: number }; validation: HydModel['validation'];
  totals: { requiredLs: number; suppliedLs: number; deficitLs: number; sourcesAvailableLs: number; servedPct: number; leakLs: number; minPressure: number | null; lowPressureNodes: number; insufficientHours?: number };
}

export type NodeBy = 'pressao' | 'atendimento';
export type LinkBy = 'vazao' | 'velocidade' | 'perda' | 'situacao';
interface HydState {
  models: Record<string, HydModel>;
  hour: number; // index into the hourly series
  nodeBy: NodeBy;
  linkBy: LinkBy;
  limits: { pLow: number; pHigh: number; vHigh: number; hlHigh: number };
  consumersAtHour: boolean; // consumers coloured by the shown hour instead of the worst hour of the day
  set: (p: Partial<HydState>) => void;
}
export const useHyd = create<HydState>()(
  persist(
    (set) => ({ models: {}, hour: 19, nodeBy: 'pressao', linkBy: 'vazao', limits: { pLow: 10, pHigh: 50, vHigh: 2.5, hlHigh: 5 }, consumersAtHour: false, set: (p) => set(p) }),
    { name: 'ybygis-hidraulica', partialize: ({ hour, nodeBy, linkBy, limits, consumersAtHour }) => ({ hour, nodeBy, linkBy, limits, consumersAtHour }) },
  ),
);

/** First hydraulic model registered for the project in use, '' without one (live binding: every importer sees the change). */
export let STUDY_MODEL = '';
export async function setModel(system: string) {
  STUDY_MODEL = '';
  const r = await api<{ models: { id: string }[] }>(`/hydraulic/models?system=${encodeURIComponent(system)}`).catch(() => null);
  STUDY_MODEL = r?.models[0]?.id ?? '';
}

export async function loadModel(id = STUDY_MODEL, force = false) {
  const cur = useHyd.getState().models[id];
  if (cur?.geojson && !force) return cur;
  const m = await api<HydModel>(`/hydraulic/models/${id}`, { timeout: 30000 });
  useHyd.setState((x) => ({ models: { ...x.models, [id]: m } }));
  return m;
}

export const HCOL = {
  semPressao: '#7f1d1d', insuficiente: '#dc2626', adequada: '#16a34a', elevada: '#2563eb', parcial: '#f97316', semDemanda: '#94a3b8',
  fechado: '#6b7280', aberto: '#16a34a', baixa: '#94a3b8', alta: '#dc2626', media: '#ca8a04',
};

/** Legend rows for the current colouring rules (values and units shown, limits configurable). */
export function legendRows(by: NodeBy | LinkBy, l: HydState['limits']): [string, string][] {
  const f = (v: number) => v.toLocaleString('pt-BR');
  switch (by) {
    case 'pressao': return [[HCOL.semPressao, 'sem pressão (≤ 0 mca)'], [HCOL.insuficiente, `insuficiente (< ${f(l.pLow)} mca)`], [HCOL.adequada, `adequada (${f(l.pLow)}–${f(l.pHigh)} mca)`], [HCOL.elevada, `elevada (> ${f(l.pHigh)} mca)`]];
    case 'atendimento': return [[HCOL.insuficiente, 'atendimento < 5% (possível interrupção)'], [HCOL.parcial, 'parcial (5–99%)'], [HCOL.adequada, 'pleno (≥ 99%)'], [HCOL.semDemanda, 'sem demanda']];
    case 'vazao': return [['#bfdbfe', '< 20 L/s'], ['#60a5fa', '20–100 L/s'], ['#2563eb', '100–250 L/s'], ['#1e3a8a', '> 250 L/s'], [HCOL.fechado, 'fechada / sem fluxo']];
    case 'velocidade': return [[HCOL.baixa, '< 0,3 m/s (baixa)'], [HCOL.adequada, `0,3–${f(l.vHigh)} m/s`], [HCOL.alta, `> ${f(l.vHigh)} m/s`], [HCOL.fechado, 'fechada']];
    case 'perda': return [[HCOL.adequada, '< 1 m/km'], [HCOL.media, `1–${f(l.hlHigh)} m/km`], [HCOL.alta, `> ${f(l.hlHigh)} m/km`], [HCOL.fechado, 'fechada']];
    default: return [[HCOL.aberto, 'aberta / em operação'], [HCOL.fechado, 'fechada / desligada']];
  }
}

function nodeColor(n: HydNode | undefined, i: number, st: HydState): string {
  if (!n || n.p == null) return HCOL.semDemanda;
  const p = n.p[i];
  if (st.nodeBy === 'atendimento') {
    const r = n.req?.[i] ?? 0;
    if (r < 1e-3) return HCOL.semDemanda;
    const k = (n.dem?.[i] ?? 0) / r;
    return k < 0.05 ? HCOL.insuficiente : k < 0.99 ? HCOL.parcial : HCOL.adequada;
  }
  return p <= 0 ? HCOL.semPressao : p < st.limits.pLow ? HCOL.insuficiente : p > st.limits.pHigh ? HCOL.elevada : HCOL.adequada;
}

function linkColor(l: HydLink | undefined, i: number, st: HydState): string {
  if (!l) return HCOL.semDemanda;
  const closed = l.s[i] === 0;
  const q = Math.abs(l.q[i]);
  switch (st.linkBy) {
    case 'vazao': return closed || q < 0.01 ? HCOL.fechado : q < 20 ? '#bfdbfe' : q < 100 ? '#60a5fa' : q < 250 ? '#2563eb' : '#1e3a8a';
    case 'velocidade': { const v = Math.abs(l.v[i]); return closed ? HCOL.fechado : v < 0.3 ? HCOL.baixa : v > st.limits.vHigh ? HCOL.alta : HCOL.adequada; }
    case 'perda': { const h = Math.abs(l.hl?.[i] ?? 0); return closed ? HCOL.fechado : h < 1 ? HCOL.adequada : h > st.limits.hlHigh ? HCOL.alta : HCOL.media; }
    default: return closed ? HCOL.fechado : HCOL.aberto;
  }
}

const fmt = (v: number | undefined, d = 1) => (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));

/** Model geometry + (optional) result at hour index i, as one collection: links, devices (pumps/valves) and nodes. */
export function hydFeatures(m: HydModel, r: HydResultPart | null, i: number): FeatureCollection {
  const st = useHyd.getState();
  const feats: Feature[] = [];
  if (!m.geojson) return { type: 'FeatureCollection', features: [] };
  for (const f of m.geojson.links.features) {
    const id = String(f.properties?.id);
    const l = r?.links[id];
    const etype = String(f.properties?.etype);
    const closedStatic = (m.elements?.links[id]?.initialStatus as string | undefined)?.toLowerCase().includes('closed');
    const role = f.properties?.role; // adutora (trunk) vs distribuição: darker and wider without a result
    const color = r ? linkColor(l, i, st) : closedStatic ? HCOL.fechado : etype !== 'Pipe' ? '#a78bfa' : role === 'adutora' ? '#1d4ed8' : '#38bdf8';
    const label = r && l ? `${fmt(Math.abs(l.q[i]), 0)} L/s${etype === 'Pipe' ? ` · ${fmt(Math.abs(l.v[i]), 2)} m/s` : ''}` : ''; // plain network: ids in the card, not on the map
    feats.push({ ...f, properties: { id, etype, role: 'hlink', color, label, closed: r ? l?.s[i] === 0 : !!closedStatic, q: l ? Math.abs(l.q[i]) : role === 'adutora' ? 200 : 20 } });
    if (etype !== 'Pipe') {
      const c = (f.geometry as LineString).coordinates;
      const mid = [(c[0][0] + c[c.length - 1][0]) / 2, (c[0][1] + c[c.length - 1][1]) / 2];
      const off = r ? l?.s[i] === 0 : !!closedStatic;
      feats.push({ type: 'Feature', geometry: { type: 'Point', coordinates: mid }, properties: { id, etype, role: 'hdevice', color: off ? HCOL.fechado : etype === 'Pump' ? '#7c3aed' : '#f59e0b',
        label: `${id}${r && l ? ` · ${off ? 'desligada' : `${fmt(Math.abs(l.q[i]), 0)} L/s`}` : ''}` } });
    }
  }
  for (const f of m.geojson.nodes.features) {
    const id = String(f.properties?.id);
    const etype = String(f.properties?.etype);
    const n = r?.nodes[id];
    const tank = r?.tanks[id];
    let color = etype === 'Junction' ? '#e2e8f0' : etype === 'Tank' ? '#0891b2' : '#10b981';
    let label = etype === 'Junction' ? '' : id;
    if (r && etype === 'Junction') {
      color = nodeColor(n, i, st);
      label = n?.p ? `${fmt(n.p[i])} mca` : '';
    } else if (tank) {
      const pct = ((tank.level[i] - tank.minLevel) / (tank.maxLevel - tank.minLevel)) * 100;
      color = pct < 10 ? HCOL.insuficiente : pct < 30 ? HCOL.parcial : '#0891b2';
      label = `${id} · ${fmt(tank.level[i], 2)} m (${fmt(pct, 0)}%)`;
    }
    feats.push({ ...f, properties: { id, etype, role: 'hnode', color, label, r: etype === 'Junction' ? 5 : 8 } });
  }
  return { type: 'FeatureCollection', features: feats };
}

const FONT = ['Noto Sans Bold'];
/** Adds (once) the line/device/node/label layers of a hydraulic source; `prefix` is `w-hyd` (network) or `sc-<id>-h`. */
export function ensureHydLayers(map: maplibregl.Map, src: string, prefix: string, data: FeatureCollection, before?: string) {
  const s = map.getSource(src) as maplibregl.GeoJSONSource | undefined;
  if (s) s.setData(data);
  else map.addSource(src, { type: 'geojson', data });
  if (map.getLayer(`${prefix}-pipe`)) return hydLayerIds(prefix);
  layerModel[prefix] = layerModel[prefix] ?? STUDY_MODEL;
  const add = (l: maplibregl.LayerSpecification) => map.addLayer(l, before && map.getLayer(before) ? before : undefined);
  add({ id: `${prefix}-pipe`, type: 'line', source: src, filter: ['==', ['get', 'role'], 'hlink'], layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': ['get', 'color'], 'line-width': ['interpolate', ['linear'], ['zoom'], 10, 2, 14, ['interpolate', ['linear'], ['get', 'q'], 0, 2.5, 100, 5, 400, 8]],
      'line-dasharray': ['case', ['get', 'closed'], ['literal', [1.5, 1.5]], ['literal', [1, 0]]] } });
  add({ id: `${prefix}-node`, type: 'circle', source: src, filter: ['in', ['get', 'role'], ['literal', ['hnode', 'hdevice']]],
    paint: { 'circle-color': ['get', 'color'], 'circle-radius': ['interpolate', ['linear'], ['zoom'], 10, ['*', ['get', 'r'], 0.6], 15, ['*', ['get', 'r'], 1.4]],
      'circle-stroke-color': '#0f172a', 'circle-stroke-width': 1.2 } });
  add({ id: `${prefix}-label`, type: 'symbol', source: src, minzoom: 15, filter: ['!=', ['get', 'label'], ''],
    layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 10, 'symbol-placement': 'point', 'text-variable-anchor': ['top', 'bottom', 'left', 'right'],
      'text-radial-offset': 1, 'text-padding': 3, 'symbol-sort-key': ['match', ['get', 'role'], 'hdevice', 0, 'hnode', 1, 2] },
    paint: { 'text-color': '#0f172a', 'text-halo-color': 'rgba(255,255,255,0.95)', 'text-halo-width': 1.5 } });
  return hydLayerIds(prefix);
}
/** layer prefix -> hydraulic model drawn there (so a click opens the right element) */
export const layerModel: Record<string, string> = {};
export const hydLayerIds = (prefix: string) => [`${prefix}-pipe`, `${prefix}-node`, `${prefix}-label`];

/** Hourly series of one element for charts: [label, value][]. */
export const series = (hours: number[], vals: number[] | undefined) =>
  (vals ?? []).map((v, i) => [`${String(Math.floor(hours[i])).padStart(2, '0')}:00`, v] as [string, number]);
export const hourLabel = (h: number) => `${String(Math.floor(h)).padStart(2, '0')}:${String(Math.round((h % 1) * 60)).padStart(2, '0')}`;
/** "dia 2, 07:00" for runs longer than a day (hour of the run → day and clock). */
export const periodLabel = (h: number | null | undefined, multiDay = true) =>
  h == null ? '—' : multiDay ? `dia ${Math.floor(h / 24) + 1}, ${hourLabel(h % 24)}` : hourLabel(h);

/** Draws the hydraulic network (no result) on the base layer w-hyd. */
export async function drawNetwork(map: maplibregl.Map | null, id = STUDY_MODEL) {
  const src = map?.getSource('w-hyd') as maplibregl.GeoJSONSource | undefined;
  if (!id) return void src?.setData({ type: 'FeatureCollection', features: [] });
  try {
    const m = await loadModel(id);
    src?.setData(hydFeatures(m, null, 0));
    layerModel['w-hyd'] = id;
  } catch {
    /* no hydraulic model for this system yet */
  }
}
