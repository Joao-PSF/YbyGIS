import { useEffect, useMemo, useRef, useState } from 'react';
import * as maplibregl from 'maplibre-gl';
import { type ExpressionSpecification, type GeoJSONSource, type LayerSpecification, type StyleSpecification, type VectorTileSource } from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import type { Feature, FeatureCollection, Point, Polygon } from 'geojson';
import { useShallow } from 'zustand/react/shallow';
import { DEFAULT_VIEW, selectZone, useUI, useWorkspace } from '../store';
import { CATEGORIES } from '../lib/categories';
import { fmtInt, inZone, labelPoint } from '../lib/geo';
import { API_URL } from '../lib/api';
import { statsFor } from '../lib/sync';
import type { Dataset, MapViewState, Zone } from '../types';
import { applyTool, createDraw, mapRef } from './controller';
import { attachCbers } from './cbers';
import { FEATURES } from '../lib/features';
import { attachWater } from '../water/layers';
import { attach as attachSim, pick as pickSim } from '../sim/mapLayer';
import { useSim } from '../sim/store';
import { applyOrder, useLayerTree, workspaceLayerIds } from './layerTree';

// maplibre v6 derives its worker path at runtime, which bundlers cannot see; point it at the emitted asset
maplibregl.setWorkerUrl(workerUrl);

const FONT = ['Noto Sans Bold'];
const VIEW_KEY = 'ybygis:view';

const BASE_STYLE: StyleSpecification = {
  version: 8,
  glyphs: 'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf',
  sources: {
    // shortcut: public OSM tiles are for light/demo use only (tile usage policy); use OpenFreeMap or own tiles when deployed.
    osm: {
      type: 'raster',
      tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'],
      tileSize: 256,
      maxzoom: 19,
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    },
    // satellite imagery is CBERS-4A only, added by ./cbers.ts per scene
  },
  layers: [
    // seen where no CBERS-4A scene covers the map: no other imagery is put there
    { id: 'bg', type: 'background', paint: { 'background-color': '#15181d' } },
    // dark streets = OSM inverted (brightness-min > max) and hue-rotated back, desaturated
    {
      id: 'base-dark',
      type: 'raster',
      source: 'osm',
      paint: { 'raster-brightness-min': 0.92, 'raster-brightness-max': 0.08, 'raster-hue-rotate': 180, 'raster-saturation': -0.55, 'raster-contrast': 0.1 },
    },
    { id: 'base-light', type: 'raster', source: 'osm', layout: { visibility: 'none' }, paint: { 'raster-saturation': -0.25 } },
  ],
};

function initialView(): MapViewState {
  try {
    const v = JSON.parse(localStorage.getItem(VIEW_KEY) ?? '');
    if (Array.isArray(v.center) && typeof v.zoom === 'number') return v;
  } catch {
    /* first run */
  }
  return useWorkspace.getState().homeView ?? DEFAULT_VIEW;
}

const fc = <T extends Feature>(features: T[]): FeatureCollection => ({ type: 'FeatureCollection', features });

const pointsCache = new WeakMap<Dataset['records'], FeatureCollection>();
function datasetFC(ds: Dataset, scopeZones: Parameters<typeof inZone>[0][]): FeatureCollection {
  const build = (keep: (r: Dataset['records'][number]) => boolean) =>
    fc(
      ds.records.flatMap((r) =>
        r.lat != null && r.lon != null && keep(r)
          ? [{ type: 'Feature' as const, geometry: { type: 'Point' as const, coordinates: [r.lon, r.lat] }, properties: { m: r.matricula, c: r.cat } }]
          : [],
      ),
    );
  if (ds.scope === 'zonas') return build((r) => scopeZones.some((z) => inZone(z, r)));
  let hit = pointsCache.get(ds.records);
  if (!hit) pointsCache.set(ds.records, (hit = build(() => true)));
  return hit;
}

/** Points of a base stored in PostGIS: vector tiles with only what each tile shows (clustered below z15). */
function tileUrl(ds: Dataset, scopeZones: Zone[]) {
  const zones = ds.scope === 'zonas' ? `&zones=${scopeZones.map((z) => `${z.id}:${z.version}`).join(',')}` : '';
  return `${API_URL}/datasets/${ds.id}/tiles/{z}/{x}/{y}.pbf?rev=${ds.remote!.rev}&display=${ds.display ?? 'agrupar'}${zones}`;
}

const lastData = new Map<string, unknown>();
function upsertVector(map: maplibregl.Map, id: string, url: string) {
  const src = map.getSource(id) as VectorTileSource | undefined;
  if (!src) map.addSource(id, { type: 'vector', tiles: [url], minzoom: 0, maxzoom: 16 });
  else if (lastData.get(id) !== url) src.setTiles([url]);
  lastData.set(id, url);
}
/**
 * A base that moved from the browser to the server, or switched between grouped and individual points, needs a
 * different source (a GeoJSON source cannot turn clustering on or off): drop its old layers and source.
 */
const sourceKind = new Map<string, string>();
function resetIfKindChanged(map: maplibregl.Map, id: string, kind: string) {
  if (!map.getSource(id) || sourceKind.get(id) === kind) return void sourceKind.set(id, kind);
  for (const l of map.getStyle().layers) if ('source' in l && l.source === id) map.removeLayer(l.id);
  map.removeSource(id);
  lastData.delete(id);
  sourceKind.set(id, kind);
}

function upsertSource(map: maplibregl.Map, id: string, data: FeatureCollection, cluster = false) {
  const src = map.getSource(id) as GeoJSONSource | undefined;
  if (!src) {
    // radius 40 px matches the server grid (64 px cells); generateId lets hover use feature-state
    map.addSource(id, { type: 'geojson', data, generateId: true, ...(cluster && { cluster: true, clusterRadius: 40, clusterMaxZoom: 14 }) });
  } else if (lastData.get(id) !== data) src.setData(data);
  lastData.set(id, data);
}

/** Hover ring on the cluster or point under the mouse. */
let hovered: maplibregl.MapGeoJSONFeature | null = null;
function setHover(map: maplibregl.Map, f: maplibregl.MapGeoJSONFeature | null) {
  if (hovered?.id === f?.id && hovered?.source === f?.source) return;
  const target = (x: maplibregl.MapGeoJSONFeature) => ({ source: x.source, sourceLayer: x.sourceLayer, id: x.id });
  if (hovered && map.getSource(hovered.source)) map.setFeatureState(target(hovered), { hover: false });
  hovered = f && f.id !== undefined && /^ds-/.test(f.source) ? f : null;
  if (hovered) map.setFeatureState(target(hovered), { hover: true });
}
const HOVER: ExpressionSpecification = ['boolean', ['feature-state', 'hover'], false];
const ensureLayer = (map: maplibregl.Map, spec: LayerSpecification) => map.getLayer(spec.id) || map.addLayer(spec);
const vis = (on: boolean) => (on ? 'visible' : 'none');

const CAT_COLOR = ['match', ['get', 'c'], ...CATEGORIES.flatMap((c) => [c.key, c.color]), '#8b929c'] as unknown as string;

export function MapView() {
  const el = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(false);
  const ws = useWorkspace(
    useShallow((s) => ({
      zones: s.zones,
      datasets: s.datasets,
      geoLayers: s.geoLayers,
      layerOrder: s.layerOrder,
      zonesLayer: s.zonesLayer,
      basemap: s.basemap,
      theme: s.theme,
    })),
  );
  const { selectedZoneIds, editingZoneId, tool, serverStats } = useUI(
    useShallow((s) => ({ selectedZoneIds: s.selectedZoneIds, editingZoneId: s.editingZoneId, tool: s.tool, serverStats: s.zoneStats })),
  );

  useEffect(() => {
    const v = initialView();
    const map = new maplibregl.Map({
      container: el.current!,
      style: BASE_STYLE,
      center: v.center,
      zoom: v.zoom,
      attributionControl: { compact: true },
      maxPitch: 0,
    });
    mapRef.map = map;
    let detachCbers: (() => void) | undefined;
    let water: ReturnType<typeof attachWater> | undefined;
    let offTree: (() => void) | undefined;
    // init as soon as the style is ready: 'load' waits for every first tile, and one slow remote tile server
    // (OSM, SNIRH) would otherwise hold the whole map back
    let inited = false;
    const init = () => {
      if (inited || !map.isStyleLoaded()) return;
      inited = true;
      mapRef.draw = createDraw(map);
      // CBERS-4A off: no catalogue or tile requests, and a saved satellite basemap falls back to streets
      if (FEATURES.cbers) detachCbers = attachCbers(map);
      else if (useWorkspace.getState().basemap === 'satelite') useWorkspace.getState().set({ basemap: 'ruas' });
      water = attachWater(map);
      offTree = useLayerTree.subscribe(() => applyOrder(map));
      setReady(true);
      useUI.setState({ mapReady: true });
      attachSim();
    };
    // hide the boot screen (index.html) once the first tiles are drawn; a slow tile server must not hold it forever
    const boot = () => {
      const b = document.getElementById('boot');
      if (!b) return;
      b.classList.add('out');
      setTimeout(() => b.remove(), 450);
    };
    map.once('load', boot);
    const bootTimer = setTimeout(boot, 8000);
    map.on('style.load', init);
    map.on('load', init);
    map.on('styledata', init);
    map.on('moveend', () => {
      const c = map.getCenter();
      localStorage.setItem(VIEW_KEY, JSON.stringify({ center: [c.lng, c.lat], zoom: map.getZoom() }));
    });
    map.on('mousemove', (e) => {
      useUI.setState({ cursor: [e.lngLat.lng, e.lngLat.lat] });
      if (useUI.getState().tool !== 'selecionar') return;
      const hit = map.queryRenderedFeatures(e.point, { layers: interactiveLayers(map) });
      map.getCanvas().style.cursor = hit.length || pickSim(e, true) ? 'pointer' : '';
      setHover(map, hit[0] ?? null);
    });
    map.on('click', async (e) => {
      if (useUI.getState().tool !== 'selecionar') return;
      if (pickSim(e)) return;
      useSim.setState({ selected: null });
      // Águas points (intakes, stations) first, then zones and properties, then basins (they cover everything)
      if (water?.pick(e, 'points')) return;
      const [f] = map.queryRenderedFeatures(e.point, { layers: interactiveLayers(map) });
      if (!f) {
        if (water?.pick(e, 'areas')) return;
        return useUI.setState({ selectedProperty: null });
      }
      const layer = f.layer.id;
      if (layer.endsWith('-clusters')) {
        const src = map.getSource(layer.replace(/-clusters$/, ''));
        const center = (f.geometry as Point).coordinates as [number, number];
        if (src?.type === 'geojson') map.easeTo({ center, zoom: await (src as GeoJSONSource).getClusterExpansionZoom(f.properties.cluster_id) });
        // server clusters are 64 px grid cells, not a tree: two levels in splits a cell into ~16, z15 shows every point
        else map.easeTo({ center, zoom: Math.min(Math.floor(map.getZoom()) + 2, 15) });
      } else if (layer.endsWith('-points')) {
        useUI.setState({ selectedProperty: { datasetId: layer.slice(3, -7), matricula: String(f.properties.m) } });
      } else if (layer === 'zones-fill') {
        useUI.setState({ selectedProperty: null });
        selectZone(f.properties.id, e.originalEvent.shiftKey);
      }
    });
    const ro = new ResizeObserver(() => map.resize());
    ro.observe(el.current!);
    return () => {
      clearTimeout(bootTimer);
      ro.disconnect();
      detachCbers?.();
      water?.detach();
      offTree?.();
      mapRef.draw?.stop();
      map.remove();
      mapRef.map = mapRef.draw = null;
    };
  }, []);

  useEffect(() => {
    if (ready) applyTool(tool);
  }, [ready, tool]);

  const selected = useMemo(() => new Set(selectedZoneIds), [selectedZoneIds]);
  const visibleZones = useMemo(() => ws.zones.filter((z) => z.visible && z.id !== editingZoneId), [ws.zones, editingZoneId]);

  const zonesFC = useMemo(
    () => fc(visibleZones.map((z) => ({ type: 'Feature', geometry: z.geometry, properties: { id: z.id, color: z.color, sel: selected.has(z.id) } }))),
    [visibleZones, selected],
  );
  const labelsFC = useMemo(
    () =>
      fc(
        visibleZones.map((z) => {
          const n = statsFor(z, ws.datasets, serverStats)?.total;
          return { ...labelPoint(z.geometry as Polygon), properties: { label: ws.datasets.length && n != null ? `${z.name}\n${fmtInt(n)} imóveis` : z.name } };
        }),
      ),
    [visibleZones, ws.datasets, serverStats],
  );
  const scopeZones = useMemo(
    () => (selectedZoneIds.length ? ws.zones.filter((z) => selected.has(z.id)) : ws.zones.filter((z) => z.visible)),
    [ws.zones, selected, selectedZoneIds.length],
  );
  const pointsFC = useMemo(
    () => new Map(ws.datasets.filter((d) => !d.remote).map((d) => [d.id, datasetFC(d, scopeZones)])),
    [ws.datasets, scopeZones],
  );

  useEffect(() => {
    const map = mapRef.map;
    if (!ready || !map) return;
    const dark = ws.theme === 'escuro';
    map.setLayoutProperty('base-dark', 'visibility', vis(ws.basemap === 'ruas' && dark));
    map.setLayoutProperty('base-light', 'visibility', vis(ws.basemap === 'ruas' && !dark));

    const groups: Record<string, string[]> = { zones: ['zones-fill', 'zones-line', 'zones-label'] };
    const live = new Set(['zones', 'zones-labels']);

    // zones
    upsertSource(map, 'zones', zonesFC);
    upsertSource(map, 'zones-labels', labelsFC);
    ensureLayer(map, { id: 'zones-fill', type: 'fill', source: 'zones', paint: { 'fill-color': ['get', 'color'] } });
    ensureLayer(map, { id: 'zones-line', type: 'line', source: 'zones', paint: { 'line-color': ['get', 'color'] }, layout: { 'line-join': 'round' } });
    ensureLayer(map, {
      id: 'zones-label',
      type: 'symbol',
      source: 'zones-labels',
      layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 14, 'text-line-height': 1.25, 'text-allow-overlap': true },
    });
    const zo = ws.zonesLayer.opacity;
    map.setPaintProperty('zones-fill', 'fill-opacity', ['case', ['get', 'sel'], 0.42 * zo, 0.24 * zo]);
    map.setPaintProperty('zones-line', 'line-opacity', zo);
    map.setPaintProperty('zones-line', 'line-width', ['case', ['get', 'sel'], 3.5, 2]);
    map.setPaintProperty('zones-label', 'text-opacity', zo);
    map.setPaintProperty('zones-label', 'text-color', ws.basemap === 'ruas' && !dark ? '#1a1e24' : '#ffffff');
    map.setPaintProperty('zones-label', 'text-halo-color', ws.basemap === 'ruas' && !dark ? '#ffffff' : 'rgba(10,12,16,0.85)');
    map.setPaintProperty('zones-label', 'text-halo-width', 1.6);
    for (const l of groups.zones) map.setLayoutProperty(l, 'visibility', vis(ws.zonesLayer.visible));

    // property datasets
    for (const ds of ws.datasets) {
      const sid = `ds-${ds.id}`;
      live.add(sid);
      const grouped = (ds.display ?? 'agrupar') === 'agrupar';
      resetIfKindChanged(map, sid, ds.remote ? 'vector' : grouped ? 'geojson-cluster' : 'geojson');
      if (ds.remote) upsertVector(map, sid, tileUrl(ds, scopeZones));
      else upsertSource(map, sid, pointsFC.get(ds.id)!, grouped);
      const src = ds.remote ? { source: sid, 'source-layer': 'p' } : { source: sid };
      const ids = [`${sid}-clusters`, `${sid}-count`, `${sid}-points`];
      groups[ds.id] = ids;
      ensureLayer(map, { id: ids[0], type: 'circle', ...src, filter: ['has', 'point_count'] });
      ensureLayer(map, {
        id: ids[1],
        type: 'symbol',
        ...src,
        filter: ['has', 'point_count'],
        // overlapping counts are dropped instead of piled up; the circles stay
        layout: { 'text-field': ['get', 'point_count_abbreviated'], 'text-font': FONT, 'text-size': 10.5, 'text-padding': 1 },
        paint: { 'text-color': '#ffffff', 'text-halo-color': 'rgba(10,12,16,0.35)', 'text-halo-width': 0.6 },
      });
      ensureLayer(map, { id: ids[2], type: 'circle', ...src, filter: ['!', ['has', 'point_count']] });
      const color = ds.colorMode === 'categoria' ? CAT_COLOR : ds.color;
      map.setPaintProperty(ids[0], 'circle-color', ds.colorMode === 'categoria' ? '#3d6fd6' : ds.color);
      // area grows with the count (radius ~ sqrt): 2 → 7 px, 100 → 11 px, 1 000 → 15 px, 10 000+ → 19 px
      map.setPaintProperty(ids[0], 'circle-radius', ['interpolate', ['linear'], ['sqrt', ['get', 'point_count']], 1.4, 7, 10, 11, 31.6, 15, 100, 19]);
      map.setPaintProperty(ids[0], 'circle-opacity', ['case', HOVER, 0.95 * ds.opacity, 0.78 * ds.opacity]);
      map.setPaintProperty(ids[0], 'circle-stroke-width', ['case', HOVER, 2.5, 1]);
      map.setPaintProperty(ids[0], 'circle-stroke-color', ['case', HOVER, '#ffffff', 'rgba(255,255,255,0.6)']);
      map.setPaintProperty(ids[0], 'circle-stroke-opacity', ds.opacity);
      map.setPaintProperty(ids[1], 'text-opacity', ds.opacity);
      map.setPaintProperty(ids[2], 'circle-color', color);
      map.setPaintProperty(ids[2], 'circle-radius', ['interpolate', ['linear'], ['zoom'], 10, ['case', HOVER, 4, 1.6], 13, ['case', HOVER, 5, 2.6], 17, ['case', HOVER, 8, 6]]);
      map.setPaintProperty(ids[2], 'circle-opacity', ds.opacity);
      // no outline while zoomed out, where dense dots would turn white
      map.setPaintProperty(ids[2], 'circle-stroke-width', ['interpolate', ['linear'], ['zoom'], 11, 0, 14, 1, 16, 1.2]);
      map.setPaintProperty(ids[2], 'circle-stroke-color', '#ffffff');
      map.setPaintProperty(ids[2], 'circle-stroke-opacity', 0.9 * ds.opacity);
      for (const l of ids) map.setLayoutProperty(l, 'visibility', vis(ds.visible && !mapRef.hiddenDatasets.has(ds.id)));
    }

    // imported geographic layers (limits, etc.)
    for (const gl of ws.geoLayers) {
      const sid = `gl-${gl.id}`;
      live.add(sid);
      upsertSource(map, sid, gl.data);
      const ids = [`${sid}-fill`, `${sid}-line`, `${sid}-circle`];
      groups[gl.id] = ids;
      const isPoly = ['match', ['geometry-type'], ['Polygon', 'MultiPolygon'], true, false] as const;
      ensureLayer(map, { id: ids[0], type: 'fill', source: sid, filter: isPoly as never });
      ensureLayer(map, { id: ids[1], type: 'line', source: sid, filter: ['!=', ['geometry-type'], 'Point'] as never });
      ensureLayer(map, { id: ids[2], type: 'circle', source: sid, filter: ['match', ['geometry-type'], ['Point', 'MultiPoint'], true, false] as never });
      map.setPaintProperty(ids[0], 'fill-color', gl.color);
      map.setPaintProperty(ids[0], 'fill-opacity', 0.12 * gl.opacity);
      map.setPaintProperty(ids[1], 'line-color', gl.color);
      map.setPaintProperty(ids[1], 'line-opacity', gl.opacity);
      map.setPaintProperty(ids[1], 'line-width', 1.8);
      map.setPaintProperty(ids[2], 'circle-color', gl.color);
      map.setPaintProperty(ids[2], 'circle-opacity', gl.opacity);
      map.setPaintProperty(ids[2], 'circle-radius', 4);
      for (const l of ids) map.setLayoutProperty(l, 'visibility', vis(gl.visible));
    }

    // drop layers/sources of removed datasets and geo layers
    for (const l of map.getStyle().layers) {
      const m = /^((?:ds|gl)-[^]+?)-(clusters|count|points|fill|line|circle)$/.exec(l.id);
      if (m && !live.has(m[1])) map.removeLayer(l.id);
    }
    for (const s of Object.keys(map.getStyle().sources)) {
      if (/^(ds|gl)-/.test(s) && !live.has(s)) {
        map.removeSource(s);
        lastData.delete(s);
      }
    }

    // stacking follows the layer manager tree (Camadas), which also holds the water and operations layers
    for (const k of Object.keys(workspaceLayerIds)) delete workspaceLayerIds[k];
    Object.assign(workspaceLayerIds, groups);
    applyOrder(map);
  }, [ready, ws, zonesFC, labelsFC, pointsFC, scopeZones]);

  return <div ref={el} style={{ position: 'absolute', inset: 0 }} />;
}

function interactiveLayers(map: maplibregl.Map) {
  return map
    .getStyle()
    .layers.filter((l) => /^ds-.+-(clusters|points)$/.test(l.id) || l.id === 'zones-fill')
    .filter((l) => map.getLayoutProperty(l.id, 'visibility') !== 'none')
    .map((l) => l.id);
}
