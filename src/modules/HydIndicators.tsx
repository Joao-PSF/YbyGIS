import { useState } from 'react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { Help } from '../components/Help';
import { SeriesChart } from '../water/Chart';
import { periodLabel, useHyd } from './hydraulic';
import type { HydScenarioResult } from './scenarios';
import { ExposureList } from './SimEditor';
import { SourcesResult } from './HydroPanel';
import { ReservoirResult } from './ReservoirPanel';
import r_ from './results.module.scss';
import { F, Kpi, StackBar, num, COL } from './ResultsUI';

const go = (r: HydScenarioResult, h: number | null | undefined) => h != null && useHyd.setState({ hour: Math.max(0, r.hours.findIndex((x) => x >= Math.floor(h))) });

/** Consumers by the condition of their hydraulic node (counts from the backend). */
export function severityParts(r: HydScenarioResult): [string, number, string][] | null {
  const c = r.consumerSeverity;
  if (!c) return null;
  return [['Sem problema', c.atendido, COL.delivered], ['Atenção', c.atencao, '#f59e0b'], ['Crítica', c.deficit, COL.loss], ['Possível interrupção', c.sem_oferta, '#991b1b'],
    ...(c.somente_setor ? [['Só com setor', c.somente_setor, COL.evap] as [string, number, string]] : [])];
}
export const alertCount = (r: HydScenarioResult) => (r.consumerSeverity ? r.consumerSeverity.atencao + r.consumerSeverity.deficit + r.consumerSeverity.sem_oferta : null);

/** Required × delivered along the period: by day for runs longer than a day, by hour otherwise. */
export function DemandChart({ r }: { r: HydScenarioResult }) {
  const i = r.indicators;
  if (i && i.daily.length > 1)
    return <SeriesChart kind="line" unit="m³" color={COL.delivered} label="Entregue" points={i.daily.map((d) => [`dia ${d.day}`, d.deliveredM3] as [string, number])}
      second={{ values: i.daily.map((d) => d.requiredM3), color: 'var(--text-muted)', label: 'Requerida', dashed: true }}
      highlight={{ on: i.daily.map((d) => d.servedVolPct < 99.5), label: 'dias com demanda não atendida' }} />;
  const demand = Object.keys(r.nodes).filter((k) => r.nodes[k].req);
  const tot = (f: 'req' | 'dem') => r.hours.map((_, k) => demand.reduce((t, n) => t + (r.nodes[n][f]?.[k] ?? 0), 0));
  const req = tot('req');
  const dem = tot('dem');
  if (!demand.length) return <div className={ui.faint}>Sem nós de demanda no resultado.</div>;
  return <SeriesChart kind="line" unit="L/s" color={COL.delivered} label="Atendida" points={r.hours.map((h, k) => [periodLabel(h, false), dem[k]] as [string, number])}
    second={{ values: req, color: 'var(--text-muted)', label: 'Requerida', dashed: true }} highlight={{ on: req.map((v, k) => v - dem[k] > 0.05), label: 'horas com déficit' }} />;
}

/**
 * Period indicators split by tab: `hidraulica` (first failure, critical moment, tanks), `abastecimento` (served volume,
 * durations, sectors, days, projection, flood), `ambiental` (reservoir balance or the sources). Computed every 1 min
 * (5 min for 7 and 30 days) by the backend; nothing is recomputed here.
 */
export function HydIndicators({ r, part }: { r: HydScenarioResult; part: 'hidraulica' | 'abastecimento' | 'ambiental' }) {
  const i = r.indicators;
  const multi = r.run.durationH > 24;
  const pl = (h: number | null | undefined) => periodLabel(h, multi);
  const at = (h: number | null | undefined) => h == null ? <span>—</span> : <button className={s.linkish} onClick={() => go(r, h)} title="Mostrar este instante no mapa">{pl(h)}</button>;

  if (part === 'ambiental') {
    const b = i?.balance;
    return (
      <>
        {r.reservoir && <ReservoirResult r={r.reservoir} />}
        {r.sources && <SourcesResult sources={r.sources} hydro={r.hydro} />}
        {!r.reservoir && b && (
          <div className={s.section}>
            <h3 className={r_.subTitle}>Retirada das fontes no período</h3>
            <table className={`${ui.table} ${r_.tableTight}`}>
              <thead><tr><th>Fonte</th><th>m³</th><th>L/s médio</th></tr></thead>
              <tbody>{Object.entries(b.sources).map(([k, x]) => <tr key={k}><td>{x.name.replace(/ \(demonstrativ[oa]\)/, '')}</td><td>{F.m3(x.withdrawnM3)}</td><td>{F.ls(x.meanLs)}</td></tr>)}</tbody>
            </table>
            <span className={r_.note}>Sem balanço do manancial neste estudo (não há série de armazenamento): a pressão sobre as fontes aparece nas classes acima.</span>
          </div>
        )}
      </>
    );
  }
  if (!i) return null;
  const b = i.balance;

  if (part === 'hidraulica')
    return (
      <div className={s.section}>
        <h3 className={r_.subTitle}>Quando e onde falhou <Help title="Definições">Insuficiente: {i.definitions.insufficient}. Interrupção: {i.definitions.interruption}. Passo de cálculo: {i.definitions.stepMin} min. Clique num instante para vê-lo no mapa.</Help></h3>
        <table className={`${ui.table} ${r_.tableTight}`}>
          <tbody>
            <tr><td>1ª pressão abaixo de 10 mca</td><td>{at(i.first.lowPressureH)}</td></tr>
            <tr><td>1ª demanda não atendida</td><td>{at(i.first.deficitH)}</td></tr>
            <tr><td>Ativo indisponível</td><td>{i.first.unavailable ? <>{i.first.unavailable.name} · {at(i.first.unavailable.t_h)}</> : '—'}</td></tr>
            <tr><td>Maior déficit</td><td>{F.ls(i.critical.maxUnmetLs)} L/s · {at(i.critical.maxUnmetH)}</td></tr>
            <tr><td>Mais nós críticos</td><td>{i.critical.maxCriticalNodes} · {at(i.critical.maxCriticalNodesH)}</td></tr>
            <tr><td>Pressão mínima</td><td>{i.critical.minPressure != null && i.critical.minPressure < 0 ? '< 0 mca (sem água)' : `${F.p(i.critical.minPressure)} mca`} · {i.critical.minPressureNode} · {at(i.critical.minPressureH)}</td></tr>
          </tbody>
        </table>
        {Object.keys(b.tanks).length > 0 && (
          <>
            <h3 className={r_.subTitle}>Reservatórios da rede</h3>
            <table className={`${ui.table} ${r_.tableTight}`}>
              <thead><tr><th>Tanque</th><th>Início → fim (m³)</th><th>Mín.</th><th>Começa a baixar</th><th>Nível mín.</th></tr></thead>
              <tbody>{Object.entries(b.tanks).map(([k, x]) => (
                <tr key={k}><td>{k}</td><td>{F.m3(x.volumeStartM3)} → {F.m3(x.volumeEndM3)}</td><td>{F.m3(x.volumeMinM3)}</td><td>{at(x.firstFallH)}</td><td>{at(x.firstEmptyH)}{x.emptyH ? ` (${num(x.emptyH, 1)} h)` : ''}</td></tr>
              ))}</tbody>
            </table>
          </>
        )}
      </div>
    );

  // abastecimento
  const sev = severityParts(r);
  return (
    <>
      <div className={s.section}>
        <div className={r_.kpis}>
          <Kpi label="Demanda não atendida" value={F.m3(b.unmetM3)} unit="m³" tone={b.unmetM3 > 0.5 ? 'bad' : 'good'} sub={`de ${F.m3(b.requiredM3)} m³ requeridos`} />
          <Kpi label="Tempo médio sem atendimento" value={num(i.duration.nodeInsufficientMeanH, 1)} unit="h" sub={`máx. ${num(i.duration.nodeInsufficientMaxH, 1)} h por nó`}
            help={`Média, entre os nós de demanda, das horas com ${i.definitions.insufficient}.`} />
          <Kpi label="Maior falha contínua" value={num(i.duration.longestContinuousH, 1)} unit="h" help={`Maior sequência de instantes insuficientes (${i.definitions.insufficient}) num mesmo nó.`} />
        </div>
        {i.duration.interruptionH != null && (
          <>
            <h3 className={r_.subTitle}>Tipo de falha (média por nó de consumo) <Help title="Três condições">Interrupção: {i.definitions.interruption}. Entrega parcial: entre 5% e 99% da demanda. Só pressão baixa: demanda entregue, mas pressão abaixo de 10 mca. Calculado a cada {i.definitions.stepMin} min em {i.duration.consumerNodes} nós de consumo.</Help></h3>
            <StackBar parts={[['Interrupção', i.duration.interruptionH, '#991b1b'], ['Entrega parcial', i.duration.partialH ?? 0, COL.loss], ['Só pressão baixa', i.duration.lowPressureOnlyH ?? 0, '#f59e0b']]} unit="h" />
          </>
        )}
        <h3 className={r_.subTitle}>Demanda requerida × atendida</h3>
        <DemandChart r={r} />
        {sev && (
          <>
            <h3 className={r_.subTitle}>Matrículas pela condição do nó <Help title="Matrículas em alerta">Cada matrícula é associada ao setor (polígono) e, dentro dele, ao nó de demanda mais próximo. Atenção, crítica ou possível interrupção: o nó teve pressão abaixo de 10 mca ou entrega menor que a demanda em algum instante, por duração e volume. É condição estimada pelo modelo, não medição no imóvel.</Help></h3>
            <StackBar parts={sev} />
          </>
        )}
      </div>
      <div className={s.section}>
        <h3 className={r_.subTitle}>Setores <Help title="Colunas">Atendido: volume entregue ÷ requerido no período. Horas: instantes em que algum nó do setor esteve insuficiente. 1ª falha: clique para ver no mapa.</Help></h3>
        <table className={`${ui.table} ${r_.tableTight}`}>
          <thead><tr><th>Setor</th><th>Atendido</th><th>Não atend. (m³)</th><th>Horas</th><th>1ª falha</th></tr></thead>
          <tbody>{Object.entries(i.sectors).map(([id, x]) => (
            <tr key={id}><td>{x.name.replace('Setor demonstrativo ', '')}</td><td className={x.servedVolPct < 99.5 ? (x.servedVolPct < 95 ? r_.bad : r_.warnText) : undefined}>{F.pct(x.servedVolPct)}%</td><td>{F.m3(x.unmetM3)}</td>
              <td>{num(x.insufficientH, 1)}</td><td>{at(x.firstInsufficientH)}</td></tr>
          ))}</tbody>
        </table>
      </div>
      {i.daily.length > 1 && (
        <div className={s.section}>
          <h3 className={r_.subTitle}>Atendimento por dia</h3>
          <SeriesChart kind="bar" unit="%" color={COL.delivered} points={i.daily.map((d) => [`dia ${d.day}`, d.servedVolPct] as [string, number])}
            highlight={{ on: i.daily.map((d) => d.servedVolPct < 99.5), label: 'abaixo de 99,5%' }} />
          <details><summary style={{ fontSize: 12, cursor: 'pointer' }}>Tabela diária</summary>
            <table className={`${ui.table} ${r_.tableTight}`}>
              <thead><tr><th>Dia</th><th>Atendido</th><th>Não atend. (m³)</th><th>P. mín. (mca)</th><th>Horas insuf.</th></tr></thead>
              <tbody>{i.daily.map((d) => <tr key={d.day}><td>{d.day}</td><td>{F.pct(d.servedVolPct)}%</td><td>{F.m3(d.requiredM3 - d.deliveredM3)}</td>
                <td>{d.minPressure < 0 ? '< 0' : F.p(d.minPressure)}</td><td>{num(d.insufficientH, 1)}</td></tr>)}</tbody>
            </table>
          </details>
        </div>
      )}
      {r.projection && (
        <div className={s.section}>
          <h3 className={r_.subTitle}>Projeção de demanda <span className={ui.faint} style={{ fontWeight: 400 }}>· {r.projection.kind}</span>
            <Help title="Projeção">Capacidade atual das fontes: {num(r.totals.sourcesAvailableLs, 0)} L/s. {r.projection.area !== 'setores' ? `Nova demanda nos nós ${Object.values(r.projection.areaNodes).flat().join(', ')} (área de expansão). ` : ''}Mesma infraestrutura (sem obras), salvo o que o cenário alterou. Para avaliar reforços, compare com um cenário que acrescente o reforço.</Help></h3>
          <table className={`${ui.table} ${r_.tableTight}`}>
            <thead><tr><th>Setor</th><th>Hoje (L/s)</th><th>Projetada</th><th>Matrículas</th></tr></thead>
            <tbody>{Object.entries(r.projection.sectors).map(([id, x]) => (
              <tr key={id}><td>{x.name.replace('Setor demonstrativo ', '')} <span className={ui.faint}>({num(x.annualRatePct, 1)}% a.a.)</span></td><td>{F.ls(x.baseLs)}</td>
                <td>{F.ls(x.projectedLs)} (+{F.pct(x.growthPct)}%)</td><td>{num(x.consumersBase)} → {num(x.consumersProjected)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
      {r.flood && (
        <div className={s.section}>
          <h3 className={r_.subTitle}>Inundação — exposição e consequências</h3>
          <ExposureList e={r.flood} />
        </div>
      )}
    </>
  );
}

/** Series of one element or of the system, along the period (no recomputation: stored hourly results). */
export function PeriodChart({ r }: { r: HydScenarioResult }) {
  const hour = useHyd((x) => Math.min(x.hour, r.hours.length - 1));
  const demand = Object.keys(r.nodes).filter((k) => r.nodes[k].req);
  const [v, setV] = useState('p');
  const [el, setEl] = useState(r.indicators?.critical.minPressureNode ?? demand[0]);
  const multi = r.run.durationH > 24;
  const lab = (h: number) => periodLabel(h, multi);
  const sum = (f: (k: string, i: number) => number) => r.hours.map((h, i) => [lab(h), demand.reduce((t, k) => t + f(k, i), 0)] as [string, number]);
  type Opt = [string, string, string, () => [string, number | null][], { value: number; label: string }?];
  const opts: Opt[] = [
    ['p', `Pressão no nó ${el}`, 'mca', () => r.hours.map((h, i) => [lab(h), r.nodes[el]?.p?.[i] ?? null]), { value: 10, label: 'mínimo 10 mca (NBR 12218)' }],
    ['deficit', 'Déficit do sistema', 'L/s', () => sum((k, i) => Math.max((r.nodes[k].req?.[i] ?? 0) - (r.nodes[k].dem?.[i] ?? 0), 0))],
    ['req', 'Demanda requerida', 'L/s', () => sum((k, i) => r.nodes[k].req?.[i] ?? 0)],
    ['dem', 'Demanda atendida', 'L/s', () => sum((k, i) => r.nodes[k].dem?.[i] ?? 0)],
    ...Object.keys(r.tanks).map((t) => [`t:${t}`, `Nível ${t}`, 'm', () => r.hours.map((h, i) => [lab(h), r.tanks[t].level[i]]), { value: r.tanks[t].minLevel, label: 'nível mínimo operacional' }] as Opt),
    ...Object.keys(r.pumps).map((p) => [`b:${p}`, `Bomba ${p} (vazão)`, 'L/s', () => r.hours.map((h, i) => [lab(h), r.pumps[p].q[i]])] as Opt),
  ];
  const o = opts.find((x) => x[0] === v) ?? opts[0];
  const pts = o[3]();
  return (
    <>
      <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
        <select className={ui.select} style={{ flex: 1, height: 30 }} value={v} onChange={(e) => setV(e.target.value)} aria-label="Série no gráfico">
          {opts.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        {v === 'p' && <select className={ui.select} style={{ width: 90, height: 30 }} value={el} onChange={(e) => setEl(e.target.value)} aria-label="Nó">{demand.map((k) => <option key={k}>{k}</option>)}</select>}
      </div>
      <SeriesChart kind="line" unit={o[2]} color={v === 'deficit' ? COL.loss : COL.intake} label={o[1]} points={pts} refLine={o[4]}
        highlight={v === 'p' ? { on: pts.map((p) => p[1] != null && p[1] < 10), label: 'abaixo de 10 mca' } : undefined} />
      <span className={r_.note}>Agora no mapa: {lab(r.hours[hour])}.</span>
    </>
  );
}
