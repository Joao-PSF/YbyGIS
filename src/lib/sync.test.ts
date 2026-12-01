import { beforeEach, describe, expect, it, vi } from 'vitest';

// browser globals the store and API client read at import time
vi.hoisted(() => {
  Object.assign(globalThis, { location: new URL('http://localhost:5173/'), window: globalThis });
});
const idb = vi.hoisted(() => new Map<string, unknown>());
vi.mock('idb-keyval', () => ({
  get: async (k: string) => idb.get(k),
  set: async (k: string, v: unknown) => void idb.set(k, v),
  del: async (k: string) => void idb.delete(k),
}));

import { useUI, useWorkspace } from '../store';
import { connect, fingerprintOf, statsFor } from './sync';
import { DEMO_ID, demoDataset } from './demo';
import type { Dataset, PropertyRecord, Zone } from '../types';

type ServerDataset = Omit<Dataset, 'records'> & { records: PropertyRecord[] };
/** A tiny in-memory stand-in for the YbyGIS API, with the same revision rules as backend/app/data.py. */
let server: { up: boolean; writable?: boolean; zones: Zone[]; tombstones: Set<string>; datasets: ServerDataset[]; calls: string[] };

const json = (data: unknown, status = 200) => new Response(status === 204 ? null : JSON.stringify(data), { status });
const meta = ({ records, ...d }: ServerDataset) => ({ ...d, remote: { count: records.length, noGeo: 0, rev: 1 } });
const same = (a: Zone, b: Zone) => a.name === b.name && a.color === b.color && JSON.stringify(a.geometry) === JSON.stringify(b.geometry);

async function fakeFetch(input: string, init: RequestInit = {}) {
  const url = new URL(input);
  const path = url.pathname.replace(/^\/api/, '');
  const method = init.method ?? 'GET';
  server.calls.push(`${method} ${path}`);
  if (!server.up) throw new TypeError('Failed to fetch');
  const body = init.body ? JSON.parse(String(init.body)) : undefined;
  if (path === '/health') return json({ database: true, writable: server.writable ?? true });
  if (path === '/workspace') return json({ settings: {}, zones: server.zones, datasets: server.datasets.map(meta), layers: [] });
  if (path === '/zones/stats') return json({});
  if (path === '/workspace/settings') return json(body);
  let m = /^\/zones\/(.+)$/.exec(path);
  if (m) {
    const id = m[1];
    const cur = server.zones.find((z) => z.id === id);
    if (method === 'PUT') {
      const { baseRev, ...z } = body as Zone & { baseRev: number | null };
      if (!cur && server.tombstones.has(id)) return json({ detail: { reason: 'deleted', message: 'excluída' } }, 409);
      if (cur && baseRev !== cur.rev) {
        if (same(cur, z)) return json(cur);
        return json({ detail: { reason: 'changed', message: 'alterada', zone: cur } }, 409);
      }
      const saved = { ...z, rev: (cur?.rev ?? 0) + 1 };
      server.zones = [...server.zones.filter((x) => x.id !== id), saved];
      return json(saved);
    }
    if (method === 'DELETE') {
      const base = url.searchParams.get('baseRev');
      if (!cur) return json(null, 204);
      if (base !== null && Number(base) !== cur.rev) return json({ detail: { reason: 'changed', message: 'alterada', zone: cur } }, 409);
      server.zones = server.zones.filter((x) => x.id !== id);
      server.tombstones.add(id);
      return json(null, 204);
    }
  }
  if (path === '/datasets' && method === 'POST') {
    if (server.datasets.some((d) => d.id === body.id)) return json({ detail: 'Já existe uma base com este id.' }, 409);
    server.datasets.push(body);
    return json(meta(body), 201);
  }
  m = /^\/datasets\/([^/]+)$/.exec(path);
  if (m && method === 'PATCH') return json(meta(server.datasets.find((d) => d.id === m![1])!));
  if (m && method === 'DELETE') {
    server.datasets = server.datasets.filter((d) => d.id !== m![1]);
    return json(null, 204);
  }
  m = /^\/datasets\/([^/]+)\/records$/.exec(path);
  if (m) {
    const ds = server.datasets.find((d) => d.id === m![1])!;
    ds.records = body.mode === 'replace' ? body.records : [...ds.records, ...body.records];
    return json(meta(ds));
  }
  return json({ detail: `rota não simulada: ${method} ${path}` }, 404);
}

const rec = (m: string): PropertyRecord => ({ matricula: m, lat: -2.51, lon: -44.25, cat: 'RESIDENCIAL' });
const square = { type: 'Polygon' as const, coordinates: [[[-44.26, -2.52], [-44.24, -2.52], [-44.24, -2.5], [-44.26, -2.5], [-44.26, -2.52]]] };
const zone = (id: string, extra: Partial<Zone> = {}): Zone => ({
  id,
  name: id,
  color: '#3b82f6',
  visible: true,
  version: 1,
  createdAt: '2026-11-01T00:00:00Z',
  updatedAt: '2026-11-01T00:00:00Z',
  geometry: square,
  ...extra,
});
const dataset = (id: string, source: Dataset['source'], records: PropertyRecord[]): Dataset => ({
  id,
  name: id,
  source,
  importedAt: '2026-11-01T00:00:00Z',
  updatedAt: '2026-11-01T00:00:00Z',
  records,
  visible: true,
  opacity: 1,
  colorMode: 'categoria',
  color: '#2f7cf6',
  scope: 'mapa',
});
const names = () => useWorkspace.getState().zones.map((z) => z.name).sort();
const goOffline = () => {
  server.up = false;
  useUI.setState({ server: 'offline' });
};
/** A browser restart: the persisted workspace stays, the UI state starts over. */
const restart = () => useUI.setState({ server: 'verificando', readOnly: false, zoneStats: null });

beforeEach(() => {
  idb.clear();
  server = { up: true, zones: [], tombstones: new Set(), datasets: [], calls: [] };
  vi.stubGlobal('fetch', vi.fn(fakeFetch));
  restart();
  useWorkspace.setState({ zones: [], datasets: [], geoLayers: [], layerOrder: ['zones'], seeded: true, pendingDeletes: [] });
});

describe('migration and duplicates', () => {
  it('migrates a browser project to an empty server, keeping a local backup', async () => {
    useWorkspace.setState({ zones: [zone('z1')], datasets: [dataset('d1', 'arquivo', [rec('1'), rec('2')])], layerOrder: ['d1', 'zones'] });
    await connect();
    expect(useUI.getState().server).toBe('online');
    expect(server.zones.map((z) => z.id)).toEqual(['z1']);
    expect(server.datasets[0].records.map((r) => r.matricula)).toEqual(['1', '2']);
    // the browser now keeps only metadata; the records live on the server
    const [d] = useWorkspace.getState().datasets;
    expect(d.records).toEqual([]);
    expect(d.remote?.count).toBe(2);
    expect(useWorkspace.getState().zones[0]).toMatchObject({ rev: 1, dirty: false });
    const backup = JSON.parse(String(idb.get('ybygis-backup-antes-do-servidor')));
    expect(backup.datasets[0].records).toHaveLength(2);
  });

  it('is idempotent: connecting again uploads nothing', async () => {
    useWorkspace.setState({ zones: [zone('z1')], datasets: [dataset('d1', 'arquivo', [rec('1')])] });
    await connect();
    server.calls = [];
    restart();
    await connect();
    expect(server.calls.filter((c) => !c.startsWith('GET'))).toEqual([]);
    expect(server.datasets).toHaveLength(1);
  });

  it('does not upload a second copy of the example base', async () => {
    server.datasets.push({ ...dataset('server-demo', 'exemplo', [rec('1')]) });
    useWorkspace.setState({ datasets: [dataset('local-demo', 'exemplo', [rec('1')])] });
    await connect();
    expect(server.calls).not.toContain('POST /datasets');
    expect(useWorkspace.getState().datasets.map((d) => d.id)).toEqual(['server-demo']);
  });

  it('gives the example base the same id in every browser', () => {
    expect(demoDataset().id).toBe(DEMO_ID);
    expect(fingerprintOf(demoDataset().records)).toBe(fingerprintOf(demoDataset().records));
  });

  it('recognises a base already uploaded from another browser origin by its content', async () => {
    const records = [rec('10'), rec('11')];
    server.datasets.push({ ...dataset('from-5173', 'arquivo', records), fingerprint: fingerprintOf(records) });
    useWorkspace.setState({ datasets: [dataset('from-4173', 'arquivo', records)] });
    await connect();
    expect(server.datasets.map((d) => d.id)).toEqual(['from-5173']);
    expect(useWorkspace.getState().datasets.map((d) => d.id)).toEqual(['from-5173']);
  });

  it('still uploads a different base that was imported on purpose', async () => {
    server.datasets.push({ ...dataset('a', 'arquivo', [rec('1')]), fingerprint: fingerprintOf([rec('1')]) });
    useWorkspace.setState({ datasets: [dataset('b', 'arquivo', [rec('1'), rec('2')])] });
    await connect();
    expect(server.datasets.map((d) => d.id).sort()).toEqual(['a', 'b']);
  });

  it('finishes an interrupted upload instead of leaving the base half sent', async () => {
    server.datasets.push({ ...dataset('d1', 'arquivo', [rec('1')]) }); // only the first chunk arrived
    useWorkspace.setState({ datasets: [dataset('d1', 'arquivo', [rec('1'), rec('2'), rec('3')])] });
    await connect();
    expect(server.datasets[0].records).toHaveLength(3);
  });

  it('does not bring back a zone deleted on the server from a stale origin', async () => {
    server.tombstones.add('old');
    useWorkspace.setState({ zones: [zone('old')] }); // a copy from before revisions, never edited here
    await connect();
    expect(server.zones).toEqual([]);
    expect(useWorkspace.getState().zones).toEqual([]);
  });
});

describe('zones online and offline', () => {
  it('keeps a zone created online after a restart, without duplicating it', async () => {
    await connect();
    const id = useWorkspace.getState().addZone(square);
    await vi.waitFor(() => expect(server.zones).toHaveLength(1), { timeout: 2000 });
    await vi.waitFor(() => expect(useWorkspace.getState().zones[0].dirty).toBe(false));
    restart();
    await connect();
    expect(server.zones.map((z) => z.id)).toEqual([id]);
    expect(useWorkspace.getState().zones).toHaveLength(1);
  });

  it('writes zone edits through to the server', async () => {
    await connect();
    useWorkspace.getState().addZone(square);
    await vi.waitFor(() => expect(server.zones).toHaveLength(1), { timeout: 2000 });
    const id = server.zones[0].id;
    useWorkspace.getState().updateZone(id, { name: 'Centro' });
    await vi.waitFor(() => expect(server.zones[0]).toMatchObject({ name: 'Centro', rev: 2 }), { timeout: 2000 });
  });

  it('sends a zone created offline when the server comes back', async () => {
    await connect();
    goOffline();
    useWorkspace.getState().addZone(square);
    expect(useWorkspace.getState().zones[0].dirty).toBe(true);
    server.up = true;
    await connect();
    expect(server.zones).toHaveLength(1);
    expect(useWorkspace.getState().zones[0]).toMatchObject({ rev: 1, dirty: false });
  });

  it('applies a deletion made offline instead of restoring the zone', async () => {
    server.zones = [{ ...zone('z1'), rev: 3 }];
    await connect();
    goOffline();
    useWorkspace.getState().removeZone('z1');
    expect(useWorkspace.getState().pendingDeletes).toEqual([{ kind: 'zone', id: 'z1', name: 'z1', rev: 3 }]);
    server.up = true;
    restart();
    await connect();
    expect(server.calls).toContain('DELETE /zones/z1');
    expect(server.zones).toEqual([]);
    expect(useWorkspace.getState().zones).toEqual([]);
    expect(useWorkspace.getState().pendingDeletes).toEqual([]);
  });

  it('keeps a zone deleted offline that was changed on the server meanwhile', async () => {
    server.zones = [{ ...zone('z1'), rev: 1 }];
    await connect();
    goOffline();
    useWorkspace.getState().removeZone('z1');
    server.zones = [{ ...zone('z1', { name: 'editada no servidor' }), rev: 2 }];
    server.up = true;
    await connect();
    expect(server.zones).toHaveLength(1);
    expect(names()).toEqual(['editada no servidor']);
    expect(useWorkspace.getState().pendingDeletes).toEqual([]);
    expect(useUI.getState().toast?.msg).toMatch(/foi mantida/);
  });

  it('sends an offline edit over the revision it was based on', async () => {
    server.zones = [{ ...zone('z1'), rev: 1 }];
    await connect();
    goOffline();
    useWorkspace.getState().updateZone('z1', { name: 'editada offline' });
    server.up = true;
    await connect();
    expect(server.zones[0]).toMatchObject({ name: 'editada offline', rev: 2 });
    expect(names()).toEqual(['editada offline']);
  });

  it('keeps both versions when the same zone changed here and on the server', async () => {
    server.zones = [{ ...zone('z1'), rev: 1 }];
    await connect();
    goOffline();
    useWorkspace.getState().updateZone('z1', { name: 'minha edição' });
    server.zones = [{ ...zone('z1', { name: 'edição do servidor' }), rev: 2 }];
    server.up = true;
    await connect();
    expect(server.zones.map((z) => z.name).sort()).toEqual(['edição do servidor', 'minha edição (versão local)']);
    expect(names()).toEqual(['edição do servidor', 'minha edição (versão local)']);
    expect(useWorkspace.getState().zones.every((z) => !z.dirty)).toBe(true);
  });

  it('does not duplicate a zone when only its visibility conflicts with another window', async () => {
    server.zones = [{ ...zone('z1'), rev: 1 }];
    await connect();
    goOffline();
    useWorkspace.getState().updateZone('z1', { visible: false });
    server.zones = [{ ...zone('z1', { color: '#ff0000' }), rev: 2 }]; // another window changed the colour meanwhile
    server.up = true;
    await connect();
    expect(server.zones).toHaveLength(1);
    expect(useWorkspace.getState().zones).toHaveLength(1);
    expect(useWorkspace.getState().zones[0]).toMatchObject({ color: '#ff0000', visible: true, rev: 2, dirty: false });
  });

  it('preserves an offline edit of a zone deleted on the server', async () => {
    server.zones = [{ ...zone('z1'), rev: 1 }];
    await connect();
    goOffline();
    useWorkspace.getState().updateZone('z1', { name: 'editada' });
    server.zones = [];
    server.tombstones.add('z1');
    server.up = true;
    await connect();
    expect(server.zones.map((z) => z.name)).toEqual(['editada (versão local)']);
  });

  it('treats a retried write that already landed as success, not a conflict', async () => {
    server.zones = [{ ...zone('z1', { name: 'nova' }), rev: 2 }]; // the response of rev 1 → 2 was lost
    useWorkspace.setState({ zones: [{ ...zone('z1', { name: 'nova' }), rev: 1, dirty: true }] });
    await connect();
    expect(server.zones).toHaveLength(1);
    expect(names()).toEqual(['nova']);
  });

  it('goes offline when the backend drops during a write, then recovers the pending change', async () => {
    await connect();
    server.up = false;
    useWorkspace.getState().addZone(square);
    await vi.waitFor(() => expect(useUI.getState().server).toBe('offline'), { timeout: 2000 });
    expect(useWorkspace.getState().zones[0].dirty).toBe(true);
    server.up = true;
    await connect();
    expect(server.zones).toHaveLength(1);
  });

  it('falls back to the browser copy when the server is down', async () => {
    server.up = false;
    useWorkspace.setState({ zones: [zone('z1')], datasets: [dataset('d1', 'arquivo', [rec('1')])] });
    await connect();
    expect(useUI.getState().server).toBe('offline');
    expect(useWorkspace.getState().datasets[0].records).toHaveLength(1);
  });

  it('turns a loaded project into deletions and overwrites on the server', async () => {
    server.zones = [{ ...zone('keep'), rev: 4 }, { ...zone('drop'), rev: 1 }];
    await connect();
    useWorkspace.getState().loadProject({ app: 'ybygis', zones: [zone('keep', { name: 'do arquivo' })], datasets: [] });
    await vi.waitFor(() => expect(server.zones.map((z) => z.name)).toEqual(['do arquivo']), { timeout: 2000 });
    expect(server.zones[0].rev).toBe(5);
  });
});

describe('read-only server (public demo)', () => {
  it('shows the server data but keeps the changes of this browser local', async () => {
    server.writable = false;
    server.zones = [{ ...zone('z1'), rev: 1 }];
    useWorkspace.setState({ datasets: [dataset('d1', 'arquivo', [rec('1')])] });
    await connect();
    expect(useUI.getState()).toMatchObject({ server: 'online', readOnly: true });
    expect(names()).toEqual(['z1']);
    useWorkspace.getState().updateZone('z1', { name: 'só aqui' });
    useWorkspace.getState().addZone(square);
    await new Promise((r) => setTimeout(r, 600));
    expect(server.calls.filter((c) => !c.startsWith('GET'))).toEqual([]); // nothing was sent, not even the migration
    expect(useWorkspace.getState().zones.filter((z) => z.dirty)).toHaveLength(2);
  });
});

describe('indicators', () => {
  it('uses server indicators for server bases and local ones otherwise', () => {
    const z = zone('z1');
    const local = dataset('d1', 'arquivo', [rec('1'), { ...rec('2'), lon: -40 }]);
    expect(statsFor(z, [local], null)?.total).toBe(1);
    const remote = { ...local, records: [], remote: { count: 2, noGeo: 0, rev: 1 } };
    expect(statsFor(z, [remote], null)).toBeNull(); // still loading
    const st = { total: 7, byCat: {}, economias: null, consumo: null, faturamento: null };
    expect(statsFor(z, [remote], { z1: st })?.total).toBe(7);
  });
});
