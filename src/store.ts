import { create } from 'zustand';
import { createJSONStorage, persist, type StateStorage } from 'zustand/middleware';
import { del, get, set } from 'idb-keyval';
import type { Polygon } from 'geojson';
import type { CbersScene, Dataset, GeoLayer, MapViewState, PendingDelete, ServerZoneStats, Tool, Zone } from './types';
import { ZONE_PALETTE } from './lib/categories';
import type { CbersSelection, DateEntry } from './map/cbersSelect';

// IndexedDB instead of localStorage: imported bases easily pass the 5 MB localStorage limit.
const idb: StateStorage = {
  getItem: async (k) => (await get<string>(k)) ?? null,
  setItem: (k, v) => set(k, v),
  removeItem: (k) => del(k),
};

export const DEFAULT_VIEW: MapViewState = { center: [-40, -8], zoom: 4.6 }; // no place is preselected
/** Earlier versions opened on a fixed place by default: those exact views give way to the neutral one; any other is the user's. */
const OLD_HOMES = ['-38.975,-5.03,11.2', '-44.252,-2.507,14.2'];
export const homeOf = (v?: MapViewState | null): MapViewState => (!v || OLD_HOMES.includes(`${v.center},${v.zoom}`) ? DEFAULT_VIEW : v);

interface WorkspaceData {
  zones: Zone[];
  datasets: Dataset[];
  geoLayers: GeoLayer[];
  /** top first; 'zones' is the zones layer, other ids are datasets or geo layers */
  layerOrder: string[];
  zonesLayer: { visible: boolean; opacity: number };
  basemap: 'ruas' | 'satelite';
  theme: 'escuro' | 'claro';
  homeView: MapViewState;
  seeded: boolean;
  /** deletions not yet confirmed by the server */
  pendingDeletes: PendingDelete[];
}

interface Workspace extends WorkspaceData {
  addZone: (geometry: Polygon) => string;
  updateZone: (id: string, patch: Partial<Zone>) => void;
  removeZone: (id: string) => void;
  duplicateZone: (id: string) => string | undefined;
  addDataset: (ds: Dataset) => void;
  updateDataset: (id: string, patch: Partial<Dataset>) => void;
  removeDataset: (id: string) => void;
  addGeoLayer: (gl: GeoLayer) => void;
  updateGeoLayer: (id: string, patch: Partial<GeoLayer>) => void;
  removeGeoLayer: (id: string) => void;
  moveLayer: (id: string, dir: -1 | 1) => void;
  set: (patch: Partial<WorkspaceData>) => void;
  loadProject: (data: unknown) => void;
  exportProject: () => Omit<WorkspaceData, 'pendingDeletes'> & { app: string; version: number };
}

const EMPTY: WorkspaceData = {
  zones: [],
  datasets: [],
  geoLayers: [],
  layerOrder: ['zones'],
  zonesLayer: { visible: true, opacity: 1 },
  basemap: 'ruas',
  theme: 'escuro',
  homeView: DEFAULT_VIEW,
  seeded: false,
  pendingDeletes: [],
};

/** Deleting something the server may know about leaves a pending deletion for the sync to send. */
function pendingFor(kind: PendingDelete['kind'], items: { id: string; name: string; rev?: number }[], known: (x: never) => boolean): PendingDelete[] {
  return items.filter((x) => known(x as never)).map((x) => ({ kind, id: x.id, name: x.name, rev: x.rev }));
}
const zoneKnown = (z: Zone) => z.rev !== undefined || !!z.dirty; // dirty: its create may already be in flight
const remoteKnown = (x: Dataset | GeoLayer) => !!x.remote;

const now = () => new Date().toISOString();

function nextZone(zones: Zone[]) {
  const n = Math.max(0, ...zones.map((z) => Number(/^Zona (\d+)/.exec(z.name)?.[1] ?? 0))) + 1;
  const used = new Set(zones.map((z) => z.color));
  return {
    name: `Zona ${String(n).padStart(2, '0')}`,
    color: ZONE_PALETTE.find((c) => !used.has(c)) ?? ZONE_PALETTE[zones.length % ZONE_PALETTE.length],
  };
}

export const useWorkspace = create<Workspace>()(
  persist(
    (setState, getState) => ({
      ...EMPTY,
      addZone: (geometry) => {
        const id = crypto.randomUUID();
        const t = now();
        setState((s) => ({ zones: [...s.zones, { id, ...nextZone(s.zones), geometry, visible: true, version: 1, createdAt: t, updatedAt: t, dirty: true }] }));
        return id;
      },
      updateZone: (id, patch) =>
        setState((s) => ({
          zones: s.zones.map((z) =>
            z.id === id ? { ...z, ...patch, version: patch.geometry ? z.version + 1 : z.version, updatedAt: now(), dirty: true } : z,
          ),
        })),
      removeZone: (id) =>
        setState((s) => ({
          zones: s.zones.filter((z) => z.id !== id),
          pendingDeletes: [...s.pendingDeletes, ...pendingFor('zone', s.zones.filter((z) => z.id === id), zoneKnown)],
        })),
      duplicateZone: (id) => {
        const src = getState().zones.find((z) => z.id === id);
        if (!src) return;
        const copy: Zone = {
          ...src,
          id: crypto.randomUUID(),
          name: `${src.name} (cópia)`,
          color: nextZone(getState().zones).color,
          geometry: structuredClone(src.geometry),
          visible: true,
          version: 1,
          createdAt: now(),
          updatedAt: now(),
          rev: undefined,
          dirty: true,
        };
        setState((s) => ({ zones: [...s.zones, copy] }));
        return copy.id;
      },
      addDataset: (ds) => setState((s) => ({ datasets: [...s.datasets, ds], layerOrder: [ds.id, ...s.layerOrder] })),
      updateDataset: (id, patch) =>
        setState((s) => ({ datasets: s.datasets.map((d) => (d.id === id ? { ...d, ...patch, updatedAt: now() } : d)) })),
      removeDataset: (id) =>
        setState((s) => ({
          datasets: s.datasets.filter((d) => d.id !== id),
          layerOrder: s.layerOrder.filter((l) => l !== id),
          pendingDeletes: [...s.pendingDeletes, ...pendingFor('dataset', s.datasets.filter((d) => d.id === id), remoteKnown)],
        })),
      addGeoLayer: (gl) => setState((s) => ({ geoLayers: [...s.geoLayers, gl], layerOrder: [gl.id, ...s.layerOrder] })),
      updateGeoLayer: (id, patch) => setState((s) => ({ geoLayers: s.geoLayers.map((g) => (g.id === id ? { ...g, ...patch } : g)) })),
      removeGeoLayer: (id) =>
        setState((s) => ({
          geoLayers: s.geoLayers.filter((g) => g.id !== id),
          layerOrder: s.layerOrder.filter((l) => l !== id),
          pendingDeletes: [...s.pendingDeletes, ...pendingFor('layer', s.geoLayers.filter((g) => g.id === id), remoteKnown)],
        })),
      moveLayer: (id, dir) =>
        setState((s) => {
          const order = [...s.layerOrder];
          const i = order.indexOf(id);
          const j = i + dir;
          if (i < 0 || j < 0 || j >= order.length) return {};
          [order[i], order[j]] = [order[j], order[i]];
          return { layerOrder: order };
        }),
      set: (patch) => setState(patch),
      loadProject: (data) => {
        const d = data as Partial<WorkspaceData> & { app?: string };
        if (!d || d.app !== 'ybygis' || !Array.isArray(d.zones) || !Array.isArray(d.datasets))
          throw new Error('Arquivo não é um projeto YbyGIS válido.');
        const geoLayers = Array.isArray(d.geoLayers) ? d.geoLayers : [];
        const ids = ['zones', ...d.datasets.map((x) => x.id), ...geoLayers.map((x) => x.id)];
        const order = (Array.isArray(d.layerOrder) ? d.layerOrder : []).filter((id) => ids.includes(id));
        // loading a project replaces this one: what it drops is deleted on the server, what it holds is written over
        const cur = getState();
        const revs = new Map(cur.zones.map((z) => [z.id, z.rev]));
        const keep = new Set(ids);
        const newZoneIds = new Set(d.zones.map((z) => z.id));
        setState({
          ...EMPTY,
          pendingDeletes: [
            ...cur.pendingDeletes,
            ...pendingFor('zone', cur.zones.filter((z) => !newZoneIds.has(z.id)), zoneKnown),
            ...pendingFor('dataset', cur.datasets.filter((x) => !keep.has(x.id)), remoteKnown),
            ...pendingFor('layer', cur.geoLayers.filter((x) => !keep.has(x.id)), remoteKnown),
          ],
          zones: d.zones.map((z) => ({ ...z, rev: revs.get(z.id), dirty: true })),
          // a project file is self-contained: whatever it holds is uploaded again when a server is online
          datasets: d.datasets.map(({ remote: _r, ...x }) => x),
          geoLayers: geoLayers.map(({ remote: _r, ...x }) => x),
          layerOrder: [...order, ...ids.filter((id) => !order.includes(id))],
          zonesLayer: d.zonesLayer ?? EMPTY.zonesLayer,
          basemap: d.basemap === 'satelite' ? 'satelite' : 'ruas',
          theme: d.theme === 'claro' ? 'claro' : 'escuro',
          homeView: homeOf(d.homeView),
          seeded: true,
        });
      },
      exportProject: () => {
        const { zones, datasets, geoLayers, layerOrder, zonesLayer, basemap, theme, homeView, seeded } = getState();
        return { app: 'ybygis', version: 1, zones, datasets, geoLayers, layerOrder, zonesLayer, basemap, theme, homeView, seeded };
      },
    }),
    {
      name: 'ybygis-workspace',
      storage: createJSONStorage(() => idb),
      partialize: ({ zones, datasets, geoLayers, layerOrder, zonesLayer, basemap, theme, homeView, seeded, pendingDeletes }) => ({
        zones, datasets, geoLayers, layerOrder, zonesLayer, basemap, theme, homeView, seeded, pendingDeletes,
      }),
      // stores saved before pendingDeletes existed
      merge: (saved, current) => ({ ...current, ...(saved as object), homeView: homeOf((saved as Partial<WorkspaceData>)?.homeView), pendingDeletes: (saved as Partial<WorkspaceData>)?.pendingDeletes ?? [] }),
    },
  ),
);

export type Panel = 'zonas' | 'camadas' | 'aguas' | 'ops' | 'analise' | null;
export type Page = 'mapa' | 'dados' | 'config';

interface UI {
  tool: Tool;
  multiSelect: boolean;
  selectedZoneIds: string[];
  selectedProperty: { datasetId: string; matricula: string } | null;
  editingZoneId: string | null;
  measure: { kind: 'distancia' | 'area'; value: number } | null;
  panel: Panel;
  page: Page;
  sidebarCollapsed: boolean;
  /** section open in Simulações */
  analysisTab: 'simulacao' | 'cadastro' | 'projecoes' | 'monitoramento' | 'previsao';
  fullscreen: boolean;
  cursor: [number, number] | null;
  mapReady: boolean;
  confirm: { title: string; message: string; okLabel: string; onOk: () => void } | null;
  toast: { msg: string; kind: 'info' | 'erro' } | null;
  /** YbyGIS API: online = data lives in PostGIS; offline = browser-only mode (MVP 1 behaviour) */
  server: 'verificando' | 'online' | 'offline';
  /** the server answers but refuses changes from this browser (public demo, or another computer in local mode) */
  readOnly: boolean;
  zoneStats: Record<string, ServerZoneStats> | null;
  cbers: CbersState;
}

export interface CbersState {
  status: 'inativo' | 'aproxime' | 'consultando' | 'pronto' | 'sem-cobertura' | 'fora-da-data' | 'erro';
  /** the catalogue answer for the area around the view */
  scenes: CbersScene[];
  /** acquisition dates with imagery in the view, most recent first */
  timeline: DateEntry[];
  /** "Mais recente" by default; a date or scene the user chose stays until they change it */
  selection: CbersSelection;
  /** scenes on the map, top first (several when one scene does not cover the view) */
  shown: CbersScene[];
  /** share of the view covered by the shown scenes, 0–1 */
  coverage: number;
  /** distinct acquisition days on the map, most recent first */
  dates: string[];
  error?: string;
  /** tiles of the current load: requested and finished (loaded, failed or cancelled) */
  progress: { requested: number; done: number } | null;
  tileErrors: number;
}

export const useUI = create<UI>()(() => ({
  tool: 'selecionar',
  multiSelect: false,
  selectedZoneIds: [],
  selectedProperty: null,
  editingZoneId: null,
  measure: null,
  panel: null,
  page: 'mapa',
  sidebarCollapsed: false,
  analysisTab: 'simulacao',
  fullscreen: false,
  cursor: null,
  mapReady: false,
  confirm: null,
  toast: null,
  server: 'verificando',
  readOnly: false,
  zoneStats: null,
  cbers: { status: 'inativo', scenes: [], timeline: [], selection: { mode: 'recente' }, shown: [], coverage: 0, dates: [], progress: null, tileErrors: 0 },
}));

let toastTimer: number | undefined;
export function toast(msg: string, kind: 'info' | 'erro' = 'info') {
  useUI.setState({ toast: { msg, kind } });
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => useUI.setState({ toast: null }), 4500);
}

export function confirmAction(title: string, message: string, okLabel: string, onOk: () => void) {
  useUI.setState({ confirm: { title, message, okLabel, onOk } });
}

export function selectZone(id: string, additive = false) {
  const { selectedZoneIds, multiSelect } = useUI.getState();
  if (additive || multiSelect)
    useUI.setState({
      selectedZoneIds: selectedZoneIds.includes(id) ? selectedZoneIds.filter((z) => z !== id) : [...selectedZoneIds, id],
    });
  else useUI.setState({ selectedZoneIds: [id] });
}
