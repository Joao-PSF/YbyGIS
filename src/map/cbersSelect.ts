/**
 * Which CBERS-4A scenes to show, from the scenes the INPE catalogue returned for the area.
 *
 * - "Mais recente" (default): the most recent scene that covers the view; where it leaves part of the view
 *   uncovered, the next most recent scenes fill it (each region keeps its own date on the map).
 * - A chosen date: only scenes acquired that day (adjacent scenes of the same pass form a same-day mosaic);
 *   nothing from other dates is mixed in, and a view outside them is reported, never silently switched.
 * - A chosen scene: that scene alone.
 * No cloud or "best looking" logic: INPE publishes no cloud cover for this collection, and the choice of an
 * older date is the user's.
 */
import { area, bboxPolygon, difference, featureCollection, intersect, pointOnFeature } from '@turf/turf';
import type { Feature, MultiPolygon, Point, Polygon } from 'geojson';
import type { CbersScene } from '../types';

export type Box = [number, number, number, number];
export type CbersSelection = { mode: 'recente' } | { mode: 'data'; date: string; sceneId?: string };

export interface DateEntry {
  /** acquisition day, YYYY-MM-DD (UTC) */
  date: string;
  /** scenes of that day touching the view, in catalogue order */
  scenes: CbersScene[];
  /** share of the view those scenes cover, 0–1 */
  coverage: number;
}

export interface Pick {
  /** drawn top first */
  shown: CbersScene[];
  /** share of the view covered by what is shown, 0–1 */
  coverage: number;
  /** distinct acquisition days on screen, most recent first */
  dates: string[];
  /** label anchor (inside the view) for each shown scene, to tell the dates of a mixed-date view apart */
  labels: { id: string; date: string; point: [number, number] }[];
  /** the chosen date or scene does not reach the current view */
  outside: boolean;
}

/** Most scenes stacked at once: each one is a set of tile requests to INPE. */
export const MAX_SHOWN = 4;
/** Ignore slivers: a scene must add at least this share of the view to be drawn. */
const MIN_SHARE = 0.005;

export const dayOf = (sc: CbersScene) => (sc.datetime ? sc.datetime.slice(0, 10) : 'sem-data');
const newestFirst = (a: CbersScene, b: CbersScene) => (b.datetime ?? '').localeCompare(a.datetime ?? '') || a.id.localeCompare(b.id);
const footprint = (sc: CbersScene): Feature<Polygon> => ({ type: 'Feature', properties: {}, geometry: sc.geometry ?? bboxPolygon(sc.bbox).geometry });

type Area = Feature<Polygon | MultiPolygon>;
const cut = (a: Area, b: Feature<Polygon>) => difference(featureCollection([a, b])) as Area | null;
const overlap = (a: Area, b: Feature<Polygon>) => intersect(featureCollection([a, b])) as Area | null;

/** Lay scenes over the view in the given order, keeping only those that add visible area. */
function stack(view: Box, candidates: CbersScene[], limit = MAX_SHOWN) {
  const whole = bboxPolygon(view) as Area;
  const total = area(whole);
  let rest: Area | null = whole;
  const shown: CbersScene[] = [];
  const labels: Pick['labels'] = [];
  for (const sc of candidates) {
    if (!rest || shown.length >= limit) break;
    const fp = footprint(sc);
    const part = overlap(rest, fp);
    if (!part || area(part) < MIN_SHARE * total) continue;
    shown.push(sc);
    labels.push({ id: sc.id, date: dayOf(sc), point: (pointOnFeature(part) as Feature<Point>).geometry.coordinates as [number, number] });
    rest = cut(rest, fp);
  }
  const coverage = rest ? Math.max(0, 1 - area(rest) / total) : 1;
  return { shown, labels, coverage };
}

/** The dates with imagery touching the view, most recent first. Dates without a scene never appear. */
export function timeline(scenes: CbersScene[], view: Box): DateEntry[] {
  const byDay = new Map<string, CbersScene[]>();
  for (const sc of [...scenes].sort(newestFirst)) byDay.set(dayOf(sc), [...(byDay.get(dayOf(sc)) ?? []), sc]);
  const out: DateEntry[] = [];
  for (const [date, list] of byDay) {
    const { shown, coverage } = stack(view, list, Infinity);
    if (shown.length) out.push({ date, scenes: shown, coverage });
  }
  return out;
}

export function pick(scenes: CbersScene[], view: Box, sel: CbersSelection): Pick {
  const sorted = [...scenes].sort(newestFirst);
  const candidates =
    sel.mode === 'recente'
      ? sorted
      : sel.sceneId
        ? sorted.filter((s) => s.id === sel.sceneId)
        : sorted.filter((s) => dayOf(s) === sel.date);
  const { shown, labels, coverage } = stack(view, candidates);
  return { shown, labels, coverage, dates: [...new Set(shown.map(dayOf))], outside: sel.mode === 'data' && !shown.length };
}

export const fmtDay = (date: string) => (date === 'sem-data' ? 'data não informada' : date.split('-').reverse().join('/'));
