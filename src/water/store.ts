import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export type WaterLayer = 'ma' | 'basins' | 'rivers' | 'stations' | 'rainfall' | 'drought' | 'intakes' | 'wells' | 'units' | 'assets' | 'network' | 'sectors' | 'events' | 'leaks' | 'priorities' | 'study' | 'hydnet';
export type WaterTab = 'acude' | 'hidrografia' | 'estacoes' | 'secas' | 'subterraneas' | 'captacoes' | 'oficiais';
export type WaterSelection =
  | { kind: 'basin'; code: string }
  | { kind: 'station'; code: number }
  | { kind: 'intake'; id: string }
  | { kind: 'well'; id: string }
  | { kind: 'unit'; id: number }
  | { kind: 'asset'; props: Record<string, unknown> }
  | { kind: 'hyd'; id: string; etype: string; model: string }
  | { kind: 'remote'; layer: string; lon: number; lat: number }
  | null;

interface WaterState {
  layers: Record<WaterLayer, { visible: boolean; opacity: number }>;
  /** BHO6 Otto level drawn by the basins layer */
  level: 1 | 2 | 3 | 4;
  /** drought month on the map (independent of the CBERS-4A date) */
  drought: { year: number; month: number } | null;
  tab: WaterTab;
  selection: WaterSelection;
  /** waiting for a map click to place a new intake */
  placing: boolean;
  /** bumped when intakes change, so the map reloads them */
  intakesRev: number;
  /** official remote layers (ANA/SGB ArcGIS) switched on */
  remote: Record<string, boolean>;
  /** opacity of each official remote layer */
  remoteOpacity: Record<string, number>;
  /** bumped when operational data changes */
  opsRev: number;
  set: (patch: Partial<WaterState>) => void;
  toggle: (layer: WaterLayer, visible?: boolean) => void;
  opacity: (layer: WaterLayer, value: number) => void;
}

const L = (visible: boolean, opacity = 1) => ({ visible, opacity });

export const useWater = create<WaterState>()(
  persist(
    (set) => ({
      layers: {
        // the hydrography base covers the Parnaíba region (MA/PI), not Quixadá: off until asked for
        ma: L(false), basins: L(false, 0.9), rivers: L(false), stations: L(false), rainfall: L(false), drought: L(false, 0.65), intakes: L(true),
        wells: L(false), units: L(false, 0.5), assets: L(true), network: L(false), sectors: L(false), events: L(false), leaks: L(true), priorities: L(true, 0.5),
        study: L(true), hydnet: L(true),
      },
      remote: {},
      remoteOpacity: {},
      opsRev: 0,
      level: 2,
      drought: null,
      tab: 'acude',
      selection: null,
      placing: false,
      intakesRev: 0,
      set: (patch) => set(patch),
      toggle: (layer, visible) =>
        set((s) => ({ layers: { ...s.layers, [layer]: { ...s.layers[layer], visible: visible ?? !s.layers[layer].visible } } })),
      opacity: (layer, value) => set((s) => ({ layers: { ...s.layers, [layer]: { ...s.layers[layer], opacity: value } } })),
    }),
    // preferences only; the data always comes from the server
    {
      name: 'ybygis-aguas',
      // v3: Quixadá only (MA hydrography layers off, reservoir tab first); saved preferences restart once
      version: 3,
      migrate: (saved) => ({ ...(saved as object), layers: undefined, tab: 'acude' }) as never,
      partialize: ({ layers, level, tab, remote, remoteOpacity }) => ({ layers, level, tab, remote, remoteOpacity }),
      // preferences saved before new layers existed keep the defaults for them
      merge: (saved, cur) => ({ ...cur, ...(saved as object), layers: { ...cur.layers, ...((saved as Partial<WaterState>)?.layers ?? {}) } }),
    },
  ),
);

/** Drought classes of the Monitor de Secas (official names; colours follow its legend). */
export const DROUGHT = [
  { key: 'SI', label: 'Sem seca relativa', color: 'rgba(255,255,255,0)' },
  { key: 'S0', label: 'S0 — Seca fraca', color: '#ffff00' },
  { key: 'S1', label: 'S1 — Seca moderada', color: '#fcd37f' },
  { key: 'S2', label: 'S2 — Seca grave', color: '#ffaa00' },
  { key: 'S3', label: 'S3 — Seca extrema', color: '#e60000' },
  { key: 'S4', label: 'S4 — Seca excepcional', color: '#730000' },
] as const;

export const MONTHS = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];
export const monthLabel = (m: { year: number; month: number }) => `${MONTHS[m.month - 1]} de ${m.year}`;
export const fmtDate = (iso: string | null | undefined) => (iso ? iso.slice(0, 10).split('-').reverse().join('/') : '—');
