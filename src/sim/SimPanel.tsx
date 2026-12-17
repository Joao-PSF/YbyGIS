/** Left panel: what the next run will use. Every field is saved and checked by the server when it loses focus. */
import { useEffect, useState } from 'react';
import { History, LoaderCircle, Trash2, Upload } from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import s from './sim.module.scss';
import a from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { api } from '../lib/api';
import { toast } from '../store';
import { Help } from '../components/Help';
import { useProject } from './project';
import { inputFromFile, Issues } from './ProjectDialog';
import { STATE } from './SimBar';
import { RiverPanel } from './RiverPanel';
import { SourcePanel } from './SourcePanel';
import { edit, editSimulation, fmtAt, getEngine, ms, openProject, reuseInput, saveProject, setBase, setCondition, showRun, useSim, type Change, type Fidelity, type Input, type Source, type Transfer, type Use } from './store';

export const FIELD: Record<Change['field'], [string, string]> = {
  status: ['situação inicial', ''], diameter_mm: ['diâmetro', 'mm'], roughness: ['rugosidade', ''], head_m: ['nível', 'm'], init_level_m: ['nível inicial', 'm'], demand_ls: ['demanda base', 'L/s'],
};
export const fieldValue = (c: Pick<Change, 'field' | 'value'>) => (c.field === 'status' ? (c.value ? 'aberto' : 'fechado') : `${c.value.toLocaleString('pt-BR')} ${FIELD[c.field][1]}`.trim());

/** Text while typing; the value goes out on blur or Enter, and comes back from what was saved. */
export function Num({ label, value, unit, onSave, onClear, min = 0, max, step = 'any', help, placeholder = 'do modelo' }: { label: string; value: number | null | undefined; unit?: string; onSave: (v: number) => void; onClear?: () => void; min?: number; max?: number; step?: number | 'any'; help?: string; placeholder?: string }) {
  const [t, setT] = useState('');
  const saved = value == null ? '' : String(value);
  const rev = useSim((x) => x.project);
  useEffect(() => setT(saved), [saved, rev]);
  const send = () => {
    const v = Number(t.replace(',', '.'));
    if (t === '' && onClear) value != null && onClear(); // back to the value of the model
    else if (t === '' || !Number.isFinite(v)) setT(saved);
    else if (v !== value) onSave(v);
  };
  return (
    <label className={ui.field}>
      <span>{label}{unit ? ` (${unit})` : ''}{help && <Help title={label}>{help}</Help>}</span>
      <input className={ui.input} type="number" inputMode="decimal" min={min} max={max} step={step} value={t} placeholder={placeholder} onChange={(e) => setT(e.target.value)} onBlur={send} onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />
    </label>
  );
}

export const USE: Record<Use, string> = { process: 'água de processo', export: 'exportação', loss: 'perdas reais' };
export const KIND: Record<string, string> = { observado: 'observado', declarado: 'declarado', derivado: 'derivado', hipotese: 'hipótese', simulado: 'simulado', sintetico: 'sintético' };
const usesText = (input: Input) => {
  return [...new Set((input.water_uses ?? []).map((u) => `${USE[u.use]} (${KIND[u.kind] ?? u.kind})`))].join(', ');
};
const INTERVALS: [number, string][] = [[300, '5 min'], [900, '15 min'], [1800, '30 min'], [3600, '1 h'], [10800, '3 h'], [21600, '6 h'], [86400, '1 dia']];
const STEPS: [number, string][] = [[60, '1 min'], [300, '5 min'], [900, '15 min'], [1800, '30 min'], [3600, '1 h']];

const EXCHANGE: [number, string][] = [[86400, 'uma vez por dia'], [43200, 'a cada 12 h'], [21600, 'a cada 6 h'], [3600, 'a cada 1 h']];
export const REPRESENTATION: Record<Fidelity['representation'], string> = { network: 'tubulações cadastradas', skeleton: 'só as tubulações principais', sectors: 'um nó por setor' };
export const CALIBRATION: Record<Fidelity['calibration'], string> = { none: 'não calibrado', partial: 'parcialmente calibrado', calibrated: 'calibrado' };

/** What the network is. Only declared: the program does not judge it. */
function FidelityFields({ value }: { value: Fidelity | null }) {
  const [f, setF] = useState({ representation: value?.representation ?? '', calibration: value?.calibration ?? 'none', reference: value?.reference?.dataset ?? '', hypotheses: (value?.hypotheses ?? []).join('\n') });
  const bind = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    void edit({ fidelity: f.representation ? {
      representation: f.representation as Fidelity['representation'], calibration: f.calibration as Fidelity['calibration'],
      reference: f.calibration === 'none' ? null : { origin: 'informada no projeto', kind: 'declarado', ...value?.reference, dataset: f.reference.trim() }, hypotheses: f.hypotheses.split('\n').map((x) => x.trim()).filter(Boolean),
    } : null });
  };
  return (
    <details className={s.item}>
      <summary>Representação e calibração <span className={ui.faint}>{value ? `${REPRESENTATION[value.representation]}, ${CALIBRATION[value.calibration]}` : 'não declaradas'}</span></summary>
      <form className={s.form} onSubmit={save}>
        <label className={ui.field}><span>A rede representa</span><select className={ui.select} {...bind('representation')}><option value="">não declarado</option>{Object.entries(REPRESENTATION).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        {f.representation && (
          <>
            <label className={ui.field}><span>Calibração</span><select className={ui.select} {...bind('calibration')}>{Object.entries(CALIBRATION).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
            {f.calibration !== 'none' && <label className={ui.field}><span>Medições usadas na calibração</span><input className={ui.input} required {...bind('reference')} /></label>}
            <label className={ui.field}><span>Hipóteses, uma por linha</span><textarea className={ui.input} rows={3} {...bind('hypotheses')} /></label>
          </>
        )}
        <button className={`${ui.btn} ${ui.sm}`}>Salvar</button>
      </form>
    </details>
  );
}

export function SimPanel() {
  const { project, issues, saving } = useSim(useShallow((x) => ({ project: x.project, issues: x.issues, saving: x.saving })));
  const input = project?.input;
  return (
    <>
      {input ? <Settings input={input} saving={saving} /> : <ChooseModel />}
      {(issues.length > 0 || !!project?.issues.length) && <div className={a.section}><Issues issues={issues.length ? issues : project!.issues} /></div>}
      {input && <Runs />}
    </>
  );
}

function Settings({ input, saving }: { input: Input; saving: boolean }) {
  const sim = input.simulation;
  const el = useSim((x) => x.project!.elements);
  const n = (k: string) => el?.nodes.filter((x) => x.type === k).length ?? 0;
  const days = sim.duration_s / 86400;
  const [local, setLocal] = useState('');
  useEffect(() => setLocal(input.start.slice(0, 16)), [input.start]);
  return (
    <>
      <div className={a.section}>
        <h3 className={a.sectionTitle}>Modelo {saving && <LoaderCircle size={15} className="spin" />}</h3>
        <span className={ui.faint}>Nós: {n('junction')} · mananciais de nível fixo: {n('reservoir')} · reservatórios: {n('tank')} · trechos: {el?.links.length ?? 0} · revisão {input.model_revision}</span>
        {input.provenance.map((p, i) => <span key={i} className={ui.faint}>{p.dataset} · {p.kind}</span>)}
        {!el?.crs && <div className={`${ui.notice} ${ui.warn}`}>Modelo sem sistema de coordenadas: calcula, mas não aparece no mapa.</div>}
        <FidelityFields key={JSON.stringify(input.fidelity ?? null)} value={input.fidelity ?? null} />
        <ImportModel label="Trocar modelo" />
      </div>
      <div className={a.section}>
        <h3 className={a.sectionTitle}>Período</h3>
        <label className={ui.field}><span>Início</span>
          <input className={ui.input} type="datetime-local" value={local} onChange={(e) => setLocal(e.target.value)} onBlur={() => local && local !== input.start.slice(0, 16) && edit({ start: `${local}:00${/(Z|[+-]\d\d:\d\d)$/.exec(input.start)?.[0] ?? '-03:00'}` })} />
        </label>
        <div className={s.two}>
          <Num label="Duração" unit="dias" value={+days.toFixed(6)} min={0.01} max={3660} onSave={(v) => editSimulation({ duration_s: Math.round((v * 86400) / sim.output_interval_s) * sim.output_interval_s })} />
          <label className={ui.field}><span>Saída a cada</span>
            <select className={ui.select} value={sim.output_interval_s} onChange={(e) => editSimulation({ output_interval_s: +e.target.value })}>
              {[...INTERVALS, ...(INTERVALS.some(([v]) => v === sim.output_interval_s) ? [] : [[sim.output_interval_s, `${sim.output_interval_s} s`] as [number, string]])].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          <label className={ui.field}><span>Passo hidráulico</span>
            <select className={ui.select} value={sim.hydraulic_step_s} onChange={(e) => editSimulation({ hydraulic_step_s: +e.target.value })}>
              {[...STEPS, ...(STEPS.some(([v]) => v === sim.hydraulic_step_s) ? [] : [[sim.hydraulic_step_s, `${sim.hydraulic_step_s} s`] as [number, string]])].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
        </div>
      </div>
      <div className={a.section}>
        <h3 className={a.sectionTitle}>Demanda</h3>
        <div className={s.two}>
          <Num label="Multiplicador" value={sim.demand_multiplier} onSave={(v) => editSimulation({ demand_multiplier: v })} onClear={() => editSimulation({ demand_multiplier: null })} help="Fator aplicado a todas as demandas. Vazio: o valor do modelo." />
          <label className={ui.field}><span>Método</span>
            <select className={ui.select} value={sim.demand_model ?? ''} onChange={(e) => editSimulation({ demand_model: (e.target.value || null) as 'PDA' | 'DDA' | null })}>
              <option value="">do modelo</option><option value="PDA">dependente da pressão (PDA)</option><option value="DDA">fixa (DDA)</option>
            </select>
          </label>
          {sim.demand_model === 'PDA' && (
            <>
              <Num label="Pressão mínima" unit="mca" value={sim.minimum_pressure_mca} onSave={(v) => editSimulation({ minimum_pressure_mca: v })} onClear={() => editSimulation({ minimum_pressure_mca: null })} help="Abaixo dela o nó não recebe água." />
              <Num label="Pressão requerida" unit="mca" value={sim.required_pressure_mca} onSave={(v) => editSimulation({ required_pressure_mca: v })} onClear={() => editSimulation({ required_pressure_mca: null })} help="A partir dela o nó recebe toda a demanda." />
            </>
          )}
        </div>
        {!!input.water_uses?.length && <span className={ui.faint}>Demandas que não são consumo: {usesText(input)}</span>}
        {sim.demand_model === 'DDA' && <span className={ui.faint}>Com demanda fixa não há déficit nem atendimento calculados.</span>}
      </div>
      <SourcePanel input={input} />
      <RiverPanel input={input} />
      {!!(input.sources?.length || input.rivers?.length || input.wells?.length) && (
        <div className={a.section}>
          <label className={ui.field}><span>Troca entre a rede e as fontes <Help title="Troca entre a rede e as fontes">A cada passo, os limites de captação são refeitos com o volume e o nível do momento. Uma regra cruzada no meio do passo só vale no passo seguinte. Precisa ser múltipla do intervalo de saída. As séries continuam com um valor por dia.</Help></span>
            <select className={ui.select} value={sim.exchange_step_s ?? 86400} onChange={(e) => editSimulation({ exchange_step_s: +e.target.value === 86400 ? null : +e.target.value })}>
              {[...EXCHANGE, ...(EXCHANGE.some(([v]) => v === (sim.exchange_step_s ?? 86400)) ? [] : [[sim.exchange_step_s!, `${sim.exchange_step_s} s`] as [number, string]])].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select></label>
        </div>
      )}
      {!!el?.links.some((x) => x.type === 'pump') && (
        <div className={a.section}>
          <h3 className={a.sectionTitle}>Energia</h3>
          <Num label="Rendimento das bombas" unit="%" value={sim.pump_efficiency_pct} min={1} max={100} placeholder="não informado" onSave={(v) => editSimulation({ pump_efficiency_pct: v })} onClear={() => editSimulation({ pump_efficiency_pct: null })} help="Conjunto motor e bomba. Sem rendimento informado aqui ou no .inp, a energia não é calculada." />
        </div>
      )}
      <div className={a.section}>
        <h3 className={a.sectionTitle}>Condições alteradas <Help title="Condições alteradas">Valores diferentes do modelo, só neste cenário. Para incluir uma, selecione o elemento no mapa.</Help></h3>
        {!input.changes?.length && <span className={ui.faint}>Nenhuma. Selecione um elemento no mapa para alterar.</span>}
        <ul className={s.changes}>
          {input.changes?.map((c) => (
            <li key={`${c.element_kind}${c.element_id}${c.field}`}>
              <button className={s.link} onClick={() => useSim.setState({ selected: { kind: c.element_kind, id: c.element_id } })}>{c.element_id}</button>
              <span>{FIELD[c.field][0]}: {fieldValue(c)}</span>
              <button className={ui.iconBtn} onClick={() => setCondition(null, c)} aria-label={`Remover a condição de ${c.element_id}`} title="Voltar ao valor do modelo"><Trash2 size={15} /></button>
            </li>
          ))}
        </ul>
        <Scenario value={input.scenario_id} />
      </div>
    </>
  );
}

function Scenario({ value }: { value: string }) {
  const [t, setT] = useState(value);
  useEffect(() => setT(value), [value]);
  const id = t.trim().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^A-Za-z0-9_.-]+/g, '-').slice(0, 64);
  return (
    <label className={ui.field}><span>Nome do cenário <Help title="Nome do cenário">Executar de novo com o mesmo nome atualiza o resultado em foco; as execuções anteriores ficam no histórico.</Help></span>
      <input className={ui.input} value={t} maxLength={64} onChange={(e) => setT(e.target.value)} onBlur={() => (id && id !== value ? edit({ scenario_id: id }) : setT(value))} onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />
    </label>
  );
}

function ImportModel({ label }: { label: string }) {
  const p = useSim((x) => x.project);
  const current = useProject((x) => x.current);
  async function pick(f?: File) {
    if (!f || !current) return;
    try {
      const old = p?.input;
      const fresh = inputFromFile(await f.text(), f.name, current, old?.crs ?? 'EPSG:4326');
      const n = Number(/^r(\d+)$/.exec(old?.model_revision ?? '')?.[1] ?? (old ? 1 : 0)) + 1;
      // the new network keeps the period and the method already chosen; conditions belong to elements of the old one
      if (old && p) await edit({ ...fresh, model_revision: `r${String(n).padStart(2, '0')}`, start: old.start, simulation: old.simulation, scenario_id: old.scenario_id });
      else {
        await saveProject(current, p?.name ?? current, fresh);
        await openProject(current);
      }
    } catch (e) {
      toast((e as Error).message, 'erro');
    }
  }
  return (
    <label className={`${ui.btn} ${ui.sm} ${s.file}`}><Upload size={15} /> {label}
      <input type="file" accept=".inp,.json" onChange={(e) => (void pick(e.target.files?.[0]), (e.target.value = ''))} />
    </label>
  );
}

interface RegisteredModel { id: string; name: string; summary: { junctions: number; links: number }; validation: { ok: boolean } }
/** Project without a model: import one or take the network already in the register. */
function ChooseModel() {
  const current = useProject((x) => x.current);
  const name = useSim((x) => x.project?.name);
  const [models, setModels] = useState<RegisteredModel[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setModels([]);
    if (current) api<{ models: RegisteredModel[] }>(`/hydraulic/models?system=${encodeURIComponent(current)}`, { timeout: 10000 }).then((r) => setModels(r.models), () => undefined);
  }, [current]);
  async function take(m: RegisteredModel) {
    setBusy(true);
    try {
      const full = await api<{ inp: string; map: Record<string, { asset?: string }>; links: string[]; water_uses: Input['water_uses']; sectors: Input['sectors']; sources: Source[]; transfers: Transfer[]; source_notes: string[] }>(`/hydraulic/models/${m.id}/engine-input`);
      const input = inputFromFile(full.inp, `${m.name}.inp`, current!, 'EPSG:4326');
      const balance = full.sources.length > 0 && (await getEngine()).source_engine?.available;
      if (full.source_notes.length) toast(`Fora do balanço dos mananciais: ${full.source_notes.join(' ')}`);
      await saveProject(current!, name ?? current!, { ...input, source_map: full.map as never, water_uses: full.water_uses, sectors: full.sectors, sources: balance ? full.sources : [], transfers: balance ? full.transfers : [], provenance: [{ dataset: m.name.slice(0, 120), origin: 'cadastro do YbyGIS', kind: 'declarado' }] });
      await openProject(current!);
    } catch (e) {
      toast((e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  }
  if (!current) return <div className={a.section}><button className={ui.btn} onClick={() => useProject.setState({ dialog: true })}>Abrir, criar ou importar um projeto</button></div>;
  return (
    <div className={a.section}>
      <h3 className={a.sectionTitle}>Modelo hidráulico</h3>
      <span className={ui.faint}>O projeto ainda não tem um modelo para simular.</span>
      {models.map((m) => <button key={m.id} className={ui.btn} disabled={busy || !m.validation.ok} onClick={() => take(m)}>{busy && <LoaderCircle size={15} className="spin" />} Usar o modelo cadastrado: {m.name}</button>)}
      <ImportModel label="Importar .inp ou .json" />
    </div>
  );
}

function Runs() {
  const { runs, activeId, baseId } = useSim(useShallow((x) => ({ runs: x.runs, activeId: x.activeId, baseId: x.baseId })));
  return (
    <details className={a.section}>
      <summary className={s.summary}><History size={16} /> Histórico de execuções ({runs.length})</summary>
      <ul className={s.runs}>
        {runs.map((r) => (
          <li key={r.run_id} data-active={r.run_id === activeId}>
            <button className={s.link} onClick={() => showRun(r.run_id)} title={r.run_id}>{r.scenario_id}</button>
            <span className={ui.faint}>{new Date(r.created_at).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })} · {STATE[r.state]}{r.partial ? ' (parcial)' : ''}<br />{fmtAt(ms(r.start), r.start, false)} · {(r.duration_s / 86400).toLocaleString('pt-BR', { maximumFractionDigits: 2 })} dia(s)</span>
            <span className={ui.row}>
              <button className={`${ui.btn} ${ui.sm}`} aria-pressed={baseId === r.run_id} onClick={() => setBase(baseId === r.run_id ? null : r.run_id)}>{baseId === r.run_id ? 'Base ✓' : 'Base'}</button>
              <button className={`${ui.btn} ${ui.sm}`} onClick={() => reuseInput(r.run_id)}>Usar entradas</button>
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
