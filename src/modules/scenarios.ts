/**
 * Saved simulation scenarios as map layers. Every scenario has its own GeoJSON source and layers (sc-<id>-*), built
 * from the registered study geometries plus the scenario result (by asset/sector/link id), so the layer manager can
 * show, hide, reorder and fade each one for real. One scenario is shown at a time (the active one); two scenarios are
 * compared with an A/B switch or a differences layer, never by stacking two opaque results.
 * Consumers potentially affected come from vector tiles computed on the server (nothing loads all consumers here).
 */
import type * as maplibregl from 'maplibre-gl';
import type { Feature, FeatureCollection, Polygon } from 'geojson';
import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { API_URL, ApiError, api } from '../lib/api';
import { mapRef } from '../map/controller';
import { confirmAction, toast, useUI, useWorkspace } from '../store';
import { currentSystem, useStudy, type SimBody, type SimResult, type SystemData } from './study';
import { ensureHydLayers, hydFeatures, hydLayerIds, layerModel, loadModel, useHyd, type HydResultPart } from './hydraulic';

export type ScenarioStatus = 'aguardando' | 'calculado' | 'desatualizado';
export type Method = 'operacional' | 'hidraulica';
export interface Scenario {
  id: string; system: string; name: string; event: string; method?: Method; eventLabel: string; reference_id: string | null; params: SimBody; status: ScenarioStatus;
  staleReason?: string; rev: number; createdAt: string; updatedAt: string; runAt: string | null;
  totals?: SimResult['totals'] & Partial<HydResultPart['totals']>; result?: AnyResult;
}
export interface Alert { code: string; label: string }
export type ScenarioResult = Omit<SimResult, 'assets' | 'links'> & {
  assets: Record<string, SimResult['assets'][string] & { alerts: Alert[]; state?: string; links?: string[] }>;
  links: (SimResult['links'][number] & { source: string; target: string; available: boolean; alerts: Alert[] })[];
  method?: 'operacional';
};
/** EPANET result: same sector/asset/totals shape as the operational one, plus the hourly hydraulic series. */
export type HydScenarioResult = Omit<ScenarioResult, 'links' | 'method' | 'totals'> & HydResultPart & {
  assets: Record<string, ScenarioResult['assets'][string] & { minPressure?: number; lowPressureNodes?: string[]; lowPressureHours?: number; insufficientHours?: number; leakLs?: number; nodes?: string[];
    nodeStates?: Record<string, string>; elements?: string[]; tank?: string; levelStart?: number; levelEnd?: number; levelMin?: number; levelMax?: number; velocityMax?: number;
    hourly?: { req: number[]; dem: number[]; leak: number[] } }>;
  explanation: ScenarioResult['explanation'] & { affectedSectors: (ScenarioResult['explanation']['affectedSectors'][number] & { nodesAffected?: number; nodesTotal?: number })[] };
  indicators?: Indicators; projection?: ProjectionResult; flood?: import('./SimEditor').FloodExposure;
  sources?: Record<string, import('./HydroPanel').SourceStress>; hydro?: import('./HydroPanel').HydroSeries;
  reservoir?: import('./ReservoirPanel').ReservoirRes;
  consumerSeverity?: { atendido: number; atencao: number; deficit: number; sem_oferta: number; somente_setor: number };
};
type NodeInd = { insufficientH: number; interruptionH: number; longestInsufficientH: number; longestInterruptionH: number; events: number; firstInsufficientH: number | null;
  minPressure: number; minPressureH: number; unmetM3: number; requiredM3: number };
export interface Indicators {
  definitions: { servedVolPct: string; insufficient: string; interruption: string; stepMin: number; units: string };
  first: { lowPressureH: number | null; deficitH: number | null; unavailable: { target: string; name: string; t_h: number; cause: string } | null };
  critical: { maxUnmetLs: number; maxUnmetH: number | null; maxCriticalNodes: number; maxCriticalNodesH: number | null; minPressure: number | null; minPressureNode: string | null; minPressureH: number | null };
  balance: { requiredM3: number; deliveredM3: number; unmetM3: number; servedVolPct: number; leakM3: number;
    sources: Record<string, { asset: string | null; name: string; withdrawnM3: number; meanLs: number }>;
    tanks: Record<string, { asset: string | null; volumeStartM3: number; volumeEndM3: number; volumeMinM3: number; minLevelH: number; firstFallH: number | null; firstEmptyH: number | null; emptyH: number }> };
  duration: { nodeInsufficientMeanH: number; nodeInsufficientMaxH: number; longestContinuousH: number; systemInsufficientH: number;
    /** mean per consumer node of each condition (absent in older results) */ interruptionH?: number; partialH?: number; lowPressureOnlyH?: number; consumerNodes?: number };
  physical?: { negativePressureNodeH: number; deliveredAtNegativePressureM3: number; note: string };
  sectors: Record<string, { name: string; requiredM3: number; deliveredM3: number; unmetM3: number; servedVolPct: number; leakM3: number; insufficientH: number; longestInsufficientH: number;
    events: number; firstInsufficientH: number | null; nodeInsufficientMeanH: number; nodeInsufficientMaxH: number }>;
  nodes: Record<string, NodeInd>;
  daily: { day: number; requiredM3: number; deliveredM3: number; servedVolPct: number; minPressure: number; insufficientH: number }[];
  /** period mass check (absent in results computed before it existed) */
  mass?: { sourcesM3: number; tanksDeltaM3: number; nodesM3: number; gapPct: number; note: string };
}
export interface ProjectionResult {
  kind: string; area: string; areaNodes: Record<string, string[]>; geometry: unknown;
  params: { horizon_months: number; origin: string; rate_pct?: number };
  sectors: Record<string, { name: string; baseLs: number; projectedLs: number; addedLs: number; growthPct: number; consumersBase: number; consumersProjected: number; annualRatePct: number }>;
}
export type AnyResult = ScenarioResult | HydScenarioResult;
export const isHyd = (r: AnyResult | undefined | null): r is HydScenarioResult => (r as HydScenarioResult | undefined)?.method === 'hidraulica';
export interface Comparison {
  a: { id: string; name: string; totals: SimResult['totals'] & Partial<HydResultPart['totals']>; affectedConsumers: number };
  b: { id: string; name: string; totals: SimResult['totals'] & Partial<HydResultPart['totals']>; affectedConsumers: number };
  delta: { sourcesAvailableLs: number; requiredLs: number; suppliedLs: number; deficitLs: number; servedPts: number; affectedConsumers: number };
  sectors: { id: string; name: string; servedA: number; servedB: number; deltaPts: number; stateA: string; stateB: string; consumers: number; change: 'melhorou' | 'piorou' | 'igual' }[];
  assets: { id: string; name: string; kind: string; onA: boolean; onB: boolean; usedA: number | null; usedB: number | null; utilA: number | null; utilB: number | null }[];
  warnings?: string[];
  environment?: import('./ReservoirPanel').EnvCmp | null;
  indicators?: Record<'a' | 'b', { servedVolPct: number; unmetM3: number; requiredM3: number; firstDeficitH: number | null; nodeInsufficientMeanH: number; longestContinuousH: number; minPressure: number | null; maxUnmetLs: number }> | null;
}

interface ScenarioState {
  list: Scenario[];
  events: Record<string, string>;
  activeId: string | null; // the scenario drawn as results (when visible) and opened in the panels
  visible: Record<string, boolean>;
  opacity: Record<string, number>;
  compare: { a: string; b: string; mode: 'a' | 'b' | 'diff'; data: Comparison } | null;
  editing: string | null; // scenario whose parameters are open in Análises
  set: (p: Partial<ScenarioState>) => void;
}
export const useScenarios = create<ScenarioState>()(
  persist(
    (set) => ({ list: [], events: {}, activeId: null, visible: {}, opacity: {}, compare: null, editing: null, set: (p) => set(p) }),
    // display preferences only; scenarios and results live on the server
    { name: 'ybygis-cenarios', partialize: ({ activeId, visible, opacity }) => ({ activeId, visible, opacity }) },
  ),
);

export const COLORS = {
  atendido: '#16a34a', atencao: '#eab308', deficit: '#f97316', sem_oferta: '#dc2626', indisponivel: '#6b7280', pressao: '#ca8a04', insuficiente: '#94a3b8',
  melhorou: '#16a34a', piorou: '#be123c', igual: '#a1a1aa',
};
export const LEGEND: [string, string][] = [
  [COLORS.atendido, 'Atendimento suficiente'], [COLORS.atencao, 'Atenção (pressão baixa ou falha curta)'], [COLORS.deficit, 'Crítico (≥ 2 h ou 5% do período insuficiente, ou ≥ 10% do volume)'], [COLORS.sem_oferta, 'Possível interrupção (sem oferta)'],
  [COLORS.indisponivel, 'Ativo ou conexão indisponível'], [COLORS.pressao, 'Pressão operacional elevada / no limite'], [COLORS.insuficiente, 'Dados insuficientes'],
];
/** Hydraulic (EPANET) defaults: each source limit is an explicit operational hypothesis, never derived from river discharge. */
export const HDEFAULTS: Record<string, (ref?: Scenario) => SimBody> = {
  normal: () => ({ label: '', method: 'hidraulica' }),
  estiagem: () => ({ label: '', method: 'hidraulica', assets: { 'demo-captacao-0': { capacity_ls: 220 } } }),
  falha: () => ({ label: '', method: 'hidraulica', assets: { 'ita-poco-vinhais': { on: false } } }),
  estiagem_falha: () => ({ label: '', method: 'hidraulica', assets: { 'demo-captacao-0': { capacity_ls: 220 }, 'ita-poco-vinhais': { on: false } } }),
  demanda: () => ({ label: '', method: 'hidraulica', demand_change_pct: 20 }),
  projecao: () => ({ label: '', method: 'hidraulica', projection: { horizon_months: 60, rate_pct: 2, origin: 'consumo', area: 'setores' } }),
  inundacao: () => ({ label: '', method: 'hidraulica', duration_h: 72, flood: { areas: [], start_h: 6, protection_extra_m: 0, src: 'demo' } }),
  mitigacao: (ref) => ({ ...(ref?.params.method === 'hidraulica' ? ref.params : { method: 'hidraulica' as const }), label: '', real_loss_reduction_pct: 30,
    assets: { ...(ref?.params.method === 'hidraulica' ? ref.params.assets : {}), 'ita-poco-cohama': { intensive: true } }, links: { ...(ref?.params.links ?? {}), 'VR-INTERLIG': { on: true } } }),
};
export const DEFAULTS: Record<string, (ref?: Scenario) => SimBody> = {
  normal: () => ({ label: '' }),
  estiagem: () => ({ label: '', drought_pct: 25 }),
  falha: () => ({ label: '', assets: { 'ita-poco-vinhais': { on: false } } }),
  estiagem_falha: () => ({ label: '', drought_pct: 25, assets: { 'ita-poco-vinhais': { on: false } } }),
  demanda: () => ({ label: '', demand_change_pct: 10 }),
  // mitigation starts from the reference event and adds measures the user can change
  mitigacao: (ref) => ({ ...(ref?.params ?? {}), label: '', real_loss_reduction_pct: 30, assets: { ...(ref?.params.assets ?? {}), 'ita-poco-cohama': { intensive: true } } }),
};

const merge = (s: Scenario) => useScenarios.setState((x) => ({ list: x.list.some((y) => y.id === s.id) ? x.list.map((y) => (y.id === s.id ? { ...y, ...s } : y)) : [...x.list, s] }));
export const byId = (id: string | null) => useScenarios.getState().list.find((s) => s.id === id) ?? null;

export async function loadScenarios(system = currentSystem()) {
  try {
    const r = await api<{ scenarios: Scenario[]; events: Record<string, string> }>(`/scenarios?system=${system}`);
    const keep = new Map(useScenarios.getState().list.map((s) => [s.id, s.result]));
    useScenarios.setState((x) => ({
      list: r.scenarios.map((s) => ({ ...s, result: keep.get(s.id) })), events: r.events,
      activeId: r.scenarios.some((s) => s.id === x.activeId) ? x.activeId : null,
    }));
    const st = useScenarios.getState();
    // results of the scenarios that will be drawn
    await Promise.all(st.list.filter((s) => s.totals && (st.visible[s.id] || s.id === st.activeId)).map((s) => fetchScenario(s.id)));
    renderScenarios();
  } catch {
    /* offline: nothing to draw */
  }
}

export async function fetchScenario(id: string) {
  const s = await api<Scenario>(`/scenarios/${id}`);
  merge(s);
  return s;
}

export async function createScenario(name: string, event: string, referenceId: string | null, method: Method = 'operacional') {
  const ref = byId(referenceId) ?? undefined;
  const qx = currentSystem() === 'quixada';  // Quixadá: the reservoir balance is part of every hydraulic scenario
  const params = qx ? { label: name, method: 'hidraulica' as const, duration_h: 168 as const, reservoir: {}, ...(event === 'projecao' ? { projection: { horizon_months: 60, rate_pct: 2, origin: 'consumo', area: 'setores' as const } } : {}) }
    : { ...(method === 'hidraulica' ? HDEFAULTS : DEFAULTS)[event]?.(ref), label: name };
  if (params.flood && !params.flood.areas.length) params.flood.areas = (await api<{ areas: NonNullable<SimBody['flood']>['areas'] }>('/flood/demo-areas')).areas;
  const s = await api<Scenario>(`/scenarios?system=${currentSystem()}`, { method: 'POST', json: { name, event, reference_id: referenceId, params } });
  merge(s);
  useScenarios.setState({ activeId: s.id, editing: s.id });
  renderScenarios();
  return s;
}

/** Writes over the revision the client knows; a newer change made elsewhere is reloaded, never overwritten. */
async function patch(id: string, body: Record<string, unknown>) {
  const s = byId(id);
  if (!s) return null;
  try {
    const out = await api<Scenario>(`/scenarios/${id}`, { method: 'PATCH', json: { ...body, base_rev: s.rev } });
    merge({ ...out, result: out.result ?? s.result });
    return out;
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) {
      await fetchScenario(id);
      toast('O cenário foi alterado em outra janela: a versão atual foi carregada. Refaça a alteração se ainda for necessária.', 'erro');
      return null;
    }
    throw e;
  }
}
/** The A–F study of the expanded network (Simulações › Cenários do estudo ampliado). Created once; existing ones are kept. */
type SetItem = { name: string; event: string; ref?: string; params: Partial<SimBody> };
/** Quixadá: every scenario couples the Pedras Brancas balance (initial volume = last SAR reading unless stated). */
const RES = (x: Record<string, unknown> = {}) => ({ reservoir: { horizon_days: 365, ...x } });
export const QX_SET: SetItem[] = [
  { name: 'A — Operação de referência (7 dias)', event: 'normal', params: { duration_h: 168, ...RES() } },
  { name: 'B — Estiagem: armazenamento reduzido (7 dias)', event: 'estiagem', params: { duration_h: 168, ...RES({ initial_pct: 5.2 }) } },
  { name: 'C — Estiagem prolongada (30 dias)', event: 'estiagem', params: { duration_h: 720, ...RES({ initial_pct: 5.6 }) } },
  { name: 'D — Mitigação: perdas −30% (estiagem prolongada)', event: 'mitigacao', ref: 'C — Estiagem prolongada (30 dias)', params: { duration_h: 720, real_loss_reduction_pct: 30, ...RES({ initial_pct: 5.6 }) } },
  // conservative loss reductions, read as the condition AFTER the interventions (not an instant reduction during the drought);
  // identical to C except the relative loss reduction (D = 30% stays as the long-term / sensitivity case)
  ...[5, 10, 15].map((k) => ({ name: `D${k} — Perdas −${k}% após intervenções (estiagem prolongada)`, event: 'mitigacao', ref: 'C — Estiagem prolongada (30 dias)',
    params: { duration_h: 720 as const, real_loss_reduction_pct: k, ...RES({ initial_pct: 5.6 }) } })),
  { name: 'E — Crescimento 2% a.a., 5 anos (7 dias)', event: 'projecao', params: { duration_h: 168, projection: { horizon_months: 60, rate_pct: 2, origin: 'consumo', area: 'setores' }, ...RES() } },
  { name: 'F — Crescimento com reforço (bombas e ETA)', event: 'demanda', ref: 'E — Crescimento 2% a.a., 5 anos (7 dias)', params: { duration_h: 168, projection: { horizon_months: 60, rate_pct: 2, origin: 'consumo', area: 'setores' },
    pumps: { EEAT: { speed: 1.1 }, 'EB-PB': { speed: 1.1 } }, assets: { 'qx-eta-quixada': { expansion_ls: 200 }, 'qx-captacao-pb': { expansion_ls: 200 } }, ...RES() } },
  { name: 'G — Crescimento sem conservação (30 dias)', event: 'projecao', params: { duration_h: 720, projection: { horizon_months: 60, rate_pct: 2, origin: 'consumo', area: 'setores' }, ...RES() } },
  { name: 'H — Crescimento com redução de perdas (30 dias)', event: 'mitigacao', ref: 'G — Crescimento sem conservação (30 dias)', params: { duration_h: 720, real_loss_reduction_pct: 30,
    projection: { horizon_months: 60, rate_pct: 2, origin: 'consumo', area: 'setores' }, ...RES() } },
  { name: 'I — Restrição hídrica e outros usos (30 dias)', event: 'estiagem', params: { duration_h: 720, real_loss_reduction_pct: 15,
    ...RES({ initial_pct: 5.2, others: 'explicita', other_withdrawals_hm3_day: 0.02, release_hm3_day: 0.02, release_reference_hm3_day: 0.03 }) } },
];
export const STUDY_SET: SetItem[] = [
  { name: 'A — Operação normal (rede ampliada)', event: 'normal', params: {} },
  { name: 'B — Estiagem histórica set/2016 (72 h)', event: 'estiagem', params: { duration_h: 72, hydro: { asset: 'demo-captacao-0', mode: 'historico', start: '2016-09-06' } } },
  { name: 'C — Estiagem prolongada e falha do P2 (30 dias)', event: 'estiagem_falha', params: { duration_h: 720, assets: { 'ita-poco-vinhais': { on: false } },
    hydro: { asset: 'demo-captacao-0', mode: 'cenario', start_index: 1.2, min_index: 0.45, decline_days: 7, low_days: 15, recovery_days: 8, end_index: 0.9 } } },
  { name: 'D — Mitigação da estiagem prolongada', event: 'mitigacao', ref: 'C — Estiagem prolongada e falha do P2 (30 dias)', params: { duration_h: 720, real_loss_reduction_pct: 30,
    assets: { 'ita-poco-vinhais': { on: true }, 'ita-poco-cohama': { intensive: true } }, links: { 'VR-INTERLIG': { on: true } },
    hydro: { asset: 'demo-captacao-0', mode: 'cenario', start_index: 1.2, min_index: 0.45, decline_days: 7, low_days: 15, recovery_days: 8, end_index: 0.9 } } },
  { name: 'E — Expansão territorial (demanda efetiva)', event: 'demanda', params: { demand_basis: 'efetiva' } },
  { name: 'F — Expansão com reforço', event: 'demanda', ref: 'E — Expansão territorial (demanda efetiva)', params: { demand_basis: 'efetiva',
    assets: { 'ita-poco-turu': { on: true }, 'demo-eta-1': { expansion_ls: 560 }, 'demo-captacao-0': { expansion_ls: 560 } } } },
];

export async function createStudySet(onStep?: (name: string) => void) {
  for (const x of currentSystem() === 'quixada' ? QX_SET : STUDY_SET) {
    const old = useScenarios.getState().list.find((y) => y.name === x.name);
    if (old) {  // already created: only re-run when its result is missing or out of date (never duplicated)
      if (old.status !== 'calculado') (onStep?.(x.name), await runScenario(old.id));
      continue;
    }
    onStep?.(x.name);
    const ref = x.ref ? useScenarios.getState().list.find((y) => y.name === x.ref)?.id ?? null : null;
    const s = await createScenario(x.name, x.event, ref, 'hidraulica');
    await saveParams(s.id, { label: x.name, method: 'hidraulica', ...x.params } as SimBody);
    await runScenario(s.id);
  }
}

export const renameScenario = (id: string, name: string) => patch(id, { name });
export const saveParams = (id: string, params: SimBody, extra: Record<string, unknown> = {}) => patch(id, { params: { ...params, label: byId(id)?.name ?? params.label }, ...extra });

export async function runScenario(id: string) {
  const s = await api<Scenario>(`/scenarios/${id}/run`, { method: 'POST', timeout: 300000 });
  merge(s);
  await showScenario(id);
  return s;
}

export async function duplicateScenario(id: string) {
  const src = byId(id);
  if (!src) return;
  const s = await api<Scenario>(`/scenarios/${id}/duplicate`, { method: 'POST', json: { name: `${src.name} (cópia)` } });
  merge(s);
  useScenarios.setState({ activeId: s.id, editing: s.id });
  renderScenarios();
}

export function deleteScenario(id: string) {
  const s = byId(id);
  if (!s) return;
  confirmAction('Excluir cenário', `“${s.name}” e os seus resultados serão excluídos. O cadastro dos ativos não muda.`, 'Excluir', async () => {
    await api(`/scenarios/${id}`, { method: 'DELETE' });
    useScenarios.setState((x) => ({ list: x.list.filter((y) => y.id !== id), activeId: x.activeId === id ? null : x.activeId, editing: x.editing === id ? null : x.editing,
      compare: x.compare && (x.compare.a === id || x.compare.b === id) ? null : x.compare }));
    removeScenarioLayers(mapRef.map, id);
    renderScenarios();
  });
}

/** Makes a scenario the visible result layer (the others stay saved, hidden), loading its result when needed. */
export async function showScenario(id: string) {
  const s = byId(id);
  if (!s) return;
  if (s.totals && !s.result) await fetchScenario(id);
  const r = byId(id)?.result;
  if (isHyd(r)) await loadModel(r.model.id).catch(() => null);
  useScenarios.setState((x) => ({ activeId: id, compare: null, visible: Object.fromEntries([...Object.keys(x.visible), id].map((k) => [k, k === id])) }));
  useUI.setState({ panel: 'analise', analysisTab: 'simulacao' });
  renderScenarios();
}

export function setScenarioVisible(id: string, on: boolean) {
  if (on) return showScenario(id);
  useScenarios.setState((x) => ({ visible: { ...x.visible, [id]: false } }));
  renderScenarios();
}

export async function compareScenarios(a: string, b: string, mode: 'a' | 'b' | 'diff' = 'diff') {
  await Promise.all([a, b].map((id) => (byId(id)?.result ? null : fetchScenario(id))));
  const data = await api<Comparison>(`/scenarios/compare?a=${a}&b=${b}`);
  useScenarios.setState({ compare: { a, b, mode, data } });
  renderScenarios();
}
export function setCompareMode(mode: 'a' | 'b' | 'diff') {
  const c = useScenarios.getState().compare;
  if (!c) return;
  useScenarios.setState({ compare: { ...c, mode } });
  renderScenarios();
}

// ---------------------------------------------------------------- map

/** MapLibre layer ids of each scenario, for the layer manager (ordering, opacity). */
export const scenarioLayerIds: Record<string, string[]> = {};
const baseIds = (id: string) => [`sc-${id}-fill`, `sc-${id}-line`, `sc-${id}-link`, `sc-${id}-point`, `sc-${id}-sector-label`, `sc-${id}-label`];
// drawing order inside a scenario: sectors, network, assets and labels on top
const ids = (id: string) => { const b = baseIds(id); return [...b.slice(0, 3), ...hydLayerIds(`sc-${id}-h`), ...b.slice(3)]; };
const FONT = ['Noto Sans Bold'];

function assetClass(st: ScenarioResult['assets'][string] | undefined) {
  if (!st) return 'insuficiente';
  if (!st.on) return 'indisponivel';
  const codes = st.alerts?.map((a) => a.code) ?? [];
  if (st.kind === 'setor') return st.state ?? 'atendido';
  if (codes.some((c) => ['proximo_limite', 'pressao_operacional', 'maior_solicitacao', 'conexao_no_limite'].includes(c))) return 'pressao';
  if (codes.includes('capacidade_reduzida')) return 'reduzida';
  return 'ok';
}

/** Registered study geometry + this scenario's result (by id). */
export function scenarioFeatures(d: SystemData, r: AnyResult | undefined): FeatureCollection {
  const feats: Feature[] = [];
  for (const f of d.assets.features) {
    const id = String(f.properties?.id);
    const st = r?.assets[id];
    let cls = assetClass(st);
    let label = !st ? String(f.properties?.name)
      : st.kind === 'setor' ? `${f.properties?.name}\n${Math.round(st.servedPct ?? 100)}% atendido`
        : !st.on ? `${f.properties?.name} · indisponível` : st.usedLs != null ? `${f.properties?.name} · ${Math.round(st.usedLs)} L/s` : String(f.properties?.name);
    const res = isHyd(r) ? r.reservoir : undefined;
    if (res && f.properties?.kind === 'manancial') {
      // the source shows its simulated storage at the end of the period (red outline below the operational reference)
      cls = res.indicators.storage.finalHm3 < res.refHm3 ? 'deficit' : 'agua';
      label = `${f.properties?.name}
fim: ${res.indicators.storage.finalPct.toLocaleString('pt-BR', { maximumFractionDigits: 1 })}% (${res.indicators.storage.finalHm3.toLocaleString('pt-BR', { maximumFractionDigits: 2 })} hm³)`;
    }
    feats.push({ ...f, properties: { id, kind: st?.kind ?? f.properties?.kind, name: f.properties?.name, cls, label, servedPct: st?.servedPct, alerts: (st?.alerts ?? []).length } });
    if (f.geometry?.type === 'Polygon') {
      const ring = (f.geometry as Polygon).coordinates[0];
      const xs = ring.map((c) => c[0]);
      const ys = ring.map((c) => c[1]);
      feats.push({ type: 'Feature', geometry: { type: 'Point', coordinates: [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2] },
        properties: { id, role: 'label', cls, label } });
    }
  }
  if (isHyd(r)) {
    // flood extent (exposure, not computed by EPANET) and the demand-expansion area of a projection
    const extra: [Polygon, string, string][] = [...(r.flood?.areas ?? []).map((a) => [a.geometry as Polygon, 'inundacao', `${a.name}${a.water_level_m != null ? ` · lâmina ${a.water_level_m} m` : ''}`] as [Polygon, string, string]),
      ...(r.projection?.geometry ? [[r.projection.geometry as Polygon, 'expansao', 'Área de expansão da demanda']] as [Polygon, string, string][] : [])];
    for (const [g, cls, label] of extra) {
      if (g?.type !== 'Polygon') continue;
      feats.push({ type: 'Feature', geometry: g, properties: { id: `${cls}-${label}`, cls, label } });
      const ring = g.coordinates[0];
      feats.push({ type: 'Feature', geometry: { type: 'Point', coordinates: [ring.reduce((t, c) => t + c[0], 0) / ring.length, ring.reduce((t, c) => t + c[1], 0) / ring.length] }, properties: { role: 'label', cls, label } });
    }
    return { type: 'FeatureCollection', features: feats }; // the EPANET network replaces the operational graph
  }
  const flows = new Map(r?.links.map((l) => [l.id, l]) ?? []);
  for (const f of d.links.features) {
    const l = flows.get(String(f.properties?.id));
    const cls = !l ? 'insuficiente' : !l.available ? 'indisponivel' : l.alerts.some((a) => a.code === 'conexao_no_limite') ? 'pressao' : 'ok';
    feats.push({ ...f, properties: { id: f.properties?.id, role: 'link', cls, flowLs: l?.flowLs ?? 0 } });
  }
  return { type: 'FeatureCollection', features: feats };
}

const C = (k: keyof typeof COLORS) => COLORS[k];
const CLS_COLOR = ['match', ['get', 'cls'], 'atendido', C('atendido'), 'deficit', C('deficit'), 'sem_oferta', C('sem_oferta'), 'indisponivel', C('indisponivel'),
  'pressao', C('pressao'), 'insuficiente', C('insuficiente'), 'reduzida', C('deficit'), 'inundacao', '#0ea5e9', 'expansao', '#a855f7', '#2563eb'] as unknown as maplibregl.ExpressionSpecification;

function ensureLayers(map: maplibregl.Map, id: string, data: FeatureCollection, r?: AnyResult) {
  const src = `sc-${id}`;
  const s = map.getSource(src) as maplibregl.GeoJSONSource | undefined;
  if (s) s.setData(data);
  else map.addSource(src, { type: 'geojson', data });
  const [fill, line, link, point, sectorLabel, label] = baseIds(id);
  if (!map.getLayer(fill)) {
    map.addLayer({ id: fill, type: 'fill', source: src, filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': CLS_COLOR, 'fill-opacity': 0.3 } });
    map.addLayer({ id: line, type: 'line', source: src, filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'line-color': CLS_COLOR, 'line-width': 2.5 } });
    map.addLayer({ id: link, type: 'line', source: src, filter: ['==', ['get', 'role'], 'link'], layout: { 'line-cap': 'round' },
      paint: { 'line-color': CLS_COLOR, 'line-width': ['interpolate', ['linear'], ['get', 'flowLs'], 0, 2, 100, 4, 400, 7],
        'line-dasharray': ['case', ['==', ['get', 'cls'], 'indisponivel'], ['literal', [2, 2]], ['literal', [1, 0]]] } });
    map.addLayer({ id: point, type: 'circle', source: src, filter: ['all', ['==', ['geometry-type'], 'Point'], ['!', ['has', 'role']]],
      paint: { 'circle-color': ['match', ['get', 'kind'], 'eta', '#7c3aed', 'reservatorio', '#0891b2', 'captacao', '#10b981', 'poco', '#0ea5e9', '#6366f1'],
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 7, 13, 11], 'circle-stroke-width': 4, 'circle-stroke-color': CLS_COLOR } });
    map.addLayer({ id: sectorLabel, type: 'symbol', source: src, minzoom: 10, filter: ['==', ['get', 'role'], 'label'],
      layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': ['interpolate', ['linear'], ['zoom'], 10, 11, 14, 13], 'text-padding': 6, 'text-max-width': 12 },
      paint: { 'text-color': '#0f172a', 'text-halo-color': 'rgba(255,255,255,0.95)', 'text-halo-width': 2 } });
    map.addLayer({ id: label, type: 'symbol', source: src, minzoom: 9, filter: ['all', ['==', ['geometry-type'], 'Point'], ['!', ['has', 'role']]],
      layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': 11, 'text-offset': [0, 1.5], 'text-anchor': 'top', 'text-max-width': 12 },
      paint: { 'text-color': '#0f172a', 'text-halo-color': 'rgba(255,255,255,0.95)', 'text-halo-width': 1.6 } });
  }
  if (isHyd(r)) {
    const m = useHyd.getState().models[r.model.id];
    if (m) {
      const hour = Math.min(useHyd.getState().hour, r.hours.length - 1);
      ensureHydLayers(map, `sc-${id}-h`, `sc-${id}-h`, hydFeatures(m, r, hour), `sc-${id}-point`);
      layerModel[`sc-${id}-h`] = r.model.id;
    } else loadModel(r.model.id).then(() => renderScenarios(), () => {});
  }
  scenarioLayerIds[id] = ids(id);
}

export function removeScenarioLayers(map: maplibregl.Map | null, id: string) {
  if (!map) return;
  for (const l of ids(id)) if (map.getLayer(l)) map.removeLayer(l);
  for (const src of [`sc-${id}`, `sc-${id}-h`]) if (map.getSource(src)) map.removeSource(src);
  delete scenarioLayerIds[id];
}

function setVis(map: maplibregl.Map, layer: string, on: boolean) {
  if (map.getLayer(layer)) map.setLayoutProperty(layer, 'visibility', on ? 'visible' : 'none');
}

/** Consumers inside the sectors, with the state of their sector in the shown scenario (server vector tiles). */
function ensureConsumers(map: maplibregl.Map, s: Scenario | null) {
  const h = useHyd.getState();
  const at = s && isHyd(s.result) && h.consumersAtHour ? `&t=${Math.min(h.hour, s.result.hours.length - 1)}` : '';
  const url = s?.runAt ? `${API_URL}/scenarios/${s.id}/consumers/tiles/{z}/{x}/{y}.pbf?v=${encodeURIComponent(s.runAt)}${at}` : null;
  const src = map.getSource('sc-consumers') as maplibregl.VectorTileSource | undefined;
  if (url && !src) {
    map.addSource('sc-consumers', { type: 'vector', tiles: [url], minzoom: 10, maxzoom: 16 });
    const AFF = ['>', ['get', 'affected'], 0] as unknown as maplibregl.ExpressionSpecification;
    map.addLayer({ id: 'sc-consumers-circle', type: 'circle', source: 'sc-consumers', 'source-layer': 'c', filter: AFF,
      // severity, not a yes/no: interruption, critical (duration/volume), attention; individual points stay small
      paint: { 'circle-color': ['match', ['get', 'state'], 'sem_oferta', C('sem_oferta'), 'deficit', C('deficit'), 'atencao', C('atencao'), C('deficit')],
        'circle-radius': ['case', ['>', ['get', 'total'], 1], ['interpolate', ['linear'], ['sqrt', ['get', 'total']], 1, 8, 12, 20], 3.5],
        'circle-opacity': ['case', ['>', ['get', 'total'], 1], 0.85, 0.75], 'circle-stroke-color': '#fff', 'circle-stroke-width': ['case', ['>', ['get', 'total'], 1], 1.5, 0.6] } });
    map.addLayer({ id: 'sc-consumers-count', type: 'symbol', source: 'sc-consumers', 'source-layer': 'c', filter: ['all', AFF, ['>', ['get', 'total'], 1]],
      // counts never block the sector and asset labels (higher priority)
      layout: { 'text-field': ['concat', ['to-string', ['get', 'affected']], '/', ['to-string', ['get', 'total']]], 'text-font': FONT, 'text-size': 10, 'text-allow-overlap': true, 'text-ignore-placement': true },
      paint: { 'text-color': '#fff' } });
  } else if (url && src && (src as unknown as { tiles?: string[] }).tiles?.[0] !== url) src.setTiles([url]);
  return url != null;
}

function ensureDiff(map: maplibregl.Map, d: SystemData, cmp: NonNullable<ScenarioState['compare']>) {
  const change = new Map(cmp.data.sectors.map((s) => [s.id, s]));
  const feats: Feature[] = [];
  for (const f of d.assets.features) {
    const c = change.get(String(f.properties?.id));
    if (!c || f.geometry?.type !== 'Polygon') continue;
    const ring = (f.geometry as Polygon).coordinates[0];
    const xs = ring.map((p) => p[0]);
    const ys = ring.map((p) => p[1]);
    const label = `${c.name}\n${Math.round(c.servedA)}% → ${Math.round(c.servedB)}% (${c.deltaPts >= 0 ? '+' : ''}${c.deltaPts.toFixed(0)} p.p.)`;
    feats.push({ ...f, properties: { change: c.change, label } });
    feats.push({ type: 'Feature', geometry: { type: 'Point', coordinates: [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2] }, properties: { change: c.change, label, role: 'label' } });
  }
  const data: FeatureCollection = { type: 'FeatureCollection', features: feats };
  const s = map.getSource('sc-diff') as maplibregl.GeoJSONSource | undefined;
  if (s) s.setData(data);
  else {
    map.addSource('sc-diff', { type: 'geojson', data });
    const col = ['match', ['get', 'change'], 'melhorou', C('melhorou'), 'piorou', C('piorou'), C('igual')] as unknown as maplibregl.ExpressionSpecification;
    map.addLayer({ id: 'sc-diff-fill', type: 'fill', source: 'sc-diff', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': col, 'fill-opacity': 0.35 } });
    map.addLayer({ id: 'sc-diff-line', type: 'line', source: 'sc-diff', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'line-color': col, 'line-width': 3 } });
    map.addLayer({ id: 'sc-diff-label', type: 'symbol', source: 'sc-diff', filter: ['==', ['get', 'role'], 'label'],
      // collision-aware: overlapping sector labels give way instead of piling up (the colors still show every sector)
      layout: { 'text-field': ['get', 'label'], 'text-font': FONT, 'text-size': ['interpolate', ['linear'], ['zoom'], 10, 11, 14, 13], 'text-padding': 4, 'text-max-width': 12,
        'text-variable-anchor': ['center', 'top', 'bottom'], 'text-radial-offset': 0.8 },
      paint: { 'text-color': '#0f172a', 'text-halo-color': 'rgba(255,255,255,0.95)', 'text-halo-width': 2 } });
  }
}

/** Draws the saved scenarios: the active visible one (or the compared pair), with consumers; base study fill hidden under it. */
export function renderScenarios() {
  const map = mapRef.map;
  const d = useStudy.getState().data;
  if (!map || !d || !map.getSource('w-study')) return; // isStyleLoaded() stays false while any tile is still loading
  const st = useScenarios.getState();
  const cmp = st.compare;
  const shown = cmp ? (cmp.mode === 'a' ? cmp.a : cmp.mode === 'b' ? cmp.b : null) : st.activeId && st.visible[st.activeId] ? st.activeId : null;
  for (const s of st.list) {
    if (!s.result && !map.getSource(`sc-${s.id}`)) continue;
    ensureLayers(map, s.id, scenarioFeatures(d, s.result), s.result);
    const on = s.id === shown && !!s.result;
    const op = st.opacity[s.id] ?? 1;
    for (const l of ids(s.id)) {
      setVis(map, l, on);
      const t = map.getLayer(l)?.type;
      const prop = t === 'fill' ? 'fill-opacity' : t === 'line' ? 'line-opacity' : t === 'circle' ? 'circle-opacity' : t === 'symbol' ? 'text-opacity' : null;
      if (prop) map.setPaintProperty(l, prop, (t === 'fill' ? (isHyd(s.result) ? 0.12 : 0.3) : 1) * op);
    }
  }
  const consumersOn = ensureConsumers(map, shown ? byId(shown) : null);
  for (const l of ['sc-consumers-circle', 'sc-consumers-count']) setVis(map, l, !!shown && consumersOn);
  // the study's own matrícula layer would cover the impact layer with the same properties: hidden while a scenario is shown
  const dsId = `${currentSystem()}-ruas`;
  const studyDs = useWorkspace.getState().datasets.find((x) => x.id === dsId);
  if (shown && consumersOn) mapRef.hiddenDatasets.add(dsId);
  else mapRef.hiddenDatasets.delete(dsId);
  for (const l of map.getStyle().layers) if (l.id.startsWith(`ds-${dsId}-`)) setVis(map, l.id, !(shown && consumersOn) && studyDs?.visible !== false);
  if (cmp) ensureDiff(map, d, cmp);
  for (const l of ['sc-diff-fill', 'sc-diff-line', 'sc-diff-label']) setVis(map, l, !!cmp && cmp.mode === 'diff');
  // the registered (cadastro) drawing of the study stays under a result, without its fill competing with it
  const anyResult = !!shown || (!!cmp && cmp.mode === 'diff');
  for (const l of ['w-study-fill', 'w-study-line', 'w-study-sector-label', 'w-study-label']) if (map.getLayer(l)) map.setLayoutProperty(l, 'visibility', anyResult ? 'none' : 'visible');
  // a hydraulic result draws its own copy of the network: the plain network layer would only repeat it underneath
  const hydShown = !!shown && isHyd(byId(shown)?.result);
  for (const l of hydLayerIds('w-hyd')) if (map.getLayer(l) && hydShown) map.setLayoutProperty(l, 'visibility', 'none');
  if (shown && scenarioLayerIds[shown]) scenarioLayerIds[shown] = [...ids(shown), 'sc-consumers-circle', 'sc-consumers-count'];
  if (cmp?.mode === 'diff') scenarioLayerIds.__diff = ['sc-diff-fill', 'sc-diff-line', 'sc-diff-label'];
  import('../map/layerTree').then((m) => m.applyOrder(map));
}

// the timeline and the colouring only redraw the stored hourly results (no new run)
useHyd.subscribe((x, p) => {
  if (x.hour !== p.hour || x.nodeBy !== p.nodeBy || x.linkBy !== p.linkBy || x.limits !== p.limits || x.consumersAtHour !== p.consumersAtHour) renderScenarios();
});
// drawn as soon as both the map and the study are there (either can arrive after the scenarios on start-up)
useStudy.subscribe((x, p) => x.data !== p.data && renderScenarios());
useUI.subscribe((x, p) => x.mapReady && !p.mapReady && renderScenarios());
