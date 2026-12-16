/** The simulated network on the map: geometry set once per run, values of the instant as feature state. */
import type * as maplibregl from 'maplibre-gl';
import type { ExpressionSpecification, MapMouseEvent } from 'maplibre-gl';
import type { Feature } from 'geojson';
import { mapRef } from '../map/controller';
import { useUI } from '../store';
import { useSim, VARIABLES, type Elements, type MapVariable } from './store';

/** Fixed classes by variable: [lower limit, color, label]. The first has no lower limit. */
export const CLASSES: Record<MapVariable, [number, string, string][]> = {
  pressure: [[-Infinity, '#b91c1c', '< 0'], [0, '#f97316', '0 a 10'], [10, '#16a34a', '10 a 50'], [50, '#7c3aed', '≥ 50']],
  demand_deficit: [[-Infinity, '#16a34a', '0'], [0.005, '#eab308', '0 a 1'], [1, '#f97316', '1 a 5'], [5, '#b91c1c', '≥ 5']],
  demand_served: [[-Infinity, '#94a3b8', '0'], [0.005, '#7dd3fc', '0 a 1'], [1, '#0ea5e9', '1 a 5'], [5, '#1d4ed8', '≥ 5']],
  flow: [[-Infinity, '#94a3b8', '< 1'], [1, '#7dd3fc', '1 a 10'], [10, '#0ea5e9', '10 a 50'], [50, '#1d4ed8', '≥ 50']],
  velocity: [[-Infinity, '#94a3b8', '< 0,1'], [0.1, '#0ea5e9', '0,1 a 1'], [1, '#f97316', '1 a 3'], [3, '#b91c1c', '≥ 3']],
  status: [[-Infinity, '#b91c1c', 'fechado'], [0.5, '#16a34a', 'aberto']],
};
const NO_DATA = '#6b7280';
const color = (v: MapVariable): ExpressionSpecification => {
  const x = VARIABLES[v].kind === 'link' ? ['abs', ['feature-state', 'v']] : ['feature-state', 'v'];
  return ['case', ['!=', ['typeof', ['feature-state', 'v']], 'number'], NO_DATA, ['step', x, CLASSES[v][0][1], ...CLASSES[v].slice(1).flatMap(([a, c]) => [a, c])]] as unknown as ExpressionSpecification;
};
const IDS = ['sim-links', 'sim-links-hit', 'sim-nodes', 'sim-selected-link', 'sim-selected-node'];
const point = (p?: [number, number] | null) => !!p && Number.isFinite(p[0]) && Number.isFinite(p[1]);

function features(e: Elements): { nodes: Feature[]; links: Feature[] } {
  const at = new Map(e.nodes.map((n) => [n.id, n.coordinates]));
  return {
    nodes: e.nodes.filter((n) => point(n.coordinates)).map((n) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: n.coordinates! }, properties: { id: n.id, type: n.type } })),
    links: e.links.flatMap((k) => {
      const [a, b] = [at.get(k.from_node!), at.get(k.to_node!)];
      return point(a) && point(b) ? [{ type: 'Feature' as const, geometry: { type: 'LineString' as const, coordinates: [a!, ...(k.vertices ?? []), b!] }, properties: { id: k.id, type: k.type } }] : [];
    }),
  };
}

function ensure(map: maplibregl.Map) {
  if (map.getSource('sim-nodes')) return;
  const empty = { type: 'FeatureCollection' as const, features: [] };
  for (const s of ['sim-links', 'sim-nodes']) map.addSource(s, { type: 'geojson', data: empty, promoteId: 'id' });
  const round = { 'line-cap': 'round', 'line-join': 'round' } as const;
  map.addLayer({ id: 'sim-selected-link', type: 'line', source: 'sim-links', layout: round, filter: ['==', ['get', 'id'], ''], paint: { 'line-color': '#facc15', 'line-width': 10, 'line-opacity': 0.8 } });
  map.addLayer({ id: 'sim-links', type: 'line', source: 'sim-links', layout: round, paint: { 'line-width': ['interpolate', ['linear'], ['zoom'], 9, 1.5, 14, 4, 18, 7] } });
  map.addLayer({ id: 'sim-links-hit', type: 'line', source: 'sim-links', paint: { 'line-width': 14, 'line-opacity': 0 } }); // a thin pipe is hard to hit
  const size = (k: number): ExpressionSpecification => ['interpolate', ['linear'], ['zoom'], 9, ['match', ['get', 'type'], 'junction', 1.8 * k, 5 * k], 14, ['match', ['get', 'type'], 'junction', 5 * k, 9 * k], 18, ['match', ['get', 'type'], 'junction', 8 * k, 12 * k]];
  map.addLayer({ id: 'sim-selected-node', type: 'circle', source: 'sim-nodes', filter: ['==', ['get', 'id'], ''], paint: { 'circle-color': '#facc15', 'circle-radius': size(1.8) } });
  map.addLayer({ id: 'sim-nodes', type: 'circle', source: 'sim-nodes', paint: { 'circle-radius': size(1), 'circle-stroke-color': ['match', ['get', 'type'], 'junction', '#ffffff', '#0f172a'], 'circle-stroke-width': ['match', ['get', 'type'], 'junction', 1, 2.5] } });
}

/** Over the other layers; called after any reordering. */
export function raise(map: maplibregl.Map) {
  for (const id of ['sim-selected-link', 'sim-links', 'sim-links-hit', 'sim-selected-node', 'sim-nodes']) if (map.getLayer(id)) map.moveLayer(id);
}

let drawn: Elements | null = null;
let variables = '';
export function render(fit = false) {
  const map = mapRef.map;
  if (!map || !useUI.getState().mapReady) return;
  const { elements, values, nodeVar, linkVar, selected, ...st } = useSim.getState();
  const onMap = st.onMap && !st.covered;
  if (!elements && !map.getSource('sim-nodes')) return;
  ensure(map);
  if (elements !== drawn) {
    drawn = elements;
    const f = elements ? features(elements) : { nodes: [], links: [] };
    for (const k of ['nodes', 'links'] as const) (map.getSource(`sim-${k}`) as maplibregl.GeoJSONSource).setData({ type: 'FeatureCollection', features: f[k] });
    raise(map);
    if (fit) fitNetwork();
  }
  if (variables !== nodeVar + linkVar) {
    variables = nodeVar + linkVar;
    map.setPaintProperty('sim-nodes', 'circle-color', ['match', ['get', 'type'], 'reservoir', '#0284c7', 'tank', '#0891b2', color(nodeVar)]);
    map.setPaintProperty('sim-links', 'line-color', color(linkVar));
  }
  for (const s of ['sim-nodes', 'sim-links']) map.removeFeatureState({ source: s });
  for (const v of values) if (v.value != null) map.setFeatureState({ source: v.element_kind === 'node' ? 'sim-nodes' : 'sim-links', id: v.element_id }, { v: v.value });
  for (const id of IDS) map.setLayoutProperty(id, 'visibility', onMap ? 'visible' : 'none');
  map.setFilter('sim-selected-node', ['==', ['get', 'id'], selected?.kind === 'node' ? selected.id : '']);
  map.setFilter('sim-selected-link', ['==', ['get', 'id'], selected?.kind === 'link' ? selected.id : '']);
}

export function fitNetwork() {
  const map = mapRef.map;
  const pts = useSim.getState().elements?.nodes.filter((n) => point(n.coordinates)).map((n) => n.coordinates!) ?? [];
  if (!map || !pts.length) return;
  const [xs, ys] = [pts.map((p) => p[0]), pts.map((p) => p[1])];
  const box = map.getContainer();
  const menu = document.querySelector('nav[aria-label="Navegação principal"]')?.getBoundingClientRect().right ?? 0;
  const left = Math.min(menu + 400, box.clientWidth * 0.5);
  map.fitBounds([[Math.min(...xs), Math.min(...ys)], [Math.max(...xs), Math.max(...ys)]], { padding: { top: 140, bottom: Math.min(340, box.clientHeight * 0.45), left, right: 60 }, maxZoom: 16, duration: 700 });
}

/** A click on the simulated network. Returns whether something was hit. */
export function pick(e: MapMouseEvent, only = false): boolean {
  const map = mapRef.map;
  if (!map?.getLayer('sim-nodes') || !useSim.getState().onMap || useSim.getState().covered) return false;
  const [f] = [...map.queryRenderedFeatures(e.point, { layers: ['sim-nodes'] }), ...map.queryRenderedFeatures(e.point, { layers: ['sim-links-hit'] })];
  if (!f) return false;
  if (!only) useSim.setState({ selected: { kind: f.source === 'sim-nodes' ? 'node' : 'link', id: String(f.properties.id) } });
  return true;
}

let started = false;
/** Keeps the map in step with the state, from the first opening on. */
export function attach() {
  if (started) return;
  started = true;
  useSim.subscribe((s, p) => {
    if (s.elements !== p.elements || s.values !== p.values || s.nodeVar !== p.nodeVar || s.linkVar !== p.linkVar || s.onMap !== p.onMap || s.covered !== p.covered || s.selected !== p.selected)
      render(s.elements !== p.elements && !!s.elements && s.elements.nodes.length !== p.elements?.nodes.length);
  });
  useUI.subscribe((u, p) => u.mapReady && !p.mapReady && render(true));
  render(true);
}
