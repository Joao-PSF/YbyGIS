import * as XLSX from 'xlsx';
import type { PropertyRecord } from '../types';
import { normalizeCategory } from './categories';

export type FieldKey =
  | 'matricula'
  | 'latitude'
  | 'longitude'
  | 'categoria'
  | 'economias'
  | 'situacao_ligacao'
  | 'consumo_m3'
  | 'faturamento'
  | 'competencia';

export const FIELDS: { key: FieldKey; label: string; required?: boolean; aliases: string[] }[] = [
  { key: 'matricula', label: 'Matrícula', required: true, aliases: ['matricula', 'id', 'inscricao', 'codigo', 'cod_matricula', 'mat'] },
  { key: 'latitude', label: 'Latitude', required: true, aliases: ['latitude', 'lat', 'y', 'coord_y'] },
  { key: 'longitude', label: 'Longitude', required: true, aliases: ['longitude', 'lon', 'lng', 'long', 'x', 'coord_x'] },
  { key: 'categoria', label: 'Categoria', aliases: ['categoria', 'category', 'cat', 'tipo', 'uso', 'categoria_tarifaria'] },
  { key: 'economias', label: 'Economias', aliases: ['economias', 'economia', 'qtd_economias', 'num_economias'] },
  { key: 'situacao_ligacao', label: 'Situação da ligação', aliases: ['situacao_ligacao', 'situacao', 'status', 'situacao_agua', 'ligacao'] },
  { key: 'consumo_m3', label: 'Consumo (m³)', aliases: ['consumo_m3', 'consumo', 'volume', 'consumo_medido'] },
  { key: 'faturamento', label: 'Faturamento (R$)', aliases: ['faturamento', 'valor', 'valor_faturado', 'fatura', 'faturado'] },
  { key: 'competencia', label: 'Competência', aliases: ['competencia', 'referencia', 'mes_ref', 'periodo'] },
];

export type Mapping = Record<FieldKey, string>;
export type Row = Record<string, unknown>;

const norm = (s: string) =>
  s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim().replace(/[\s-]+/g, '_');

export function autoMap(headers: string[]): Mapping {
  const m = {} as Mapping;
  const used = new Set<string>();
  for (const f of FIELDS) {
    const h = headers.find((h) => !used.has(h) && f.aliases.includes(norm(h)));
    m[f.key] = h ?? '';
    if (h) used.add(h);
  }
  return m;
}

/** Accepts numbers and pt-BR or en-US formatted strings ("-2,51", "1.234,5", "1,234.5"). */
export function parseNum(v: unknown): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null;
  if (typeof v !== 'string') return null;
  let s = v.trim().replace(/\s/g, '');
  if (!s) return null;
  if (s.includes(',') && s.includes('.'))
    s = s.lastIndexOf(',') > s.lastIndexOf('.') ? s.replace(/\./g, '').replace(',', '.') : s.replace(/,/g, '');
  else if (s.includes(',')) s = s.replace(',', '.');
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

const inBrazil = (lat: number, lon: number) => lat >= -34 && lat <= 5.5 && lon >= -74.5 && lon <= -28.5;

export type IssueKind = 'sem_matricula' | 'duplicada' | 'coord_invalida' | 'coord_invertida' | 'fora_area' | 'sem_coord';
export interface Issue {
  row: number;
  matricula?: string;
  kind: IssueKind;
  message: string;
}
export interface ValidationResult {
  records: PropertyRecord[];
  issues: Issue[];
  summary: { total: number; importaveis: number; georreferenciados: number; semCoordenada: number; rejeitados: number };
}

export function validateRows(rows: Row[], m: Mapping): ValidationResult {
  const seen = new Set<string>();
  const records: PropertyRecord[] = [];
  const issues: Issue[] = [];
  const mapped = new Set(Object.values(m).filter(Boolean));

  rows.forEach((row, idx) => {
    const line = idx + 2; // row 1 is the header
    const raw = (k: FieldKey) => (m[k] ? row[m[k]] : undefined);
    const str = (k: FieldKey) => {
      const v = raw(k);
      return v == null || String(v).trim() === '' ? undefined : String(v).trim();
    };
    const num = (k: FieldKey) => parseNum(raw(k)) ?? undefined;

    const matricula = str('matricula');
    if (!matricula) {
      issues.push({ row: line, kind: 'sem_matricula', message: 'Registro sem matrícula — rejeitado' });
      return;
    }
    if (seen.has(matricula)) {
      issues.push({ row: line, matricula, kind: 'duplicada', message: 'Matrícula repetida — mantida a primeira ocorrência' });
      return;
    }
    seen.add(matricula);

    let lat = parseNum(raw('latitude'));
    let lon = parseNum(raw('longitude'));
    const push = (kind: IssueKind, message: string) => issues.push({ row: line, matricula, kind, message });
    if (lat == null || lon == null) {
      if (str('latitude') || str('longitude')) push('coord_invalida', 'Coordenada não numérica — importado sem localização');
      else push('sem_coord', 'Sem coordenadas — importado sem localização');
      lat = lon = null;
    } else if (Math.abs(lat) > 90 || Math.abs(lon) > 180 || (lat === 0 && lon === 0)) {
      push('coord_invalida', 'Coordenada fora do intervalo válido — importado sem localização');
      lat = lon = null;
    } else if (!inBrazil(lat, lon) && inBrazil(lon, lat)) {
      push('coord_invertida', 'Latitude e longitude parecem invertidas — não corrigido; importado sem localização');
      lat = lon = null;
    } else if (!inBrazil(lat, lon)) {
      push('fora_area', 'Coordenada fora do território brasileiro — verifique');
    }

    const extra: Record<string, string> = {};
    for (const [k, v] of Object.entries(row)) {
      if (mapped.has(k) || v == null || String(v).trim() === '') continue;
      extra[k] = typeof v === 'object' ? JSON.stringify(v) : String(v);
    }
    const categoria = str('categoria');
    records.push({
      matricula,
      lat,
      lon,
      cat: normalizeCategory(categoria),
      categoria,
      economias: num('economias'),
      situacao: str('situacao_ligacao'),
      consumo: num('consumo_m3'),
      faturamento: num('faturamento'),
      competencia: str('competencia'),
      extra: Object.keys(extra).length ? extra : undefined,
    });
  });

  const geo = records.filter((r) => r.lat != null).length;
  return {
    records,
    issues,
    summary: {
      total: rows.length,
      importaveis: records.length,
      georreferenciados: geo,
      semCoordenada: records.length - geo,
      rejeitados: rows.length - records.length,
    },
  };
}

/** Update by matrícula: incoming records replace existing ones, new ones are appended. */
export function mergeRecords(old: PropertyRecord[], incoming: PropertyRecord[]): PropertyRecord[] {
  const byId = new Map(old.map((r) => [r.matricula, r]));
  for (const r of incoming) byId.set(r.matricula, r);
  return [...byId.values()];
}

function decodeText(buf: ArrayBuffer): string {
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(buf);
  } catch {
    return new TextDecoder('windows-1252').decode(buf); // Excel "CSV" exports in Brazil
  }
}

export function parseSheet(buf: ArrayBuffer, fileName: string): { headers: string[]; rows: Row[] } {
  const wb = /\.(csv|txt)$/i.test(fileName)
    ? XLSX.read(decodeText(buf), { type: 'string', raw: true }) // raw keeps "0045.8923" as text
    : XLSX.read(buf, { type: 'array' });
  const ws = wb.Sheets[wb.SheetNames[0]];
  if (!ws) return { headers: [], rows: [] };
  const headers = ((XLSX.utils.sheet_to_json<unknown[]>(ws, { header: 1 })[0] ?? []) as unknown[]).map(String);
  const rows = XLSX.utils.sheet_to_json<Row>(ws, { defval: '', raw: true });
  return { headers, rows };
}

/** Rows from an API response: GeoJSON FeatureCollection, an array, or an object wrapping an array. */
export function rowsFromJson(data: unknown): { headers: string[]; rows: Row[] } {
  let rows: Row[] = [];
  const obj = data as Record<string, unknown>;
  if (obj && obj.type === 'FeatureCollection' && Array.isArray(obj.features)) {
    rows = (obj.features as { properties?: Row; geometry?: { type: string; coordinates: number[] } }[]).map((f) => ({
      ...(f.properties ?? {}),
      ...(f.geometry?.type === 'Point' ? { longitude: f.geometry.coordinates[0], latitude: f.geometry.coordinates[1] } : {}),
    }));
  } else if (Array.isArray(data)) {
    rows = data.filter((r) => r && typeof r === 'object') as Row[];
  } else if (obj && typeof obj === 'object') {
    const arr = ['data', 'items', 'results', 'records', 'imoveis'].map((k) => obj[k]).find(Array.isArray);
    if (arr) rows = arr.filter((r) => r && typeof r === 'object') as Row[];
  }
  const headers = [...new Set(rows.slice(0, 200).flatMap((r) => Object.keys(r)))];
  return { headers, rows };
}

const TEMPLATE_ROWS = [
  // every FIELDS column, plus "setor" (sector of service, kept as an extra attribute; the map also links by position)
  ['matricula', 'latitude', 'longitude', 'categoria', 'economias', 'situacao_ligacao', 'consumo_m3', 'faturamento', 'competencia', 'setor'],
  ['123456', '-2.510000', '-44.240000', 'RESIDENCIAL', '1', 'ATIVA', '18.5', '96.40', '202610', 'SET-COHAMA'],
  ['123457', '-2.510200', '-44.240300', 'COMERCIAL', '1', 'ATIVA', '42.0', '310.25', '202610', 'SET-COHAMA'],
];

export function downloadTemplate(kind: 'csv' | 'xlsx') {
  const ws = XLSX.utils.aoa_to_sheet(TEMPLATE_ROWS);
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, 'imoveis');
  XLSX.writeFile(wb, `modelo_imoveis.${kind}`, { bookType: kind });
}

export function recordsToCsv(records: PropertyRecord[]): string {
  const extraKeys = [...new Set(records.flatMap((r) => Object.keys(r.extra ?? {})))];
  const head = ['matricula', 'latitude', 'longitude', 'categoria', 'economias', 'situacao_ligacao', 'consumo_m3', 'faturamento', 'competencia', ...extraKeys];
  const esc = (v: unknown) => {
    const s = v == null ? '' : String(v);
    return /[",\n;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = records.map((r) =>
    [r.matricula, r.lat, r.lon, r.categoria, r.economias, r.situacao, r.consumo, r.faturamento, r.competencia, ...extraKeys.map((k) => r.extra?.[k])]
      .map(esc)
      .join(','),
  );
  return [head.join(','), ...lines].join('\n');
}
