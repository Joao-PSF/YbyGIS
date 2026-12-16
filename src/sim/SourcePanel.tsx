/** Storage behind the fixed-level node of the model: without it the source never runs out. The server calculates and checks; here it is only edited. */
import { useEffect, useState } from 'react';
import { useShallow } from 'zustand/react/shallow';
import s from './sim.module.scss';
import a from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { Help } from '../components/Help';
import { KIND, Num } from './SimPanel';
import { n, parseCurve, parseDaily } from './source';
import { edit, getEngine, useSim, type Daily, type Input, type Source } from './store';

export function SourcePanel({ input }: { input: Input }) {
  const reservoirs = useSim(useShallow((x) => x.project?.elements?.nodes.filter((k) => k.type === 'reservoir').map((k) => k.id) ?? []));
  const valves = useSim(useShallow((x) => x.project?.elements?.links.filter((k) => k.type === 'FCV').map((k) => k.id) ?? []));
  const [ready, setReady] = useState<boolean | null>(null);
  const [adding, setAdding] = useState(false);
  useEffect(() => void getEngine().then((e) => setReady(!!e.source_engine?.available), () => setReady(false)), []);
  const source = input.sources?.[0];
  if (!reservoirs.length) return null;
  return (
    <div className={a.section}>
      <h3 className={a.sectionTitle}>Manancial <Help title="Manancial">Com o balanço, o Ribasim calcula o volume dia a dia e o EPANET retira até o limite de cada dia. O que a rede não retira fica no manancial. Sem ele, o nível é fixo e a água não acaba.</Help></h3>
      {source ? <Fields source={source} /> : (
        <>
          <span className={ui.faint}>Nível fixo, sem limite de volume.</span>
          {ready === false && <span className={ui.faint}>O balanço do manancial não está disponível neste servidor (Ribasim não instalado).</span>}
          {ready && !valves.length && <span className={ui.faint}>O balanço precisa de uma válvula de controle de vazão (FCV) na captação do modelo.</span>}
          {ready && valves.length > 0 && !adding && <button className={`${ui.btn} ${ui.sm}`} onClick={() => setAdding(true)}>Calcular o balanço do manancial</button>}
          {adding && <NewSource nodes={reservoirs} valves={valves} onDone={() => setAdding(false)} />}
        </>
      )}
    </div>
  );
}

function NewSource({ nodes, valves, onDone }: { nodes: string[]; valves: string[]; onDone: () => void }) {
  const [f, setF] = useState({ node: nodes[0], valve: valves[0], curve: '', capacity: '', initial: '', inflow: '', evaporation: '' });
  const [error, setError] = useState('');
  const bind = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  async function save(e: React.FormEvent) {
    e.preventDefault();
    try {
      const daily = (t: string): Daily => ({ values: parseDaily(t), kind: 'hipotese' });
      await edit({ sources: [{ node_id: f.node, intake_link: f.valve, level_volume: parseCurve(f.curve), capacity_hm3: n(f.capacity), initial_volume_hm3: n(f.initial), inflow_m3s: daily(f.inflow), evaporation_mm_day: daily(f.evaporation) }] });
      if (!useSim.getState().issues.length) onDone();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <form className={s.form} onSubmit={save}>
      <div className={s.two}>
        <label className={ui.field}><span>Nó do manancial</span><select className={ui.select} {...bind('node')}>{nodes.map((x) => <option key={x}>{x}</option>)}</select></label>
        <label className={ui.field}><span>Válvula da captação</span><select className={ui.select} {...bind('valve')}>{valves.map((x) => <option key={x}>{x}</option>)}</select></label>
      </div>
      <label className={ui.field}><span>Curva cota:volume (m:hm³)</span><input className={ui.input} placeholder="110:0; 120:40" required {...bind('curve')} /></label>
      <div className={s.two}>
        <label className={ui.field}><span>Capacidade (hm³)</span><input className={ui.input} type="number" step="any" min={0} required {...bind('capacity')} /></label>
        <label className={ui.field}><span>Volume inicial (hm³)</span><input className={ui.input} type="number" step="any" min={0} required {...bind('initial')} /></label>
        <label className={ui.field}><span>Afluência (m³/s)</span><input className={ui.input} required {...bind('inflow')} /></label>
        <label className={ui.field}><span>Evaporação (mm/dia)</span><input className={ui.input} required {...bind('evaporation')} /></label>
      </div>
      {error && <span className={s.flag} role="alert">{error}</span>}
      <div className={s.actions}><button className={`${ui.btn} ${ui.sm} ${ui.primary}`}>Incluir</button><button type="button" className={`${ui.btn} ${ui.sm}`} onClick={onDone}>Cancelar</button></div>
    </form>
  );
}

function Series({ label, unit, help, value, onSave }: { label: string; unit: string; help: string; value: Daily; onSave: (v: Daily) => void }) {
  const saved = value.values.map((v) => v.toLocaleString('pt-BR', { maximumFractionDigits: 6, useGrouping: false })).join(' ');
  const [t, setT] = useState(saved);
  const [error, setError] = useState('');
  const rev = useSim((x) => x.project);
  useEffect(() => (setT(saved), setError('')), [saved, rev]);
  const send = () => {
    if (t === saved) return;
    try {
      onSave({ ...value, values: parseDaily(t) });
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <>
      <label className={ui.field}><span>{label} ({unit}){value.values.length > 1 && `, ${value.values.length} dias`} <Help title={label}>{help} Um valor constante ou um por dia, separados por espaço.</Help></span>
        <input className={ui.input} value={t} onChange={(e) => setT(e.target.value)} onBlur={send} onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} aria-invalid={!!error} /></label>
      <label className={ui.field}><span>Origem do dado</span>
        <select className={ui.select} value={value.kind} onChange={(e) => onSave({ ...value, kind: e.target.value })} aria-label={`Origem de ${label}`}>{Object.entries(KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
      {error && <span className={s.flag} role="alert">{error}</span>}
    </>
  );
}

function Fields({ source }: { source: Source }) {
  const put = (patch: Partial<Source>) => edit({ sources: [{ ...source, ...patch }] });
  const other = source.other_use;
  const rule = source.limits?.[0];
  const more = (source.limits?.length ?? 0) > 1;
  const nominal = useSim((x) => x.project?.elements?.links.find((k) => k.id === source.intake_link)?.attributes.setting ?? 0);
  const setRule = (patch: Partial<NonNullable<typeof rule>>) => put({ limits: [{ below_hm3: source.capacity_hm3, max_ls: nominal, ...rule, // a new rule changes nothing until it is edited
     ...patch }] });
  return (
    <>
      <span className={ui.faint}>Nó {source.node_id} · captação pela válvula {source.intake_link} · curva com {source.level_volume.length} pontos, capacidade {source.capacity_hm3.toLocaleString('pt-BR')} hm³</span>
      <div className={s.two}>
        <Num label="Volume inicial" unit="hm³" value={source.initial_volume_hm3} max={source.capacity_hm3} onSave={(v) => put({ initial_volume_hm3: v })} />
        <Num label="Volume mínimo da captação" unit="hm³" value={source.min_operable_volume_hm3 ?? 0} max={source.capacity_hm3} onSave={(v) => put({ min_operable_volume_hm3: v })} help="Abaixo dele a captação não retira água, mesmo com volume no manancial." />
        <Series label="Afluência" unit="m³/s" value={source.inflow_m3s} onSave={(v) => put({ inflow_m3s: v })} help="Vazão que entra no manancial. Chuva não é convertida em vazão." />
        <Series label="Evaporação" unit="mm/dia" value={source.evaporation_mm_day} onSave={(v) => put({ evaporation_mm_day: v })} help="Lâmina evaporada, aplicada à área do dia. Se já descontar a chuva sobre o espelho, não some essa chuva na afluência." />
      </div>
      {more ? <span className={ui.faint}>Regra de captação com {source.limits!.length} faixas, editável na entrada JSON.</span> : rule ? (
        <div className={s.two}>
          <Num label="Restringir abaixo de" unit="hm³" value={rule.below_hm3} onSave={(v) => setRule({ below_hm3: v })} />
          <Num label="Limite da captação" unit="L/s" value={rule.max_ls} onSave={(v) => setRule({ max_ls: v })} />
          <button className={s.link} onClick={() => put({ limits: [] })}>Remover a regra</button>
        </div>
      ) : <button className={`${ui.btn} ${ui.sm}`} onClick={() => setRule({})}>Incluir regra de restrição</button>}
      {other ? (
        <div className={s.two}>
          <label className={ui.field}><span>Outro uso</span><input key={other.name} className={ui.input} defaultValue={other.name} maxLength={120} onBlur={(e) => e.target.value.trim() && e.target.value !== other.name && put({ other_use: { ...other, name: e.target.value.trim() } })} /></label>
          <label className={ui.field}><span>Prioridade</span>
            <select className={ui.select} value={other.priority} onChange={(e) => put({ other_use: { ...other, priority: e.target.value as typeof other.priority } })}><option value="after_supply">depois do abastecimento</option><option value="before_supply">antes do abastecimento</option></select></label>
          <Series label="Demanda do outro uso" unit="m³/s" value={other.demand_m3s} onSave={(v) => put({ other_use: { ...other, demand_m3s: v } })} help="Retirada direta do manancial, fora da rede." />
          <Num label="Outro uso para abaixo de" unit="hm³" value={other.min_volume_hm3 ?? 0} onSave={(v) => put({ other_use: { ...other, min_volume_hm3: v } })} />
          <button className={s.link} onClick={() => put({ other_use: null })}>Remover o outro uso</button>
        </div>
      ) : <button className={`${ui.btn} ${ui.sm}`} onClick={() => put({ other_use: { name: 'outro uso', demand_m3s: { values: [0], kind: 'hipotese' }, priority: 'after_supply' } })}>Incluir outro uso</button>}
      <label className={ui.row}><input type="checkbox" checked={!!source.head_follows_level} onChange={(e) => put({ head_follows_level: e.target.checked })} /> Nível do nó acompanha o manancial <Help title="Nível do nó">Só quando a curva e a rede usam a mesma referência de cota.</Help></label>
      <button className={s.link} onClick={() => edit({ sources: [] })}>Voltar ao nível fixo</button>
    </>
  );
}
