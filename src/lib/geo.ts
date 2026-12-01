import { area, bbox, booleanPointInPolygon, length, pointOnFeature } from '@turf/turf';
import type { Feature, LineString, Polygon } from 'geojson';
import type { Dataset, PropertyRecord, Zone } from '../types';
import { CATEGORIES, type CategoryKey } from './categories';

const nf = (d = 0) => new Intl.NumberFormat('pt-BR', { maximumFractionDigits: d, minimumFractionDigits: d });
export const fmtInt = (n: number) => nf(0).format(n);
export const fmtNum = (n: number, d = 1) => nf(d).format(n);
export const fmtMoney = (n: number) => n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });

export function fmtArea(m2: number) {
  if (m2 >= 100_000) return `${fmtNum(m2 / 1e6, 2)} km²`;
  if (m2 >= 10_000) return `${fmtNum(m2 / 1e4, 2)} ha`;
  return `${fmtInt(m2)} m²`;
}
export const fmtDistance = (m: number) => (m >= 1000 ? `${fmtNum(m / 1000, 2)} km` : `${fmtInt(m)} m`);

export const compKey = (s: string) =>
  /^\d{6}$/.test(s) ? s : s.replace(/^(\d{2})\/(\d{4})$/, '$2$1').replace(/^(\d{4})-(\d{2}).*$/, '$1$2');
export const fmtComp = (s: string) => compKey(s).replace(/^(\d{4})(\d{2})$/, '$2/$1');

export const zoneArea = (z: Zone) => area(z.geometry);
export const lineLength = (g: LineString) => length({ type: 'Feature', geometry: g, properties: {} }, { units: 'meters' });
export const polygonArea = (g: Polygon) => area(g);
export const labelPoint = (g: Polygon) => pointOnFeature({ type: 'Feature', geometry: g, properties: {} } as Feature<Polygon>);

export function inZone(zone: Zone, r: PropertyRecord, box = bbox(zone.geometry)) {
  if (r.lat == null || r.lon == null) return false;
  if (r.lon < box[0] || r.lat < box[1] || r.lon > box[2] || r.lat > box[3]) return false;
  return booleanPointInPolygon([r.lon, r.lat], zone.geometry);
}

export interface Measured {
  value: number;
  competencia?: string;
  /** true when records from other competências were left out */
  mixed: boolean;
}
export interface ZoneStats {
  total: number;
  byCat: Record<CategoryKey, number>;
  economias: number | null;
  consumo: Measured | null;
  faturamento: Measured | null;
  items: { ds: Dataset; i: number }[];
}

/** Sum a field without mixing periods: only the latest competência present is used. */
function sumLatest(recs: PropertyRecord[], key: 'consumo' | 'faturamento'): Measured | null {
  const withValue = recs.filter((r) => r[key] != null);
  if (!withValue.length) return null;
  const comps = withValue.map((r) => (r.competencia ? compKey(r.competencia) : ''));
  const latest = comps.reduce((a, b) => (b > a ? b : a), '');
  const picked = latest ? withValue.filter((_, i) => comps[i] === latest) : withValue;
  return {
    value: picked.reduce((s, r) => s + (r[key] ?? 0), 0),
    competencia: latest || undefined,
    mixed: picked.length < recs.length,
  };
}

const cache = new WeakMap<Zone, { datasets: Dataset[]; stats: ZoneStats }>();

export function zoneStats(zone: Zone, datasets: Dataset[]): ZoneStats {
  const hit = cache.get(zone);
  if (hit && hit.datasets === datasets) return hit.stats;
  const box = bbox(zone.geometry);
  const items: ZoneStats['items'] = [];
  for (const ds of datasets) ds.records.forEach((r, i) => inZone(zone, r, box) && items.push({ ds, i }));
  const recs = items.map(({ ds, i }) => ds.records[i]);
  const byCat = Object.fromEntries(CATEGORIES.map((c) => [c.key, 0])) as Record<CategoryKey, number>;
  for (const r of recs) byCat[r.cat]++;
  const eco = recs.filter((r) => r.economias != null);
  const stats: ZoneStats = {
    total: recs.length,
    byCat,
    economias: eco.length ? eco.reduce((s, r) => s + r.economias!, 0) : null,
    consumo: sumLatest(recs, 'consumo'),
    faturamento: sumLatest(recs, 'faturamento'),
    items,
  };
  cache.set(zone, { datasets, stats });
  return stats;
}

/** Decimal degrees → 2°30'38"S */
export function dms(v: number, pos: string, neg: string) {
  const a = Math.abs(v);
  const d = Math.floor(a);
  const m = Math.floor((a - d) * 60);
  const s = Math.round(((a - d) * 60 - m) * 60);
  return `${d}°${String(m).padStart(2, '0')}′${String(s).padStart(2, '0')}″${v < 0 ? neg : pos}`;
}
