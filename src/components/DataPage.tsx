import { useEffect, useMemo, useRef, useState } from 'react';
import { HydModelsPanel } from '../modules/HydraulicView';
import {
  CircleAlert,
  Database,
  Download,
  Eye,
  EyeOff,
  FileJson,
  FileSpreadsheet,
  FlaskConical,
  Globe,
  LoaderCircle,
  Pencil,
  Shapes,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import type { FeatureCollection } from 'geojson';
import p from './Pages.module.scss';
import ui from '../styles/ui.module.scss';
import { confirmAction, toast, useUI, useWorkspace } from '../store';
import { autoMap, downloadTemplate, FIELDS, mergeRecords, parseSheet, recordsToCsv, rowsFromJson, validateRows, type Mapping, type Row } from '../lib/importer';
import { demoDataset } from '../lib/demo';
import { fmtInt } from '../lib/geo';
import type { Dataset, PropertyRecord } from '../types';
import { api } from '../lib/api';
import { fetchAllRecords, writeRecords } from '../lib/sync';
import { ContractGroup, HidroWebCard } from './ImportCenter';

const MAX_FILE = 50 * 1024 * 1024;

export function download(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = Object.assign(document.createElement('a'), { href: url, download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function importGeoJsonFile(file: File | undefined, reset: () => void) {
  if (!file) return;
  try {
    if (file.size > MAX_FILE) throw new Error('Arquivo acima de 50 MB.');
    const data = JSON.parse(await file.text());
    const features = data?.type === 'FeatureCollection' ? data.features : data?.type === 'Feature' ? [data] : null;
    if (!Array.isArray(features)) throw new Error('O arquivo não é um GeoJSON (FeatureCollection ou Feature).');
    const valid = features.filter((f: { geometry?: { type?: string } }) => f?.geometry?.type);
    if (!valid.length) throw new Error('Nenhuma geometria encontrada.');
    const fc: FeatureCollection = { type: 'FeatureCollection', features: valid };
    useWorkspace.getState().addGeoLayer({
      id: crypto.randomUUID(),
      name: file.name.replace(/\.(geo)?json$/i, ''),
      data: fc,
      visible: true,
      opacity: 1,
      color: '#e8ad42',
    });
    toast(`Camada “${file.name}” adicionada (${fmtInt(valid.length)} feições).`);
  } catch (e) {
    toast(`Não foi possível ler o GeoJSON: ${(e as Error).message}`, 'erro');
  } finally {
    reset();
  }
}

interface Pending {
  headers: string[];
  rows: Row[];
  source: Dataset['source'];
  origin: string;
  name: string;
}

export function DataPage() {
  const [pending, setPending] = useState<Pending | null>(null);
  const server = useUI((u) => u.server);
  return (
    <div className={p.page}>
      <div className={p.head}>
        <div style={{ flex: 1 }}>
          <h1>Dados e integrações</h1>
          <p>
            Todas as importações por arquivo ficam aqui, com modelo para download e validação antes de gravar.{' '}
            {server === 'online' ? 'Os dados ficam no servidor YbyGIS (PostgreSQL/PostGIS).' : 'Servidor indisponível: os dados ficam neste navegador.'}
          </p>
        </div>
        <button className={ui.iconBtn} onClick={() => useUI.setState({ page: 'mapa' })} aria-label="Voltar ao mapa" title="Voltar ao mapa">
          <X size={20} />
        </button>
      </div>
      {pending ? <ImportWizard pending={pending} onClose={() => setPending(null)} /> : <Sources onRows={setPending} />}
    </div>
  );
}

function Sources({ onRows }: { onRows: (p: Pending) => void }) {
  const file = useRef<HTMLInputElement>(null);
  const geo = useRef<HTMLInputElement>(null);
  const [url, setUrl] = useState('');
  const [busy, setBusy] = useState(false);

  async function readFile(f?: File) {
    if (!f) return;
    try {
      if (f.size > MAX_FILE) throw new Error('arquivo acima de 50 MB');
      const { headers, rows } = parseSheet(await f.arrayBuffer(), f.name);
      if (!rows.length) throw new Error('a planilha não tem registros');
      onRows({ headers, rows, source: 'arquivo', origin: f.name, name: f.name.replace(/\.[^.]+$/, '') });
    } catch (e) {
      toast(`Não foi possível ler o arquivo: ${(e as Error).message}`, 'erro');
    } finally {
      if (file.current) file.current.value = '';
    }
  }

  async function fetchApi() {
    let u: URL;
    try {
      u = new URL(url.trim());
      if (!/^https?:$/.test(u.protocol)) throw new Error();
    } catch {
      return toast('Informe uma URL http(s) válida.', 'erro');
    }
    setBusy(true);
    try {
      const res = await fetch(u, { headers: { Accept: 'application/json, application/geo+json' } });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const { headers, rows } = rowsFromJson(await res.json());
      if (!rows.length) throw new Error('a resposta não contém uma lista de registros');
      onRows({ headers, rows, source: 'api', origin: u.href, name: u.hostname });
    } catch (e) {
      const msg = (e as Error).message;
      toast(`Falha ao consultar a API: ${msg === 'Failed to fetch' ? 'sem resposta ou bloqueada por CORS' : msg}`, 'erro');
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <DatasetTable />
      <h2 className={p.groupTitle}>Bases Comerciais <span>matrículas, consumo e faturamento</span></h2>
      <div className={p.grid}>
        <section className={p.card}>
          <h2>
            <FileSpreadsheet size={19} /> Matrículas, consumo e faturamento
          </h2>
          <p>Selecione o arquivo, confira as colunas e valide os registros antes de importar. Obrigatórios: matrícula, latitude e longitude (WGS84). Consumo e faturamento entram na mesma base, por competência.</p>
          <MatriculaColumns />
          <input ref={file} type="file" accept=".csv,.txt,.xlsx,.xls,.ods" hidden onChange={(e) => readFile(e.target.files?.[0])} />
          <button className={`${ui.btn} ${ui.primary}`} onClick={() => file.current?.click()}>
            <Upload size={16} /> Selecionar arquivo
          </button>
          <div className={ui.row}>
            <button className={`${ui.btn} ${ui.sm}`} onClick={() => downloadTemplate('xlsx')}>
              <Download size={15} /> Modelo XLSX
            </button>
            <button className={`${ui.btn} ${ui.sm}`} onClick={() => downloadTemplate('csv')}>
              <Download size={15} /> Modelo CSV
            </button>
          </div>
        </section>
      </div>
      <h2 className={p.groupTitle}>Bases Operacionais <span>ativos, redes, setores, relações de abastecimento e ocorrências</span></h2>
      <div className={p.grid}>
        <ContractGroup group="Bases Operacionais" />
      </div>
      <h2 className={p.groupTitle}>Modelos Hidráulicos <span>redes EPANET (.inp), validação, vínculos com os ativos e planilhas</span></h2>
      <section className={p.wide}><HydModelsPanel /></section>
      <h2 className={p.groupTitle}>Recursos Hídricos <span>captações, poços e séries hidrológicas</span></h2>
      <div className={p.grid}>
        <ContractGroup group="Recursos Hídricos" />
        <HidroWebCard />
      </div>
      <h2 className={p.groupTitle}>Camadas Geográficas e fontes externas</h2>
      <div className={p.grid}>
        <section className={p.card}>
          <h2>
            <Globe size={19} /> API / endpoint
          </h2>
          <p>Consulte um endpoint que devolva JSON (lista de objetos) ou GeoJSON de pontos. O servidor precisa permitir CORS.</p>
          <form
            className={ui.row}
            onSubmit={(e) => {
              e.preventDefault();
              fetchApi();
            }}
          >
            <input className={ui.input} style={{ flex: 1 }} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://exemplo.org/v1/properties" aria-label="URL da API" />
            <button className={ui.btn} disabled={busy || !url.trim()}>
              {busy ? <LoaderCircle size={16} /> : 'Consultar'}
            </button>
          </form>
          <p className={ui.faint}>Para disponibilizar dados, exporte qualquer base em CSV ou GeoJSON na tabela acima.</p>
        </section>
        <section className={p.card}>
          <h2>
            <Shapes size={19} /> Camada geográfica (GeoJSON)
          </h2>
          <p>Limites de bairros, municípios, setores ou qualquer feição. A camada aparece no painel Camadas.</p>
          <input ref={geo} type="file" accept=".geojson,.json,application/geo+json" hidden onChange={(e) => importGeoJsonFile(e.target.files?.[0], () => (e.target.value = ''))} />
          <button className={ui.btn} onClick={() => geo.current?.click()}>
            <FileJson size={16} /> Adicionar GeoJSON
          </button>
        </section>
        <ExternalDb onRows={onRows} />
      </div>
      <h2 className={p.groupTitle}>Dados de exemplo</h2>
      <div className={p.grid}>
        <section className={p.card}>
          <h2>
            <FlaskConical size={19} /> Matrículas de exemplo
          </h2>
          <p>1.800 matrículas fictícias no Cohama e Vinhais (São Luís — MA), para explorar o mapa sem dados reais. Rotuladas como demonstrativas.</p>
          <button
            className={ui.btn}
            onClick={() => {
              useWorkspace.getState().addDataset(demoDataset());
              toast('Base sintética carregada.');
            }}
          >
            Carregar base sintética
          </button>
        </section>
      </div>
    </>
  );
}

function MatriculaColumns() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className={`${ui.btn} ${ui.sm} ${ui.ghost}`} style={{ alignSelf: 'flex-start' }} onClick={() => setOpen(!open)} aria-expanded={open}>
        Colunas aceitas ({FIELDS.filter((f) => f.required).length} obrigatórias)
      </button>
      {open && (
        <table className={ui.table} style={{ fontSize: 12 }}>
          <thead><tr><th>Coluna do modelo</th><th>Campo</th><th>Obrig.</th><th>Também reconhece</th></tr></thead>
          <tbody>{FIELDS.map((f) => <tr key={f.key}><td><code>{f.key}</code></td><td>{f.label}</td><td>{f.required ? 'sim' : 'não'}</td><td>{f.aliases.slice(1, 4).join(', ')}</td></tr>)}</tbody>
        </table>
      )}
    </>
  );
}

function DatasetTable() {
  const datasets = useWorkspace((w) => w.datasets);
  const { updateDataset, removeDataset } = useWorkspace.getState();
  const [renaming, setRenaming] = useState<string | null>(null);
  if (!datasets.length)
    return (
      <section className={p.card}>
        <h2>Bases importadas</h2>
        <p>Nenhuma base ainda. Importe uma planilha ou carregue os dados de exemplo.</p>
      </section>
    );
  const slug = (n: string) => n.normalize('NFD').replace(/[^\w]+/g, '_').toLowerCase();
  return (
    <section className={p.wide}>
      <div className={p.wideHead}>
        <h2>Bases importadas</h2>
      </div>
      <div className={p.scroll}>
        <table className={ui.table}>
          <thead>
            <tr>
              <th>Nome</th>
              <th>Origem</th>
              <th style={{ textAlign: 'right' }}>Registros</th>
              <th style={{ textAlign: 'right' }}>Sem coordenada</th>
              <th>Exibir imóveis</th>
              <th>Atualizado</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {datasets.map((d) => {
              const total = d.remote?.count ?? d.records.length;
              const noGeo = d.remote?.noGeo ?? d.records.filter((r) => r.lat == null).length;
              return (
                <tr key={d.id}>
                  <td>
                    {renaming === d.id ? (
                      <input
                        className={ui.input}
                        defaultValue={d.name}
                        autoFocus
                        aria-label="Nome da base"
                        onBlur={(e) => {
                          if (e.target.value.trim()) updateDataset(d.id, { name: e.target.value.trim() });
                          setRenaming(null);
                        }}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
                          if (e.key === 'Escape') setRenaming(null);
                        }}
                      />
                    ) : (
                      <span className={ui.row}>
                        <strong style={{ opacity: d.visible ? 1 : 0.5 }}>{d.name}</strong>
                        <button className={ui.iconBtn} onClick={() => setRenaming(d.id)} aria-label="Renomear base" title="Renomear">
                          <Pencil size={14} />
                        </button>
                      </span>
                    )}
                  </td>
                  <td className={ui.muted} title={d.origin} style={{ maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {{ arquivo: 'Arquivo', api: 'API', exemplo: 'Exemplo sintético', postgresql: 'PostgreSQL externo' }[d.source]}
                    {d.origin ? ` · ${d.origin}` : ''}
                  </td>
                  <td style={{ textAlign: 'right' }}>{fmtInt(total)}</td>
                  <td style={{ textAlign: 'right' }}>{fmtInt(noGeo)}</td>
                  <td>
                    <select className={ui.select} value={d.scope} onChange={(e) => updateDataset(d.id, { scope: e.target.value as Dataset['scope'] })} aria-label="Onde exibir os imóveis">
                      <option value="mapa">No mapa inteiro</option>
                      <option value="zonas">Só dentro das zonas</option>
                    </select>
                  </td>
                  <td className={ui.muted}>{new Date(d.updatedAt).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })}</td>
                  <td>
                    <span className={ui.row} style={{ gap: 2 }}>
                      <button className={ui.iconBtn} onClick={() => updateDataset(d.id, { visible: !d.visible })} aria-label={d.visible ? 'Ocultar base' : 'Mostrar base'} title={d.visible ? 'Ocultar' : 'Mostrar'}>
                        {d.visible ? <Eye size={16} /> : <EyeOff size={16} />}
                      </button>
                      <button className={ui.iconBtn} onClick={() => exportAs(d, (r) => download(`${slug(d.name)}.csv`, recordsToCsv(r), 'text/csv;charset=utf-8'))} aria-label="Exportar CSV" title="Exportar CSV">
                        <Download size={16} />
                      </button>
                      <button className={ui.iconBtn} onClick={() => exportAs(d, (r) => download(`${slug(d.name)}.geojson`, JSON.stringify(toGeoJson(r)), 'application/geo+json'))} aria-label="Exportar GeoJSON" title="Exportar GeoJSON">
                        <FileJson size={16} />
                      </button>
                      <button
                        className={ui.iconBtn}
                        onClick={() => confirmAction('Remover base', `“${d.name}” e seus ${fmtInt(total)} registros serão removidos deste projeto.`, 'Remover', () => removeDataset(d.id))}
                        aria-label="Remover base"
                        title="Remover"
                      >
                        <Trash2 size={16} />
                      </button>
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div style={{ padding: '10px 20px' }} className={ui.faint}>
        “Só dentro das zonas” mostra os imóveis das zonas selecionadas ou, sem seleção, de todas as zonas visíveis.
      </div>
    </section>
  );
}

/** Server bases are read in pages only when the user exports them. */
async function exportAs(d: Dataset, save: (records: PropertyRecord[]) => void) {
  try {
    save(d.remote ? await fetchAllRecords(d.id) : d.records);
  } catch (e) {
    toast(`Não foi possível exportar: ${(e as Error).message}`, 'erro');
  }
}

const toGeoJson = (records: PropertyRecord[]): FeatureCollection => ({
  type: 'FeatureCollection',
  features: records
    .filter((r) => r.lat != null && r.lon != null)
    .map(({ lat, lon, cat: _cat, extra, ...r }) => ({ type: 'Feature', geometry: { type: 'Point', coordinates: [lon!, lat!] }, properties: { ...r, ...extra } })),
});

function ImportWizard({ pending, onClose }: { pending: Pending; onClose: () => void }) {
  const datasets = useWorkspace((w) => w.datasets);
  const [mapping, setMapping] = useState<Mapping>(() => autoMap(pending.headers));
  const [mode, setMode] = useState<'novo' | 'substituir' | 'atualizar'>('novo');
  const [target, setTarget] = useState(datasets[0]?.id ?? '');
  const [name, setName] = useState(pending.name);
  const result = useMemo(() => validateRows(pending.rows, mapping), [pending.rows, mapping]);
  const missing = FIELDS.filter((f) => f.required && !mapping[f.key]);
  const mappedCols = new Set(Object.values(mapping));
  const sm = result.summary;

  function commit() {
    const ws = useWorkspace.getState();
    const t = new Date().toISOString();
    if (mode === 'novo') {
      ws.addDataset({
        id: crypto.randomUUID(),
        name: name.trim() || pending.name,
        source: pending.source,
        origin: pending.origin,
        importedAt: t,
        updatedAt: t,
        records: result.records,
        visible: true,
        opacity: 1,
        colorMode: 'categoria',
        color: '#2f7cf6',
        scope: 'mapa',
      });
    } else {
      const old = datasets.find((d) => d.id === target);
      if (!old) return;
      if (old.remote) writeRecords(target, mode, result.records, pending.origin); // the server replaces or upserts by matrícula
      else ws.updateDataset(target, { records: mode === 'substituir' ? result.records : mergeRecords(old.records, result.records), origin: pending.origin });
    }
    toast(`${fmtInt(sm.importaveis)} registros importados (${fmtInt(sm.georreferenciados)} no mapa).`);
    useUI.setState({ page: 'mapa' });
    onClose();
  }

  return (
    <section className={p.wide}>
      <div className={p.wideHead}>
        <h2>
          <FileSpreadsheet size={19} /> Importar “{pending.origin}”
        </h2>
        <span className={ui.faint}>{fmtInt(pending.rows.length)} linhas · {pending.headers.length} colunas</span>
        <button className={ui.iconBtn} onClick={onClose} aria-label="Cancelar importação">
          <X size={18} />
        </button>
      </div>

      <div className={p.mapGrid}>
        {FIELDS.map((f) => (
          <label key={f.key} className={ui.field}>
            <span>
              {f.label}
              {f.required && ' *'}
            </span>
            <select className={ui.select} value={mapping[f.key]} onChange={(e) => setMapping({ ...mapping, [f.key]: e.target.value })}>
              <option value="">— não importar —</option>
              {pending.headers.map((h) => (
                <option key={h} value={h}>
                  {h}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      <div style={{ padding: '0 20px' }} className={ui.faint}>
        Colunas não associadas são mantidas como atributos extras na ficha do imóvel.
      </div>

      <div className={p.scroll} style={{ marginTop: 16, maxHeight: 280, borderTop: '1px solid var(--border)' }}>
        <table className={ui.table}>
          <thead>
            <tr>
              <th>#</th>
              {pending.headers.map((h) => (
                <th key={h} className={mappedCols.has(h) ? p.mapped : undefined}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pending.rows.slice(0, 10).map((r, i) => (
              <tr key={i}>
                <td className={ui.faint}>{i + 2}</td>
                {pending.headers.map((h) => (
                  <td key={h}>{String(r[h] ?? '')}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className={p.stats}>
        <div>
          <strong>{fmtInt(sm.total)}</strong>linhas lidas
        </div>
        <div className={p.ok}>
          <strong>{fmtInt(sm.georreferenciados)}</strong>com coordenada válida
        </div>
        <div className={p.mid}>
          <strong>{fmtInt(sm.semCoordenada)}</strong>sem localização (consultáveis)
        </div>
        <div className={p.bad}>
          <strong>{fmtInt(sm.rejeitados)}</strong>rejeitadas
        </div>
      </div>

      {(missing.length > 0 || result.issues.length > 0) && (
        <div style={{ padding: '16px 20px 0', display: 'flex', flexDirection: 'column', gap: 10 }}>
          {missing.length > 0 && (
            <div className={`${ui.notice} ${ui.warn}`}>
              <CircleAlert size={16} /> Associe as colunas obrigatórias: {missing.map((f) => f.label).join(', ')}.
            </div>
          )}
          {result.issues.length > 0 && (
            <details>
              <summary style={{ cursor: 'pointer', fontWeight: 600 }}>
                {fmtInt(result.issues.length)} ocorrência(s) de validação
              </summary>
              <div className={p.scroll} style={{ maxHeight: 220, marginTop: 8 }}>
                <table className={ui.table}>
                  <thead>
                    <tr>
                      <th>Linha</th>
                      <th>Matrícula</th>
                      <th>Ocorrência</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.issues.slice(0, 500).map((it, i) => (
                      <tr key={i}>
                        <td>{it.row}</td>
                        <td>{it.matricula ?? '—'}</td>
                        <td>{it.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </details>
          )}
        </div>
      )}

      <div className={p.footer}>
        <label className={ui.field}>
          <span>Destino</span>
          <select className={ui.select} value={mode} onChange={(e) => setMode(e.target.value as typeof mode)}>
            <option value="novo">Nova base</option>
            <option value="substituir" disabled={!datasets.length}>
              Substituir base existente
            </option>
            <option value="atualizar" disabled={!datasets.length}>
              Atualizar base (por matrícula)
            </option>
          </select>
        </label>
        {mode === 'novo' ? (
          <label className={ui.field} style={{ flex: 1, minWidth: 220 }}>
            <span>Nome da base</span>
            <input className={ui.input} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
        ) : (
          <label className={ui.field} style={{ flex: 1, minWidth: 220 }}>
            <span>Base</span>
            <select className={ui.select} value={target} onChange={(e) => setTarget(e.target.value)}>
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <button className={ui.btn} onClick={onClose}>
          Cancelar
        </button>
        <button className={`${ui.btn} ${ui.primary}`} disabled={missing.length > 0 || !sm.importaveis} onClick={commit}>
          Importar {fmtInt(sm.importaveis)} registros
        </button>
      </div>
    </section>
  );
}

type Relation = { schema: string; name: string; kind: string };

/** Read-only PostgreSQL configured on the server; the browser only sees table names and rows. */
function ExternalDb({ onRows }: { onRows: (p: Pending) => void }) {
  const server = useUI((u) => u.server);
  const [st, setSt] = useState<{ configured: boolean; ok: boolean; error?: string } | null>(null);
  const [rels, setRels] = useState<Relation[]>([]);
  const [pick, setPick] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (server !== 'online') return;
    api<NonNullable<typeof st>>('/external/status')
      .then(async (s) => {
        setSt(s);
        if (s.ok) setRels(await api<Relation[]>('/external/relations'));
      })
      .catch((e: Error) => setSt({ configured: true, ok: false, error: e.message }));
  }, [server]);

  async function read() {
    const rel = rels[pick];
    if (!rel) return;
    setBusy(true);
    try {
      const r = await api<{ headers: string[]; rows: Row[]; truncated: boolean }>(
        `/external/relations/${encodeURIComponent(rel.schema)}/${encodeURIComponent(rel.name)}/rows?limit=50000`,
        { timeout: 120000 },
      );
      if (!r.rows.length) throw new Error('a tabela está vazia');
      if (r.truncated) toast('Foram lidas as primeiras 50.000 linhas.', 'erro');
      onRows({ headers: r.headers, rows: r.rows, source: 'postgresql', origin: `postgresql:${rel.schema}.${rel.name}`, name: rel.name });
    } catch (e) {
      toast(`Falha ao ler a tabela: ${(e as Error).message}`, 'erro');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className={p.card}>
      <h2>
        <Database size={19} /> Banco de dados (PostgreSQL)
      </h2>
      <p>
        Conexão somente leitura configurada no servidor YbyGIS (<code>YBY_EXTERNAL_DATABASE_URL</code> em <code>backend/.env</code>). As credenciais nunca chegam ao
        navegador.
      </p>
      {server !== 'online' ? (
        <span className={ui.badge} style={{ alignSelf: 'flex-start' }}>
          requer o servidor YbyGIS
        </span>
      ) : !st ? (
        <span className={ui.faint}>Verificando…</span>
      ) : !st.configured ? (
        <span className={ui.badge} style={{ alignSelf: 'flex-start' }}>
          não configurada
        </span>
      ) : !st.ok ? (
        <div className={`${ui.notice} ${ui.warn}`}>
          <CircleAlert size={16} /> {st.error ?? 'Sem conexão.'}
        </div>
      ) : (
        <div className={ui.row}>
          <select className={ui.select} style={{ flex: 1 }} value={pick} onChange={(e) => setPick(+e.target.value)} aria-label="Tabela ou view">
            {rels.map((r, i) => (
              <option key={`${r.schema}.${r.name}`} value={i}>
                {r.schema}.{r.name} {r.kind === 'VIEW' ? '(view)' : ''}
              </option>
            ))}
          </select>
          <button className={ui.btn} onClick={read} disabled={busy || !rels.length}>
            {busy ? <LoaderCircle size={16} className="spin" /> : 'Ler'}
          </button>
        </div>
      )}
    </section>
  );
}
