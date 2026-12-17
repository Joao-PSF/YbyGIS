/** Storage behind the fixed-level nodes of the model, and transfers between sources: without it a source never runs out. The server calculates and checks; here it is only edited. */
import { useEffect, useState } from 'react';
import { useShallow } from 'zustand/react/shallow';
import s from './sim.module.scss';
import a from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { Help } from '../components/Help';
import { KIND, Num } from './SimPanel';
import { n, parseCurve, parseDaily } from './source';
import { edit, getEngine, useSim, type Daily, type Input, type Source, type Transfer } from './store';

export function SourcePanel({ input }: { input: Input }) {
  const reservoirs = useSim(useShallow((x) => x.project?.elements?.nodes.filter((k) => k.type === 'reservoir').map((k) => k.id) ?? []));
  const valves = useSim(useShallow((x) => x.project?.elements?.links.filter((k) => k.type === 'FCV').map((k) => k.id) ?? []));
  const [ready, setReady] = useState<boolean | null>(null);
  const [adding, setAdding] = useState(false);
  useEffect(() => void getEngine().then((e) => setReady(!!e.source_engine?.available), () => setReady(false)), []);
  const sources = input.sources ?? [];
  const transfers = input.transfers ?? [];
  const taken = [...sources, ...(input.rivers ?? []), ...(input.wells ?? [])];
  if (!reservoirs.length) return null;
  const put = (i: number, patch: Partial<Source>) => edit({ sources: sources.map((x, k) => (k === i ? { ...x, ...patch } : x)) });
  const remove = (x: Source) => edit({ sources: sources.filter((k) => k !== x), transfers: transfers.filter((t) => ![t.from_source, t.to_source].includes(keyOf(x))) });
  const putTransfer = (i: number, patch: Partial<Transfer>) => edit({ transfers: transfers.map((x, k) => (k === i ? { ...x, ...patch } : x)) });
  return (
    <div className={a.section}>
      <h3 className={a.sectionTitle}>Mananciais <Help title="Mananciais">Com o balanço, o Ribasim calcula o volume dia a dia e o EPANET retira até o limite de cada dia. O que a rede não retira fica no manancial. Sem ele, o nível é fixo e a água não acaba.</Help></h3>
      {!sources.length && <span className={ui.faint}>Nível fixo, sem limite de volume.</span>}
      {ready === false && <span className={ui.faint}>O balanço dos mananciais não está disponível neste servidor (Ribasim não instalado).</span>}
      {ready && !valves.length && <span className={ui.faint}>O balanço precisa de uma válvula de controle de vazão (FCV) na captação do modelo.</span>}
      {sources.map((x, i) => (
        <details key={keyOf(x)} className={s.item} open={sources.length === 1 || undefined}>
          <summary>{nameOf(x)} <span className={ui.faint}>{x.initial_volume_hm3.toLocaleString('pt-BR')} de {x.capacity_hm3.toLocaleString('pt-BR')} hm³</span></summary>
          <div className={s.form}>
            <Fields source={x} put={(patch) => put(i, patch)} />
            <button className={s.link} onClick={() => remove(x)}>{x.node_id ? 'Voltar ao nível fixo' : 'Remover o manancial'}</button>
          </div>
        </details>
      ))}
      {ready && valves.length > 0 && !adding && <button className={`${ui.btn} ${ui.sm}`} onClick={() => setAdding(true)}>{sources.length ? 'Incluir manancial' : 'Calcular o balanço do manancial'}</button>}
      {adding && <NewSource sources={sources} nodes={reservoirs.filter((x) => !taken.some((k) => k.node_id === x))} valves={valves.filter((x) => !taken.some((k) => k.intake_link === x))} onDone={() => setAdding(false)} />}
      {sources.length > 1 && (
        <>
          <h3 className={a.sectionTitle}>Transferências <Help title="Transferências">Água bruta levada de um manancial a outro, em um só sentido. O que sai da origem é igual ao que chega, mais a perda e o que está em trânsito. A água que chega em um dia pode ser usada a partir do dia seguinte.</Help></h3>
          {transfers.map((t, i) => (
            <details key={t.id} className={s.item}>
              <summary>{t.name ?? t.id} <span className={ui.faint}>{t.capacity_ls.toLocaleString('pt-BR')} L/s{t.stage === 'planned' && ' · planejada'}</span></summary>
              <div className={s.form}>
                <TransferFields t={t} put={(patch) => putTransfer(i, patch)} />
                <button className={s.link} onClick={() => edit({ transfers: transfers.filter((k) => k !== t) })}>Remover a transferência</button>
              </div>
            </details>
          ))}
          <NewTransfer sources={sources} transfers={transfers} />
        </>
      )}
    </div>
  );
}

const keyOf = (x: Source) => (x.node_id ?? x.id)!;
const nameOf = (x: Source) => x.name ?? keyOf(x);
const fresh = (prefix: string, used: string[]) => {
  let i = used.length + 1;
  while (used.includes(`${prefix}-${i}`)) i++;
  return `${prefix}-${i}`;
};

function NewTransfer({ sources, transfers }: { sources: Source[]; transfers: Transfer[] }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ from: keyOf(sources[1]), to: keyOf(sources[0]), capacity: '' });
  const bind = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  if (!open) return <button className={`${ui.btn} ${ui.sm}`} onClick={() => setOpen(true)}>Incluir transferência</button>;
  const name = (id: string) => nameOf(sources.find((x) => keyOf(x) === id)!);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    await edit({ transfers: [...transfers, { id: fresh('TRANSF', transfers.map((x) => x.id)), name: `${name(f.from)} → ${name(f.to)}`.slice(0, 120), from_source: f.from, to_source: f.to, capacity_ls: n(f.capacity) }] });
    if (!useSim.getState().issues.length) setOpen(false);
  }
  const list = sources.map((x) => <option key={keyOf(x)} value={keyOf(x)}>{nameOf(x)}</option>);
  return (
    <form className={s.form} onSubmit={save}>
      <div className={s.two}>
        <label className={ui.field}><span>Origem</span><select className={ui.select} {...bind('from')}>{list}</select></label>
        <label className={ui.field}><span>Destino</span><select className={ui.select} {...bind('to')}>{list}</select></label>
        <label className={ui.field}><span>Capacidade da adutora (L/s)</span><input className={ui.input} type="number" step="any" min={0} required {...bind('capacity')} /></label>
      </div>
      <div className={s.actions}><button className={`${ui.btn} ${ui.sm} ${ui.primary}`}>Incluir</button><button type="button" className={`${ui.btn} ${ui.sm}`} onClick={() => setOpen(false)}>Cancelar</button></div>
    </form>
  );
}

function TransferFields({ t, put }: { t: Transfer; put: (patch: Partial<Transfer>) => void }) {
  const period = t.periods?.[0];
  const setPeriod = (since: string, until: string) => put({ periods: since ? [{ since, until: until || null }] : [] });
  return (
    <>
      <div className={s.two}>
        <Num label="Capacidade da adutora" unit="L/s" value={t.capacity_ls} onSave={(v) => put({ capacity_ls: v })} />
        <Num label="Capacidade da elevatória" unit="L/s" value={t.pump_capacity_ls} placeholder="sem elevatória" onSave={(v) => put({ pump_capacity_ls: v })} onClear={() => put({ pump_capacity_ls: null })} help="Vale a menor das duas capacidades." />
        <Num label="Operação" unit="h/dia" value={t.hours_per_day ?? 24} max={24} onSave={(v) => put({ hours_per_day: v })} />
        <label className={ui.field}><span>Situação da obra</span>
          <select className={ui.select} value={t.stage ?? 'existing'} onChange={(e) => put({ stage: e.target.value as Transfer['stage'] })}><option value="existing">existente</option><option value="planned">planejada</option></select></label>
        {(t.periods?.length ?? 0) > 1 ? <span className={ui.faint}>{t.periods!.length} períodos de operação, editáveis na entrada JSON.</span> : (
          <>
            <Day label="Opera desde" value={period?.since} onSave={(v) => setPeriod(v, period?.until ?? '')} />
            <Day label="Opera até" value={period?.until} disabled={!period} onSave={(v) => setPeriod(period!.since, v)} />
          </>
        )}
        <Num label="Perda no caminho" unit="%" value={t.loss_pct ?? 0} max={99.9} onSave={(v) => put({ loss_pct: v, loss_kind: v ? t.loss_kind ?? 'hipotese' : null })} />
        {!!t.loss_pct && <label className={ui.field}><span>Origem da perda</span>
          <select className={ui.select} value={t.loss_kind ?? ''} onChange={(e) => put({ loss_kind: e.target.value })}>{Object.entries(KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>}
        <Num label="Tempo de trânsito" unit="dias" value={t.travel_days ?? 0} max={60} step={1} onSave={(v) => put({ travel_days: Math.round(v) })} />
        <Num label="Volume mínimo na origem" unit="hm³" value={t.from_min_volume_hm3 ?? 0} onSave={(v) => put({ from_min_volume_hm3: v })} help="Abaixo dele a transferência para." />
        <Num label="Operar com destino abaixo de" unit="hm³" value={t.to_below_hm3} placeholder="sempre" onSave={(v) => put({ to_below_hm3: v })} onClear={() => put({ to_below_hm3: null })} />
        <label className={ui.field}><span>Prioridade na origem</span>
          <select className={ui.select} value={t.priority ?? 'after_supply'} onChange={(e) => put({ priority: e.target.value as Transfer['priority'] })}><option value="after_supply">depois do abastecimento</option><option value="before_supply">antes do abastecimento</option></select></label>
      </div>
      {t.stage === 'planned' && !period && <span className={ui.faint}>Obra planejada sem data de início: não transfere água neste cenário.</span>}
    </>
  );
}

/** Saved when the field is left: a date being typed passes through years that nobody meant. */
function Day({ label, value, disabled, onSave }: { label: string; value?: string | null; disabled?: boolean; onSave: (v: string) => void }) {
  return <label className={ui.field}><span>{label}</span><input key={value ?? ''} className={ui.input} type="date" disabled={disabled} defaultValue={value ?? ''} onBlur={(e) => e.target.value !== (value ?? '') && onSave(e.target.value)} /></label>;
}

function NewSource({ sources, nodes, valves, onDone }: { sources: Source[]; nodes: string[]; valves: string[]; onDone: () => void }) {
  const [f, setF] = useState({ name: '', node: (valves.length && nodes[0]) || '', valve: valves[0] ?? '', curve: '', capacity: '', initial: '', inflow: '', evaporation: '' });
  const [error, setError] = useState('');
  const bind = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  async function save(e: React.FormEvent) {
    e.preventDefault();
    try {
      const daily = (t: string): Daily => ({ values: parseDaily(t), kind: 'hipotese' });
      const at = f.node ? { node_id: f.node, intake_link: f.valve } : { id: fresh('MANANCIAL', sources.map(keyOf)) };
      await edit({ sources: [...sources, { ...at, name: f.name.trim() || null, level_volume: parseCurve(f.curve), capacity_hm3: n(f.capacity), initial_volume_hm3: n(f.initial), inflow_m3s: daily(f.inflow), evaporation_mm_day: daily(f.evaporation) }] });
      if (!useSim.getState().issues.length) onDone();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  return (
    <form className={s.form} onSubmit={save}>
      <div className={s.two}>
        <label className={ui.field}><span>Nome</span><input className={ui.input} maxLength={120} {...bind('name')} /></label>
        <label className={ui.field}><span>Nó do manancial</span><select className={ui.select} {...bind('node')}>{valves.length > 0 && nodes.map((x) => <option key={x}>{x}</option>)}{sources.length > 0 && <option value="">fora da rede</option>}</select></label>
        {f.node && <label className={ui.field}><span>Válvula da captação</span><select className={ui.select} {...bind('valve')}>{valves.map((x) => <option key={x}>{x}</option>)}</select></label>}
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

/** With `onClear` the series may be absent: an empty box is "not informed", not zero. */
function Series({ label, unit, help, value, onSave, onClear }: { label: string; unit: string; help: string; value: Daily | null | undefined; onSave: (v: Daily) => void; onClear?: () => void }) {
  const saved = (value?.values ?? []).map((v) => v.toLocaleString('pt-BR', { maximumFractionDigits: 6, useGrouping: false })).join(' ');
  const [t, setT] = useState(saved);
  const [error, setError] = useState('');
  const rev = useSim((x) => x.project);
  useEffect(() => (setT(saved), setError('')), [saved, rev]);
  const send = () => {
    if (t === saved) return;
    if (onClear && !t.trim()) return onClear();
    try {
      onSave({ kind: 'hipotese', ...value, values: parseDaily(t) });
    } catch (e) {
      setError((e as Error).message);
    }
  };
  return (
    <>
      <label className={ui.field}><span>{label} ({unit}){(value?.values.length ?? 0) > 1 && `, ${value!.values.length} dias`} <Help title={label}>{help} Um valor constante ou um por dia, separados por espaço.</Help></span>
        <input className={ui.input} value={t} placeholder={onClear && 'não informada'} onChange={(e) => setT(e.target.value)} onBlur={send} onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} aria-invalid={!!error} /></label>
      <label className={ui.field}><span>Origem do dado</span>
        <select className={ui.select} value={value?.kind ?? 'hipotese'} disabled={!value} onChange={(e) => onSave({ ...value!, kind: e.target.value })} aria-label={`Origem de ${label}`}>{Object.entries(KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
      {error && <span className={s.flag} role="alert">{error}</span>}
    </>
  );
}

function Fields({ source, put }: { source: Source; put: (patch: Partial<Source>) => void }) {
  const coupled = !!source.node_id;
  const other = source.other_use;
  const rule = source.limits?.[0];
  const more = (source.limits?.length ?? 0) > 1;
  const nominal = useSim((x) => x.project?.elements?.links.find((k) => k.id === source.intake_link)?.attributes.setting ?? 0);
  const setRule = (patch: Partial<NonNullable<typeof rule>>) => put({ limits: [{ below_hm3: source.capacity_hm3, max_ls: nominal, ...rule, // a new rule changes nothing until it is edited
     ...patch }] });
  return (
    <>
      <span className={ui.faint}>{coupled ? `Nó ${source.node_id} · captação pela válvula ${source.intake_link}` : 'Fora da rede: só transferências e usos próprios'} · curva com {source.level_volume.length} pontos, capacidade {source.capacity_hm3.toLocaleString('pt-BR')} hm³</span>
      <div className={s.two}>
        <Num label="Volume inicial" unit="hm³" value={source.initial_volume_hm3} max={source.capacity_hm3} onSave={(v) => put({ initial_volume_hm3: v })} />
        <Num label="Volume morto" unit="hm³" value={source.dead_volume_hm3 ?? 0} max={source.capacity_hm3} onSave={(v) => put({ dead_volume_hm3: v })} help="Abaixo dele ninguém retira água. A evaporação continua." />
        {coupled && <Num label="Volume mínimo da captação" unit="hm³" value={source.min_operable_volume_hm3 ?? 0} max={source.capacity_hm3} onSave={(v) => put({ min_operable_volume_hm3: v })} help="Abaixo dele a captação não retira água, mesmo com volume no manancial." />}
        {coupled && <Num label="Outorga da captação" unit="L/s" value={source.license_ls} placeholder="não informada" onSave={(v) => put({ license_ls: v })} onClear={() => put({ license_ls: null })} />}
        <Series label="Afluência" unit="m³/s" value={source.inflow_m3s} onSave={(v) => put({ inflow_m3s: v })} help="Vazão que entra no manancial. Chuva não é convertida em vazão." />
        <Series label="Evaporação" unit="mm/dia" value={source.evaporation_mm_day} onSave={(v) => put({ evaporation_mm_day: v })} help="Lâmina evaporada, aplicada à área do dia. Se já descontar a chuva sobre o espelho, deixe vazia a chuva sobre o espelho." />
        <Series label="Chuva sobre o espelho" unit="mm/dia" value={source.rain_mm_day} onSave={(v) => put({ rain_mm_day: v })} onClear={() => put({ rain_mm_day: null })} help="Só a chuva que cai no lago, sobre a área do início do dia." />
        <Series label="Descarga ao rio" unit="m³/s" value={source.release_m3s} onSave={(v) => put({ release_m3s: v })} onClear={() => put({ release_m3s: null })} help="Vazão remanescente a jusante. Sai antes de todos os usos." />
      </div>
      {!!source.intake_periods?.length && <span className={ui.faint}>Períodos de operação da captação: {source.intake_periods.length}, editáveis na entrada JSON.</span>}
      {source.extra_loss && <span className={ui.faint}>Outras perdas: {source.extra_loss.reason}, editáveis na entrada JSON.</span>}
      {!coupled ? null : more ? <span className={ui.faint}>Regra de captação com {source.limits!.length} faixas, editável na entrada JSON.</span> : rule ? (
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
      {coupled && <label className={ui.row}><input type="checkbox" checked={!!source.head_follows_level} onChange={(e) => put({ head_follows_level: e.target.checked })} /> Nível do nó acompanha o manancial <Help title="Nível do nó">Só quando a curva e a rede usam a mesma referência de cota.</Help></label>}
    </>
  );
}
