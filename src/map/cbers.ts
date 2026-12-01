/**
 * CBERS-4A/WPM imagery (INPE) as the satellite basemap. The INPE file server sends no CORS headers, so the
 * browser never reads the COGs: the YbyGIS API renders 256 px WEBP tiles from byte ranges of the remote files.
 *
 * Which scenes are drawn is decided in cbersSelect.ts (most recent by default, or the date the user chose);
 * this module queries the catalogue, keeps the map layers in step and reports loading progress.
 */
import type * as maplibregl from 'maplibre-gl';
import type { FeatureCollection } from 'geojson';
import { toast, useUI, useWorkspace, type CbersState } from '../store';
import { api, ApiError, API_URL } from '../lib/api';
import type { CbersScene } from '../types';
import { dayOf, fmtDay, pick, timeline, type Box, type CbersSelection, type Pick } from './cbersSelect';

export const CBERS_MIN_ZOOM = 9; // overviews of the 2 m scenes go down to ~256 m/px
const NATIVE_ZOOM = 16; // 2.4 m/px at the equator; MapLibre over-zooms beyond it
/** A blurry but cheap first view: one z11 tile (~1 MB) covers a whole screen at zoom 15. */
const PREVIEW_MAXZOOM = 11;
const MAX_SPAN = 4; // degrees, the API limit for one catalogue query
const FONT = ['Noto Sans Bold'];

/**
 * Several origins for the same tiles: browsers open at most 6 HTTP/1.1 connections per host, and INPE serves
 * each connection at ~0.5 MB/s, so a second host name for the API halves the time of a fresh screen.
 */
const TILE_HOSTS = String(import.meta.env.VITE_CBERS_TILE_HOSTS ?? '')
  .split(',')
  .map((s) => s.trim().replace(/\/$/, ''))
  .filter(Boolean);
const tileUrls = (id: string) => (TILE_HOSTS.length ? TILE_HOSTS : [API_URL]).map((b) => `${b}/cbers/tiles/${id}/{z}/{x}/{y}.webp`);

let queried: { box: Box; scenes: CbersScene[] } | null = null;
let inflight: AbortController | null = null;
let shownKey: string | null = null;
let mapInst: maplibregl.Map | null = null;

const set = (patch: Partial<CbersState>) => useUI.setState((u) => ({ cbers: { ...u.cbers, ...patch } }));
const contains = (a: Box, b: Box) => a[0] <= b[0] && a[1] <= b[1] && a[2] >= b[2] && a[3] >= b[3];

function viewBox(map: maplibregl.Map): Box {
  const b = map.getBounds();
  return [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()];
}

/** The view grown by half its size on each side, so small pans and zooms reuse the same catalogue answer. */
function padded([w, s, e, n]: Box): Box {
  const dx = Math.min((e - w) / 2, (MAX_SPAN - (e - w)) / 2);
  const dy = Math.min((n - s) / 2, (MAX_SPAN - (n - s)) / 2);
  const r = (v: number) => Math.round(v * 1000) / 1000;
  return [r(Math.max(-180, w - dx)), r(Math.max(-90, s - dy)), r(Math.min(180, e + dx)), r(Math.min(90, n + dy))];
}

export const sceneDate = (sc: CbersScene) => fmtDay(dayOf(sc));

export async function searchScenes(box: Box, signal?: AbortSignal) {
  const r = await api<{ scenes: CbersScene[] }>(`/cbers/scenes?bbox=${box.join(',')}`, { signal, timeout: 25000 });
  return r.scenes;
}

const message = (e: unknown) =>
  e instanceof ApiError ? e.message : 'Sem resposta do servidor YbyGIS. Verifique se a API está em execução.';

/** Called after each map move (debounced) and when the basemap switches to satellite. */
async function update(map: maplibregl.Map) {
  if (useWorkspace.getState().basemap !== 'satelite') return;
  if (map.getZoom() < CBERS_MIN_ZOOM) return set({ status: 'aproxime', timeline: [] });
  const view = viewBox(map);
  if (!queried || !contains(queried.box, view)) {
    inflight?.abort(); // the user moved on; the older answer is useless
    const ctrl = (inflight = new AbortController());
    const box = padded(view);
    set({ status: 'consultando', error: undefined });
    try {
      const scenes = await searchScenes(box, AbortSignal.any([ctrl.signal, AbortSignal.timeout(25000)]));
      if (ctrl.signal.aborted) return;
      queried = { box, scenes };
    } catch (e) {
      if (ctrl.signal.aborted) return;
      queried = null;
      return set({ status: 'erro', error: message(e), scenes: [], timeline: [] });
    } finally {
      if (inflight === ctrl) inflight = null;
    }
  }
  refresh(map);
}

/** Recompute what is drawn for the current view and selection. */
function refresh(map: maplibregl.Map, moved = true) {
  if (!queried) return;
  const view = viewBox(map);
  const { selection, dates: before } = useUI.getState().cbers;
  const p = pick(queried.scenes, view, selection);
  const status: CbersState['status'] = p.outside ? 'fora-da-data' : p.shown.length ? 'pronto' : 'sem-cobertura';
  set({ status, scenes: queried.scenes, timeline: timeline(queried.scenes, view), shown: p.shown, coverage: p.coverage, dates: p.dates });
  // "Mais recente" follows the view: say so when that moves the map to another date
  if (moved && selection.mode === 'recente' && before.length && p.dates.length && before[0] !== p.dates[0])
    toast(`Imagem CBERS-4A mais recente desta área: ${fmtDay(p.dates[0])}.`);
  render(map, p);
}

function select(selection: CbersSelection) {
  set({ selection, tileErrors: 0 });
  useWorkspace.getState().set({ basemap: 'satelite' });
  if (mapInst) refresh(mapInst, false);
}
/** Back to the default: the most recent imagery of the view. */
export const selectLatest = () => select({ mode: 'recente' });
/** Show one acquisition date (all its scenes in view), or one scene of it. */
export const selectDate = (date: string, sceneId?: string) => select({ mode: 'data', date, sceneId });
/** Older (+1) or newer (-1) date with imagery in the view. */
export function stepDate(dir: 1 | -1) {
  const { timeline: t, selection, dates } = useUI.getState().cbers;
  const current = selection.mode === 'data' ? selection.date : dates[0];
  const i = t.findIndex((d) => d.date === current);
  const next = t[i < 0 ? 0 : i + dir];
  if (next) selectDate(next.date);
}

function footprints(p: Pick): FeatureCollection {
  const mixed = p.dates.length > 1;
  return {
    type: 'FeatureCollection',
    features: [
      ...p.shown.map((sc) => ({ type: 'Feature' as const, properties: { id: sc.id }, geometry: sc.geometry })),
      // a view made of several dates says on the map which date each region is
      ...(mixed ? p.labels : []).map((l) => ({
        type: 'Feature' as const,
        properties: { label: `CBERS-4A · ${fmtDay(l.date)}` },
        geometry: { type: 'Point' as const, coordinates: l.point },
      })),
    ],
  };
}

const removeImagery = (map: maplibregl.Map) => {
  for (const l of map.getStyle().layers) if (/^cbers-(img|pre):/.test(l.id)) map.removeLayer(l.id);
  for (const id of Object.keys(map.getStyle().sources)) if (/^cbers(-pre)?:/.test(id)) map.removeSource(id);
};

function render(map: maplibregl.Map, p: Pick | null) {
  const on = useWorkspace.getState().basemap === 'satelite' && p;
  const key = on ? p.shown.map((s) => s.id).join('|') : '';
  const fp = map.getSource('cbers-footprint') as maplibregl.GeoJSONSource | undefined;
  if (key !== shownKey) {
    removeImagery(map);
    shownKey = key;
    // right above the base layers, under zones, points and drawings
    const before = map.getStyle().layers.find((l) => !['bg', 'base-dark', 'base-light'].includes(l.id))?.id;
    // bottom first: each added layer goes right under `before`, so the last one (most recent) ends on top
    for (const sc of on ? [...p.shown].reverse() : []) {
      const common = { type: 'raster' as const, tiles: tileUrls(sc.id), tileSize: 256, minzoom: CBERS_MIN_ZOOM, bounds: sc.bbox };
      map.addSource(`cbers-pre:${sc.id}`, { ...common, maxzoom: PREVIEW_MAXZOOM });
      map.addSource(`cbers:${sc.id}`, {
        ...common,
        maxzoom: NATIVE_ZOOM,
        attribution: 'CBERS-4A/WPM © <a href="https://data.inpe.br/" target="_blank">INPE</a> (CC BY 4.0)',
      });
      // the preview only matters where full tiles take seconds; it sits under them and is covered as they arrive
      map.addLayer({ id: `cbers-pre:${sc.id}`, type: 'raster', source: `cbers-pre:${sc.id}`, minzoom: 12, paint: { 'raster-fade-duration': 0 } }, before);
      map.addLayer({ id: `cbers-img:${sc.id}`, type: 'raster', source: `cbers:${sc.id}`, paint: { 'raster-fade-duration': 150 } }, before);
    }
    set({ progress: null, tileErrors: 0 });
  }
  const data = on ? footprints(p) : { type: 'FeatureCollection' as const, features: [] };
  if (fp) fp.setData(data);
  else {
    map.addSource('cbers-footprint', { type: 'geojson', data });
    const before = map.getStyle().layers.find((l) => !['bg', 'base-dark', 'base-light'].includes(l.id) && !/^cbers-(img|pre):/.test(l.id))?.id;
    map.addLayer(
      {
        id: 'cbers-outline',
        type: 'line',
        source: 'cbers-footprint',
        filter: ['==', ['geometry-type'], 'Polygon'],
        paint: { 'line-color': '#f0b429', 'line-width': 1.5, 'line-dasharray': [3, 2], 'line-opacity': 0.8 },
      },
      before,
    );
    map.addLayer(
      {
        id: 'cbers-label',
        type: 'symbol',
        source: 'cbers-footprint',
        filter: ['==', ['geometry-type'], 'Point'],
        layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 12, 'text-allow-overlap': true },
        paint: { 'text-color': '#ffffff', 'text-halo-color': 'rgba(10,12,16,0.9)', 'text-halo-width': 1.6 },
      },
      before,
    );
  }
}

const isImagery = (e: unknown) => /^cbers:/.test((e as { sourceId?: string }).sourceId ?? '') && !!(e as { tile?: unknown }).tile;
function bump(field: 'requested' | 'done', errors = 0) {
  const c = useUI.getState().cbers;
  const p = c.progress ?? { requested: 0, done: 0 };
  set({ progress: { ...p, [field]: p[field] + 1 }, tileErrors: c.tileErrors + errors });
}

export function attachCbers(map: maplibregl.Map) {
  mapInst = map;
  let t: number | undefined;
  const later = () => {
    clearTimeout(t);
    t = window.setTimeout(() => update(map), 350);
  };
  map.on('moveend', later);
  map.on('dataloading', (e) => isImagery(e) && bump('requested'));
  map.on('data', (e) => isImagery(e) && bump('done'));
  map.on('dataabort', (e) => isImagery(e) && bump('done'));
  map.on('error', (e) => isImagery(e) && bump('done', 1));
  map.on('idle', () => useUI.getState().cbers.progress && set({ progress: null }));
  const offWs = useWorkspace.subscribe((s, p) => {
    if (s.basemap === p.basemap) return;
    if (s.basemap === 'satelite') update(map);
    else {
      inflight?.abort();
      set({ status: 'inativo', progress: null });
      render(map, null);
    }
  });
  if (useWorkspace.getState().basemap === 'satelite') update(map);
  return () => {
    clearTimeout(t);
    inflight?.abort();
    offWs();
    shownKey = null;
    mapInst = null;
  };
}
