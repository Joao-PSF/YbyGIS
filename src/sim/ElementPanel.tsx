/** Right panel: the selected element, its values at the instant, its series in both compared runs and the conditions that can change. */
import { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import a from '../App.module.scss';
import s from './sim.module.scss';
import ui from '../styles/ui.module.scss';
import { SeriesChart } from '../water/Chart';
import { FIELD, KIND, USE } from './SimPanel';
import { RESTRICTION } from './source';
import { activeRun, fmtAt, getSeries, ms, setCondition, setUse, useSim, type Change, type Elements, type Field, type SimElement, type Use } from './store';

const TYPE: Record<string, string> = { junction: 'Nó', reservoir: 'Manancial', tank: 'Reservatório', pipe: 'Tubulação', pump: 'Bomba', source: 'Manancial fora da rede', transfer: 'Transferência', river: 'Rio', well: 'Poço' };
const ATTR: Record<string, [string, string]> = {
  elevation_m: ['Cota', 'm'], head_m: ['Nível', 'm'], demand_ls: ['Demanda base', 'L/s'], init_level_m: ['Nível inicial', 'm'], min_level_m: ['Nível mínimo', 'm'], max_level_m: ['Nível máximo', 'm'],
  max_volume_m3: ['Volume máximo', 'm³'], initial_status: ['Situação inicial', ''], diameter_mm: ['Diâmetro', 'mm'], length_m: ['Comprimento', 'm'], roughness: ['Rugosidade', ''], setting: ['Regulagem', ''],
  capacity_hm3: ['Capacidade', 'hm³'], spill_level_m: ['Cota de sangria', 'm'], dead_volume_hm3: ['Volume morto', 'hm³'], min_operable_volume_hm3: ['Volume mínimo da captação', 'hm³'],
};
const FIELDS: Record<string, Field[]> = { junction: ['demand_ls'], reservoir: ['head_m'], tank: ['init_level_m'], pipe: ['status', 'diameter_mm', 'roughness'], pump: ['status'] };
const STORAGE: [string, string, string][] = [['source_volume', 'Volume do manancial', 'hm³'], ['source_level', 'Cota do manancial', 'm']];
const DAILY: [string, string, string][] = [['source_inflow_volume', 'Afluência no dia', 'm³'], ['source_rain_volume', 'Chuva sobre o espelho no dia', 'm³'], ['source_evaporation_volume', 'Evaporação no dia', 'm³'], ['source_extra_loss_volume', 'Outras perdas no dia', 'm³'],
  ['source_spill_volume', 'Vertimento no dia', 'm³'], ['source_release_volume', 'Descarga ao rio no dia', 'm³'], ['source_other_served_volume', 'Outro uso no dia', 'm³'], ['source_transfer_in_volume', 'Recebido de transferências no dia', 'm³'], ['source_transfer_out_volume', 'Enviado a transferências no dia', 'm³']];
const SERIES: Record<string, [string, string, string][]> = {
  source: [...STORAGE, ...DAILY],
  transfer: [['transfer_sent_volume', 'Enviado no dia', 'm³'], ['transfer_received_volume', 'Recebido no dia', 'm³'], ['transfer_loss_volume', 'Perda no dia', 'm³'], ['transfer_transit_volume', 'Em trânsito no fim do dia', 'm³'], ['transfer_limit', 'Capacidade disponível no dia', 'L/s']],
  junction: [['pressure', 'Pressão', 'mca'], ['demand_served', 'Vazão entregue', 'L/s'], ['demand_deficit', 'Déficit', 'L/s'],
    ['process_served_volume', 'Água de processo no intervalo', 'm³'], ['export_served_volume', 'Exportação no intervalo', 'm³'], ['loss_served_volume', 'Perdas reais no intervalo', 'm³']], reservoir: [['withdrawal', 'Captação', 'L/s'],
    ...STORAGE, ['source_authorized', 'Limite pela capacidade, outorga e regra', 'L/s'], ['source_available', 'Vazão disponível no dia', 'L/s'], ['source_limit', 'Limite aplicado à captação', 'L/s'],
    ['source_supply_volume', 'Retirada da rede no dia', 'm³'], ...DAILY, ['source_gap_volume', 'Diferença entre os motores no dia', 'm³'],
    ['river_flow', 'Vazão do rio', 'm³/s'], ['river_gauge', 'Leitura da régua', 'm'], ['river_level', 'Cota da água na captação', 'm'], ['river_depth', 'Profundidade na captação', 'm'], ['river_margin', 'Folga de nível da captação', 'm'],
    ['river_available', 'Vazão disponível para captar', 'L/s'], ['river_physical', 'Capacidade das estruturas neste nível', 'L/s'], ['river_authorized', 'Limite por válvula, outorga, regra, ETA e paradas', 'L/s'], ['river_limit', 'Limite aplicado à captação', 'L/s'],
    ['river_supply_volume', 'Captado no dia', 'm³'], ['river_other_served_volume', 'Outro uso no dia', 'm³'], ['river_upstream_volume', 'Captado a montante no dia', 'm³'], ['river_downstream_volume', 'Segue pelo rio no dia', 'm³'],
    ['well_limit', 'Limite do poço', 'L/s'], ['well_sustainable_volume', 'Volume sustentável no dia', 'm³'], ['well_supply_volume', 'Captado no dia', 'm³']],
  pump: [['flow', 'Vazão', 'L/s'], ['status', 'Situação (1 = ligada)', ''], ['pump_energy', 'Energia no intervalo', 'kWh']], tank: [['level', 'Nível', 'm'], ['stored_volume', 'Volume', 'm³']], link: [['flow', 'Vazão', 'L/s'], ['velocity', 'Velocidade', 'm/s'], ['status', 'Situação (1 = aberto)', '']],
};

/** `role`: what stands behind a fixed-level node. */
type Found = SimElement & { name?: string; role?: 'source' | 'river' | 'well' };
/** Network element, or a source or transfer that exists only in the balance. */
function find(elements: Elements | null, { kind, id }: { kind: 'node' | 'link'; id: string }): Found | undefined {
  const own = (kind === 'node' ? elements?.nodes : elements?.links)?.find((x) => x.id === id);
  const lake = kind === 'node' ? elements?.sources?.find((x) => x.id === id) : undefined;
  for (const role of ['river', 'well'] as const) {
    const x = own && kind === 'node' && elements?.[`${role}s`]?.find((k) => k.id === id);
    if (x) return { ...own, name: x.name, role };
  }
  if (own) return lake ? { ...own, name: lake.name, attributes: { ...own.attributes, ...lake.attributes } } : own;
  if (lake) return { id, name: lake.name, type: 'source', attributes: lake.attributes };
  const t = kind === 'link' && elements?.transfers?.find((x) => x.id === id);
  const name = (x: string) => elements?.sources?.find((k) => k.id === x)?.name ?? x;
  return t ? { id, name: t.name, type: 'transfer', attributes: {}, from_node: name(t.from_source), to_node: name(t.to_source) } : undefined;
}

export function ElementPanel() {
  const { selected, elements } = useSim(useShallow((x) => ({ selected: x.selected, elements: x.elements })));
  const el = selected && find(elements, selected);
  if (!selected || !el) return null;
  return (
    <section className={`${ui.panel} ${a.rightPanel}`} aria-label={`Elemento ${el.id}`}>
      <header className={ui.panelHeader}>
        <h2 className={ui.panelTitle}>{el.name ?? el.id}<span className={ui.faint}> {TYPE[el.role ?? el.type] ?? TYPE[el.type] ?? `Válvula ${el.type}`}</span></h2>
        <button className={ui.iconBtn} onClick={() => useSim.setState({ selected: null })} aria-label="Fechar"><X size={18} /></button>
      </header>
      <div className={ui.panelBody}>
        <ElementSeries key={el.id} kind={selected.kind} el={el} />
        {selected.kind === 'node' && <RiverIntake id={el.id} />}
        {FIELDS[el.type] && <Conditions key={`c${el.id}`} kind={selected.kind} el={el} />}
        {el.type === 'junction' && <WaterUse el={el} />}
        <div className={a.section}>
          {Object.entries(el.attributes ?? {}).map(([k, v]) => <div key={k} className={a.kv}><span>{ATTR[k]?.[0] ?? k}</span><span>{k === 'initial_status' ? (v ? 'aberto' : 'fechado') : `${v.toLocaleString('pt-BR', { maximumFractionDigits: 3 })} ${ATTR[k]?.[1] ?? ''}`}</span></div>)}
          {el.from_node && <div className={a.kv}><span>Sentido positivo</span><span>{el.from_node} → {el.to_node}</span></div>}
        </div>
      </div>
    </section>
  );
}

function ElementSeries({ kind, el }: { kind: 'node' | 'link'; el: Found }) {
  const run = useSim(activeRun);
  const { baseId, altId, at, runs } = useSim(useShallow((x) => ({ baseId: x.baseId, altId: x.altId, at: x.at, runs: x.runs })));
  const options = (SERIES[el.type] ?? SERIES.link).filter(([k]) => (!run?.variables || run.variables.includes(k)) && [undefined, el.role ?? 'source'].some((x) => x === /^(source|river|well)_/.exec(k)?.[1]));
  const [v, setV] = useState(options[0]?.[0]);
  const [data, setData] = useState<{ id: string; pts: { t: number; v: number | null }[]; other: Map<number, number | null> | null } | null>(null);
  const daily = /^(source|transfer|river|well)_/.test(v ?? ''); // one value at the end of each day
  // the other side of the comparison, when the run on screen is one of the two
  const other = run && baseId && (run.run_id === baseId ? altId : baseId);
  const done = run?.last_confirmed_at;
  useEffect(() => {
    if (!run || !done || !v) return setData(null);
    let on = true;
    const read = (id: string) => getSeries(id, v, el.id).then((x) => x.points.map((p) => ({ t: ms(p.simulated_at), v: p.value })).filter((p) => !daily || p.v != null));
    Promise.all([read(run.run_id), other ? read(other).catch(() => null) : null]).then(([pts, o]) => on && setData({ id: run.run_id, pts, other: o && new Map(o.map((p) => [p.t, p.v])) }), () => on && setData(null));
    return () => void (on = false);
  }, [run?.run_id, run?.state, other, v, el.id]);
  if (!run || !options.length) return null;
  const [, label, unit] = options.find((x) => x[0] === v)!;
  const step = run.engine?.settings.exchange_step_s ?? 86400;
  const named = (l: string) => (step === 86400 ? l : l.replace(/\b(no|do) (fim do )?dia\b/, (_, p, end) => (end ? 'no fim do passo' : `${p} passo de ${step / 3600} h`)));
  const now = daily ? data?.pts.filter((p) => p.t <= at).at(-1) : data?.pts.find((p) => p.t === at);
  // at most ~400 points on a 340 px chart, always keeping the real instants
  const every = Math.max(1, Math.ceil((data?.pts.length ?? 0) / 400));
  const pts = data?.pts.filter((_, i) => i % every === 0) ?? [];
  const name = (id: string) => (id === baseId ? 'Base' : 'Alternativa');
  return (
    <div className={a.section}>
      <select className={ui.select} value={v} onChange={(e) => setV(e.target.value)} aria-label="Série">{options.map(([k, l, u]) => <option key={k} value={k}>{named(l)}{u && ` (${u})`}</option>)}</select>
      <div className={a.kv}><span>{fmtAt(now?.t ?? at, run.start)}</span><strong>{now?.v == null ? 'sem valor' : `${now.v.toLocaleString('pt-BR', { maximumFractionDigits: unit === 'hm³' ? 4 : 2 })} ${unit}`}</strong></div>
      {pts.length > 1 && (
        <SeriesChart kind="line" gaps={false} color="#3b82f6" unit={unit} label={other ? name(run.run_id) : named(label)} points={pts.map((p) => [fmtAt(p.t, run.start), p.v])}
          second={other && data?.other ? { values: pts.map((p) => data.other!.get(p.t) ?? null), color: '#f59e0b', label: name(runs.find((r) => r.run_id === other)!.run_id), dashed: true } : undefined} />
      )}
      {every > 1 && <span className={ui.faint}>Gráfico com 1 a cada {every} instantes; a exportação traz todos.</span>}
    </div>
  );
}

const NEEDS: Record<string, string> = { min_level: 'cota mínima de operação', submergence: 'submergência', suction: 'altura de sucção', grounding: 'profundidade sob a balsa' };
/** Lowest limit of the intake on the day on screen, and the level each structure needs. */
function RiverIntake({ id }: { id: string }) {
  const river = useSim((x) => x.elements?.rivers?.find((k) => k.id === id));
  const run = useSim(activeRun);
  const at = useSim((x) => x.at);
  const [days, setDays] = useState<{ t: number; v: number }[]>([]);
  useEffect(() => {
    setDays([]);
    if (!river || !run?.last_confirmed_at) return;
    let on = true;
    getSeries(run.run_id, 'river_restriction', id).then((x) => on && setDays(x.points.flatMap((p) => (p.value == null ? [] : [{ t: ms(p.simulated_at), v: p.value }]))), () => undefined);
    return () => void (on = false);
  }, [run?.run_id, run?.state, id, !!river]);
  if (!river) return null;
  const now = days.filter((d) => d.t <= at).at(-1);
  return (
    <div className={a.section}>
      {now && run && <div className={a.kv}><span>Menor limite da captação em {fmtAt(now.t, run.start, (run.engine?.settings.exchange_step_s ?? 86400) !== 86400)}</span><strong>{Object.values(RESTRICTION)[now.v]}</strong></div>}
      {river.structures.map((x, i) => <div key={i} className={a.kv}><span>{x.name}, {x.capacity_ls.toLocaleString('pt-BR')} L/s</span><span>{x.required_level_m == null ? 'sem limite de nível' : `cota da água ≥ ${x.required_level_m.toLocaleString('pt-BR')} m${x.limits_range_m ? ` ± ${x.limits_range_m.toLocaleString('pt-BR')}` : ''}, por ${NEEDS[x.condition!]}`}</span></div>)}
    </div>
  );
}

function Conditions({ kind, el }: { kind: 'node' | 'link'; el: SimElement }) {
  const input = useSim((x) => x.project?.input);
  const model = useSim((x) => (kind === 'node' ? x.project?.elements?.nodes : x.project?.elements?.links)?.find((e) => e.id === el.id));
  if (!input || !model) return null; // the working input has another network
  return (
    <div className={a.section}>
      <h3 className={a.sectionTitle}>Condições do próximo cálculo</h3>
      {FIELDS[el.type].map((f) => {
        const c = input.changes?.find((x) => x.element_kind === kind && x.element_id === el.id && x.field === f);
        const value = c?.value ?? model.attributes[f === 'status' ? 'initial_status' : f];
        const save = (v: number) => v !== value && setCondition({ element_kind: kind, element_id: el.id, field: f, value: v } as Change);
        return (
          <label key={f} className={s.condition} data-changed={!!c}>
            <span>{FIELD[f][0]}{FIELD[f][1] && ` (${FIELD[f][1]})`}</span>
            {f === 'status'
              ? <select className={ui.select} value={value} onChange={(e) => save(+e.target.value)}><option value={1}>aberto</option><option value={0}>fechado</option></select>
              : <input key={value} className={ui.input} type="number" step="any" min={f === 'head_m' ? undefined : 0} defaultValue={value} onBlur={(e) => e.target.value !== '' && save(+e.target.value)} onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />}
            {c && <button type="button" className={s.link} onClick={() => setCondition(null, c)}>desfazer</button>}
          </label>
        );
      })}
    </div>
  );
}

/** What the demand of this node is for. A use by category of the .inp covers many nodes and changes with the model, not here. */
function WaterUse({ el }: { el: SimElement }) {
  const input = useSim((x) => x.project?.input);
  if (!input) return null;
  const own = input.water_uses?.find((u) => u.node_id === el.id);
  return (
    <div className={a.section}>
      <label className={s.condition} data-changed={!!own}>
        <span>Uso da água</span>
        <select className={ui.select} value={own?.use ?? ''} disabled={!!own?.category} onChange={(e) => setUse(el.id, (e.target.value || null) as Use | null, own?.kind)}>
          <option value="">consumo</option>{Object.entries(USE).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      {own && !own.category && (
        <label className={s.condition}>
          <span>Origem do dado</span>
          <select className={ui.select} value={own.kind} onChange={(e) => setUse(el.id, own.use, e.target.value)}>{Object.entries(KIND).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        </label>
      )}
    </div>
  );
}
