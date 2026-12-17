/**
 * Simulation on the map, as one more client of the public API (/api/v1). The project, its working input and its runs live
 * on the server; here there is only what is on screen. Reading, moving in time, comparing and exporting never start a run.
 */
import { create } from 'zustand';
import { api, API_URL, ApiError } from '../lib/api';
import { confirmAction, toast, useUI } from '../store';

export type Field = 'status' | 'diameter_mm' | 'roughness' | 'head_m' | 'init_level_m' | 'demand_ls';
export interface Change { element_kind: 'node' | 'link'; element_id: string; field: Field; value: number }
export interface Simulation {
  duration_s: number; hydraulic_step_s: number; output_interval_s: number; pattern_step_s?: number | null; demand_multiplier?: number | null; demand_model?: 'DDA' | 'PDA' | null;
  minimum_pressure_mca?: number | null; required_pressure_mca?: number | null; pressure_exponent?: number | null; mass_balance_tolerance_pct?: number; pump_efficiency_pct?: number | null; exchange_step_s?: number | null;
}
export type Use = 'process' | 'export' | 'loss';
export interface WaterUse { use: Use; kind: string; node_id?: string | null; category?: string | null }
/** One value by day of the run, or a constant one, with the origin of the data. */
export interface Daily { values: number[]; kind: string }
export interface Source {
  /** node_id and intake_link: coupled to the network. id: outside it, only with transfers and its own uses. */
  node_id?: string | null; intake_link?: string | null; id?: string | null; name?: string | null;
  level_volume: [number, number][]; capacity_hm3: number; initial_volume_hm3: number; dead_volume_hm3?: number; min_operable_volume_hm3?: number; inflow_m3s: Daily; evaporation_mm_day: Daily;
  rain_mm_day?: Daily | null; release_m3s?: Daily | null; extra_loss?: { m3s: Daily; reason: string } | null; license_ls?: number | null; intake_periods?: DateRange[];
  limits?: { below_hm3: number; max_ls: number }[]; head_follows_level?: boolean; other_use?: { name: string; demand_m3s: Daily; min_volume_hm3?: number; priority: 'before_supply' | 'after_supply' } | null;
}
export interface DateRange { since: string; until?: string | null }
export interface Transfer {
  id: string; name?: string | null; from_source: string; to_source: string; capacity_ls: number; pump_capacity_ls?: number | null; hours_per_day?: number; stage?: 'existing' | 'planned'; periods?: DateRange[];
  from_min_volume_hm3?: number; to_below_hm3?: number | null; loss_pct?: number; loss_kind?: string | null; travel_days?: number; priority?: 'before_supply' | 'after_supply';
}
/** Daily values; null is a day without reading, filled only as `gaps` says. */
export interface Readings { values: (number | null)[]; kind: string; gaps?: 'refuse' | 'hold' | 'interpolate'; reference?: unknown }
export interface Structure {
  name: string; type: 'fixed' | 'floating'; capacity_ls: number; stage?: 'existing' | 'planned'; periods?: DateRange[]; min_level_m?: number | null; mouth_m?: number | null; min_submergence_m?: number | null; pump_axis_m?: number | null;
  max_suction_lift_m?: number | null; bed_m?: number | null; min_depth_m?: number | null; limits_kind?: string | null; limits_range_m?: number | null; restart_margin_m?: number; capacity_by_level?: [number, number][];
}
export interface Stop { cause: 'maintenance' | 'energy' | 'quality' | 'other'; periods: DateRange[]; max_ls?: number; note?: string | null }
export interface River {
  node_id: string; intake_link: string; name?: string | null; station?: string | null; at_intake: boolean; to_intake?: { flow_factor?: number | null; level_offset_m?: number | null; kind: string; reason: string } | null;
  flow_m3s?: Readings | null; gauge_m?: Readings | null; gauge_zero_m?: number | null; datum?: string | null; rating?: { points: [number, number][]; outside?: 'refuse' | 'extrapolate'; reference?: unknown } | null; bed_m?: number | null;
  remaining_m3s: Daily; max_share_pct?: number | null; upstream?: string[]; other_use?: { name: string; demand_m3s: Daily; priority: 'before_supply' | 'after_supply' } | null; license_ls?: number | null; plant_limit_ls?: Daily | null;
  limits?: { below_m3s: number; max_ls: number }[]; stops?: Stop[]; structures?: Structure[]; head_follows_level?: boolean;
}
export interface Well { node_id: string; intake_link: string; name?: string | null; sustainable_ls: Daily; stage?: 'existing' | 'planned'; periods?: DateRange[]; reference?: unknown }
/** What the network is, said by whoever made it. */
export interface Fidelity {
  representation: 'network' | 'skeleton' | 'sectors'; calibration: 'none' | 'partial' | 'calibrated'; reference?: { dataset: string; origin: string; kind: string; reference_date?: string | null } | null; hypotheses?: string[];
}
export interface Input {
  schema_version: '1.0'; project_id: string; system_id: string; model_revision: string; scenario_id: string; start: string; crs: string | null;
  network: { format: 'structured' | 'epanet-inp'; [k: string]: unknown }; simulation: Simulation; changes: Change[]; provenance: { dataset: string; origin: string; kind: string }[]; source_map: unknown[];
  water_uses?: WaterUse[]; sectors?: { id: string; name?: string | null; nodes: string[] }[]; sources?: Source[]; transfers?: Transfer[]; rivers?: River[]; wells?: Well[]; fidelity?: Fidelity | null;
}
export interface Issue { severity: 'error' | 'warning'; code: string; message: string; element_id?: string | null; field?: string | null }
export interface SimElement { id: string; type: string; attributes: Record<string, number>; coordinates?: [number, number] | null; from_node?: string; to_node?: string; vertices?: [number, number][] }
export interface Elements {
  crs: string | null; nodes: SimElement[]; links: SimElement[];
  sources?: { id: string; name: string; in_network: boolean; attributes: Record<string, number> }[]; transfers?: { id: string; name: string; from_source: string; to_source: string; stage: string }[];
  rivers?: { id: string; name: string; structures: { name: string; type: string; capacity_ls: number; required_level_m: number | null; condition: string | null; limits_range_m: number | null }[] }[]; wells?: { id: string; name: string; stage: string }[];
}
export interface ProjectInfo { project_id: string; name: string; has_model: number | boolean; runs: number | null; last_run_at: string | null }
export interface Project { project_id: string; name: string; input: Input | null; input_hash: string | null; issues: Issue[]; elements: Elements | null }
export interface Run {
  run_id: string; scenario_id: string; model_revision: string; input_hash: string; state: 'queued' | 'running' | 'completed' | 'cancelled' | 'failed'; created_at: string; start: string;
  duration_s: number; interval_s: number; partial: boolean; last_confirmed_at: string | null; last_valid_at: string | null; warnings: Issue[] | null; errors: Issue[] | null;
  totals: { residual_m3: number; intervals_outside_tolerance: number; intervals_unbalanced?: number; source_days_unmatched?: number } | null;
  engine: { engine: string; version: string; settings: { demand_model: string; exchange_step_s?: number }; source_engine?: { engine: string; version: string } } | null;
  fidelity?: Fidelity | null; variables: string[] | null; water_uses: Partial<Record<Use, string[]>>; sectors: { id: string; name: string }[];
}
export type Period = 'total' | 'day' | 'week' | 'month';
export type Indicator = 'stored_volume' | 'withdrawn_volume' | 'process_volume' | 'treated_volume' | 'export_volume' | 'loss_volume' | 'requested_volume' | 'served_volume' | 'deficit_volume' | 'service'
  | 'source_volume' | 'source_inflow_volume' | 'source_evaporation_volume' | 'source_spill_volume' | 'source_other_served_volume' | 'source_other_deficit_volume' | 'source_transferred_volume' | 'river_supply_volume' | 'river_downstream_volume' | 'river_below_remaining' | 'well_supply_volume' | 'pump_energy' | 'minimum_pressure' | 'interruption' | 'longest_interruption' | 'full_interruption';
export interface Balance { withdrawn_m3: number; delivered_m3: number; emitters_m3: number; storage_change_m3: number; residual_m3: number; residual_pct: number; intervals: number; intervals_outside_tolerance: number; tolerance_pct: number }
export type SourceTerm = 'initial_m3' | 'inflow_m3' | 'rain_m3' | 'transfer_in_m3' | 'evaporation_m3' | 'extra_loss_m3' | 'spill_m3' | 'supply_m3' | 'release_m3' | 'other_m3' | 'transfer_out_m3' | 'final_m3' | 'useful_m3' | 'operable_m3' | 'withdrawn_m3' | 'gap_m3';
/** useful_m3 and operable_m3 are absent in results saved before there were transfers. */
export type SourceBalance = Partial<Record<SourceTerm, number | null>> & { id?: string; name?: string };
export interface TransferBalance { id: string; name: string; sent_m3: number; loss_m3: number; received_m3: number; transit_initial_m3: number; transit_final_m3: number }
/** Everything that enters and leaves the whole system; what the network takes from a lake is internal. */
export type SystemTerm = 'inflow_m3' | 'rain_m3' | 'river_m3' | 'well_m3' | 'fixed_level_m3' | 'evaporation_m3' | 'extra_loss_m3' | 'spill_m3' | 'release_m3' | 'other_m3' | 'transfer_loss_m3' | 'delivered_m3' | 'emitters_m3'
  | 'source_change_m3' | 'transit_change_m3' | 'tank_change_m3' | 'residual_m3' | 'residual_pct';
export type SystemBalance = Record<SystemTerm, number | null>;
export interface RiverBalance {
  id: string; name: string; flow_m3: number; upstream_m3: number; other_requested_m3: number; other_served_m3: number; supply_m3: number; remaining_requested_m3: number; downstream_m3: number;
  restriction_days: Record<string, number>; uncertain_days: number; minimum_margin_m: number | null;
}
export interface WellBalance { id: string; name: string; sustainable_m3: number; supply_m3: number; stopped_days: number }
export interface SummaryRow extends Record<Indicator, number | null> {
  since: string; until: string; hours: number; minimum_pressure_at: { element_id: string; simulated_at: string } | null; longest_interruption_at: string | null; interrupted_nodes: number | null; demand_nodes: number; balance: Balance | null; source_balance: SourceBalance | null; system_balance: SystemBalance | null; sources: SourceBalance[]; transfers: TransferBalance[]; rivers: RiverBalance[]; wells: WellBalance[];
}
export interface Summary { interruption_fraction: number; resolution_s: number; rows: SummaryRow[] }
export interface CompareSummary {
  warnings: string[]; input_differences: { field: string; base: unknown; alternative: unknown }[];
  rows: { since: string; until: string; aligned: boolean; values: Record<Indicator, { base: number | null; alternative: number | null; difference: number | null }>; balance: { base: Balance | null; alternative: Balance | null }; source_balance: { base: SourceBalance | null; alternative: SourceBalance | null }; system_balance: { base: SystemBalance | null; alternative: SystemBalance | null };
    sources: { base: SourceBalance[] | null; alternative: SourceBalance[] | null }; transfers: { base: TransferBalance[] | null; alternative: TransferBalance[] | null };
    rivers: { base: RiverBalance[] | null; alternative: RiverBalance[] | null }; wells: { base: WellBalance[] | null; alternative: WellBalance[] | null } }[];
}
export interface Value { element_kind: 'node' | 'link'; element_id: string; variable: string; value: number | null; quality: string }
export interface System { id: string; assets: number; synthetic: boolean; models: number; scenarios: number }

export const VARIABLES = {
  pressure: { kind: 'node', label: 'Pressão', unit: 'mca', d: 1 }, demand_deficit: { kind: 'node', label: 'Déficit', unit: 'L/s', d: 2 }, demand_served: { kind: 'node', label: 'Vazão entregue', unit: 'L/s', d: 2 },
  flow: { kind: 'link', label: 'Vazão', unit: 'L/s', d: 1 }, velocity: { kind: 'link', label: 'Velocidade', unit: 'm/s', d: 2 }, status: { kind: 'link', label: 'Situação', unit: '', d: 0 },
} as const;
export type MapVariable = keyof typeof VARIABLES;

interface SimState {
  project: Project | null;
  /** the input as edited here; saved with the project */
  saving: boolean;
  issues: Issue[]; // errors of an edit the server refused
  runs: Run[];
  activeId: string | null;
  baseId: string | null;
  altId: string | null;
  elements: Elements | null; // of the active run or, without one, of the working input
  at: number; // ms, simulated instant on screen
  values: Value[];
  nodeVar: MapVariable;
  linkVar: MapVariable;
  onMap: boolean;
  /** a scenario of the register is on the map in its place */
  covered: boolean;
  selected: { kind: 'node' | 'link'; id: string } | null;
  period: Period;
  sector: string; // '' = the whole system
  tab: 'resultados' | 'comparacao';
  dock: boolean;
  starting: boolean;
}
const NONE = { project: null, saving: false, issues: [], runs: [], activeId: null, baseId: null, altId: null, elements: null, at: 0, values: [], selected: null, starting: false, sector: '' };
export const useSim = create<SimState>()(() => ({ ...NONE, nodeVar: 'pressure', linkVar: 'flow', onMap: true, covered: false, period: 'day', tab: 'resultados', dock: true }));
const set = useSim.setState;
const get = useSim.getState;

// ------------------------------------------------------------------ the project remembered in this browser

const KEY = 'ybygis-project';
const BASE_KEY = (p: string) => `ybygis-base:${p}`;
export const lastProject = () => localStorage.getItem(KEY);
export const rememberProject = (id: string | null) => (id ? localStorage.setItem(KEY, id) : localStorage.removeItem(KEY));

const url = (path = '', p = get().project?.project_id) => `/v1/projects/${encodeURIComponent(p ?? '')}${path}`;
export const activeRun = (s = get()) => s.runs.find((r) => r.run_id === s.activeId) ?? null;
export const ms = (iso: string) => new Date(iso).getTime();
/** Instants already on disk: the start, then one by output interval up to the last confirmed. */
export const lastMs = (r: Run) => (r.last_confirmed_at ? ms(r.last_confirmed_at) : ms(r.start));
const offsetMin = (iso: string) => { const m = /([+-])(\d\d):(\d\d)$/.exec(iso); return m ? (m[1] === '-' ? -1 : 1) * (+m[2] * 60 + +m[3]) : 0; };
/** Simulated time in the time zone of the model, whatever the zone of the browser. */
export const fmtAt = (t: number, start: string, time = true) =>
  new Date(t + offsetMin(start) * 60000).toLocaleString('pt-BR', { timeZone: 'UTC', day: '2-digit', month: '2-digit', year: 'numeric', ...(time ? { hour: '2-digit', minute: '2-digit' } : {}) });

// ------------------------------------------------------------------ open, create, save

let engine: Promise<{ source_engine?: { available: boolean } }> | undefined;
/** What this server can calculate; asked once. */
export const getEngine = () => (engine ??= api<{ source_engine?: { available: boolean } }>('/v1/engine').catch((e) => { engine = undefined; throw e; }));
export const listProjects = () => api<ProjectInfo[]>('/v1/projects');
export const listSystems = () => api<System[]>('/system', { timeout: 8000 }).catch(() => [] as System[]); // without PostGIS there are only engine projects

/** Opens the project with its last run on screen. Returns false when the engine does not know it. Nothing is calculated. */
export async function openProject(id: string): Promise<boolean> {
  stopFollowing();
  set(NONE);
  let project: Project;
  try {
    project = await api<Project>(url('', id));
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return false;
    throw e;
  }
  const runs = await api<Run[]>(url('/runs', id));
  const base = localStorage.getItem(BASE_KEY(id));
  set({ project, runs, elements: project.elements, baseId: runs.some((r) => r.run_id === base) ? base : null });
  const last = runs.find((r) => r.last_confirmed_at && r.input_hash === project.input_hash) ?? runs.find((r) => r.last_confirmed_at) ?? runs[0];
  if (last) await showRun(last.run_id);
  return true;
}
export const closeProject = () => (stopFollowing(), set(NONE));

export async function saveProject(id: string, name: string, input?: Input, isNew = false) {
  return api<Project>(url('', id), { method: 'PUT', json: { name, ...(input ? { input } : {}), new: isNew }, timeout: 60000 });
}

let saves: Promise<unknown> = Promise.resolve();
/** Edits the working input. The server validates it: an edit it refuses stays out and its errors are shown. */
export function edit(patch: Partial<Input>) {
  saves = saves.then(async () => {
    const p = get().project;
    if (!p?.input) return;
    set({ saving: true });
    try {
      const project = await saveProject(p.project_id, p.name, { ...p.input, ...patch });
      if (get().project?.project_id !== project.project_id) return;
      set({ project, issues: [], ...(get().activeId ? {} : { elements: project.elements }) });
    } catch (e) {
      const d = (e as ApiError).detail as { issues?: Issue[] } | undefined;
      set({ issues: d?.issues?.length ? d.issues : [{ severity: 'error', code: 'refused', message: (e as Error).message }] });
      set((s) => ({ project: s.project && { ...s.project } })); // fields go back to the saved value
    } finally {
      set({ saving: false });
    }
  });
  return saves;
}
export const editSimulation = (patch: Partial<Simulation>) => edit({ simulation: { ...get().project!.input!.simulation, ...patch } });
export function setCondition(c: Change | null, remove?: Change) {
  const same = (a: Change, b: Change) => a.element_kind === b.element_kind && a.element_id === b.element_id && a.field === b.field;
  const now = get().project!.input!.changes ?? [];
  const out = c ?? remove!;
  return edit({ changes: [...now.filter((x) => !same(x, out)), ...(c ? [c] : [])] });
}

/** What the demand of a node is for; null = consumption. */
export function setUse(node: string, use: Use | null, kind = 'declarado') {
  const now = get().project!.input!.water_uses ?? [];
  return edit({ water_uses: [...now.filter((x) => x.node_id !== node), ...(use ? [{ use, kind, node_id: node }] : [])] });
}

// ------------------------------------------------------------------ runs

/** Runs the working input. The same input is never calculated twice: its finished run comes back to the screen. */
export async function execute() {
  await saves;
  const { project, runs, baseId } = get();
  if (!project?.input || get().issues.length || get().starting) return;
  set({ starting: true });
  try {
    const failed = runs.filter((r) => r.input_hash === project.input_hash && (r.state === 'failed' || r.state === 'cancelled')).length;
    const run = await api<Run>(url('/runs'), { method: 'POST', json: project.input, headers: { 'Idempotency-Key': `web:${project.input_hash}:${failed}` }, timeout: 60000 });
    const known = get().runs.some((r) => r.run_id === run.run_id);
    if (known) toast('Estas entradas já foram calculadas: exibindo a execução existente.');
    else set((s) => ({ runs: [run, ...s.runs] }));
    if (baseId && baseId !== run.run_id) set({ altId: run.run_id, tab: 'comparacao' });
    set({ dock: true });
    await showRun(run.run_id);
  } catch (e) {
    const d = (e as ApiError).detail as { issues?: Issue[] } | undefined;
    if (d?.issues?.length) set({ issues: d.issues });
    toast((e as Error).message, 'erro');
  } finally {
    set({ starting: false });
  }
}
export const cancelRun = (id: string) => api<Run>(url(`/runs/${id}/cancel`), { method: 'POST' }).then(putRun, (e: Error) => toast(e.message, 'erro'));
const putRun = (r: Run) => set((s) => ({ runs: s.runs.map((x) => (x.run_id === r.run_id ? r : x)) }));

let timer: number | undefined;
function stopFollowing() {
  clearTimeout(timer);
}
/** shortcut: asks for the state once a second; the API also has SSE (/stream) if the number of clients grows. */
function follow(id: string) {
  stopFollowing();
  const project = get().project?.project_id;
  const tick = async () => {
    const r = await api<Run>(url(`/runs/${id}`, project)).catch(() => null);
    if (get().project?.project_id !== project || get().activeId !== id) return;
    if (r) {
      const before = activeRun();
      const atEnd = !before || get().at >= lastMs(before); // keep the last instant on screen while it advances, unless the user went back in time
      putRun(r);
      if (!get().elements || before?.state === 'queued') await loadElements(id);
      if (atEnd || !get().values.length) goTo(lastMs(r));
    }
    if (!r || r.state === 'queued' || r.state === 'running') timer = window.setTimeout(tick, 1000);
  };
  timer = window.setTimeout(tick, 300);
}

async function loadElements(id: string) {
  const e = await api<Elements>(url(`/runs/${id}/map?crs=EPSG:4326`)).catch(() => null);
  if (e?.nodes.length && get().activeId === id) set({ elements: e });
}

/** Puts a saved run on the map, keeping the instant when it exists in both. */
export async function showRun(id: string) {
  const r = get().runs.find((x) => x.run_id === id);
  if (!r) return;
  const keep = get().at;
  set({ activeId: id, values: [] });
  if (r.state === 'queued' || r.state === 'running') follow(id);
  else stopFollowing();
  await loadElements(id);
  goTo(keep >= ms(r.start) && keep <= lastMs(r) ? keep : lastMs(r));
}

export function setBase(id: string | null) {
  const p = get().project;
  if (!p) return;
  if (id) localStorage.setItem(BASE_KEY(p.project_id), id);
  else localStorage.removeItem(BASE_KEY(p.project_id));
  set((s) => ({ baseId: id, altId: s.altId === id ? null : s.altId }));
}

/** Brings the inputs of a past run back to the editor (after confirming, since it replaces the current ones). */
export function reuseInput(id: string) {
  confirmAction('Usar as entradas desta execução', 'As entradas atuais do projeto serão substituídas pelas desta execução. As execuções salvas não mudam.', 'Substituir', () => {
    void api<Input>(url(`/runs/${id}/input`)).then((input) => edit(input), (e: Error) => toast(e.message, 'erro'));
  });
}

// ------------------------------------------------------------------ instant on screen

const cache = new Map<string, Value[]>();
let wanted = '';
/** Moves to the saved instant nearest to t. */
export function goTo(t: number) {
  const r = activeRun();
  if (!r) return;
  const a = ms(r.start);
  const step = r.interval_s * 1000;
  const at = Math.min(lastMs(r), a + Math.max(0, Math.round((t - a) / step)) * step);
  set({ at });
  if (!r.last_confirmed_at) return;
  const { nodeVar, linkVar } = get();
  const key = `${r.run_id}|${at}|${nodeVar}|${linkVar}`;
  wanted = key;
  const hit = cache.get(key);
  if (hit) return set({ values: hit });
  void (async () => {
    const out: Value[] = [];
    for (let offset: number | null = 0; offset != null; ) {
      const page: { values: Value[]; next_offset: number | null } = await api(url(`/runs/${r.run_id}/instant?at=${new Date(at).toISOString()}&variable=${nodeVar}&variable=${linkVar}&offset=${offset}&limit=50000`));
      out.push(...page.values);
      offset = page.next_offset;
    }
    if (cache.size > 300) cache.delete(cache.keys().next().value!);
    cache.set(key, out);
    if (wanted === key) set({ values: out });
  })().catch((e: Error) => wanted === key && toast(e.message, 'erro'));
}
export const setVariable = (k: 'nodeVar' | 'linkVar', v: MapVariable) => (set({ [k]: v }), goTo(get().at));

const part = (sector: string) => (sector ? `&sector=${encodeURIComponent(sector)}` : '');
export const getSummary = (id: string, period: Period, sector = '') => api<Summary>(url(`/runs/${id}/summary?period=${period}${part(sector)}`), { timeout: 60000 });
export const getComparison = (a: string, b: string, period: Period, sector = '') => api<CompareSummary>(url(`/compare/summary?base=${a}&alternative=${b}&period=${period}${part(sector)}`), { timeout: 60000 });
export interface Series { points: { simulated_at: string; value: number | null }[]; unit: string }
export const getSeries = (id: string, variable: string, element: string) => api<Series>(url(`/runs/${id}/series?variable=${variable}&element_id=${encodeURIComponent(element)}`));
/** Same run, variables and interval that are on screen. */
export const exportUrl = (id: string, variables: string[], since?: string, until?: string) =>
  `${API_URL}${url(`/runs/${id}/export.csv`)}?${new URLSearchParams([...variables.map((v) => ['variable', v]), ...(since ? [['since', since]] : []), ...(until ? [['until', until]] : [])])}`;

/** The panel of the run settings, beside the map. */
export const openSimulation = () => useUI.setState({ page: 'mapa', panel: 'analise', analysisTab: 'simulacao' });
