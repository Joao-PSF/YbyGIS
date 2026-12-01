import { useEffect, useRef, useState } from 'react';
import * as XLSX from 'xlsx';
import { ChevronRight, Download, LoaderCircle, Upload } from 'lucide-react';
import p from './Pages.module.scss';
import ui from '../styles/ui.module.scss';
import { api } from '../lib/api';
import { parseSheet, type Row } from '../lib/importer';
import { toast } from '../store';
import { useWater } from '../water/store';

export interface Column { name: string; type: string; required: boolean; unit?: string | null; example?: unknown; description?: string | null; options?: string[] }
export interface Contract { type: string; label: string; group: string; description: string; geometry: 'point' | 'polygon' | 'line' | null; columns: Column[] }
interface Validation { rows: number; valid: number; invalidRows: number; errors: { row: number; column: string; message: string }[]; preview: Record<string, unknown>[] }

/** Template files come from the same contract the server validates with: header row + one example row. */
export function templateRows(c: Contract) {
  return [c.columns.map((x) => x.name), c.columns.map((x) => (x.example ?? '') as string | number)];
}
export function downloadContract(c: Contract, kind: 'csv' | 'xlsx') {
  const ws = XLSX.utils.aoa_to_sheet(templateRows(c));
  const wb = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(wb, ws, c.label.slice(0, 31));
  const help = XLSX.utils.aoa_to_sheet([['coluna', 'tipo', 'obrigatório', 'unidade', 'valores aceitos', 'descrição'],
    ...c.columns.map((x) => [x.name, x.type, x.required ? 'sim' : 'não', x.unit ?? '', x.options?.join(', ') ?? '', x.description ?? ''])]);
  XLSX.utils.book_append_sheet(wb, help, 'Colunas');
  XLSX.writeFile(wb, `modelo_${c.type}.${kind}`, kind === 'csv' ? { bookType: 'csv', FS: ';' } : undefined);
}

/** CSV/XLSX rows as they are; GeoJSON features become rows with their geometry (and lat/lon for points). */
async function readRows(f: File, c: Contract): Promise<Row[]> {
  if (/\.(geo)?json$/i.test(f.name)) {
    const data = JSON.parse(await f.text());
    const feats = data?.type === 'FeatureCollection' ? data.features : Array.isArray(data) ? data : [];
    return feats.map((x: { properties?: Row; geometry?: { type: string; coordinates: number[] } } | Row) => {
      if (!('geometry' in x)) return x as Row;
      const g = (x as { geometry?: { type: string; coordinates: number[] } }).geometry;
      const props = { ...((x as { properties?: Row }).properties ?? {}) };
      if (g?.type === 'Point' && c.geometry === 'point') return { latitude: g.coordinates[1], longitude: g.coordinates[0], ...props };
      return { ...props, __geometry: g };
    });
  }
  return parseSheet(await f.arrayBuffer(), f.name).rows;
}

export function ContractCard({ c }: { c: Contract }) {
  const [cols, setCols] = useState(false);
  const [rows, setRows] = useState<Row[] | null>(null);
  const [file, setFile] = useState('');
  const [v, setV] = useState<Validation | null>(null);
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLInputElement>(null);
  async function pick(f: File) {
    setBusy(true);
    setV(null);
    try {
      const r = await readRows(f, c);
      if (!r.length) throw new Error('o arquivo não tem registros');
      setRows(r);
      setFile(f.name);
      setV(await api<Validation>(`/imports/${c.type}/validate`, { method: 'POST', json: { rows: r }, timeout: 120000 }));
    } catch (e) {
      toast(`Não foi possível ler ${f.name}: ${(e as Error).message}`, 'erro');
      setRows(null);
    } finally {
      setBusy(false);
      if (ref.current) ref.current.value = '';
    }
  }
  async function commit(skip: boolean) {
    setBusy(true);
    try {
      const r = await api<{ imported: number; rejectedRows: number }>(`/imports/${c.type}/commit`, { method: 'POST', json: { rows, skip_invalid: skip, source: `Arquivo ${file}` }, timeout: 180000 });
      toast(`${c.label}: ${r.imported} registro(s) importado(s)${r.rejectedRows ? `, ${r.rejectedRows} linha(s) rejeitada(s)` : ''}.`);
      useWater.setState((x) => ({ opsRev: x.opsRev + 1, intakesRev: x.intakesRev + 1 }));
      setRows(null);
      setV(null);
    } catch (e) {
      toast((e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className={p.card}>
      <h2>{c.label}</h2>
      <p>{c.description}</p>
      <button className={`${ui.btn} ${ui.sm} ${ui.ghost}`} style={{ alignSelf: 'flex-start' }} onClick={() => setCols(!cols)} aria-expanded={cols}>
        <ChevronRight size={15} style={{ transform: cols ? 'rotate(90deg)' : undefined }} /> Colunas aceitas ({c.columns.filter((x) => x.required).length} obrigatórias)
      </button>
      {cols && (
        <div className={p.scroll} style={{ maxHeight: 260 }}>
          <table className={ui.table} style={{ fontSize: 12 }}>
            <thead><tr><th>Coluna</th><th>Tipo</th><th>Obrig.</th><th>Unidade</th><th>Exemplo</th></tr></thead>
            <tbody>
              {c.columns.map((x) => (
                <tr key={x.name} title={[x.description, x.options && `Valores: ${x.options.join(', ')}`].filter(Boolean).join(' · ')}>
                  <td><code>{x.name}</code></td><td>{x.type}</td><td>{x.required ? 'sim' : 'não'}</td><td>{x.unit ?? '—'}</td><td>{String(x.example ?? '')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className={ui.row} style={{ flexWrap: 'wrap', gap: 6 }}>
        <input ref={ref} type="file" accept=".csv,.txt,.xlsx,.xls,.ods,.json,.geojson" hidden onChange={(e) => e.target.files?.[0] && pick(e.target.files[0])} />
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} onClick={() => ref.current?.click()} disabled={busy}>
          {busy ? <LoaderCircle size={15} className="spin" /> : <Upload size={15} />} Importar arquivo
        </button>
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => downloadContract(c, 'csv')}><Download size={15} /> Modelo CSV</button>
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => downloadContract(c, 'xlsx')}><Download size={15} /> Modelo XLSX</button>
      </div>
      {v && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div className={`${ui.notice} ${v.invalidRows ? ui.warn : ''}`}>
            {file}: {v.rows} linha(s) · {v.valid} válida(s){v.invalidRows ? ` · ${v.invalidRows} com erro (não serão gravadas)` : ''}
          </div>
          {v.errors.length > 0 && (
            <div className={p.scroll} style={{ maxHeight: 180 }}>
              <table className={ui.table} style={{ fontSize: 12 }}>
                <thead><tr><th>Linha</th><th>Coluna</th><th>Problema</th></tr></thead>
                <tbody>{v.errors.map((e, i) => <tr key={i}><td>{e.row}</td><td><code>{e.column}</code></td><td>{e.message}</td></tr>)}</tbody>
              </table>
            </div>
          )}
          <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
            {v.valid > 0 && (
              <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} disabled={busy} onClick={() => commit(v.invalidRows > 0)}>
                {v.invalidRows ? `Importar só as ${v.valid} válidas` : `Confirmar importação (${v.valid})`}
              </button>
            )}
            <button className={`${ui.btn} ${ui.sm}`} onClick={() => (setV(null), setRows(null))}>Cancelar</button>
          </div>
        </div>
      )}
    </section>
  );
}

/** Contract cards of one group (Bases Operacionais, Recursos Hídricos). */
export function ContractGroup({ group }: { group: string }) {
  const [list, setList] = useState<Contract[] | null>(null);
  useEffect(() => {
    api<Contract[]>('/imports/contracts').then(setList, () => setList([]));
  }, []);
  if (!list) return <p className={ui.faint}><LoaderCircle size={14} className="spin" /> Carregando os modelos…</p>;
  if (!list.length) return <p className={ui.faint}>Os modelos de importação são servidos pelo servidor YbyGIS, indisponível no momento.</p>;
  return <>{list.filter((c) => c.group === group).map((c) => <ContractCard key={c.type} c={c} />)}</>;
}

/** Official HidroWeb text/CSV export (dates, units, consistency and gaps preserved), as before in the station tab. */
export function HidroWebCard() {
  const ref = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  async function importFile(f: File) {
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append('file', f);
      const r = await api<{ rows: number; variable: string; stations: number[]; first: string; last: string; unknownStations: number[] }>('/water/series/import', { method: 'POST', body: fd, timeout: 120000 });
      toast(`Série de ${r.variable} importada: ${r.rows.toLocaleString('pt-BR')} dias (${r.first} a ${r.last}), estação ${r.stations.join(', ')}.`);
      if (r.unknownStations.length) toast(`Estação ${r.unknownStations.join(', ')} fora do inventário importado: a série ficou salva, mas não aparece no mapa.`, 'erro');
    } catch (e) {
      toast(`Arquivo não importado: ${(e as Error).message}`, 'erro');
    } finally {
      setBusy(false);
      if (ref.current) ref.current.value = '';
    }
  }
  return (
    <section className={p.card}>
      <h2>Série no formato HidroWeb</h2>
      <p>
        Arquivo baixado em <a href="https://www.snirh.gov.br/hidroweb/serieshistoricas" target="_blank" rel="noreferrer">snirh.gov.br/hidroweb</a> (texto ou CSV de cotas, vazões ou chuvas), sem modelo próprio: o leitor reconhece o formato oficial. Datas, unidades, consistência e dias sem medição são preservados; repetições são atualizadas, não duplicadas.
      </p>
      <input ref={ref} type="file" accept=".csv,.txt" hidden onChange={(e) => e.target.files?.[0] && importFile(e.target.files[0])} />
      <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} style={{ alignSelf: 'flex-start' }} onClick={() => ref.current?.click()} disabled={busy}>
        {busy ? <LoaderCircle size={15} className="spin" /> : <Upload size={15} />} Importar arquivo HidroWeb
      </button>
    </section>
  );
}
