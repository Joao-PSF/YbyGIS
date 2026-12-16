/**
 * Layer manager tree: groups of layers in drawing order (top first). The order shown in Camadas is the order the layers
 * are stacked in MapLibre: applyOrder() moves every overlay layer, bottom up. Base maps stay below everything and the
 * drawing tools (Terra Draw) and the selection highlight always stay on top.
 */
import type * as maplibregl from 'maplibre-gl';
import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { useWorkspace } from '../store';
import { raise as raiseSim } from '../sim/mapLayer';
import { scenarioLayerIds, useScenarios } from '../modules/scenarios';

export type GroupId = 'cenarios' | 'hidricos' | 'infra' | 'consumidores' | 'zonas' | 'extras';
export interface LayerGroup { id: GroupId; label: string; open: boolean; items: string[] }

/** Item keys: `w:<water layer>`, `r:<remote layer>`, `zones`, `ds:<dataset>`, `gl:<geo layer>`. */
export const DEFAULT_GROUPS: LayerGroup[] = [
  { id: 'cenarios', label: 'Cenários de Simulação', open: true, items: [] },
  { id: 'infra', label: 'Infraestrutura e Operações', open: true, items: ['w:study', 'w:hydnet', 'w:assets', 'w:network', 'w:events', 'w:leaks', 'w:sectors', 'w:priorities'] },
  { id: 'consumidores', label: 'Consumidores', open: true, items: [] },
  { id: 'hidricos', label: 'Recursos Hídricos', open: true,
    items: ['w:intakes', 'w:wells', 'w:stations', 'w:rainfall', 'w:rivers', 'w:ma', 'w:basins', 'w:units', 'w:drought',
      'r:ana-demanda', 'r:sgb-inundacao', 'r:sgb-risco', 'r:sgb-hidrogeologia'] },
  { id: 'zonas', label: 'Zonas e Áreas', open: true, items: ['zones'] },
  { id: 'extras', label: 'Camadas adicionais', open: false, items: [] },
];

interface TreeState {
  groups: LayerGroup[];
  setGroups: (g: LayerGroup[]) => void;
  toggleGroup: (id: GroupId) => void;
}

export const useLayerTree = create<TreeState>()(
  persist(
    (set) => ({
      groups: DEFAULT_GROUPS,
      setGroups: (groups) => set({ groups }),
      toggleGroup: (id) => set((s) => ({ groups: s.groups.map((g) => (g.id === id ? { ...g, open: !g.open } : g)) })),
    }),
    {
      name: 'ybygis-camadas',
      // fixed items added in a later version keep their default place
      merge: (saved, cur) => {
        const g = ((saved as Partial<TreeState>)?.groups ?? cur.groups).filter((x) => DEFAULT_GROUPS.some((d) => d.id === x.id));
        const seen = new Set(g.flatMap((x) => x.items));
        const merged = DEFAULT_GROUPS.map((d) => {
          const s = g.find((x) => x.id === d.id) ?? { ...d, items: [] };
          return { ...s, label: d.label, items: [...s.items, ...d.items.filter((i) => !seen.has(i))] };
        });
        return { ...cur, groups: g.map((x) => merged.find((m) => m.id === x.id)!).concat(merged.filter((m) => !g.some((x) => x.id === m.id))) };
      },
    },
  ),
);

/** Groups with the dynamic items of the workspace: new property bases and imported layers appear at the top of theirs. */
export function resolvedGroups(groups: LayerGroup[]): LayerGroup[] {
  const ws = useWorkspace.getState();
  const sc = useScenarios.getState();
  const dynamic: Record<string, string[]> = {
    consumidores: ws.datasets.map((d) => `ds:${d.id}`), extras: ws.geoLayers.map((g) => `gl:${g.id}`),
    cenarios: [...(sc.compare?.mode === 'diff' ? ['s:__diff'] : []), ...sc.list.map((s) => `s:${s.id}`)],
  };
  return groups.map((g) => {
    const live = dynamic[g.id];
    if (!live) return g;
    const kept = g.items.filter((i) => live.includes(i));
    // first time: follow the workspace order (shared with the server) for the bases already there
    const fresh = live.filter((i) => !kept.includes(i)).sort((a, b) => ws.layerOrder.indexOf(a.slice(3)) - ws.layerOrder.indexOf(b.slice(3)));
    return { ...g, items: [...fresh, ...kept] };
  });
}

/** MapLibre layer ids of each workspace item (zones, datasets, geo layers), filled in by MapView as it builds them. */
export const workspaceLayerIds: Record<string, string[]> = {};
/** MapLibre layer ids of each water layer key (set by water/layers.ts). */
export const waterLayerIds: Record<string, string[]> = {};

function idsOf(item: string): string[] {
  if (item.startsWith('w:')) return waterLayerIds[item.slice(2)] ?? [];
  if (item.startsWith('r:')) return [`w-remote-${item.slice(2)}`];
  if (item.startsWith('s:')) return scenarioLayerIds[item.slice(2)] ?? [];
  if (item === 'zones') return workspaceLayerIds.zones ?? [];
  return workspaceLayerIds[item.slice(3)] ?? [];
}

/** Top-first item keys of the whole tree. */
export function flatOrder(): string[] {
  return resolvedGroups(useLayerTree.getState().groups).flatMap((g) => g.items);
}

export function applyOrder(map: maplibregl.Map) {
  if (!map.isStyleLoaded() && !map.getLayer('zones-fill')) return;
  for (const item of [...flatOrder()].reverse()) for (const id of idsOf(item)) if (map.getLayer(id)) map.moveLayer(id);
  // labels and highlights stay readable over dense layers; drawing tools above everything
  for (const id of ['w-selection-fill', 'w-selection-line', 'w-study-selected', 'w-study-label', 'w-study-sector-label', 'w-basins-label', 'w-rivers-label', 'w-intakes-label', 'zones-label'])
    if (map.getLayer(id)) map.moveLayer(id);
  raiseSim(map);
  for (const l of map.getStyle().layers) if (l.id.startsWith('td-')) map.moveLayer(l.id);
}

/** Keeps the workspace layer order (persisted on the server) in step with the tree, for zones, bases and layers. */
export function syncWorkspaceOrder() {
  const order = flatOrder().filter((i) => i === 'zones' || i.startsWith('ds:') || i.startsWith('gl:')).map((i) => (i === 'zones' ? i : i.slice(3)));
  const cur = useWorkspace.getState().layerOrder;
  if (order.join() !== cur.join()) useWorkspace.getState().set({ layerOrder: order });
}
