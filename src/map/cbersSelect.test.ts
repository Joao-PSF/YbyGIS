import { describe, expect, it } from 'vitest';
import type { CbersScene } from '../types';
import { fmtDay, pick, timeline, type Box } from './cbersSelect';

/** A rectangular scene footprint (real ones are slightly rotated, the logic is the same). */
const scene = (id: string, date: string, [w, s, e, n]: Box): CbersScene => ({
  id,
  datetime: `${date}T00:00:00.000000Z`,
  bbox: [w, s, e, n],
  geometry: { type: 'Polygon', coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] },
  cloudCover: null,
  collection: 'CB4A-WPM-PCA-FUSED-1',
  platform: 'CBERS-4A',
  instrument: 'WPM',
  gsd: 2,
  product: 'RGB fusionado (PCA)',
  source: 'INPE',
});

const VIEW: Box = [-44.3, -2.6, -44.2, -2.5];
const whole = (id: string, date: string) => scene(id, date, [-44.5, -2.9, -43.9, -2.2]);
const west = (id: string, date: string) => scene(id, date, [-44.5, -2.9, -44.25, -2.2]); // west half of the view
const east = (id: string, date: string) => scene(id, date, [-44.25, -2.9, -43.9, -2.2]);
const far = (id: string, date: string) => scene(id, date, [-40, -2.9, -39.5, -2.2]);

describe('CBERS scene selection', () => {
  it('shows the most recent scene by default, regardless of look', () => {
    const p = pick([whole('old', '2024-09-15'), whole('new', '2025-05-21'), whole('mid', '2025-03-20')], VIEW, { mode: 'recente' });
    expect(p.shown.map((s) => s.id)).toEqual(['new']);
    expect(p.coverage).toBeCloseTo(1);
    expect(p.dates).toEqual(['2025-05-21']);
  });

  it('fills a gap left by the most recent scene with the next ones and keeps their dates apart', () => {
    const p = pick([west('new', '2025-05-21'), whole('old', '2024-09-15')], VIEW, { mode: 'recente' });
    expect(p.shown.map((s) => s.id)).toEqual(['new', 'old']); // new on top
    expect(p.dates).toEqual(['2025-05-21', '2024-09-15']);
    expect(p.coverage).toBeCloseTo(1);
    const [l1, l2] = p.labels;
    expect(l1.point[0]).toBeLessThan(-44.25); // each label sits on the part its scene shows
    expect(l2.point[0]).toBeGreaterThan(-44.25);
  });

  it('does not stack a scene that adds nothing visible', () => {
    const p = pick([whole('new', '2025-05-21'), whole('old', '2024-09-15')], VIEW, { mode: 'recente' });
    expect(p.shown).toHaveLength(1);
  });

  it('a chosen date shows only that day, as a same-day mosaic when needed', () => {
    const scenes = [west('a', '2024-09-15'), east('b', '2024-09-15'), whole('new', '2025-05-21')];
    const p = pick(scenes, VIEW, { mode: 'data', date: '2024-09-15' });
    expect(p.shown.map((s) => s.id).sort()).toEqual(['a', 'b']);
    expect(p.dates).toEqual(['2024-09-15']);
    expect(p.coverage).toBeCloseTo(1);
  });

  it('reports partial coverage of a chosen date instead of filling it with another date', () => {
    const p = pick([west('a', '2024-09-15'), whole('new', '2025-05-21')], VIEW, { mode: 'data', date: '2024-09-15' });
    expect(p.shown.map((s) => s.id)).toEqual(['a']);
    expect(p.coverage).toBeCloseTo(0.5, 1);
  });

  it('reports a chosen date that does not reach the view, without switching dates', () => {
    const p = pick([far('x', '2024-09-15'), whole('new', '2025-05-21')], VIEW, { mode: 'data', date: '2024-09-15' });
    expect(p.shown).toEqual([]);
    expect(p.outside).toBe(true);
  });

  it('can pin one scene among several of the same date', () => {
    const scenes = [west('a', '2024-09-15'), east('b', '2024-09-15')];
    expect(pick(scenes, VIEW, { mode: 'data', date: '2024-09-15', sceneId: 'b' }).shown.map((s) => s.id)).toEqual(['b']);
  });

  it('lists only dates that have imagery in the view, newest first, with their coverage', () => {
    const t = timeline([far('x', '2023-03-07'), west('a', '2024-09-15'), whole('new', '2025-05-21')], VIEW);
    expect(t.map((d) => d.date)).toEqual(['2025-05-21', '2024-09-15']);
    expect(t[0].coverage).toBeCloseTo(1);
    expect(t[1].coverage).toBeCloseTo(0.5, 1);
  });

  it('shows nothing when no scene covers the area', () => {
    const p = pick([far('x', '2024-09-15')], VIEW, { mode: 'recente' });
    expect(p.shown).toEqual([]);
    expect(p.coverage).toBe(0);
  });

  it('formats days for pt-BR', () => expect(fmtDay('2024-09-15')).toBe('15/09/2024'));
});
