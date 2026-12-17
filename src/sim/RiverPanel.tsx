/** Intakes in rivers and wells. The server calculates and checks; here they are only edited, each one as a form saved at once, because most fields only make sense together. */
import { useState } from 'react';
import { useShallow } from 'zustand/react/shallow';
import s from './sim.module.scss';
import a from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { Help } from '../components/Help';
import { KIND } from './SimPanel';
import { n, opt, parseCurve, parseDaily, parseReadings, seriesText } from './source';
import { edit, useSim, type Daily, type DateRange, type Input, type Readings, type River, type Stop, type Structure, type Well } from './store';

const br = (v: number) => v.toLocaleString('pt-BR');
const text = (v: number | null | undefined) => (v == null ? '' : String(v).replace('.', ','));
const curveText = (c: [number, number][] | undefined) => (c ?? []).map((p) => p.map(text).join(':')).join('; ');
const CAUSE: Record<Stop['cause'], string> = { maintenance: 'manutenção', energy: 'falta de energia', quality: 'qualidade da água', other: 'outra' };

export function RiverPanel({ input }: { input: Input }) {
  const reservoirs = useSim(useShallow((x) => x.project?.elements?.nodes.filter((k) => k.type === 'reservoir').map((k) => k.id) ?? []));
  const valves = useSim(useShallow((x) => x.project?.elements?.links.filter((k) => k.type === 'FCV').map((k) => k.id) ?? []));
  const [adding, setAdding] = useState<'river' | 'well' | null>(null);
  const rivers = input.rivers ?? [];
  const wells = input.wells ?? [];
  if (!reservoirs.length) return null;
  const used = [...(input.sources ?? []), ...rivers, ...wells];
  const nodes = reservoirs.filter((x) => !used.some((k) => k.node_id === x));
  const free = valves.filter((x) => !used.some((k) => k.intake_link === x));
  const putRiver = (x: River, y: River) => edit({ rivers: rivers.map((k) => (k === x ? y : k)) });
  const close = () => setAdding(null);
  return (
    <div className={a.section}>
      <h3 className={a.sectionTitle}>Rios e poços <Help title="Rios e poços">A captação de cada dia é limitada pela vazão que sobra no rio, pelo nível no ponto da captação e pelo que está autorizado, cada um mostrado à parte. O cálculo usa um valor por dia.</Help></h3>
      {!rivers.length && !wells.length && <span className={ui.faint}>{valves.length ? 'Nenhum.' : 'A captação em rio ou poço precisa de uma válvula de controle de vazão (FCV) no modelo.'}</span>}
      {rivers.map((r) => (
        <details key={r.node_id} className={s.item}>
          <summary>{r.name ?? r.node_id} <span className={ui.faint}>rio</span></summary>
          <div className={s.form}>
            <RiverForm key={JSON.stringify(r)} river={r} others={rivers.filter((x) => x !== r)} onSave={(y) => putRiver(r, y)} />
            <Structures river={r} put={(structures) => putRiver(r, { ...r, structures })} />
            <Stops river={r} start={input.start.slice(0, 10)} put={(stops) => putRiver(r, { ...r, stops })} />
            <button className={s.link} onClick={() => edit({ rivers: rivers.filter((x) => x !== r).map((x) => ({ ...x, upstream: x.upstream?.filter((u) => u !== r.node_id) })) })}>Remover o rio</button>
          </div>
        </details>
      ))}
      {wells.map((w) => (
        <details key={w.node_id} className={s.item}>
          <summary>{w.name ?? w.node_id} <span className={ui.faint}>poço{w.stage === 'planned' && ' · planejado'}</span></summary>
          <div className={s.form}>
            <WellForm key={JSON.stringify(w)} well={w} onSave={(y) => edit({ wells: wells.map((x) => (x === w ? y : x)) })} />
            <button className={s.link} onClick={() => edit({ wells: wells.filter((x) => x !== w) })}>Remover o poço</button>
          </div>
        </details>
      ))}
      {!adding && nodes.length > 0 && free.length > 0 && (
        <div className={s.actions}>
          <button className={`${ui.btn} ${ui.sm}`} onClick={() => setAdding('river')}>Incluir rio</button>
          <button className={`${ui.btn} ${ui.sm}`} onClick={() => setAdding('well')}>Incluir poço</button>
        </div>
      )}
      {adding === 'river' && <RiverForm nodes={nodes} valves={free} others={rivers} onSave={(y) => edit({ rivers: [...rivers, y] })} onClose={close} />}
      {adding === 'well' && <WellForm nodes={nodes} valves={free} onSave={(y) => edit({ wells: [...wells, y] })} onClose={close} />}
    </div>
  );
}

/** Text of every field; `save` turns it into the contract or throws what is wrong. With `onClose` it is a new item. */
function useForm<T extends Record<string, string>>(initial: T, save: (f: T) => Promise<unknown>, onClose?: () => void) {
  const [f, setF] = useState(initial);
  const [error, setError] = useState('');
  const bind = (k: keyof T & string) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    try {
      await save(f);
      const bad = useSim.getState().issues;
      if (bad.length) setError(bad.map((x) => x.message).join(' '));
      else onClose?.();
    } catch (err) {
      setError((err as Error).message);
    }
  }
  const changed = Object.keys(f).some((k) => f[k] !== initial[k]);
  const buttons = (
    <>
      {error && <span className={s.flag} role="alert">{error}</span>}
      <div className={s.actions}><button className={`${ui.btn} ${ui.sm} ${ui.primary}`} disabled={!onClose && !changed}>{onClose ? 'Incluir' : 'Salvar'}</button>{onClose && <button type="button" className={`${ui.btn} ${ui.sm}`} onClick={onClose}>Cancelar</button>}</div>
    </>
  );
  return { f, bind, submit, buttons };
}

const Text = ({ label, help, ...x }: { label: string; help?: string } & React.InputHTMLAttributes<HTMLInputElement>) => (
  <label className={ui.field}><span>{label}{help && <Help title={label}>{help}</Help>}</span><input className={ui.input} {...x} /></label>
);
const Pick = ({ label, options, help, ...x }: { label: string; options: Record<string, string>; help?: string } & React.SelectHTMLAttributes<HTMLSelectElement>) => (
  <label className={ui.field}><span>{label}{help && <Help title={label}>{help}</Help>}</span><select className={ui.select} {...x}>{Object.entries(options).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
);
const list = (xs: string[]) => Object.fromEntries(xs.map((x) => [x, x]));
const SERIES = 'Um valor constante ou um por dia, separados por espaço. Use - no dia sem leitura.';

function RiverForm({ river: r, nodes, valves, others, onSave, onClose }: { river?: River; nodes?: string[]; valves?: string[]; others: River[]; onSave: (r: River) => Promise<unknown>; onClose?: () => void }) {
  const move = r?.to_intake;
  const { f, bind, submit, buttons } = useForm({
    node: r?.node_id ?? nodes![0], valve: r?.intake_link ?? valves![0], name: r?.name ?? '', station: r?.station ?? '', at: r?.at_intake === false ? '' : '1',
    factor: text(move?.flow_factor), offset: text(move?.level_offset_m), reason: move?.reason ?? '', moveKind: move?.kind ?? 'hipotese',
    flow: seriesText(r?.flow_m3s), flowKind: r?.flow_m3s?.kind ?? 'hipotese', gauge: seriesText(r?.gauge_m), gaugeKind: r?.gauge_m?.kind ?? 'hipotese', gaps: (r?.flow_m3s ?? r?.gauge_m)?.gaps ?? 'refuse',
    zero: text(r?.gauge_zero_m), datum: r?.datum ?? '', curve: curveText(r?.rating?.points), outside: r?.rating?.outside ?? 'refuse', bed: text(r?.bed_m),
    remaining: seriesText(r?.remaining_m3s), remainingKind: r?.remaining_m3s.kind ?? 'hipotese', share: text(r?.max_share_pct), license: text(r?.license_ls), plant: seriesText(r?.plant_limit_ls), head: r?.head_follows_level ? '1' : '',
    use: r?.other_use?.name ?? '', demand: seriesText(r?.other_use?.demand_m3s), priority: r?.other_use?.priority ?? 'after_supply', upstream: (r?.upstream ?? []).join(' '),
  }, async (x) => {
    const readings = (t: string, kind: string, old?: Readings | null): Readings | null => (t.trim() ? { ...old, values: parseReadings(t), kind, gaps: x.gaps as Readings['gaps'] } : null);
    const daily = (t: string, kind: string): Daily => ({ values: parseDaily(t), kind });
    if (!!x.use.trim() !== !!x.demand.trim()) throw new Error('O outro uso precisa de nome e demanda.');
    await onSave({
      ...r, node_id: x.node, intake_link: x.valve, name: x.name.trim() || null, station: x.station.trim() || null, at_intake: !!x.at,
      to_intake: x.at ? null : { flow_factor: opt(x.factor), level_offset_m: opt(x.offset), kind: x.moveKind, reason: x.reason.trim() },
      flow_m3s: readings(x.flow, x.flowKind, r?.flow_m3s), gauge_m: readings(x.gauge, x.gaugeKind, r?.gauge_m), gauge_zero_m: opt(x.zero), datum: x.datum.trim() || null,
      rating: x.curve.trim() ? { ...r?.rating, points: parseCurve(x.curve, 'leitura:vazão, por exemplo 1:2; 2:6'), outside: x.outside as 'refuse' | 'extrapolate' } : null, bed_m: opt(x.bed),
      remaining_m3s: daily(x.remaining, x.remainingKind), max_share_pct: opt(x.share), license_ls: opt(x.license), plant_limit_ls: x.plant.trim() ? daily(x.plant, r?.plant_limit_ls?.kind ?? 'hipotese') : null, head_follows_level: !!x.head,
      other_use: x.use.trim() ? { name: x.use.trim(), demand_m3s: daily(x.demand, r?.other_use?.demand_m3s.kind ?? 'hipotese'), priority: x.priority as 'after_supply' } : null, upstream: x.upstream.split(' ').filter(Boolean),
    });
  }, onClose);
  const above = f.upstream.split(' ').filter(Boolean);
  const put = (k: 'upstream' | 'head', value: string) => bind(k).onChange({ target: { value } });
  return (
    <form className={s.form} onSubmit={submit}>
      {r && <span className={ui.faint}>Nó {r.node_id} · captação pela válvula {r.intake_link}{!!r.limits?.length && ` · regra de captação com ${r.limits.length} faixa(s), editável na entrada JSON`}</span>}
      <div className={s.two}>
        {!r && <Pick label="Nó do rio" options={list(nodes!)} {...bind('node')} />}
        {!r && <Pick label="Válvula da captação" options={list(valves!)} {...bind('valve')} />}
        <Text label="Nome do rio" maxLength={120} {...bind('name')} />
        <Text label="Estação" maxLength={120} placeholder="não informada" {...bind('station')} />
        <Pick label="A estação fica" options={{ 1: 'no ponto da captação', '': 'em outro ponto' }} {...bind('at')} />
        {!f.at && (
          <>
            <Text label="Vazão na captação ÷ na estação" required {...bind('factor')} />
            <Text label="Nível na captação − na estação (m)" placeholder="desconhecido" help="Sem ele o nível na captação não é calculado, e nenhum limite de nível pode ser usado." {...bind('offset')} />
            <Text label="Como a relação foi obtida" required maxLength={300} placeholder="método e incerteza" {...bind('reason')} />
            <Pick label="Origem da relação" options={KIND} {...bind('moveKind')} />
          </>
        )}
        <Text label="Vazão (m³/s)" help={`Média do dia. Se ficar vazia, é calculada pela régua e pela curva-chave. ${SERIES}`} {...bind('flow')} />
        <Pick label="Origem da vazão" options={KIND} {...bind('flowKind')} />
        <Text label="Leitura da régua (m)" help={`Não é a profundidade nem a cota. ${SERIES}`} {...bind('gauge')} />
        <Pick label="Origem da leitura" options={KIND} {...bind('gaugeKind')} />
        <Text label="Cota do zero da régua (m)" help="Nível da água = leitura + cota do zero da régua. Use a mesma referência das estruturas." {...bind('zero')} />
        <Text label="Referência altimétrica" maxLength={120} {...bind('datum')} />
        <Pick label="Dias sem leitura" options={{ refuse: 'recusar', hold: 'repetir o último valor', interpolate: 'interpolar' }} help="Os dias preenchidos ficam marcados como estimados." {...bind('gaps')} />
        <Text label="Cota do fundo na captação (m)" placeholder="não informada" help="Só para mostrar a profundidade local." {...bind('bed')} />
      </div>
      <Text label="Curva-chave leitura:vazão (m:m³/s)" placeholder="não informada" {...bind('curve')} />
      <div className={s.two}>
        {f.curve.trim() && <Pick label="Fora da curva-chave" options={{ refuse: 'recusar', extrapolate: 'prolongar o último trecho' }} help="Os dias fora da curva ficam marcados como estimados." {...bind('outside')} />}
        <Text label="Vazão que deve permanecer (m³/s)" required help="Vazão remanescente a jusante. Ela nunca é oferecida à captação. Se não houver, escreva 0." {...bind('remaining')} />
        <Pick label="Origem da remanescente" options={KIND} {...bind('remainingKind')} />
        <Text label="Máximo da vazão do dia (%)" placeholder="sem limite" help="Maior parte da vazão do rio que a captação pode tirar." {...bind('share')} />
        <Text label="Outorga da captação (L/s)" placeholder="não informada" {...bind('license')} />
        <Text label="Limite da ETA (L/s)" placeholder="não informado" {...bind('plant')} />
        <Text label="Outro uso no mesmo ponto" placeholder="nenhum" maxLength={120} {...bind('use')} />
        {f.use.trim() && (
          <>
            <Text label="Demanda do outro uso (m³/s)" {...bind('demand')} />
            <Pick label="Prioridade" options={{ after_supply: 'depois do abastecimento', before_supply: 'antes do abastecimento' }} {...bind('priority')} />
          </>
        )}
      </div>
      {others.length > 0 && (
        <div className={ui.field} role="group" aria-label="Captações a montante">
          <span>Captações a montante <Help title="Captações a montante">Marque só as que a vazão informada aqui ainda não desconta.</Help></span>
          {others.map((o) => <label key={o.node_id} className={ui.row}><input type="checkbox" checked={above.includes(o.node_id)} onChange={(e) => put('upstream', (e.target.checked ? [...above, o.node_id] : above.filter((u) => u !== o.node_id)).join(' '))} /> {o.name ?? o.node_id}</label>)}
        </div>
      )}
      <label className={ui.row}><input type="checkbox" checked={!!f.head} onChange={(e) => put('head', e.target.checked ? '1' : '')} /> Nível do nó acompanha o rio <Help title="Nível do nó">Só quando a régua e a rede usam a mesma referência de cota.</Help></label>
      {buttons}
    </form>
  );
}

function Structures({ river, put }: { river: River; put: (x: Structure[]) => Promise<unknown> }) {
  const [adding, setAdding] = useState(false);
  const xs = river.structures ?? [];
  return (
    <>
      <strong>Estruturas de captação <Help title="Estruturas de captação">As que operam no mesmo dia se somam. Para mudar a balsa de lugar, encerre o período de uma e inclua outra. Sem nenhuma, o único limite do bombeamento é a válvula.</Help></strong>
      {xs.map((x, i) => (
        <details key={`${i}${x.name}`} className={s.item}>
          <summary>{x.name} <span className={ui.faint}>{x.type === 'fixed' ? 'fixa' : 'flutuante'}, {br(x.capacity_ls)} L/s{x.stage === 'planned' && ' · planejada'}</span></summary>
          <div className={s.form}>
            <StructureForm key={JSON.stringify(x)} structure={x} onSave={(y) => put(xs.map((k) => (k === x ? y : k)))} />
            <button className={s.link} onClick={() => put(xs.filter((k) => k !== x))}>Remover a estrutura</button>
          </div>
        </details>
      ))}
      {adding ? <StructureForm onSave={(y) => put([...xs, y])} onClose={() => setAdding(false)} /> : <button className={`${ui.btn} ${ui.sm}`} onClick={() => setAdding(true)}>Incluir estrutura</button>}
    </>
  );
}

/** One period is edited here; with more than one they are kept as they are. */
const periodsOf = (since: string, until: string, old?: DateRange[]): DateRange[] => ((old?.length ?? 0) > 1 ? old! : since ? [{ since, until: until || null }] : []);
const ManyPeriods = ({ xs }: { xs?: DateRange[] }) => ((xs?.length ?? 0) > 1 ? <span className={ui.faint}>{xs!.length} períodos de operação, editáveis na entrada JSON.</span> : null);

function StructureForm({ structure: x, onSave, onClose }: { structure?: Structure; onSave: (x: Structure) => Promise<unknown>; onClose?: () => void }) {
  const { f, bind, submit, buttons } = useForm({
    name: x?.name ?? '', type: x?.type ?? 'fixed', capacity: text(x?.capacity_ls), stage: x?.stage ?? 'existing', since: x?.periods?.[0]?.since ?? '', until: x?.periods?.[0]?.until ?? '', min: text(x?.min_level_m), mouth: text(x?.mouth_m),
    sub: text(x?.min_submergence_m), axis: text(x?.pump_axis_m), lift: text(x?.max_suction_lift_m), bed: text(x?.bed_m), depth: text(x?.min_depth_m), kind: x?.limits_kind ?? '', range: text(x?.limits_range_m), margin: text(x?.restart_margin_m ?? 0),
    curve: curveText(x?.capacity_by_level),
  }, async (v) => {
    const fixed = v.type === 'fixed';
    await onSave({
      ...x, name: v.name.trim(), type: v.type as Structure['type'], capacity_ls: n(v.capacity), stage: v.stage as Structure['stage'], periods: periodsOf(v.since, v.until, x?.periods), min_level_m: opt(v.min),
      mouth_m: fixed ? opt(v.mouth) : null, min_submergence_m: fixed ? opt(v.sub) : null, pump_axis_m: fixed ? opt(v.axis) : null, max_suction_lift_m: fixed ? opt(v.lift) : null, bed_m: fixed ? null : opt(v.bed), min_depth_m: fixed ? null : opt(v.depth),
      limits_kind: v.kind || null, limits_range_m: opt(v.range), restart_margin_m: opt(v.margin) ?? 0, capacity_by_level: v.curve.trim() ? parseCurve(v.curve, 'nível:vazão, por exemplo 101:0; 103:20') : [],
    });
  }, onClose);
  return (
    <form className={s.form} onSubmit={submit}>
      <div className={s.two}>
        <Text label="Nome da estrutura" required maxLength={120} {...bind('name')} />
        <Pick label="Tipo" options={{ fixed: 'fixa', floating: 'flutuante' }} {...bind('type')} />
        <Text label="Capacidade das bombas (L/s)" required {...bind('capacity')} />
        <Pick label="Situação" options={{ existing: 'existente', planned: 'planejada' }} {...bind('stage')} />
        {(x?.periods?.length ?? 0) < 2 && <><Text label="Opera desde" type="date" {...bind('since')} /><Text label="Opera até" type="date" disabled={!f.since} {...bind('until')} /></>}
        <Text label="Cota mínima de operação (m)" placeholder="não informada" {...bind('min')} />
        {f.type === 'fixed' ? (
          <>
            <Text label="Cota da boca (m)" placeholder="não informada" {...bind('mouth')} />
            <Text label="Submergência mínima (m)" placeholder="não informada" help="Água necessária acima da boca." {...bind('sub')} />
            <Text label="Cota do eixo da bomba (m)" placeholder="não informada" {...bind('axis')} />
            <Text label="Altura máxima de sucção (m)" placeholder="não informada" {...bind('lift')} />
          </>
        ) : (
          <>
            <Text label="Cota do fundo sob a balsa (m)" placeholder="não informada" {...bind('bed')} />
            <Text label="Profundidade mínima (m)" placeholder="não informada" help="Água necessária para a balsa flutuar e captar." {...bind('depth')} />
          </>
        )}
        <Pick label="Origem dos limites de nível" options={{ '': 'sem limite de nível', ...KIND }} {...bind('kind')} />
        <Text label="Incerteza dos limites (± m)" placeholder="não informada" help="Obrigatória para limite por hipótese. Os dias com o nível dentro da faixa são contados à parte." {...bind('range')} />
        <Text label="Folga para religar (m)" help="Depois de parar por nível, só volta com o nível esta folga acima do limite." {...bind('margin')} />
      </div>
      <Text label="Capacidade por nível (m:L/s)" placeholder="a mesma em qualquer nível" {...bind('curve')} />
      <ManyPeriods xs={x?.periods} />
      {f.stage === 'planned' && !f.since && <span className={ui.faint}>Planejada sem data de início: não capta água neste cenário.</span>}
      {buttons}
    </form>
  );
}

const day = (t: string) => t.split('-').reverse().join('/');
function Stops({ river, start, put }: { river: River; start: string; put: (x: Stop[]) => Promise<unknown> }) {
  const [adding, setAdding] = useState(false);
  const xs = river.stops ?? [];
  return (
    <>
      <strong>Paradas e reduções <Help title="Paradas e reduções">Só as declaradas aqui. Nada é deduzido do nível ou da vazão do rio.</Help></strong>
      {xs.map((x, i) => <span key={i}>{CAUSE[x.cause]}, {x.periods.map((p) => (p.until ? `${day(p.since)} a ${day(p.until)}` : `desde ${day(p.since)}`)).join(', ')}, até {br(x.max_ls ?? 0)} L/s <button className={s.link} onClick={() => put(xs.filter((k) => k !== x))}>Remover</button></span>)}
      {adding ? <StopForm start={start} onSave={(y) => put([...xs, y])} onClose={() => setAdding(false)} /> : <button className={`${ui.btn} ${ui.sm}`} onClick={() => setAdding(true)}>Incluir parada</button>}
    </>
  );
}

function StopForm({ start, onSave, onClose }: { start: string; onSave: (x: Stop) => Promise<unknown>; onClose: () => void }) {
  const { bind, submit, buttons } = useForm({ cause: 'maintenance', since: start, until: '', max: '0' }, (v) => onSave({ cause: v.cause as Stop['cause'], periods: periodsOf(v.since, v.until), max_ls: n(v.max) }), onClose);
  return (
    <form className={s.form} onSubmit={submit}>
      <div className={s.two}>
        <Pick label="Causa" options={CAUSE} {...bind('cause')} />
        <Text label="Captação durante a parada (L/s)" required {...bind('max')} />
        <Text label="Desde" type="date" required {...bind('since')} />
        <Text label="Até" type="date" {...bind('until')} />
      </div>
      {buttons}
    </form>
  );
}

function WellForm({ well: w, nodes, valves, onSave, onClose }: { well?: Well; nodes?: string[]; valves?: string[]; onSave: (w: Well) => Promise<unknown>; onClose?: () => void }) {
  const { f, bind, submit, buttons } = useForm({
    node: w?.node_id ?? nodes![0], valve: w?.intake_link ?? valves![0], name: w?.name ?? '', flow: seriesText(w?.sustainable_ls), kind: w?.sustainable_ls.kind ?? 'hipotese', stage: w?.stage ?? 'existing', since: w?.periods?.[0]?.since ?? '', until: w?.periods?.[0]?.until ?? '',
  }, async (x) => onSave({ ...w, node_id: x.node, intake_link: x.valve, name: x.name.trim() || null, sustainable_ls: { values: parseDaily(x.flow), kind: x.kind }, stage: x.stage as Well['stage'], periods: periodsOf(x.since, x.until, w?.periods) }), onClose);
  return (
    <form className={s.form} onSubmit={submit}>
      {w && <span className={ui.faint}>Nó {w.node_id} · captação pela válvula {w.intake_link}</span>}
      <div className={s.two}>
        {!w && <Pick label="Nó do poço" options={list(nodes!)} {...bind('node')} />}
        {!w && <Pick label="Válvula do poço" options={list(valves!)} {...bind('valve')} />}
        <Text label="Nome do poço" maxLength={120} {...bind('name')} />
        <Text label="Vazão sustentável (L/s)" required help="Média diária que o poço, ou o conjunto deles, mantém. A capacidade instalada é a regulagem da válvula; vale a menor das duas." {...bind('flow')} />
        <Pick label="Origem da vazão sustentável" options={KIND} {...bind('kind')} />
        <Pick label="Situação" options={{ existing: 'existente', planned: 'planejado' }} {...bind('stage')} />
        {(w?.periods?.length ?? 0) < 2 && <><Text label="Opera desde" type="date" {...bind('since')} /><Text label="Opera até" type="date" disabled={!f.since} {...bind('until')} /></>}
      </div>
      <ManyPeriods xs={w?.periods} />
      {f.stage === 'planned' && !f.since && <span className={ui.faint}>Planejado sem data de início: não fornece água neste cenário.</span>}
      {buttons}
    </form>
  );
}
