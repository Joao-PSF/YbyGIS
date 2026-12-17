/** Open, create or import a project. First thing on a clean browser: nothing is opened, loaded or calculated before a choice. */
import { useEffect, useRef, useState } from 'react';
import { FolderOpen, LoaderCircle, Plus, Upload, X } from 'lucide-react';
import ui from '../styles/ui.module.scss';
import s from './sim.module.scss';
import { ApiError } from '../lib/api';
import { toast, useUI } from '../store';
import { openProjectEverywhere, useProject } from './project';
import { lastProject, listProjects, listSystems, saveProject, type Input, type Issue, type ProjectInfo, type System } from './store';

const CRS: [string, string][] = [['EPSG:4326', 'Longitude e latitude (WGS 84)'], ...[21, 22, 23, 24, 25].map((z) => [`EPSG:${31960 + z}`, `SIRGAS 2000 / UTM ${z}S`] as [string, string])];
const slug = (x: string) => x.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60);

/** The file as the input of a project: a run request (JSON) or an EPANET network (.inp). */
export function inputFromFile(text: string, name: string, project: string, crs: string): Input {
  const ids = { project_id: project, system_id: project, model_revision: 'r01', scenario_id: 'base' };
  if (/\.json$/i.test(name)) {
    const j = JSON.parse(text) as Input;
    if (!j.network || !j.simulation) throw new Error('O JSON não é uma entrada de simulação (faltam network e simulation).');
    return { water_uses: [], sectors: [], sources: [], transfers: [], rivers: [], wells: [], fidelity: null, ...j, project_id: project }; // a file without them clears those of the model it replaces
  }
  return {
    schema_version: '1.0', ...ids, start: `${new Date().getFullYear()}-01-01T00:00:00-03:00`, crs, network: { format: 'epanet-inp', inp: text },
    simulation: { duration_s: 86400, hydraulic_step_s: 900, output_interval_s: 3600 }, changes: [], provenance: [{ dataset: name.slice(0, 120), origin: 'arquivo importado', kind: 'declarado' }], source_map: [], water_uses: [], sectors: [], sources: [], transfers: [], rivers: [], wells: [], fidelity: null,
  };
}

export function ProjectDialog() {
  const { current, loading } = useProject();
  const [tab, setTab] = useState<'abrir' | 'criar' | 'importar'>('abrir');
  const [list, setList] = useState<{ projects: ProjectInfo[]; systems: System[] } | null>(null);
  const [offline, setOffline] = useState(false);
  const [name, setName] = useState('');
  const [crs, setCrs] = useState('EPSG:4326');
  const [file, setFile] = useState<File | null>(null);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const last = lastProject();
  const close = () => useProject.setState({ dialog: false });

  const load = () => {
    setOffline(false);
    setList(null);
    Promise.all([listProjects(), listSystems()]).then(([projects, systems]) => setList({ projects, systems }), () => (setOffline(true), setList({ projects: [], systems: [] })));
  };
  useEffect(() => (box.current?.focus(), load()), []);

  // one line per project: the same id may have a model in the engine and assets in the register
  const rows = (list?.projects ?? []).map((p) => ({ id: p.project_id, name: p.name, runs: p.runs ?? 0, system: list?.systems.find((x) => x.id === p.project_id) }));
  for (const x of list?.systems ?? []) if (!rows.some((r) => r.id === x.id)) rows.push({ id: x.id, name: x.id, runs: 0, system: x });
  const resume = rows.find((r) => r.id === last);

  async function open(id: string) {
    if (await openProjectEverywhere(id)) close();
  }
  async function create(e: React.FormEvent) {
    e.preventDefault();
    const id = slug(name);
    if (!id) return toast('Informe um nome com letras ou números.', 'erro');
    setBusy(true);
    setIssues([]);
    try {
      const input = tab === 'importar' && file ? inputFromFile(await file.text(), file.name, id, crs) : undefined;
      await saveProject(id, name.trim(), input, true);
      await open(id);
      useUI.setState({ page: 'mapa', panel: 'analise', analysisTab: 'simulacao' });
    } catch (err) {
      const d = (err as ApiError).detail as { issues?: Issue[] } | undefined;
      setIssues(d?.issues?.length ? d.issues : [{ severity: 'error', code: 'x', message: (err as Error).message }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={s.backdrop} onKeyDown={(e) => e.key === 'Escape' && close()}>
      <div ref={box} tabIndex={-1} className={`${ui.panel} ${s.projects}`} role="dialog" aria-modal="true" aria-label="Projetos">
        <header className={ui.panelHeader}>
          <h2 className={ui.panelTitle}>Projetos</h2>
          <button className={ui.iconBtn} onClick={close} aria-label="Fechar" title={current ? 'Fechar' : 'Continuar sem projeto'}><X size={18} /></button>
        </header>
        <div className={ui.tabs} role="tablist">
          {([['abrir', 'Abrir', FolderOpen], ['criar', 'Criar', Plus], ['importar', 'Importar', Upload]] as const).map(([k, l, Icon]) => (
            <button key={k} role="tab" aria-selected={tab === k} className={`${ui.tab} ${ui.row}`} onClick={() => (setTab(k), setIssues([]))}><Icon size={16} /> {l}</button>
          ))}
        </div>
        <div className={`${ui.panelBody} ${s.pad}`}>
          {offline && <div className={`${ui.notice} ${ui.warn}`} role="alert">Servidor de simulação indisponível. <button className={s.link} onClick={load}>Tentar de novo</button></div>}
          {tab === 'abrir' ? (
            !list ? <LoaderCircle size={20} className="spin" /> : (
              <>
                {resume && <button className={`${ui.btn} ${ui.primary}`} disabled={loading} onClick={() => open(resume.id)}>Retomar {resume.name}</button>}
                {!rows.length && !offline && <div className={ui.empty}>Nenhum projeto salvo.</div>}
                <ul className={s.list}>
                  {rows.map((r) => (
                    <li key={r.id}>
                      <button onClick={() => open(r.id)} disabled={loading} aria-current={current === r.id}>
                        <strong>{r.name}</strong>
                        <span>{[r.runs ? `${r.runs} execuç${r.runs > 1 ? 'ões' : 'ão'}` : '', r.system ? `${r.system.assets} ativos cadastrados${r.system.synthetic ? ' (demonstrativos)' : ''}` : ''].filter(Boolean).join(' · ') || 'sem execuções'}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </>
            )
          ) : (
            <form className={s.form} onSubmit={create}>
              <label className={ui.field}><span>Nome do projeto</span><input className={ui.input} value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} autoFocus /></label>
              {tab === 'importar' && (
                <>
                  <label className={ui.field}><span>Modelo (.inp do EPANET ou entrada .json)</span><input type="file" accept=".inp,.json" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
                  {!file?.name.toLowerCase().endsWith('.json') && (
                    <label className={ui.field}><span>Sistema de coordenadas do .inp</span>
                      <select className={ui.select} value={crs} onChange={(e) => setCrs(e.target.value)}>{CRS.map(([k, l]) => <option key={k} value={k}>{l} · {k}</option>)}</select>
                    </label>
                  )}
                </>
              )}
              <Issues issues={issues} />
              <button className={`${ui.btn} ${ui.primary}`} disabled={busy}>{busy && <LoaderCircle size={15} className="spin" />} {tab === 'importar' ? 'Importar' : 'Criar'}</button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}

export function Issues({ issues }: { issues: Issue[] }) {
  if (!issues.length) return null;
  const errors = issues.some((i) => i.severity === 'error');
  return (
    <div className={`${ui.notice} ${ui.warn}`} role={errors ? 'alert' : 'status'}>
      <ul className={s.issues}>
        {issues.slice(0, 12).map((i, k) => <li key={k}>{i.element_id ? `${i.element_id}: ` : ''}{i.message}{i.field ? ` (${i.field})` : ''}</li>)}
        {issues.length > 12 && <li>e mais {issues.length - 12}</li>}
      </ul>
    </div>
  );
}
