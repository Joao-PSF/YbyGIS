/**
 * Map layers of YbyGIS Águas. Everything heavy comes as vector tiles from the API (basins by Otto level, drainage
 * filtered by upstream area per zoom, stations, the drought month); only intakes and the selection are GeoJSON.
 */
import type * as maplibregl from 'maplibre-gl';
import type { FeatureCollection, Geometry } from 'geojson';
import { API_URL, api } from '../lib/api';
import { useUI, useWorkspace } from '../store';
import { DROUGHT, useWater, type WaterLayer } from './store';
import { applyOrder, waterLayerIds } from '../map/layerTree';
import { STUDY_MODEL, ensureHydLayers, hydLayerIds, layerModel } from '../modules/hydraulic';

const hydModelOf = (layer: string) => layerModel[layer.replace(/-(node|pipe)$/, '')] ?? STUDY_MODEL;

const FONT = ['Noto Sans Bold'];
const empty: FeatureCollection = { type: 'FeatureCollection', features: [] };
const byLayer: Record<WaterLayer, string[]> = {
  ma: ['w-ma-line'],
  drought: ['w-drought-fill'],
  basins: ['w-basins-fill', 'w-basins-line', 'w-basins-label'],
  rivers: ['w-rivers-remote', 'w-rivers-line', 'w-rivers-label'],
  stations: ['w-stations'],
  rainfall: ['w-stations-plu'],
  intakes: ['w-intakes', 'w-intakes-label'],
  wells: ['w-wells'],
  units: ['w-units-fill', 'w-units-line'],
  assets: ['w-assets-point'],
  network: ['w-assets-line'],
  sectors: ['w-assets-fill'],
  events: ['w-events'],
  leaks: ['w-leaks'],
  priorities: ['w-prio-fill', 'w-prio-line'],
  study: ['w-study-fill', 'w-study-line', 'w-study-line-asset', 'w-study-link', 'w-study-point', 'w-study-selected', 'w-study-label', 'w-study-sector-label'],
  hydnet: hydLayerIds('w-hyd'),
};
/** official drainage drawn from the ANA BHO 2017 service while BHO 6 segments are not stored (display only) */
const RIVERS_REMOTE = 'https://www.snirh.gov.br/arcgis/rest/services/Atlas2020/Bho_2017_BR/MapServer/export?bbox={bbox-epsg-3857}&bboxSR=3857&imageSR=3857&size=256,256&format=png32&transparent=true&layers=show:0&f=image';
export interface RemoteLayer { id: string; label: string; group: string; institution: string; note: string; tiles: string }
export let remoteCatalog: RemoteLayer[] = [];
const CLICKABLE = ['w-intakes', 'w-stations', 'w-stations-plu', 'w-basins-fill'];

function addLayers(map: maplibregl.Map) {
  const w = useWater.getState();
  const tiles = (path: string) => [`${API_URL}/water/${path}/{z}/{x}/{y}.pbf`];
  map.addSource('w-ma', { type: 'geojson', data: empty });
  map.addSource('w-basins', { type: 'vector', tiles: [`${API_URL}/water/basins/tiles/{z}/{x}/{y}.pbf?level=${w.level}`], minzoom: 3, maxzoom: 12, promoteId: { b: 'code' } });
  map.addSource('w-rivers', { type: 'vector', tiles: tiles('rivers/tiles'), minzoom: 4, maxzoom: 13 });
  map.addSource('w-stations', { type: 'vector', tiles: tiles('stations/tiles'), minzoom: 4, maxzoom: 14 });
  map.addSource('w-drought', { type: 'vector', tiles: [`${API_URL}/water/drought/tiles/{z}/{x}/{y}.pbf?year=2000&month=1`], minzoom: 3, maxzoom: 10 });
  map.addSource('w-intakes', { type: 'geojson', data: empty });
  map.addSource('w-selection', { type: 'geojson', data: empty });
  map.addSource('w-rivers-remote', { type: 'raster', tiles: [RIVERS_REMOTE], tileSize: 256, minzoom: 7, attribution: 'Drenagem: ANA BHO 2017' });
  map.addSource('w-wells', { type: 'vector', tiles: [`${API_URL}/ground/wells/tiles/{z}/{x}/{y}.pbf`], minzoom: 7, maxzoom: 14 });
  map.addSource('w-units', { type: 'vector', tiles: [`${API_URL}/ground/units/tiles/{z}/{x}/{y}.pbf`], minzoom: 3, maxzoom: 10 });
  for (const id of ['w-assets', 'w-events', 'w-leaks', 'w-prio', 'w-study']) map.addSource(id, { type: 'geojson', data: empty });

  // above the base map and CBERS-4A, under zones and properties (those are moved to the top by MapView)
  const before = map.getStyle().layers.find((l) => !['bg', 'base-dark', 'base-light'].includes(l.id) && !l.id.startsWith('cbers'))?.id;
  const add = (spec: maplibregl.LayerSpecification) => map.addLayer(spec, before);
  add({
    id: 'w-drought-fill', type: 'fill', source: 'w-drought', 'source-layer': 'd',
    paint: { 'fill-color': ['match', ['get', 'c'], ...DROUGHT.flatMap((d) => [d.key, d.color]), 'rgba(0,0,0,0)'] as never, 'fill-opacity': 0.65 },
  });
  add({ id: 'w-units-fill', type: 'fill', source: 'w-units', 'source-layer': 'u', paint: { 'fill-color': '#b08968', 'fill-opacity': 0.25 } });
  add({ id: 'w-units-line', type: 'line', source: 'w-units', 'source-layer': 'u', paint: { 'line-color': '#b08968', 'line-width': 0.8 } });
  add({ id: 'w-basins-fill', type: 'fill', source: 'w-basins', 'source-layer': 'b', paint: { 'fill-color': '#1f9ed1', 'fill-opacity': ['case', ['boolean', ['feature-state', 'hover'], false], 0.16, 0.04] } });
  add({ id: 'w-basins-line', type: 'line', source: 'w-basins', 'source-layer': 'b', paint: { 'line-color': '#1f9ed1', 'line-width': ['interpolate', ['linear'], ['zoom'], 4, 0.8, 9, 1.6] } });
  add({ id: 'w-selection-fill', type: 'fill', source: 'w-selection', filter: ['==', ['get', 'role'], 'upstream'], paint: { 'fill-color': '#22c55e', 'fill-opacity': 0.18 } });
  add({ id: 'w-selection-line', type: 'line', source: 'w-selection', paint: { 'line-color': ['match', ['get', 'role'], 'upstream', '#22c55e', '#ffd166'], 'line-width': 2.6 } });
  add({ id: 'w-ma-line', type: 'line', source: 'w-ma', paint: { 'line-color': '#f97316', 'line-width': 1.6, 'line-dasharray': [4, 2], 'line-opacity': 0.9 } });
  add({ id: 'w-rivers-remote', type: 'raster', source: 'w-rivers-remote', paint: { 'raster-opacity': 0.9 } });
  add({
    id: 'w-rivers-line', type: 'line', source: 'w-rivers', 'source-layer': 'r',
    paint: { 'line-color': '#3fa9f5', 'line-width': ['interpolate', ['linear'], ['get', 'area'], 100, 0.6, 10000, 1.6, 100000, 3, 700000, 4.5] },
  });
  add({
    id: 'w-rivers-label', type: 'symbol', source: 'w-rivers', 'source-layer': 'r', minzoom: 7, filter: ['has', 'name'],
    layout: { 'symbol-placement': 'line', 'text-field': ['get', 'name'], 'text-font': FONT, 'text-size': 11, 'symbol-spacing': 400, 'text-padding': 4 },
    paint: { 'text-color': '#bfe3ff', 'text-halo-color': 'rgba(10,12,16,0.85)', 'text-halo-width': 1.2 },
  });
  add({
    id: 'w-basins-label', type: 'symbol', source: 'w-basins', 'source-layer': 'b',
    layout: { 'text-field': ['get', 'name'], 'text-font': FONT, 'text-size': 11, 'symbol-placement': 'point', 'text-max-width': 9, 'text-padding': 8, 'symbol-sort-key': ['-', 0, ['coalesce', ['get', 'level'], 0]] },
    paint: { 'text-color': '#9fdcf5', 'text-halo-color': 'rgba(10,12,16,0.85)', 'text-halo-width': 1.2 },
  });
  add({
    id: 'w-stations', type: 'circle', source: 'w-stations', 'source-layer': 's', minzoom: 5, filter: ['==', ['get', 'kind'], 'fluviometrica'],
    paint: {
      // fluviometric (river) blue, pluviometric (rain) violet; a white ring marks telemetry, which is a transmission mode
      'circle-color': ['match', ['get', 'kind'], 'fluviometrica', '#0ea5e9', '#a78bfa'],
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 5, 2.2, 9, 4.5, 13, 6.5],
      'circle-stroke-color': ['case', ['get', 'telem'], '#ffffff', 'rgba(10,12,16,0.7)'],
      'circle-stroke-width': ['case', ['get', 'telem'], 1.8, 0.8],
      'circle-opacity': ['case', ['get', 'op'], 1, 0.45],
    },
  });
  // rain gauges as their own layer (same tiles, filtered), so each kind can be shown, hidden and ordered
  add({
    id: 'w-stations-plu', type: 'circle', source: 'w-stations', 'source-layer': 's', minzoom: 5, filter: ['!=', ['get', 'kind'], 'fluviometrica'],
    paint: {
      'circle-color': '#a78bfa', 'circle-radius': ['interpolate', ['linear'], ['zoom'], 5, 2.2, 9, 4.5, 13, 6.5],
      'circle-stroke-color': ['case', ['get', 'telem'], '#ffffff', 'rgba(10,12,16,0.7)'], 'circle-stroke-width': ['case', ['get', 'telem'], 1.8, 0.8],
      'circle-opacity': ['case', ['get', 'op'], 1, 0.45],
    },
  });
  add({ id: 'w-prio-fill', type: 'fill', source: 'w-prio', paint: { 'fill-color': ['interpolate', ['linear'], ['get', 'score'], 0, '#22c55e', 50, '#f59e0b', 100, '#dc2626'], 'fill-opacity': 0.35 } });
  add({ id: 'w-prio-line', type: 'line', source: 'w-prio', paint: { 'line-color': '#f59e0b', 'line-width': 1.5 } });
  add({ id: 'w-assets-fill', type: 'fill', source: 'w-assets', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': '#6366f1', 'fill-opacity': 0.08 } });
  add({ id: 'w-assets-line', type: 'line', source: 'w-assets', filter: ['!=', ['geometry-type'], 'Point'],
    paint: { 'line-color': ['match', ['get', 'kind'], 'adutora', '#2563eb', 'setor', '#6366f1', '#60a5fa'], 'line-width': ['match', ['get', 'kind'], 'adutora', 3, 'setor', 1.5, 1.6] } });
  add({ id: 'w-leaks', type: 'line', source: 'w-leaks',
    paint: { 'line-color': ['interpolate', ['linear'], ['get', 'score'], 0, '#22c55e', 50, '#f59e0b', 100, '#dc2626'], 'line-width': 4 } });
  add({ id: 'w-assets-point', type: 'circle', source: 'w-assets', filter: ['==', ['geometry-type'], 'Point'],
    paint: { 'circle-color': ['match', ['get', 'kind'], 'eta', '#7c3aed', 'reservatorio', '#0891b2', 'captacao', '#10b981', 'poco', '#0ea5e9', '#94a3b8'], 'circle-radius': 6, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5 } });
  add({ id: 'w-events', type: 'circle', source: 'w-events', minzoom: 11,
    paint: { 'circle-color': ['match', ['get', 'kind'], 'vazamento', '#ef4444', 'rompimento', '#b91c1c', '#f59e0b'], 'circle-radius': 3.5, 'circle-opacity': 0.85 } });
  add({ id: 'w-wells', type: 'circle', source: 'w-wells', 'source-layer': 'w',
    paint: { 'circle-color': ['case', ['get', 'mon'], '#f97316', ['==', ['get', 'origin'], 'proprio'], '#22d3ee', '#a16207'], 'circle-radius': ['interpolate', ['linear'], ['zoom'], 7, 1.5, 12, 4], 'circle-stroke-color': 'rgba(10,12,16,0.6)', 'circle-stroke-width': 0.5 } });
  // supply system study: sectors by served share, links by flow, assets by state (results of the simulation when run)
  const SERVED = ['coalesce', ['get', 'servedPct'], -1] as unknown as maplibregl.ExpressionSpecification;
  add({ id: 'w-study-fill', type: 'fill', source: 'w-study', filter: ['==', ['geometry-type'], 'Polygon'],
    paint: { 'fill-color': ['case', ['<', SERVED, 0], '#6366f1', ['>=', SERVED, 99.5], '#16a34a', ['>=', SERVED, 85], '#f59e0b', '#dc2626'], 'fill-opacity': 0.22 } });
  add({ id: 'w-study-line', type: 'line', source: 'w-study', filter: ['==', ['geometry-type'], 'Polygon'],
    paint: { 'line-color': ['case', ['<', SERVED, 0], '#6366f1', ['>=', SERVED, 99.5], '#16a34a', ['>=', SERVED, 85], '#f59e0b', '#dc2626'], 'line-width': 2 } });
  add({ id: 'w-study-line-asset', type: 'line', source: 'w-study', filter: ['all', ['==', ['geometry-type'], 'LineString'], ['!', ['has', 'role']]],
    paint: { 'line-color': '#1d4ed8', 'line-width': ['interpolate', ['linear'], ['zoom'], 9, 3, 14, 7], 'line-opacity': 0.5 } });
  add({ id: 'w-study-link', type: 'line', source: 'w-study', filter: ['==', ['get', 'role'], 'link'], layout: { 'line-cap': 'round' },
    paint: { 'line-color': ['case', ['!', ['has', 'flowLs']], '#2563eb', ['<=', ['get', 'flowLs'], 0.01], '#94a3b8', ['>=', ['coalesce', ['get', 'utilizationPct'], 0], 95], '#ea580c', '#2563eb'],
      'line-width': ['case', ['has', 'flowLs'], ['interpolate', ['linear'], ['get', 'flowLs'], 0, 1.5, 100, 3.5, 400, 7], 3],
      'line-dasharray': ['case', ['all', ['has', 'flowLs'], ['<=', ['get', 'flowLs'], 0.01]], ['literal', [2, 2]], ['literal', [1, 0]]] } });
  add({ id: 'w-study-point', type: 'circle', source: 'w-study', filter: ['all', ['==', ['geometry-type'], 'Point'], ['!', ['has', 'role']]],
    paint: { 'circle-color': ['case', ['==', ['get', 'on'], false], '#9ca3af',
      ['match', ['get', 'kind'], 'eta', '#7c3aed', 'reservatorio', '#0891b2', 'captacao', '#10b981', 'poco', '#0ea5e9', '#6366f1']],
      'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 6, 13, 10], 'circle-stroke-width': 2.5,
      'circle-stroke-color': ['case', ['==', ['get', 'on'], false], '#dc2626', ['get', 'intensive'], '#f97316', '#ffffff'] } });
  add({ id: 'w-study-selected', type: 'circle', source: 'w-study', filter: ['==', ['get', 'id'], ''],
    paint: { 'circle-color': 'rgba(0,0,0,0)', 'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 11, 13, 16], 'circle-stroke-width': 3, 'circle-stroke-color': '#ffd166' } });
  add({ id: 'w-study-label', type: 'symbol', source: 'w-study', minzoom: 9, filter: ['all', ['==', ['geometry-type'], 'Point'], ['!', ['has', 'role']]],
    // labels never forced over each other: priority by kind (production assets first), alternative anchors, padding
    layout: { 'text-field': ['coalesce', ['get', 'label'], ['get', 'name']], 'text-font': FONT, 'text-size': ['interpolate', ['linear'], ['zoom'], 9, 10, 14, 12], 'text-max-width': 12, 'symbol-sort-key': ['match', ['get', 'kind'], 'captacao', 1, 'eta', 1, 'reservatorio', 1, 'poco', 2, 3], 'text-padding': 4, 'text-variable-anchor': ['top', 'bottom', 'right', 'left'], 'text-radial-offset': 1.3, 'text-justify': 'auto' },
    paint: { 'text-color': '#0f172a', 'text-halo-color': 'rgba(255,255,255,0.95)', 'text-halo-width': 1.6 } });
  // sector name and served share always readable (placed over the clusters of consumers)
  add({ id: 'w-study-sector-label', type: 'symbol', source: 'w-study', minzoom: 10, filter: ['==', ['get', 'role'], 'label'],
    layout: { 'text-field': ['coalesce', ['get', 'label'], ['get', 'name']], 'text-font': FONT, 'text-size': 13, 'text-max-width': 14, 'text-padding': 6 },
    paint: { 'text-color': '#0f172a', 'text-halo-color': 'rgba(255,255,255,0.95)', 'text-halo-width': 2 } });
  // demonstrative EPANET network (geometry of the hydraulic model; results are drawn by the scenario layers)
  ensureHydLayers(map, 'w-hyd', 'w-hyd', empty, before);
  add({ id: 'w-intakes', type: 'circle', source: 'w-intakes', paint: { 'circle-color': '#10b981', 'circle-radius': 7, 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 2 } });
  add({
    id: 'w-intakes-label', type: 'symbol', source: 'w-intakes', minzoom: 7,
    layout: { 'text-field': ['get', 'name'], 'text-font': FONT, 'text-size': 11, 'text-offset': [0, 1.3], 'text-anchor': 'top' },
    paint: { 'text-color': '#d1fae5', 'text-halo-color': 'rgba(10,12,16,0.9)', 'text-halo-width': 1.4 },
  });
}

/** Default opacity of each layer (× the user's slider): drainage and basins stay in the background so results read first. */
const BASE_OPACITY: Record<string, number> = { 'w-drought-fill': 0.55, 'w-units-fill': 0.35, 'w-prio-fill': 0.6, 'w-assets-fill': 0.1, 'w-study-fill': 0.22,
  'w-rivers-remote': 0.4, 'w-rivers-line': 0.45, 'w-rivers-label': 0.65, 'w-basins-line': 0.5, 'w-basins-label': 0.7 };

function applyStyle(map: maplibregl.Map) {
  const w = useWater.getState();
  const on = useUI.getState().page === 'mapa';
  for (const [k, ids] of Object.entries(byLayer) as [WaterLayer, string[]][]) {
    const { visible, opacity } = w.layers[k];
    const vis = on && visible && (k !== 'drought' || !!w.drought) ? 'visible' : 'none';
    for (const id of ids) {
      if (!map.getLayer(id)) continue;
      map.setLayoutProperty(id, 'visibility', vis);
      const t = map.getLayer(id)!.type;
      const prop = t === 'raster' ? 'raster-opacity' : t === 'fill' ? 'fill-opacity' : t === 'line' ? 'line-opacity' : t === 'circle' ? 'circle-opacity' : t === 'symbol' ? 'text-opacity' : null;
      const base = BASE_OPACITY[id] ?? 1;
      if (prop && id !== 'w-basins-fill' && id !== 'w-stations' && id !== 'w-stations-plu') map.setPaintProperty(id, prop, base * opacity);
    }
  }
}

function applyRemote(map: maplibregl.Map) {
  const { remote, remoteOpacity } = useWater.getState();
  const before = map.getLayer('w-basins-fill') ? 'w-basins-fill' : undefined;
  for (const r of remoteCatalog) {
    const id = `w-remote-${r.id}`;
    if (remote[r.id] && !map.getSource(id)) {
      map.addSource(id, { type: 'raster', tiles: [r.tiles], tileSize: 256, attribution: `${r.institution}: ${r.label}` });
      map.addLayer({ id, type: 'raster', source: id, paint: { 'raster-opacity': 0.75 } }, before);
      applyOrder(map);
    }
    if (map.getLayer(id)) {
      map.setLayoutProperty(id, 'visibility', remote[r.id] && useUI.getState().page === 'mapa' ? 'visible' : 'none');
      map.setPaintProperty(id, 'raster-opacity', remoteOpacity[r.id] ?? 0.75);
    }
  }
}

export async function reloadOps(map: maplibregl.Map) {
  try {
    const [a, e] = await Promise.all([api<FeatureCollection>('/ops/assets'), api<FeatureCollection>('/ops/events')]);
    (map.getSource('w-assets') as maplibregl.GeoJSONSource)?.setData(a);
    (map.getSource('w-events') as maplibregl.GeoJSONSource)?.setData(e);
  } catch {
    /* offline */
  }
}

/** Results computed in a panel (leak priorities, priority areas) drawn on the map. */
export function showResult(map: maplibregl.Map | null, source: 'w-leaks' | 'w-prio', data: FeatureCollection) {
  (map?.getSource(source) as maplibregl.GeoJSONSource | undefined)?.setData(data);
}

let lastBasinUrl = '';
let lastDroughtUrl = '';
function applySources(map: maplibregl.Map) {
  const w = useWater.getState();
  const basinUrl = `${API_URL}/water/basins/tiles/{z}/{x}/{y}.pbf?level=${w.level}`;
  if (basinUrl !== lastBasinUrl) ((map.getSource('w-basins') as maplibregl.VectorTileSource).setTiles([basinUrl]), (lastBasinUrl = basinUrl));
  if (w.drought) {
    const u = `${API_URL}/water/drought/tiles/{z}/{x}/{y}.pbf?year=${w.drought.year}&month=${w.drought.month}`;
    if (u !== lastDroughtUrl) ((map.getSource('w-drought') as maplibregl.VectorTileSource).setTiles([u]), (lastDroughtUrl = u));
  }
}

export async function reloadIntakes(map: maplibregl.Map) {
  try {
    const list = await api<{ id: string; name: string; lon: number | null; lat: number | null; synthetic: boolean }[]>('/water/intakes');
    (map.getSource('w-intakes') as maplibregl.GeoJSONSource)?.setData({
      type: 'FeatureCollection',
      features: list
        .filter((i) => i.lon != null && i.lat != null)
        .map((i) => ({ type: 'Feature', properties: { id: i.id, name: i.synthetic ? `${i.name} (demonstração)` : i.name }, geometry: { type: 'Point', coordinates: [i.lon!, i.lat!] } })),
    });
  } catch {
    /* server offline: the Águas panel says so */
  }
}

/** Highlight on the map: the selected basin outline, and an intake's upstream basins. */
export function showSelection(map: maplibregl.Map | null, parts: { geometry: Geometry; role: 'basin' | 'upstream' }[]) {
  (map?.getSource('w-selection') as maplibregl.GeoJSONSource | undefined)?.setData({
    type: 'FeatureCollection',
    features: parts.map((p) => ({ type: 'Feature', properties: { role: p.role }, geometry: p.geometry })),
  });
}

/**
 * Called by the map click handler; returns true when an Águas feature took the click. Points (intakes, stations)
 * are tried before zones and properties, basins only after them: a basin covers everything under it.
 */
function pick(map: maplibregl.Map, e: maplibregl.MapMouseEvent, phase: 'points' | 'areas'): boolean {
  const w = useWater.getState();
  if (w.placing && phase === 'points') {
    useWater.setState({ placing: false });
    window.dispatchEvent(new CustomEvent('ybygis:intake-place', { detail: [e.lngLat.lng, e.lngLat.lat] }));
    return true;
  }
  const visible = (ls: string[]) => ls.filter((l) => map.getLayer(l) && map.getLayoutProperty(l, 'visibility') !== 'none');
  const hydScenario = (map.getStyle().layers ?? []).map((l) => l.id).filter((l) => /^sc-.+-h-(node|pipe)$/.test(l));
  const hyd = visible([...(phase === 'points' ? ['w-hyd-node'] : ['w-hyd-pipe']), ...hydScenario.filter((l) => l.endsWith(phase === 'points' ? '-node' : '-pipe'))]);
  const [h] = hyd.length ? map.queryRenderedFeatures(e.point, { layers: hyd }) : [];
  if (h) {
    useWater.setState({ selection: { kind: 'hyd', id: String(h.properties.id), etype: String(h.properties.etype), model: hydModelOf(h.layer.id) } });
    useUI.setState({ selectedZoneIds: [], selectedProperty: null });
    return true;
  }
  const layers = visible(phase === 'points' ? ['w-study-point', 'w-intakes', 'w-stations', 'w-stations-plu', 'w-wells', 'w-assets-point', 'w-events'] : ['w-study-line-asset', 'w-study-fill', 'w-leaks', 'w-assets-line', 'w-prio-fill', 'w-assets-fill']);
  const [f] = map.queryRenderedFeatures(e.point, { layers });
  if (!f && phase === 'areas') {
    const r = remoteCatalog.find((x) => w.remote[x.id]);
    if (r) {
      useWater.setState({ selection: { kind: 'remote', layer: r.id, lon: e.lngLat.lng, lat: e.lngLat.lat } });
      return true;
    }
    const [g] = map.queryRenderedFeatures(e.point, { layers: visible(['w-units-fill', 'w-basins-fill']) });
    if (!g) return false;
    useWater.setState({ selection: g.layer.id === 'w-units-fill' ? { kind: 'unit', id: Number(g.properties.id) } : { kind: 'basin', code: String(g.properties.code) } });
    useUI.setState({ selectedZoneIds: [], selectedProperty: null });
    return true;
  }
  if (!f) return false;
  if (['w-study-point', 'w-study-fill', 'w-study-line-asset', 'w-assets-point', 'w-events', 'w-leaks', 'w-assets-line', 'w-prio-fill', 'w-assets-fill'].includes(f.layer.id)) {
    useWater.setState({ selection: { kind: 'asset', props: { ...f.properties, layer: f.layer.id } } });
    return true;
  }
  if (f.layer.id === 'w-wells') {
    useWater.setState({ selection: { kind: 'well', id: String(f.properties.id) } });
    return true;
  }
  const sel =
    f.layer.id === 'w-intakes' ? { kind: 'intake' as const, id: String(f.properties.id) }
    : f.layer.id === 'w-stations' || f.layer.id === 'w-stations-plu' ? { kind: 'station' as const, code: Number(f.properties.code) }
    : { kind: 'basin' as const, code: String(f.properties.code) };
  useWater.setState({ selection: sel });
  useUI.setState({ selectedZoneIds: [], selectedProperty: null });
  return true;
}

export function attachWater(map: maplibregl.Map) {
  addLayers(map);
  Object.assign(waterLayerIds, byLayer);
  api<FeatureCollection>('/water/states/geojson?uf=MA').then((d) => (map.getSource('w-ma') as maplibregl.GeoJSONSource).setData(d), () => {});
  reloadIntakes(map);
  reloadOps(map);
  api<RemoteLayer[]>('/remote/layers').then((c) => ((remoteCatalog = c), applyRemote(map)), () => {});
  applySources(map);
  applyStyle(map);
  let hovered: string | number | undefined;
  const onMove = (e: maplibregl.MapMouseEvent) => {
    if (useUI.getState().tool !== 'selecionar') return;
    const f = map.getLayer('w-basins-fill') && map.getLayoutProperty('w-basins-fill', 'visibility') !== 'none'
      ? map.queryRenderedFeatures(e.point, { layers: ['w-basins-fill'] })[0] : undefined;
    const id = f?.properties.code as string | undefined;
    if (id === hovered) return;
    if (hovered !== undefined) map.setFeatureState({ source: 'w-basins', sourceLayer: 'b', id: hovered }, { hover: false });
    hovered = id;
    if (id !== undefined) map.setFeatureState({ source: 'w-basins', sourceLayer: 'b', id }, { hover: true });
    if (useWater.getState().placing) map.getCanvas().style.cursor = 'crosshair';
    else if (map.queryRenderedFeatures(e.point, { layers: CLICKABLE.filter((l) => map.getLayer(l) && map.getLayoutProperty(l, 'visibility') !== 'none' && l !== 'w-basins-fill') }).length)
      map.getCanvas().style.cursor = 'pointer';
  };
  map.on('mousemove', onMove);
  const offW = useWater.subscribe((s, p) => {
    if (s.layers !== p.layers || s.drought !== p.drought) applyStyle(map);
    if (s.level !== p.level || s.drought !== p.drought) applySources(map);
    if (s.intakesRev !== p.intakesRev) reloadIntakes(map);
    if (s.opsRev !== p.opsRev) reloadOps(map);
    if (s.remote !== p.remote || s.remoteOpacity !== p.remoteOpacity) applyRemote(map);
    if (s.selection !== p.selection) highlightStudy(map, s.selection?.kind === 'asset' ? String(s.selection.props.id ?? '') : null);
  });
  const offU = useUI.subscribe((s, p) => s.page !== p.page && (applyStyle(map), applyRemote(map)));
  const offWs = useWorkspace.subscribe((s, p) => s.basemap !== p.basemap && applyStyle(map));
  return {
    pick: (e: maplibregl.MapMouseEvent, phase: 'points' | 'areas') => pick(map, e, phase),
    detach: () => {
      map.off('mousemove', onMove);
      offW();
      offU();
      offWs();
    },
  };
}

/** The supply-system study on the map: assets, sectors and links, with the simulation state when there is one. */
export function showStudy(map: maplibregl.Map | null, data: FeatureCollection) {
  (map?.getSource('w-study') as maplibregl.GeoJSONSource | undefined)?.setData(data);
}

/** Highlights the selected asset of the study (yellow ring). */
export function highlightStudy(map: maplibregl.Map | null, id: string | null) {
  if (map?.getLayer('w-study-selected')) map.setFilter('w-study-selected', ['==', ['get', 'id'], id ?? '']);
}
