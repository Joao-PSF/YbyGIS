/** Results of the run on screen, under the map: time, indicators of the period, comparison and export. Nothing here calculates. */
import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Download, Eye, EyeOff, Maximize, Pause, Play } from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import s from './sim.module.scss';
import ui from '../styles/ui.module.scss';
import { toast } from '../store';
import { Help } from '../components/Help';
import { CLASSES, fitNetwork } from './mapLayer';
import {
  activeRun, exportUrl, fmtAt, getComparison, getSummary, goTo, lastMs, ms, setBase, setVariable, showRun, useSim, VARIABLES,
  type Balance, type CompareSummary, type Indicator, type MapVariable, type Period, type Run, type SourceBalance, type SourceTerm, type Summary, type SummaryRow, type SystemBalance, type SystemTerm, type RiverBalance, type TransferBalance, type Use, type WellBalance,
} from './store';
import { CALIBRATION, KIND, REPRESENTATION } from './SimPanel';
import { RESTRICTION } from './source';

const num = (v: number | null | undefined, d: number) => (v == null ? '—' : v.toLocaleString('pt-BR', { minimumFractionDigits: d, maximumFractionDigits: d }).replace(/^-(?=[0.,]*$)/, '')); // a rounded zero has no sign
/** Difference with its sign; a rounded zero has none. */
const delta = (v: number | null | undefined, d: number) => {
  if (v == null) return '—';
  const t = num(Math.abs(v), d);
  return `${/[1-9]/.test(t) ? (v > 0 ? '+' : '−') : ''}${t}`;
};
type Group = 'Manancial' | 'Água' | 'Energia' | 'Continuidade';
interface Row { k: Indicator; group: Group; label: string; unit: string; d: number; help: string; first?: boolean }
const row = (group: Group, k: Indicator, label: string, unit: string, d: number, help: string, first = false): Row => ({ group, k, label, unit, d, help, first });
/** `first`: shown before asking for more. */
const ROWS: Row[] = [
  row('Manancial', 'source_volume', 'Volume nos mananciais (fim)', 'hm³', 3, 'Volume total no fim do período, somado entre os mananciais com balanço. Só em períodos formados por dias inteiros da simulação, porque o balanço é diário.', true),
  row('Manancial', 'source_inflow_volume', 'Afluência', 'm³', 0, 'Volume que entrou nos mananciais pelos rios.'),
  row('Manancial', 'source_evaporation_volume', 'Evaporação', 'm³', 0, 'Lâmina informada × área do manancial.'),
  row('Manancial', 'source_spill_volume', 'Vertimento', 'm³', 0, 'Volume acima da capacidade.'),
  row('Manancial', 'source_other_served_volume', 'Outro uso', 'm³', 0, 'Retirada do uso concorrente, direto do manancial.'),
  row('Manancial', 'source_other_deficit_volume', 'Déficit do outro uso', 'm³', 0, 'Solicitado − retirado pelo uso concorrente.'),
  row('Manancial', 'source_transferred_volume', 'Recebido por transferências', 'm³', 0, 'Volume que chegou aos mananciais de destino, já sem as perdas.'),
  row('Manancial', 'river_supply_volume', 'Captado em rios', 'm³', 0, 'Volume retirado pela rede nas captações em rio.', true),
  row('Manancial', 'river_below_remaining', 'Dias abaixo da vazão a permanecer', 'd', 0, 'Dias em que a vazão que passa por alguma captação é menor que a declarada para permanecer no rio, com ou sem retirada.', true),
  row('Manancial', 'river_downstream_volume', 'Segue pelo rio', 'm³', 0, 'Volume que passa pelas captações mais a jusante.'),
  row('Manancial', 'well_supply_volume', 'Captado em poços', 'm³', 0, 'Volume retirado pela rede nos poços.', true),
  row('Água', 'stored_volume', 'Volume nos reservatórios (fim)', 'm³', 0, 'Soma dos reservatórios do modelo no último instante do período. Mananciais de nível fixo não têm volume.', true),
  row('Água', 'withdrawn_volume', 'Captação bruta', 'm³', 0, 'Volume que saiu dos mananciais no período.', true),
  row('Água', 'process_volume', 'Água de processo', 'm³', 0, 'Volume recebido pelos nós declarados como água de processo da ETA.'),
  row('Água', 'treated_volume', 'Água tratada', 'm³', 0, 'Captação bruta − água de processo.'),
  row('Água', 'export_volume', 'Exportação', 'm³', 0, 'Volume entregue a outros sistemas.'),
  row('Água', 'loss_volume', 'Perdas reais', 'm³', 0, 'Volume das demandas declaradas como perdas reais.'),
  row('Água', 'requested_volume', 'Volume solicitado', 'm³', 0, 'Demanda de consumo no período, sem processo, exportação e perdas declaradas.'),
  row('Água', 'served_volume', 'Volume entregue', 'm³', 0, 'Volume recebido pelo consumo no período.', true),
  row('Água', 'deficit_volume', 'Déficit', 'm³', 0, 'Solicitado − entregue.', true),
  row('Água', 'service', 'Atendimento volumétrico', '%', 1, 'Entregue ÷ solicitado.', true),
  row('Energia', 'pump_energy', 'Energia das bombas', 'kWh', 0, 'Potência hidráulica ÷ rendimento informado, somada no período.', true),
  row('Continuidade', 'interruption', 'Interrupção equivalente', 'h', 1, 'Horas em que cada nó recebeu menos de 5% do solicitado, ponderadas pelo volume solicitado.', true),
  row('Continuidade', 'longest_interruption', 'Maior interrupção contínua', 'h', 1, 'A mais longa de um único nó, sem intervalo com entrega. Contada dentro do período.'),
  row('Continuidade', 'full_interruption', 'Interrupção integral', 'h', 1, 'Horas com todos os nós de consumo do sistema, ou do setor escolhido, interrompidos ao mesmo tempo.'),
  row('Continuidade', 'minimum_pressure', 'Pressão mínima simulada', 'mca', 1, 'Menor pressão entre todos os nós e instantes do período. Nó sem caminho até uma fonte não tem pressão e fica de fora: veja a interrupção. Valor negativo é só o resultado da conta: o nó não tem abastecimento.'),
];
const GROUPS: Group[] = ['Manancial', 'Água', 'Energia', 'Continuidade'];
/** Indicators the model does not support (null everywhere) leave the screen and are named apart: unknown is not zero. */
const supported = (rows: Row[], has: (k: Indicator) => boolean) => rows.filter((r) => has(r.k));
const DECLARED: Indicator[] = ['process_volume', 'export_volume', 'loss_volume', 'pump_energy'];
const PERIODS: [Period, string][] = [['day', 'Dia'], ['week', 'Semana'], ['month', 'Mês'], ['total', 'Total']];
const WARNING: Record<string, string> = {
  different_period: 'Períodos diferentes', different_interval: 'Intervalos de saída diferentes', different_system: 'Sistemas diferentes', different_model_revision: 'Revisões diferentes do modelo',
  incomplete_series: 'Série incompleta', mass_balance: 'Balanço fora da tolerância em uma das execuções',
};
/** The period that holds an instant: an instant closes the interval behind it. */
const rowAt = <T extends { since: string; until: string }>(rows: T[], at: number) => rows.find((r) => at > ms(r.since) && at <= ms(r.until)) ?? rows[0];

export function SimDock() {
  const run = useSim(activeRun);
  const { project, dock, tab, period, sector, at, baseId, altId, onMap } = useSim(useShallow((x) => ({ project: x.project, dock: x.dock, tab: x.tab, period: x.period, sector: x.sector, at: x.at, baseId: x.baseId, altId: x.altId, onMap: x.onMap })));
  if (!run) return null;
  const closed = run.state === 'completed' || run.state === 'cancelled' || run.state === 'failed';
  const notices: string[] = [];
  if (run.state === 'failed') notices.push(`Falha na execução: ${run.errors?.[0]?.message ?? 'sem detalhe'}`);
  if (run.partial && closed) notices.push(`Série incompleta: até ${run.last_confirmed_at ? fmtAt(ms(run.last_confirmed_at), run.start) : '—'}`);
  if (run.totals?.intervals_outside_tolerance) notices.push(`Balanço fora da tolerância em ${run.totals.intervals_outside_tolerance} intervalo(s)`);
  if (run.totals?.intervals_unbalanced) notices.push(`O cálculo não convergiu em ${run.totals.intervals_unbalanced} intervalo(s): os valores deles estão marcados`);
  if (run.totals?.source_days_unmatched) notices.push(`Retirada da rede e balanço da fonte diferem além da tolerância em ${run.totals.source_days_unmatched} passo(s) de troca`);
  if (run.fidelity?.representation === 'sectors') notices.push('Cada nó representa um setor: o resultado não vale para ruas ou endereços');
  if (run.engine?.settings.demand_model === 'DDA') notices.push('Demanda fixa (DDA): déficit e atendimento não são calculados');
  if (project?.input_hash && project.input_hash !== run.input_hash) notices.push('As entradas atuais do projeto são diferentes das desta execução');
  return (
    <section className={s.dock} aria-label="Resultados da simulação">
      <header className={s.dockHead}>
        <div role="tablist" className={ui.segmented}>
          {([['resultados', 'Resultados'], ['comparacao', 'Comparação']] as const).map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} aria-pressed={tab === k} onClick={() => useSim.setState({ tab: k, dock: true })}>{l}</button>)}
        </div>
        <strong className={s.runName} title={run.run_id}>{run.scenario_id}</strong>
        {!!run.last_confirmed_at && <Timeline run={run} at={at} />}
        <button className={ui.iconBtn} onClick={fitNetwork} title="Enquadrar a rede" aria-label="Enquadrar a rede"><Maximize size={16} /></button>
        <button className={ui.iconBtn} onClick={() => useSim.setState({ onMap: !onMap })} aria-pressed={onMap} title={onMap ? 'Ocultar o resultado no mapa' : 'Mostrar o resultado no mapa'} aria-label="Resultado no mapa">{onMap ? <Eye size={17} /> : <EyeOff size={17} />}</button>
        <button className={ui.iconBtn} onClick={() => useSim.setState({ dock: !dock })} aria-expanded={dock} aria-label={dock ? 'Recolher resultados' : 'Expandir resultados'}>{dock ? <ChevronDown size={18} /> : <ChevronUp size={18} />}</button>
      </header>
      {dock && (
        <div className={s.dockBody}>
          <div className={s.controls}>
            <div className={ui.segmented} aria-label="Período dos indicadores">{PERIODS.map(([k, l]) => <button key={k} aria-pressed={period === k} onClick={() => useSim.setState({ period: k })}>{l}</button>)}</div>
            {!!run.sectors?.length && (
              <select className={ui.select} value={sector} onChange={(e) => useSim.setState({ sector: e.target.value })} aria-label="Abrangência dos indicadores">
                <option value="">Sistema inteiro</option>{run.sectors.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
              </select>
            )}
            {tab === 'resultados' && <><Legend k="nodeVar" /><Legend k="linkVar" /></>}
          </div>
          {notices.map((n) => <span key={n} className={s.flag} role="status">{n}</span>)}
          {tab === 'resultados' ? <Results key={run.run_id} run={run} period={period} sector={sector} at={at} /> : <Compare key={`${baseId}${altId}`} period={period} sector={sector} at={at} />}
        </div>
      )}
    </section>
  );
}

function Timeline({ run, at }: { run: Run; at: number }) {
  const [play, setPlay] = useState(false);
  const a = ms(run.start);
  const end = lastMs(run);
  const step = run.interval_s * 1000;
  useEffect(() => {
    if (!play) return;
    if (at >= end) return setPlay(false);
    const t = window.setTimeout(() => goTo(useSim.getState().at + step), 350);
    return () => clearTimeout(t);
  }, [play, at, end, step]);
  return (
    <div className={s.timeline}>
      <button className={ui.iconBtn} onClick={() => goTo(at - step)} disabled={at <= a} aria-label="Instante anterior"><ChevronLeft size={17} /></button>
      <button className={ui.iconBtn} onClick={() => (!play && at >= end && goTo(a), setPlay(!play))} aria-label={play ? 'Pausar' : 'Reproduzir'}>{play ? <Pause size={16} /> : <Play size={16} />}</button>
      <button className={ui.iconBtn} onClick={() => goTo(at + step)} disabled={at >= end} aria-label="Próximo instante"><ChevronRight size={17} /></button>
      <input className={ui.range} type="range" min={a} max={Math.max(end, a + step)} step={step} value={at} disabled={end <= a} onChange={(e) => goTo(+e.target.value)} aria-label="Instante simulado" aria-valuetext={fmtAt(at, run.start)} />
      <output>{fmtAt(at, run.start)}</output>
    </div>
  );
}

function Legend({ k }: { k: 'nodeVar' | 'linkVar' }) {
  const v = useSim((x) => x[k]);
  const kind = k === 'nodeVar' ? 'node' : 'link';
  return (
    <div className={s.legend}>
      <select className={ui.select} value={v} onChange={(e) => setVariable(k, e.target.value as MapVariable)} aria-label={kind === 'node' ? 'Cor dos nós' : 'Cor dos trechos'}>
        {Object.entries(VARIABLES).filter(([, x]) => x.kind === kind).map(([id, x]) => <option key={id} value={id}>{kind === 'node' ? 'Nós' : 'Trechos'}: {x.label}{x.unit && ` (${x.unit})`}</option>)}
      </select>
      {CLASSES[v].map(([, c, l]) => <span key={l}><i style={{ background: c }} />{l}</span>)}
    </div>
  );
}

const interval = (r: { since: string; until: string }, start: string) => `${fmtAt(ms(r.since), start)} – ${fmtAt(ms(r.until), start)}`;

function Results({ run, period, sector, at }: { run: Run; period: Period; sector: string; at: number }) {
  const [sum, setSum] = useState<Summary | null>(null);
  const [all, setAll] = useState(false);
  // while the run advances the summary follows, at most every few seconds
  const part = run.state === 'running' ? Math.floor(Date.now() / 4000) : run.last_confirmed_at;
  useEffect(() => {
    if (!run.last_confirmed_at) return;
    let on = true;
    getSummary(run.run_id, period, sector).then((x) => on && setSum(x), (e: Error) => toast(e.message, 'erro'));
    return () => void (on = false);
  }, [run.run_id, period, sector, part, run.last_confirmed_at !== null]);
  const pumps = useSim((x) => !!x.elements?.links.some((k) => k.type === 'pump'));
  if (!sum?.rows.length) return <span className={ui.faint}>{run.last_confirmed_at ? 'Carregando indicadores…' : 'Nenhum instante calculado ainda.'}</span>;
  const r = rowAt(sum.rows, at);
  const rows = supported(ROWS, (k) => sum.rows.some((x) => x[k] != null));
  const missing = sector ? [] : DECLARED.filter((k) => !rows.some((x) => x.k === k) && (k !== 'pump_energy' || pumps));
  const origin = (k: Indicator) => { const u = run.water_uses?.[k.split('_')[0] as Use]; return k !== 'deficit_volume' && u?.length ? u.map((x) => KIND[x] ?? x).join(', ') : null; };
  return (
    <>
      <span className={s.ref}>{interval(r, run.start)}{run.engine && ` · rede: ${run.engine.engine} ${run.engine.version}`}{run.engine?.source_engine && ` · manancial: ${run.engine.source_engine.engine} ${run.engine.source_engine.version}`}{` · modelo: ${run.fidelity ? `${REPRESENTATION[run.fidelity.representation]}, ${CALIBRATION[run.fidelity.calibration]}` : 'calibração não declarada'}`}</span>
      <div className={s.groups}>
        {GROUPS.map((g) => {
          const shown = rows.filter((x) => x.group === g && (all || x.first));
          return shown.length > 0 && (
            <section key={g} className={s.group} style={{ flexGrow: shown.length }} aria-label={g}>
              <h3>{g}</h3>
              <div className={s.cards}>
                {shown.map(({ k, label, unit, d, help }) => (
                  <div key={k} className={s.card}>
                    <span>{label}<Help title={label}>{help}{k.includes('interruption') && ` Resolução: ${sum.resolution_s / 60} min, o intervalo de saída; interrupções mais curtas só reduzem o volume entregue.`}</Help></span>
                    <strong>{num(r[k], d)}{r[k] != null && <small> {unit}</small>}</strong>
                    {origin(k) && <span>Entrada: {origin(k)}</span>}
                    {k === 'minimum_pressure' && r.minimum_pressure_at && <button className={s.link} onClick={() => (useSim.setState({ selected: { kind: 'node', id: r.minimum_pressure_at!.element_id } }), goTo(ms(r.minimum_pressure_at!.simulated_at)))}>{r.minimum_pressure_at.element_id} · {fmtAt(ms(r.minimum_pressure_at.simulated_at), run.start)}</button>}
                    {k === 'longest_interruption' && r.longest_interruption_at && <button className={s.link} onClick={() => useSim.setState({ selected: { kind: 'node', id: r.longest_interruption_at! } })}>{r.longest_interruption_at}</button>}
                    {k === 'interruption' && r.interrupted_nodes != null && <span>{r.interrupted_nodes} de {r.demand_nodes} nós</span>}
                  </div>
                ))}
              </div>
            </section>
          );
        })}
      </div>
      {all && missing.length > 0 && <span className={ui.faint}>Sem dado no modelo: {missing.map((k) => ROWS.find((x) => x.k === k)!.label.toLowerCase()).join(', ')}.</span>}
      <div className={s.actions}>
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => setAll(!all)} aria-expanded={all}>{all ? 'Menos indicadores' : 'Todos os indicadores'}</button>
        {r.balance && <MassBalance sides={[['Volume (m³)', r.balance]]} />}
        {r.source_balance && <SourceTable sides={r.sources.length > 1 ? [...r.sources.map((x): Side => [x.name!, x]), ['Soma', r.source_balance]] : [['Volume', r.source_balance]]} />}
        {r.transfers.length > 0 && <TransferTable sides={[['', r.transfers]]} />}
        {r.system_balance && <SystemTable sides={[['Volume', r.system_balance]]} />}
        {r.rivers.length > 0 && <RiverTable sides={[['', r.rivers]]} />}
        {r.wells.length > 0 && <WellTable sides={[['', r.wells]]} />}
        <PeriodTable rows={sum.rows} cols={rows} at={at} run={run} />
        <Export run={run} row={r} />
      </div>
    </>
  );
}

const BALANCE: [keyof Balance, string][] = [['withdrawn_m3', 'Captação bruta'], ['delivered_m3', '− Entregue aos nós (todos os usos)'], ['emitters_m3', '− Emissores'], ['storage_change_m3', '− Variação nos reservatórios'], ['residual_m3', '= Resíduo']];
function MassBalance({ sides }: { sides: [string, Balance][] }) {
  return (
    <details className={s.table}>
      <summary>Balanço de massa</summary>
      <div><table className={ui.table}>
        <thead><tr><th>Parcela</th>{sides.map(([l]) => <th key={l}>{l}</th>)}</tr></thead>
        <tbody>
          {BALANCE.map(([k, l]) => <tr key={k}><td>{l}</td>{sides.map(([n, b]) => <td key={n}>{num(b[k], 1)}</td>)}</tr>)}
          <tr><td>Resíduo (%)</td>{sides.map(([n, b]) => <td key={n}>{num(b.residual_pct, 3)}</td>)}</tr>
          <tr><td>Intervalos fora da tolerância</td>{sides.map(([n, b]) => <td key={n}>{b.intervals_outside_tolerance} de {b.intervals} ({num(b.tolerance_pct, 1)}%)</td>)}</tr>
        </tbody>
      </table></div>
    </details>
  );
}

const SOURCE: [SourceTerm, string][] = [['initial_m3', 'Volume inicial'], ['inflow_m3', '+ Afluência'], ['rain_m3', '+ Chuva sobre o espelho'], ['transfer_in_m3', '+ Recebido de transferências'], ['evaporation_m3', '− Evaporação'], ['extra_loss_m3', '− Outras perdas'],
  ['spill_m3', '− Vertimento'], ['supply_m3', '− Retirada da rede, pelo Ribasim'], ['release_m3', '− Descarga ao rio'], ['other_m3', '− Outro uso'], ['transfer_out_m3', '− Enviado a transferências'], ['final_m3', '= Volume final'],
  ['useful_m3', 'Volume final acima do volume morto'], ['operable_m3', 'Volume final acima do mínimo da captação'], ['withdrawn_m3', 'Retirada da rede, pelo EPANET'], ['gap_m3', 'Diferença entre os motores']];
/** Terms that only some systems have: a line of zeros would say nothing. */
const RARE: SourceTerm[] = ['rain_m3', 'transfer_in_m3', 'extra_loss_m3', 'release_m3', 'transfer_out_m3'];
type Side = [string, SourceBalance];
/** Base and alternative of the sum and, with more than one source, of each of them. */
const pairs = (base: SourceBalance, alternative: SourceBalance, each: { base: SourceBalance[] | null; alternative: SourceBalance[] | null }): Side[] => {
  const names = new Map([...(each.base ?? []), ...(each.alternative ?? [])].map((x) => [x.id, x.name]));
  const one = (list: SourceBalance[] | null, id?: string) => list?.find((x) => x.id === id) ?? {};
  return [['Base', base], ['Alternativa', alternative], ...(names.size > 1 ? [...names].flatMap(([id, name]): Side[] => [[`${name}, base`, one(each.base, id)], [`${name}, alternativa`, one(each.alternative, id)]]) : [])];
};
function SourceTable({ sides }: { sides: Side[] }) {
  const rows = SOURCE.filter(([k]) => sides.some(([, b]) => (RARE.includes(k) ? b[k] : b[k] != null)));
  return (
    <details className={s.table}>
      <summary>Balanço dos mananciais</summary>
      <div><table className={ui.table}>
        <thead><tr><th>Parcela (m³)</th>{sides.map(([l, b], i) => <th key={i}>{b.id ? <button className={s.link} onClick={() => useSim.setState({ selected: { kind: 'node', id: b.id! } })}>{l}</button> : l}</th>)}</tr></thead>
        <tbody>{rows.map(([k, l]) => <tr key={k}><td>{l}</td>{sides.map(([, b], i) => <td key={i}>{num(b[k], 1)}</td>)}</tr>)}</tbody>
      </table></div>
    </details>
  );
}

const TRANSFER: [Exclude<keyof TransferBalance, 'id' | 'name'>, string][] = [['transit_initial_m3', 'Em trânsito no início'], ['sent_m3', '+ Enviado'], ['loss_m3', '− Perda'], ['received_m3', '− Recebido'], ['transit_final_m3', '= Em trânsito no fim']];
function TransferTable({ sides }: { sides: [string, TransferBalance[]][] }) {
  return (
    <details className={s.table}>
      <summary>Transferências</summary>
      <div><table className={ui.table}>
        <thead><tr><th>Transferência (m³)</th>{TRANSFER.map(([k, l]) => <th key={k}>{l}</th>)}</tr></thead>
        <tbody>{sides.flatMap(([side, xs]) => xs.map((x) => <tr key={side + x.id}><td><button className={s.link} onClick={() => useSim.setState({ selected: { kind: 'link', id: x.id } })}>{x.name}</button>{side && ` · ${side}`}</td>{TRANSFER.map(([k]) => <td key={k}>{num(x[k], 1)}</td>)}</tr>))}</tbody>
      </table></div>
    </details>
  );
}

const SYSTEM: [SystemTerm, string][] = [['inflow_m3', 'Afluência aos mananciais'], ['rain_m3', '+ Chuva sobre os espelhos'], ['river_m3', '+ Captado em rios'], ['well_m3', '+ Captado em poços'], ['fixed_level_m3', '+ Captado em nós de nível fixo, sem limite'],
  ['evaporation_m3', '− Evaporação'], ['extra_loss_m3', '− Outras perdas dos mananciais'], ['spill_m3', '− Vertimento'], ['release_m3', '− Descarga ao rio'], ['other_m3', '− Outro uso dos mananciais'], ['transfer_loss_m3', '− Perda nas transferências'],
  ['delivered_m3', '− Entregue aos nós da rede (todos os usos)'], ['emitters_m3', '− Emissores'], ['source_change_m3', '− Variação nos mananciais'], ['transit_change_m3', '− Variação da água em trânsito'], ['tank_change_m3', '− Variação nos reservatórios']];
function SystemTable({ sides }: { sides: [string, SystemBalance][] }) {
  const line = (label: React.ReactNode, k: SystemTerm, d: number) => <tr key={k}><td>{label}</td>{sides.map(([n, b]) => <td key={n}>{num(b[k], d)}</td>)}</tr>;
  return (
    <details className={s.table}>
      <summary>Balanço do conjunto</summary>
      <div><table className={ui.table}>
        <thead><tr><th>Parcela (m³)</th>{sides.map(([l]) => <th key={l}>{l}</th>)}</tr></thead>
        <tbody>
          {SYSTEM.filter(([k]) => sides.some(([, b]) => Math.abs(b[k] ?? 0) >= 0.05)).map(([k, l]) => line(l, k, 1))}
          {line('= Resíduo', 'residual_m3', 2)}
          {line(<>Resíduo (% da captação) <Help title="Resíduo do conjunto">Inclui a diferença entre os motores. É comparado com o volume captado, e não com a evaporação, para que um erro não pareça pequeno.</Help></>, 'residual_pct', 3)}
        </tbody>
      </table></div>
    </details>
  );
}

const RIVER: ['flow_m3' | 'upstream_m3' | 'other_served_m3' | 'supply_m3' | 'downstream_m3' | 'remaining_requested_m3' | 'other_requested_m3', string][] = [['flow_m3', 'Vazão do rio'], ['upstream_m3', '− Captado a montante'], ['other_served_m3', '− Outro uso'],
  ['supply_m3', '− Captado pela rede'], ['downstream_m3', '= Segue pelo rio'], ['remaining_requested_m3', 'Volume a permanecer no rio'], ['other_requested_m3', 'Solicitado pelo outro uso']];
function RiverTable({ sides }: { sides: [string, RiverBalance[]][] }) {
  const cols = sides.flatMap(([side, xs]) => xs.map((x) => ({ side, x })));
  const line = (label: React.ReactNode, value: (x: RiverBalance) => React.ReactNode, key: string) => <tr key={key}><td>{label}</td>{cols.map(({ side, x }) => <td key={side + x.id}>{value(x)}</td>)}</tr>;
  return (
    <details className={s.table}>
      <summary>Rios</summary>
      <div><table className={ui.table}>
        <thead><tr><th>Parcela (m³)</th>{cols.map(({ side, x }) => <th key={side + x.id}><button className={s.link} onClick={() => useSim.setState({ selected: { kind: 'node', id: x.id } })}>{x.name}</button>{side && ` · ${side}`}</th>)}</tr></thead>
        <tbody>
          {RIVER.map(([k, l]) => line(l, (x) => num(x[k], 1), k))}
          {line(<>Menor folga de nível (m) <Help title="Menor folga de nível">Nível do rio menos o que precisa a estrutura menos exigente em operação. Negativa: nenhuma alcança a água.</Help></>, (x) => num(x.minimum_margin_m, 2), 'margin')}
          {line('Dias por limite da captação', (x) => Object.entries(x.restriction_days).map(([k, v]) => `${RESTRICTION[k] ?? k}: ${v}`).join('; '), 'why')}
          {line('Dias com o nível na faixa de incerteza do limite', (x) => x.uncertain_days, 'uncertain')}
        </tbody>
      </table></div>
    </details>
  );
}

function WellTable({ sides }: { sides: [string, WellBalance[]][] }) {
  return (
    <details className={s.table}>
      <summary>Poços</summary>
      <div><table className={ui.table}>
        <thead><tr><th>Poço</th><th>Sustentável (m³)</th><th>Captado pela rede (m³)</th><th>Dias parado</th></tr></thead>
        <tbody>{sides.flatMap(([side, xs]) => xs.map((x) => <tr key={side + x.id}><td><button className={s.link} onClick={() => useSim.setState({ selected: { kind: 'node', id: x.id } })}>{x.name}</button>{side && ` · ${side}`}</td><td>{num(x.sustainable_m3, 1)}</td><td>{num(x.supply_m3, 1)}</td><td>{x.stopped_days}</td></tr>))}</tbody>
      </table></div>
    </details>
  );
}

function PeriodTable({ rows, cols, at, run }: { rows: SummaryRow[]; cols: Row[]; at: number; run: Run }) {
  if (rows.length < 2) return null;
  const now = rowAt(rows, at);
  return (
    <details className={s.table}>
      <summary>Tabela por período ({rows.length})</summary>
      <div><table className={ui.table}>
        <thead><tr><th>Período</th>{cols.map((c) => <th key={c.k}>{c.label} ({c.unit})</th>)}</tr></thead>
        <tbody>{rows.slice(0, 400).map((r) => <tr key={r.since} data-now={r === now}><td><button className={s.link} onClick={() => goTo(ms(r.until))}>{interval(r, run.start)}</button></td>{cols.map((c) => <td key={c.k}>{num(r[c.k], c.d)}</td>)}</tr>)}</tbody>
      </table></div>
    </details>
  );
}

function Export({ run, row }: { run: Run; row: SummaryRow }) {
  const { nodeVar, linkVar } = useSim(useShallow((x) => ({ nodeVar: x.nodeVar, linkVar: x.linkVar })));
  const first = ms(row.since) === ms(run.start) ? row.since : new Date(ms(row.since) + 1000).toISOString(); // an instant on the border closes the period before
  return (
    <details className={s.table}>
      <summary><Download size={14} /> Exportar CSV</summary>
      <div className={s.actions}>
        <a className={`${ui.btn} ${ui.sm}`} href={exportUrl(run.run_id, [nodeVar, linkVar], first, row.until)} download>Variáveis do mapa no período</a>
        <a className={`${ui.btn} ${ui.sm}`} href={exportUrl(run.run_id, (run.variables ?? ['requested_volume', 'served_volume', 'withdrawn_volume', 'stored_volume']).filter((v) => v.endsWith('_volume') || v === 'pump_energy'), first, row.until)} download>Volumes{run.variables?.includes('pump_energy') && ' e energia'} no período</a>
        <a className={`${ui.btn} ${ui.sm}`} href={exportUrl(run.run_id, [])} download>Execução completa</a>
      </div>
    </details>
  );
}

function Compare({ period, sector, at }: { period: Period; sector: string; at: number }) {
  const { runs, baseId, altId, activeId } = useSim(useShallow((x) => ({ runs: x.runs, baseId: x.baseId, altId: x.altId, activeId: x.activeId })));
  const [c, setC] = useState<CompareSummary | null>(null);
  const [error, setError] = useState('');
  const alt = altId ?? (activeId !== baseId ? activeId : null);
  const base = runs.find((r) => r.run_id === baseId);
  const altRun = runs.find((r) => r.run_id === alt);
  const usable = useMemo(() => runs.filter((r) => r.last_confirmed_at), [runs]);
  const state = `${base?.last_confirmed_at}${altRun?.state === 'running' ? Math.floor(Date.now() / 4000) : altRun?.last_confirmed_at}`;
  useEffect(() => {
    if (!base || !altRun?.last_confirmed_at || base === altRun) return setC(null);
    let on = true;
    getComparison(base.run_id, altRun.run_id, period, sector).then((x) => on && (setC(x), setError('')), (e: Error) => on && setError(e.message));
    return () => void (on = false);
  }, [base?.run_id, altRun?.run_id, period, sector, state]);
  const label = (r: Run) => `${r.scenario_id} · ${new Date(r.created_at).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })}`;
  const pick = (title: string, value: string, onChange: (id: string) => void, not?: string) => (
    <label className={s.pick}><span>{title}</span>
      <select className={ui.select} value={value} onChange={(e) => onChange(e.target.value)}><option value="">escolha…</option>{usable.filter((r) => r.run_id !== not).map((r) => <option key={r.run_id} value={r.run_id}>{label(r)}</option>)}</select>
      {value && <button className={`${ui.btn} ${ui.sm}`} aria-pressed={value === activeId} onClick={() => showRun(value)}>{value === activeId ? 'no mapa' : 'ver no mapa'}</button>}
    </label>
  );
  const row = c ? rowAt(c.rows, at) : null;
  const cols = c ? supported(ROWS, (k) => c.rows.some((x) => x.values[k].base != null || x.values[k].alternative != null)) : [];
  return (
    <>
      <div className={s.actions}>
        {pick('Base', baseId ?? '', (id) => setBase(id || null))}
        {pick('Alternativa', alt ?? '', (id) => useSim.setState({ altId: id || null }), baseId ?? undefined)}
      </div>
      {!base && <span className={ui.faint}>Escolha a execução base.</span>}
      {error && <span className={s.flag} role="alert">{error}</span>}
      {c && row && base && (
        <>
          {c.warnings.map((w) => <span key={w} className={s.flag} role="status">{WARNING[w] ?? w}</span>)}
          {!row.aligned && <span className={s.flag} role="status">Este período não coincide nas duas execuções</span>}
          <span className={s.ref}>{interval(row, base.start)}</span>
          <div className={s.compare}>
            <table className={ui.table}>
              <thead><tr><th>Indicador</th><th>Base</th><th>Alternativa</th><th>Δ (alternativa − base)</th></tr></thead>
              {GROUPS.map((g) => cols.some((x) => x.group === g) && (
                <tbody key={g}>
                  <tr><th scope="rowgroup" colSpan={4}>{g}</th></tr>
                  {cols.filter((x) => x.group === g).map(({ k, label: l, unit: u, d, help }) => (
                    <tr key={k}><td>{l} ({u}) <Help title={l}>{help}</Help></td><td>{num(row.values[k].base, d)}</td><td>{num(row.values[k].alternative, d)}</td><td>{delta(row.values[k].difference, k === 'service' ? 2 : d)} {row.values[k].difference != null ? (u === '%' ? 'p.p.' : u) : ''}</td></tr>
                  ))}
                </tbody>
              ))}
            </table>
            <div>
              <strong>Entradas diferentes</strong>
              {c.input_differences.length ? <ul className={s.issues}>{c.input_differences.slice(0, 30).map((x) => <li key={x.field}><code>{x.field}</code>: {show(x.base, x.field)} → {show(x.alternative, x.field)}</li>)}{c.input_differences.length > 30 && <li>e mais {c.input_differences.length - 30}</li>}</ul> : <p className={ui.faint}>Nenhuma.</p>}
            </div>
          </div>
          {row.balance.base && row.balance.alternative && <MassBalance sides={[['Base (m³)', row.balance.base], ['Alternativa (m³)', row.balance.alternative]]} />}
          {row.source_balance.base && row.source_balance.alternative && <SourceTable sides={pairs(row.source_balance.base, row.source_balance.alternative, row.sources)} />}
          {!!(row.transfers.base?.length || row.transfers.alternative?.length) && <TransferTable sides={[['base', row.transfers.base ?? []], ['alternativa', row.transfers.alternative ?? []]]} />}
          {row.system_balance.base && row.system_balance.alternative && <SystemTable sides={[['Base', row.system_balance.base], ['Alternativa', row.system_balance.alternative]]} />}
          {!!(row.rivers.base?.length || row.rivers.alternative?.length) && <RiverTable sides={[['base', row.rivers.base ?? []], ['alternativa', row.rivers.alternative ?? []]]} />}
          {!!(row.wells.base?.length || row.wells.alternative?.length) && <WellTable sides={[['base', row.wells.base ?? []], ['alternativa', row.wells.alternative ?? []]]} />}
        </>
      )}
    </>
  );
}
const show = (v: unknown, field: string) => (v == null ? (field.startsWith('changes') ? 'valor do modelo' : 'não informado') : typeof v === 'object' ? JSON.stringify(v).slice(0, 80) : String(v));
