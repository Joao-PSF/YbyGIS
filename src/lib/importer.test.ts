import { describe, expect, it } from 'vitest';
import { autoMap, mergeRecords, parseNum, parseSheet, rowsFromJson, validateRows } from './importer';
import { zoneStats } from './geo';
import type { Dataset, Zone } from '../types';

const enc = (s: string) => new TextEncoder().encode(s).buffer as ArrayBuffer;

describe('importer', () => {
  it('parses pt-BR and en-US numbers', () => {
    expect(parseNum('-2,51')).toBe(-2.51);
    expect(parseNum('1.234,5')).toBe(1234.5);
    expect(parseNum('1,234.5')).toBe(1234.5);
    expect(parseNum('abc')).toBeNull();
    expect(parseNum('')).toBeNull();
  });

  it('reads a semicolon CSV, keeps matrícula as text and maps columns', () => {
    const { headers, rows } = parseSheet(enc('Matrícula;Lat;Long;Categoria\n0045.8923;-2,51;-44,24;Comercial\n'), 'x.csv');
    const m = autoMap(headers);
    expect(m.matricula).toBe('Matrícula');
    expect(m.latitude).toBe('Lat');
    expect(m.longitude).toBe('Long');
    const r = validateRows(rows, m).records[0];
    expect(r).toMatchObject({ matricula: '0045.8923', lat: -2.51, lon: -44.24, cat: 'COMERCIAL' });
  });

  it('flags missing ids, duplicates, invalid and inverted coordinates without fixing them', () => {
    const m = autoMap(['matricula', 'latitude', 'longitude']);
    const res = validateRows(
      [
        { matricula: '1', latitude: '-2.5', longitude: '-44.2' },
        { matricula: '1', latitude: '-2.5', longitude: '-44.2' },
        { matricula: '', latitude: '-2.5', longitude: '-44.2' },
        { matricula: '2', latitude: '-44.2', longitude: '-2.5' },
        { matricula: '3', latitude: 'x', longitude: '-44.2' },
        { matricula: '4', latitude: '', longitude: '' },
      ],
      m,
    );
    expect(res.issues.map((i) => i.kind)).toEqual(['duplicada', 'sem_matricula', 'coord_invertida', 'coord_invalida', 'sem_coord']);
    expect(res.summary).toMatchObject({ total: 6, importaveis: 4, georreferenciados: 1, semCoordenada: 3, rejeitados: 2 });
    expect(res.records.find((r) => r.matricula === '2')!.lat).toBeNull();
  });

  it('merges by matrícula and reads GeoJSON from an API', () => {
    const merged = mergeRecords(
      [{ matricula: 'a', lat: 1, lon: 1, cat: 'RESIDENCIAL' }],
      [{ matricula: 'a', lat: 2, lon: 2, cat: 'COMERCIAL' }, { matricula: 'b', lat: 3, lon: 3, cat: 'PUBLICO' }],
    );
    expect(merged.map((r) => [r.matricula, r.cat])).toEqual([['a', 'COMERCIAL'], ['b', 'PUBLICO']]);
    const { rows } = rowsFromJson({ type: 'FeatureCollection', features: [{ properties: { matricula: 'z' }, geometry: { type: 'Point', coordinates: [-44, -2] } }] });
    expect(rows[0]).toEqual({ matricula: 'z', longitude: -44, latitude: -2 });
  });
});

describe('zoneStats', () => {
  it('counts points inside the zone and uses only the latest competência', () => {
    const zone = {
      id: 'z', geometry: { type: 'Polygon', coordinates: [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]] },
    } as Zone;
    const ds = {
      records: [
        { matricula: '1', lat: 0.5, lon: 0.5, cat: 'RESIDENCIAL', consumo: 10, competencia: '202609' },
        { matricula: '2', lat: 0.5, lon: 0.6, cat: 'COMERCIAL', consumo: 20, competencia: '202610' },
        { matricula: '3', lat: 5, lon: 5, cat: 'COMERCIAL', consumo: 99, competencia: '202610' },
        { matricula: '4', lat: null, lon: null, cat: 'COMERCIAL' },
      ],
    } as Dataset;
    const s = zoneStats(zone, [ds]);
    expect(s.total).toBe(2);
    expect(s.byCat.RESIDENCIAL).toBe(1);
    expect(s.consumo).toEqual({ value: 20, competencia: '202610', mixed: true });
    expect(s.faturamento).toBeNull();
  });
});
