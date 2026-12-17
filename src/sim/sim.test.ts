import { beforeEach, describe, expect, it, vi } from 'vitest';

const calls: [string, RequestInit & { json?: unknown }][] = [];
const run = { run_id: 'r1', scenario_id: 'base', input_hash: 'h1', state: 'completed', start: '2026-01-01T00:00:00-03:00', interval_s: 3600, duration_s: 86400, last_confirmed_at: '2026-01-02T00:00:00-03:00', created_at: '' };
vi.mock('../lib/api', () => ({
  API_URL: '/api', ApiError: class extends Error {},
  api: vi.fn((path: string, o = {}) => (calls.push([path, o]), Promise.resolve(path.includes('/instant') ? { values: [], next_offset: null } : path.endsWith('/runs') ? run : { nodes: [], links: [] }))),
}));
vi.mock('../store', () => ({ toast: vi.fn(), confirmAction: vi.fn(), useUI: { setState: vi.fn() } }));
import { opt, parseCurve, parseDaily, parseReadings, seriesText } from './source';
import { execute, fmtAt, goTo, useSim } from './store';

beforeEach(() => {
  calls.length = 0;
  useSim.setState({ project: { project_id: 'p', name: 'p', input: {} as never, input_hash: 'h1', issues: [], elements: null }, runs: [], activeId: null, baseId: null, issues: [], starting: false, at: 0 });
});

describe('simulation client', () => {
  it('asks for the same input with the same key, and lists its run once', async () => {
    await execute();
    await execute();
    const posts = calls.filter(([, o]) => o.method === 'POST');
    expect(new Set(posts.map(([, o]) => (o.headers as Record<string, string>)['Idempotency-Key'])).size).toBe(1);
    expect(useSim.getState().runs).toHaveLength(1);
  });
  it('moves in time inside the saved instants, without starting a run', async () => {
    await execute();
    calls.length = 0;
    goTo(new Date('2026-01-01T05:20:00-03:00').getTime());
    expect(fmtAt(useSim.getState().at, run.start)).toBe('01/01/2026, 05:00');
    goTo(new Date('2030-01-01T00:00:00Z').getTime());
    expect(useSim.getState().at).toBe(new Date(run.last_confirmed_at).getTime());
    expect(useSim.getState().activeId).toBe('r1');
    expect(calls.every(([p, o]) => p.includes('/instant') && !o.method)).toBe(true);
  });
});

describe('manancial', () => {
  it('lê curva e série com vírgula decimal e recusa o que não é número', () => {
    expect(parseCurve('110,5:0; 120:40')).toEqual([[110.5, 0], [120, 40]]);
    expect(() => parseCurve('110')).toThrow();
    expect(parseDaily('0,5 1;2\n3')).toEqual([0.5, 1, 2, 3]);
    for (const bad of ['', 'x', '-1']) expect(() => parseDaily(bad)).toThrow();
  });
  it('guarda o dia sem leitura como vazio, nunca como zero', () => {
    expect(parseReadings('1,5 - -0,2')).toEqual([1.5, null, -0.2]);
    expect(seriesText({ values: [1.5, null, -0.2] })).toBe('1,5 - -0,2');
    expect([opt(' '), opt('0')]).toEqual([null, 0]);
    expect(() => parseReadings('')).toThrow();
    expect(() => opt('x')).toThrow();
  });
});
