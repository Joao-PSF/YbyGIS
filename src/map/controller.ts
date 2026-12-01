import * as maplibregl from 'maplibre-gl';
import { bbox } from '@turf/turf';
import {
  TerraDraw,
  TerraDrawCircleMode,
  TerraDrawFreehandMode,
  TerraDrawLineStringMode,
  TerraDrawPolygonMode,
  TerraDrawRectangleMode,
  TerraDrawSelectMode,
  type HexColor,
} from 'terra-draw';
import { TerraDrawMapLibreGLAdapter } from 'terra-draw-maplibre-gl-adapter';
import type { Geometry, LineString, Polygon } from 'geojson';
import { toast, useUI, useWorkspace } from '../store';
import { lineLength, polygonArea } from '../lib/geo';
import type { Tool } from '../types';

/** The single map + draw instance, shared by the panels that need to move or edit the map. */
/** hiddenDatasets: property bases a map overlay replaces for now (the study base while a scenario shows the same properties). */
export const mapRef: { map: maplibregl.Map | null; draw: TerraDraw | null; marker: maplibregl.Marker | null; hiddenDatasets: Set<string> } = {
  hiddenDatasets: new Set(),
  map: null,
  draw: null,
  marker: null,
};

const DRAW: HexColor = '#4a8ef8';
const shapeStyle = { fillColor: DRAW, fillOpacity: 0.18, outlineColor: DRAW, outlineWidth: 2 } as const;

const TOOL_MODE: Partial<Record<Tool, string>> = {
  selecionar: 'static',
  desenhar: 'freehand',
  poligono: 'polygon',
  retangulo: 'rectangle',
  circulo: 'circle',
  'medir-distancia': 'linestring',
  'medir-area': 'area',
};

export function createDraw(map: maplibregl.Map) {
  const draw = new TerraDraw({
    adapter: new TerraDrawMapLibreGLAdapter({ map }),
    modes: [
      new TerraDrawPolygonMode({ styles: { ...shapeStyle, closingPointColor: DRAW, closingPointOutlineColor: '#ffffff' } }),
      new TerraDrawPolygonMode({ modeName: 'area', styles: { ...shapeStyle, fillColor: '#f0b429', outlineColor: '#f0b429', closingPointColor: '#f0b429' } }),
      new TerraDrawRectangleMode({ styles: shapeStyle }),
      new TerraDrawCircleMode({ styles: shapeStyle }),
      new TerraDrawFreehandMode({ styles: shapeStyle }),
      new TerraDrawLineStringMode({ styles: { lineStringColor: '#f0b429', lineStringWidth: 3 } }),
      new TerraDrawSelectMode({
        flags: { polygon: { feature: { draggable: true, coordinates: { midpoints: true, draggable: true, deletable: true } } } },
        styles: {
          selectedPolygonColor: DRAW,
          selectedPolygonFillOpacity: 0.2,
          selectedPolygonOutlineColor: DRAW,
          selectedPolygonOutlineWidth: 3,
          selectionPointColor: '#ffffff',
          selectionPointOutlineColor: DRAW,
          selectionPointOutlineWidth: 2,
          selectionPointWidth: 6,
          midPointColor: DRAW,
          midPointOutlineColor: '#ffffff',
        },
      }),
    ],
  });
  draw.start();
  draw.setMode('static');

  draw.on('finish', (id, ctx) => {
    if (ctx.action !== 'draw') return;
    const { tool } = useUI.getState();
    const f = draw.getSnapshotFeature(id);
    if (!f || tool.startsWith('medir') || f.geometry.type !== 'Polygon') return;
    const geometry = f.geometry as Polygon;
    // Terra Draw is still inside its own event handler; change its store on the next tick.
    setTimeout(() => {
      if (polygonArea(geometry) < 10) {
        draw.removeFeatures([id]);
        return toast('Área pequena demais — desenhe a zona novamente.', 'erro');
      }
      const zid = useWorkspace.getState().addZone(geometry);
      useUI.setState({ tool: 'selecionar', selectedZoneIds: [zid], selectedProperty: null });
      toast('Zona criada. Renomeie e ajuste a cor no painel.');
    });
  });

  draw.on('change', (ids, type) => {
    const { tool } = useUI.getState();
    if (!tool.startsWith('medir')) return;
    // only the measured line/polygon itself; Terra Draw also stores guide points under the same mode
    const shapes = draw
      .getSnapshot()
      .filter((f) => (f.properties.mode === 'linestring' || f.properties.mode === 'area') && f.geometry.type !== 'Point');
    const current = shapes.find((s) => ids.includes(s.id!));
    if (type === 'create' && current) {
      const old = shapes.filter((f) => f !== current).map((f) => f.id!);
      if (old.length) setTimeout(() => draw.removeFeatures(old)); // keep only the measurement in progress
    }
    const f = current ?? shapes[shapes.length - 1];
    if (!f) return;
    useUI.setState({
      measure:
        f.geometry.type === 'LineString'
          ? { kind: 'distancia', value: lineLength(f.geometry as LineString) }
          : { kind: 'area', value: polygonArea(f.geometry as Polygon) },
    });
  });

  return draw;
}

/** Called whenever the tool changes. Editing is started by startEdit, which owns its own draw state. */
export function applyTool(tool: Tool) {
  const draw = mapRef.draw;
  if (!draw || tool === 'editar') return;
  draw.clear();
  draw.setMode(TOOL_MODE[tool] ?? 'static');
  useUI.setState({ measure: null, editingZoneId: null });
}

export function setTool(tool: Tool) {
  useUI.setState({ tool, selectedProperty: null });
}

const round = (g: Polygon): Polygon => ({
  type: 'Polygon',
  coordinates: g.coordinates.map((ring) => ring.map(([x, y]) => [+x.toFixed(8), +y.toFixed(8)])),
});

export function startEdit(zoneId: string) {
  const draw = mapRef.draw;
  const zone = useWorkspace.getState().zones.find((z) => z.id === zoneId);
  if (!draw || !zone) return;
  setTool('editar');
  draw.clear();
  const [res] = draw.addFeatures([{ id: zone.id, type: 'Feature', geometry: round(zone.geometry), properties: { mode: 'polygon' } }]);
  if (!res?.valid) {
    toast(`Não foi possível editar esta geometria (${res?.reason ?? 'inválida'}).`, 'erro');
    setTool('selecionar');
    return;
  }
  draw.setMode('select');
  draw.selectFeature(zone.id);
  useUI.setState({ editingZoneId: zone.id, selectedZoneIds: [zone.id] });
}

export function finishEdit(save: boolean) {
  const { editingZoneId } = useUI.getState();
  const f = editingZoneId ? mapRef.draw?.getSnapshotFeature(editingZoneId) : undefined;
  if (save && editingZoneId && f?.geometry.type === 'Polygon') {
    useWorkspace.getState().updateZone(editingZoneId, { geometry: f.geometry as Polygon });
    toast('Limites da zona atualizados.');
  }
  setTool('selecionar');
}

function padding() {
  const el = mapRef.map?.getContainer();
  const w = el?.clientWidth ?? 0;
  return w > 1000 ? { top: 90, bottom: 60, left: 60, right: 440 } : 40;
}

export function fitGeometry(g: Geometry, maxZoom = 17) {
  const b = bbox(g);
  mapRef.map?.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: padding(), maxZoom, duration: 700 });
}

export function flyTo(center: [number, number], zoom = 17, mark = false) {
  const map = mapRef.map;
  if (!map) return;
  map.flyTo({ center, zoom, duration: 900 });
  placeMarker(mark ? center : null);
}

export function placeMarker(at: [number, number] | null) {
  mapRef.marker?.remove();
  mapRef.marker = at && mapRef.map ? new maplibregl.Marker({ color: '#2f7cf6' }).setLngLat(at).addTo(mapRef.map) : null;
}

export function locateMe() {
  if (!navigator.geolocation) return toast('Geolocalização não disponível neste navegador.', 'erro');
  navigator.geolocation.getCurrentPosition(
    (p) => flyTo([p.coords.longitude, p.coords.latitude], 16, true),
    (e) => toast(e.code === e.PERMISSION_DENIED ? 'Permissão de localização negada.' : 'Não foi possível obter a localização.', 'erro'),
    { enableHighAccuracy: true, timeout: 10000 },
  );
}

export function resetView() {
  const { homeView } = useWorkspace.getState();
  mapRef.map?.flyTo({ center: homeView.center, zoom: homeView.zoom, bearing: 0, pitch: 0, duration: 800 });
}
