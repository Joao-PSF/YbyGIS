/**
 * Server sync. When the YbyGIS API is reachable, PostGIS holds zones, property bases (records), geographic
 * layers and the layer organisation; the browser keeps only metadata + UI preferences and asks the server for
 * what is on screen. When it is not reachable, the app keeps working on the browser copy (MVP 1 behaviour).
 */
import { get, set } from 'idb-keyval';
import type { FeatureCollection } from 'geojson';
import { toast, useUI, useWorkspace } from '../store';
import type { Dataset, GeoLayer, PropertyRecord, ServerZoneStats, Zone } from '../types';
import { api, ApiError } from './api';
import { demoDataset } from './demo';
import { zoneStats, type ZoneStats } from './geo';

type RemoteDataset = Omit<Dataset, 'records'> & { remote: NonNullable<Dataset['remote']> };
type RemoteLayer = Omit<GeoLayer, 'data' | 'remote'> & { features: number };
interface RemoteWorkspace {
  settings: { layerOrder?: string[]; zonesLayer?: { visible: boolean; opacity: number }; homeView?: { center: [number, number]; zoom: number } };
  zones: Zone[];
  datasets: RemoteDataset[];
  layers: RemoteLayer[];
}

const BACKUP_KEY = 'ybygis-backup-antes-do-servidor';
const CHUNK = 5000;
let applying = false; // writing server state into the store: do not echo it back
let started = false;

/** All writes go through one queue so a create always reaches the server before its updates. */
let queue: Promise<unknown> = Promise.resolve();
function enqueue(label: string, fn: () => Promise<unknown>) {
  queue = queue
    .then(() => (useUI.getState().server === 'online' && !useUI.getState().readOnly ? fn() : undefined)) // offline or read-only: the change stays pending here
    .catch((e: Error) => {
      if (e instanceof ApiError) toast(`Falha ao salvar no servidor (${label}): ${e.message}`, 'erro');
      else goOffline(e.message); // no connection: zones stay dirty, deletions pending, both sent on reconnect
    });
  return queue;
}
const timers = new Map<string, number>();
function debounce(key: string, fn: () => void, ms = 450) {
  clearTimeout(timers.get(key));
  timers.set(key, window.setTimeout(() => (timers.delete(key), fn()), ms));
}
const cancel = (key: string) => (clearTimeout(timers.get(key)), timers.delete(key));

type WS = ReturnType<typeof useWorkspace.getState>;
function applyFromServer(patch: Partial<WS> | ((s: WS) => Partial<WS>)) {
  applying = true;
  try {
    useWorkspace.setState(patch);
  } finally {
    applying = false;
  }
}

let connecting: Promise<void> | null = null;
/** Idempotent while running (StrictMode and hydration may call it twice). */
export function connect() {
  return (connecting ??= run().finally(() => (connecting = null)));
}

let retryMs = 5000;
let retryTimer: number | undefined;
/** While offline, try again with a growing delay (5 s up to 60 s); the browser's online event also retries. */
function scheduleReconnect() {
  clearTimeout(retryTimer);
  retryTimer = window.setTimeout(() => void connect(), retryMs);
  retryMs = Math.min(retryMs * 2, 60000);
}
if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') window.addEventListener('online', () => void connect());

function goOffline(reason: string) {
  const was = useUI.getState().server;
  useUI.setState({ server: 'offline' });
  scheduleReconnect();
  if (was !== 'offline')
    toast(`Servidor YbyGIS indisponível (${reason}). As alterações ficam neste navegador e são enviadas quando ele voltar.`, 'erro');
}

async function run() {
  if (useUI.getState().server !== 'offline') useUI.setState({ server: 'verificando' });
  try {
    const h = await api<{ database: boolean; writable?: boolean }>('/health', { timeout: 5000 });
    if (!h.database) throw new Error('banco indisponível');
    const readOnly = h.writable === false;
    if (readOnly && !useUI.getState().readOnly)
      toast('Servidor em modo somente leitura: suas alterações ficam apenas neste navegador.');
    useUI.setState({ readOnly });
    const remote = await api<RemoteWorkspace>('/workspace');
    if (!readOnly) await reconcile(remote);
    await adopt(await api<RemoteWorkspace>('/workspace'));
    useUI.setState({ server: 'online' });
    clearTimeout(retryTimer);
    retryMs = 5000;
    if (!started) watch();
    started = true;
    refreshStats();
  } catch (e) {
    const ws = useWorkspace.getState();
    if (!ws.seeded) {
      ws.addDataset(demoDataset());
      ws.set({ seeded: true });
    }
    if (useUI.getState().server === 'verificando' && !(ws.datasets.some((d) => d.remote) || ws.zones.length)) {
      useUI.setState({ server: 'offline' }); // first visit without a server: plain MVP 1 mode, no warning
      scheduleReconnect();
    } else goOffline((e as Error).message);
  }
}

/** Same content, same hash: recognises a base already uploaded from another browser origin. */
export function fingerprintOf(records: PropertyRecord[]): string {
  // cyrb53, enough to tell bases apart (not a security hash)
  let h1 = 0xdeadbeef ^ records.length;
  let h2 = 0x41c6ce57 ^ records.length;
  for (const r of records) {
    const s = `${r.matricula}|${r.lat ?? ''}|${r.lon ?? ''}|${r.cat};`;
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i);
      h1 = Math.imul(h1 ^ c, 2654435761);
      h2 = Math.imul(h2 ^ c, 1597334677);
    }
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return (h2 >>> 0).toString(16).padStart(8, '0') + (h1 >>> 0).toString(16).padStart(8, '0');
}

/**
 * Bring the server up to date with this browser: first the pending deletions, then the zones changed here,
 * then the bases and layers that exist only here (the first migration, or imports made offline).
 * Conflicts never lose data: the server copy is kept and a local edit becomes “(versão local)”.
 */
async function reconcile(remote: RemoteWorkspace) {
  const local = useWorkspace.getState();
  const empty = !remote.zones.length && !remote.datasets.length && !remote.layers.length;
  const localDatasets = local.datasets.filter((d) => !d.remote && d.records.length);
  const localLayers = local.geoLayers.filter((g) => !g.remote);
  if (empty && !local.seeded) {
    await uploadDataset(demoDataset());
    return;
  }
  if (localDatasets.length || localLayers.length) {
    // the browser copy is kept untouched under its own key before the records move to PostGIS
    if (!(await get(BACKUP_KEY))) await set(BACKUP_KEY, JSON.stringify({ savedAt: new Date().toISOString(), ...local.exportProject() }));
  }
  await flushDeletes();
  const onServer = new Set(remote.zones.map((z) => z.id));
  for (const z of useWorkspace.getState().zones) {
    if (z.dirty) await pushZone(z.id);
    // a copy from before revisions existed, unknown to the server: create it, unless the server deleted it
    else if (z.rev === undefined && !onServer.has(z.id)) await pushZone(z.id, true);
  }
  const known = new Set(remote.datasets.map((d) => d.id));
  const fingerprints = new Set(remote.datasets.map((d) => d.fingerprint).filter(Boolean));
  // every browser seeds its own copy of the synthetic base; the server keeps only one
  const hasExample = remote.datasets.some((d) => d.source === 'exemplo');
  for (const d of localDatasets) {
    if (d.source === 'exemplo' && hasExample) continue;
    const fp = fingerprintOf(d.records);
    if (!known.has(d.id) && fingerprints.has(fp)) continue; // the same base, uploaded from another origin
    await uploadDataset({ ...d, fingerprint: fp }, true); // a known id here means an interrupted upload: redo it
  }
  const knownLayers = new Set(remote.layers.map((l) => l.id));
  for (const g of localLayers) if (!knownLayers.has(g.id)) await uploadLayer(g);
  if (empty) await putSettings();
}

/** The server state becomes the browser state, except changes still waiting to be sent. */
async function adopt(remote: RemoteWorkspace) {
  const s = useWorkspace.getState();
  const gone = new Set(s.pendingDeletes.map((p) => p.id));
  const dirty = s.zones.filter((z) => z.dirty);
  const dirtyIds = new Set(dirty.map((z) => z.id));
  const layers = remote.layers.filter((l) => !gone.has(l.id));
  const data = await Promise.all(layers.map((l) => api<FeatureCollection>(`/layers/${l.id}/geojson`)));
  const geoLayers: GeoLayer[] = layers.map(({ features: _n, ...l }, i) => ({ ...l, data: data[i], remote: true }));
  const datasets = remote.datasets.filter((d) => !gone.has(d.id));
  const ids = ['zones', ...datasets.map((d) => d.id), ...geoLayers.map((g) => g.id)];
  const order = (remote.settings.layerOrder ?? s.layerOrder).filter((id) => ids.includes(id));
  applyFromServer({
    zones: [...remote.zones.filter((z) => !gone.has(z.id) && !dirtyIds.has(z.id)).map((z) => ({ ...z, dirty: false })), ...dirty],
    datasets: datasets.map((d) => ({ ...d, records: [] })),
    geoLayers,
    layerOrder: [...ids.filter((id) => !order.includes(id)), ...order],
    zonesLayer: remote.settings.zonesLayer ?? s.zonesLayer,
    homeView: remote.settings.homeView ?? s.homeView,
    seeded: true,
  });
}

/** Send one zone over the revision it was based on; a 409 becomes a kept conflict copy, never a silent loss. */
async function pushZone(id: string, legacy = false) {
  const z = useWorkspace.getState().zones.find((x) => x.id === id);
  if (!z || (!z.dirty && !legacy)) return;
  const { rev, dirty: _d, ...body } = z;
  let out: Zone;
  try {
    out = await api<Zone>(`/zones/${id}`, { method: 'PUT', json: { ...body, baseRev: rev ?? null } });
  } catch (e) {
    if (!(e instanceof ApiError && e.status === 409)) throw e;
    return resolveZoneConflict(z, e.detail as { reason: 'changed' | 'deleted'; zone?: Zone }, legacy);
  }
  applyFromServer((s) => ({
    // edited again while this write was in flight: keep it dirty, the next write goes over the new revision
    zones: s.zones.map((x) => (x.id !== id ? x : { ...x, rev: out.rev, dirty: x !== z })),
    // deleted while in flight: the deletion must name the revision just created
    pendingDeletes: s.pendingDeletes.map((p) => (p.kind === 'zone' && p.id === id ? { ...p, rev: out.rev } : p)),
  }));
}

/** Same drawn shape (coordinates compared to ~1 cm): a conflict that only touches name, colour or visibility. */
export function sameGeometry(a: Zone['geometry'], b: Zone['geometry'] | undefined) {
  if (!b) return false;
  const r = (g: Zone['geometry']) => JSON.stringify(g, (_k, v) => (typeof v === 'number' ? Math.round(v * 1e7) / 1e7 : v));
  return r(a) === r(b);
}

async function resolveZoneConflict(local: Zone, conflict: { reason: 'changed' | 'deleted'; zone?: Zone }, legacy: boolean) {
  applyFromServer((s) => ({
    zones: [...s.zones.filter((x) => x.id !== local.id), ...(conflict.zone ? [{ ...conflict.zone, dirty: false }] : [])],
  }));
  if (legacy) return; // a stale copy of a zone deleted on the server; nothing was edited here
  // same drawing and name on both sides, only visibility or colour differ (e.g. toggled in another window): these are
  // display settings, not content — keep the server version and say so, without a duplicate zone
  if (conflict.reason === 'changed' && conflict.zone && conflict.zone.name === local.name && sameGeometry(local.geometry, conflict.zone.geometry)) {
    if (conflict.zone.color !== local.color || conflict.zone.visible !== local.visible)
      toast(`“${local.name}” foi alterada em outra janela: a cor e a visibilidade do servidor foram mantidas.`);
    return;
  }
  const copy: Zone = { ...local, id: crypto.randomUUID(), name: `${local.name} (versão local)`, rev: undefined, dirty: true };
  applyFromServer((s) => ({ zones: [...s.zones, copy] }));
  toast(
    conflict.reason === 'changed'
      ? `“${local.name}” foi alterada no servidor. A versão do servidor foi mantida e a sua foi salva como “${copy.name}”.`
      : `“${local.name}” foi excluída no servidor. A sua edição foi preservada como “${copy.name}”.`,
    'erro',
  );
  await pushZone(copy.id);
}

const PATHS = { zone: 'zones', dataset: 'datasets', layer: 'layers' } as const;
/** Send the deletions made here. A zone changed on the server after the revision that was deleted is kept. */
async function flushDeletes() {
  for (const p of useWorkspace.getState().pendingDeletes) {
    const q = p.kind === 'zone' && p.rev !== undefined ? `?baseRev=${p.rev}` : '';
    try {
      await api(`/${PATHS[p.kind]}/${p.id}${q}`, { method: 'DELETE' });
    } catch (e) {
      if (!(e instanceof ApiError)) throw e; // no connection: stays pending
      const zone = (e.detail as { zone?: Zone } | undefined)?.zone;
      if (e.status === 409 && zone) {
        applyFromServer((s) => ({ zones: [...s.zones.filter((z) => z.id !== zone.id), { ...zone, dirty: false }] }));
        toast(`“${p.name}” foi alterada no servidor depois da exclusão e foi mantida. Exclua de novo se quiser.`, 'erro');
      } else if (e.status !== 404) throw e;
    }
    applyFromServer((s) => ({ pendingDeletes: s.pendingDeletes.filter((x) => !(x.kind === p.kind && x.id === p.id)) }));
  }
}

const putSettings = () => {
  const { layerOrder, zonesLayer, homeView } = useWorkspace.getState();
  return api('/workspace/settings', { method: 'PUT', json: { layerOrder, zonesLayer, homeView } });
};
const meta = (d: Dataset) => ({ name: d.name, origin: d.origin, visible: d.visible, opacity: d.opacity, colorMode: d.colorMode, color: d.color, scope: d.scope, display: d.display ?? 'agrupar' });

/** `overwrite`: a base with this id already on the server is replaced (project files, interrupted uploads). */
async function uploadDataset(d: Dataset, overwrite = false) {
  const { records, remote: _r, ...m } = d;
  const first = records.slice(0, CHUNK);
  let out: RemoteDataset;
  try {
    out = await api<RemoteDataset>('/datasets', { method: 'POST', json: { ...m, fingerprint: d.fingerprint ?? fingerprintOf(records), records: first }, timeout: 120000 });
  } catch (e) {
    if (!(overwrite && e instanceof ApiError && e.status === 409)) throw e;
    await api(`/datasets/${d.id}`, { method: 'PATCH', json: meta(d) });
    out = await api<RemoteDataset>(`/datasets/${d.id}/records`, { method: 'POST', json: { mode: 'replace', records: first, origin: d.origin }, timeout: 120000 });
  }
  for (let i = CHUNK; i < records.length; i += CHUNK)
    out = await api<RemoteDataset>(`/datasets/${d.id}/records`, { method: 'POST', json: { mode: 'merge', records: records.slice(i, i + CHUNK) }, timeout: 120000 });
  return out;
}

async function uploadLayer(g: GeoLayer) {
  const { data, remote: _r, ...m } = g;
  await api('/layers', { method: 'POST', json: { ...m, data }, timeout: 120000 });
}

function replaceDataset(out: RemoteDataset) {
  applyFromServer((s) => ({ datasets: s.datasets.map((d) => (d.id === out.id ? { ...d, ...out, records: [] } : d)) }));
}

/** Write-through: every workspace change made in the UI is mirrored to the server. */
function watch() {
  useWorkspace.subscribe((s, p) => {
    if (applying || useUI.getState().server !== 'online') return;
    if (s.zones !== p.zones) {
      const before = new Map(p.zones.map((z) => [z.id, z]));
      for (const z of s.zones)
        if (z.dirty && before.get(z.id) !== z)
          debounce(`z:${z.id}`, () => enqueue(z.name, () => pushZone(z.id).then(refreshStats)), before.has(z.id) ? 450 : 0);
    }
    if (s.pendingDeletes !== p.pendingDeletes && s.pendingDeletes.length) {
      for (const d of s.pendingDeletes) cancel(`${d.kind[0]}:${d.id}`);
      enqueue('exclusão', () => flushDeletes().then(refreshStats));
    }
    if (s.datasets !== p.datasets) {
      const before = new Map(p.datasets.map((d) => [d.id, d]));
      for (const d of s.datasets) {
        const prev = before.get(d.id);
        if (prev === d) continue;
        if (!d.remote && d.records.length && (!prev || prev.records !== d.records))
          enqueue(d.name, () => uploadDataset(d, true).then((out) => (replaceDataset(out), refreshStats())));
        else if (d.remote && prev && JSON.stringify(meta(prev)) !== JSON.stringify(meta(d)))
          debounce(`d:${d.id}`, () => enqueue(d.name, () => api<RemoteDataset>(`/datasets/${d.id}`, { method: 'PATCH', json: meta(d) })));
      }
    }
    if (s.geoLayers !== p.geoLayers) {
      const before = new Map(p.geoLayers.map((g) => [g.id, g]));
      for (const g of s.geoLayers) {
        const prev = before.get(g.id);
        if (prev === g) continue;
        if (!g.remote)
          enqueue(g.name, () =>
            uploadLayer(g).then(() => applyFromServer((st) => ({ geoLayers: st.geoLayers.map((x) => (x.id === g.id ? { ...x, remote: true } : x)) }))),
          );
        else if (prev)
          debounce(`l:${g.id}`, () =>
            enqueue(g.name, () => api(`/layers/${g.id}`, { method: 'PATCH', json: { name: g.name, visible: g.visible, opacity: g.opacity, color: g.color } })),
          );
      }
    }
    if (s.layerOrder !== p.layerOrder || s.zonesLayer !== p.zonesLayer || s.homeView !== p.homeView)
      debounce('settings', () => enqueue('organização das camadas', putSettings));
  });
}

/** Import into an existing server base: replace it, or upsert by matrícula (atualizar). */
export function writeRecords(id: string, mode: 'substituir' | 'atualizar', records: PropertyRecord[], origin: string) {
  return enqueue('importação', async () => {
    // the base must still be the revision this browser shows, else another tab or origin changed it meanwhile
    let out = useWorkspace.getState().datasets.find((d) => d.id === id) as RemoteDataset | undefined;
    for (let i = 0; i < Math.max(records.length, 1); i += CHUNK) {
      const m = mode === 'substituir' && i === 0 ? 'replace' : 'merge';
      const json = { mode: m, records: records.slice(i, i + CHUNK), origin, baseRev: out?.remote?.rev };
      try {
        out = await api<RemoteDataset>(`/datasets/${id}/records`, { method: 'POST', json, timeout: 120000 });
      } catch (e) {
        const current = (e as ApiError).detail as { dataset?: RemoteDataset } | undefined;
        if (current?.dataset) replaceDataset(current.dataset);
        throw e;
      }
    }
    if (out) replaceDataset(out);
    refreshStats();
  });
}

/** Every record of a server base, for explicit exports only (the map never needs them all). */
export async function fetchAllRecords(id: string): Promise<PropertyRecord[]> {
  const out: PropertyRecord[] = [];
  for (let offset = 0; ; offset += 20000) {
    const page = await api<PropertyRecord[]>(`/datasets/${id}/records?limit=20000&offset=${offset}`, { timeout: 120000 });
    out.push(...page);
    if (page.length < 20000) return out;
  }
}

export function refreshStats() {
  debounce('stats', async () => {
    if (useUI.getState().server !== 'online') return;
    try {
      useUI.setState({ zoneStats: await api<Record<string, ServerZoneStats>>('/zones/stats') });
    } catch {
      /* keep the last known values; the panel shows them until the next change */
    }
  }, 250);
}

/** Zone indicators from the server when the bases live there, else computed in the browser. */
export function statsFor(zone: Zone, datasets: Dataset[], server: Record<string, ServerZoneStats> | null): ZoneStats | null {
  if (!datasets.some((d) => d.remote)) return zoneStats(zone, datasets);
  const st = server?.[zone.id];
  if (!st) return null;
  return { ...st, byCat: st.byCat as ZoneStats['byCat'], items: [] } as ZoneStats;
}

export async function readBackup(): Promise<string | undefined> {
  return get(BACKUP_KEY);
}
