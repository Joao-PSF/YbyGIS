import { useEffect, useState } from 'react';
import { LoaderCircle, Play, Plus, Printer, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { useDraggable } from '../lib/useDraggable';
import { toast } from '../store';
import { Help } from '../components/Help';
import { KIND_LABEL } from './AssetCard';
import { buildScenarioReport } from './report';
import { fitStudy, useStudy, type Override, type SimBody } from './study';
import {
  COLORS, byId, compareScenarios, createScenario, isHyd, loadScenarios, renderScenarios, runScenario, saveParams, setCompareMode, showScenario, useScenarios, type Method, type Scenario, type ScenarioResult,
} from './scenarios';
import { HydResults } from './HydraulicView';
import { ScenarioEditor } from './SimEditor';
import { EnvCompare, EnvSummary } from './ReservoirPanel';
import x from './results.module.scss';
import { CmpCard, F, FlowNode, Kpi, Tabs, WinButtons, flowMax, networkFlows, signed, useWinMode } from './ResultsUI';
import { ApiError } from '../lib/api';

export const METHOD: Record<string, string> = { operacional: 'Operacional (balanço simplificado)', hidraulica: 'Hidráulica EPANET (pressões, 24 h a 30 dias)' };

const n = (v: number | null | undefined, d = 0) => (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));
const pts = (v: number) => `${signed(v, 1)} p.p.`;
const STATUS: Record<string, string> = { aguardando: 'aguardando cálculo', calculado: 'calculado', desatualizado: 'desatualizado' };

/** Análises Integradas › Simulação: new scenario, its parameters and runs. Each scenario is a layer in Camadas. */
export function SystemSim() {
  const data = useStudy((x) => x.data);
  const { list, events, editing, activeId } = useScenarios();
  const [creating, setCreating] = useState(false);
  useEffect(() => {
    loadScenarios();
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!data) return <div className={s.section}><span className={ui.faint}>O projeto não tem ativos cadastrados. Cadastre em Ativos ou importe em Dados.</span></div>;
  const current = byId(editing) ?? byId(activeId);
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>
          {data.name}
        </h3>
        <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
          <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} onClick={() => setCreating(!creating)} aria-expanded={creating}><Plus size={14} /> Nova simulação</button>
          <button className={`${ui.btn} ${ui.sm}`} onClick={() => data.bbox && fitStudy(data.bbox)}>Centralizar o sistema</button>
        </div>
        {creating && <NewSimulation events={events} list={list} onDone={() => setCreating(false)} />}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Cenários <span className={ui.faint}>{list.length} salvo(s) · também em Camadas</span></h3>
        {!list.length && <span className={ui.faint}>Nenhuma simulação ainda: crie uma em “Nova simulação”.</span>}
        <div className={w.rows}>
          {list.map((x) => (
            <button key={x.id} onClick={() => (useScenarios.setState({ editing: x.id }), x.totals ? showScenario(x.id) : useScenarios.setState({ activeId: x.id }))}
              aria-pressed={current?.id === x.id} style={current?.id === x.id ? { borderColor: 'var(--accent)' } : undefined}>
              <span><strong>{x.name}</strong><br /><span className={ui.faint}>{x.method === 'hidraulica' ? 'EPANET' : 'operacional'} · {x.eventLabel} · {STATUS[x.status]}{x.totals ? ` · ${n(x.totals.servedPct, 1)}% atendido` : ''}</span></span>
            </button>
          ))}
        </div>
      </div>
      {current && <ScenarioEditor key={`${current.id}:${current.rev}`} sc={current} />}
    </>
  );
}

function NewSimulation({ events, list, onDone }: { events: Record<string, string>; list: Scenario[]; onDone: () => void }) {
  const [name, setName] = useState('');
  const [event, setEvent] = useState('estiagem');
  const [ref, setRef] = useState('');
  const [method, setMethod] = useState<Method>('hidraulica');
  const [busy, setBusy] = useState(false);
  const hydOnly = event === 'projecao' || event === 'inundacao'; // need the EPANET network
  async function create() {
    if (!name.trim()) return toast('Dê um nome à simulação.', 'erro');
    setBusy(true);
    try {
      await createScenario(name.trim(), event, ref || null, hydOnly ? 'hidraulica' : method);
      onDone();
    } catch (e) {
      toast((e as Error).message, 'erro');
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className={w.form} onSubmit={(e) => (e.preventDefault(), create())}>
      <label className={`${ui.field} ${w.full}`}><span>Nome</span><input className={ui.input} autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="ex.: Estiagem de 25%" /></label>
      <label className={ui.field}><span>Método <Help title="Duas metodologias">Hidráulica: EPANET 2.2 calcula pressões, vazões, velocidades e níveis de reservatório hora a hora sobre a rede demonstrativa, com demanda dependente da pressão. Operacional: balanço preliminar de capacidades (médias, sem pressões nem reservação).</Help></span>
        <select className={ui.select} value={hydOnly ? 'hidraulica' : method} disabled={hydOnly} onChange={(e) => setMethod(e.target.value as Method)}>
          {Object.entries(METHOD).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      <label className={ui.field}><span>Tipo de evento</span>
        <select className={ui.select} value={event} onChange={(e) => setEvent(e.target.value)}>
          {Object.entries(events).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      <label className={`${ui.field} ${w.full}`}><span>Cenário de referência (comparação e ponto de partida da mitigação)</span>
        <select className={ui.select} value={ref} onChange={(e) => setRef(e.target.value)}>
          <option value="">— nenhum —</option>
          {list.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
        </select>
      </label>
      <div className={ui.row} style={{ gap: 6 }}>
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} disabled={busy}>{busy ? <LoaderCircle size={14} className="spin" /> : null} Criar simulação</button>
        <button type="button" className={`${ui.btn} ${ui.sm}`} onClick={onDone}>Cancelar</button>
      </div>
    </form>
  );
}

const ALERT_GROUPS: [string, string[]][] = [
  ['Desligados', ['desligado']], ['Com capacidade reduzida', ['capacidade_reduzida']],
  ['Com maior utilização ou no limite', ['proximo_limite', 'maior_solicitacao']],
];

/** Movable window: results of the scenario shown on the map. */
export function ScenarioResults() {
  const { activeId, list, compare, visible } = useScenarios();
  const data = useStudy((x) => x.data);
  const d = useDraggable<HTMLElement>('resultados');
  const sc = list.find((x) => x.id === activeId);
  const [closed, setClosed] = useState<string | null>(null);
  const win = useWinMode();
  if (!data || !sc?.result || compare || !visible[sc.id] || closed === `${sc.id}:${sc.runAt}`) return null;
  if (isHyd(sc.result)) {
    const ref = byId(sc.reference_id);
    return (
      <section ref={d.ref} className={`${ui.panel} ${s.rightPanel} ${win.cls}`} aria-label="Resultados da simulação hidráulica" style={win.mode === 'expanded' ? { zIndex: d.style.zIndex } : d.style} onPointerDownCapture={d.front}>
        <header className={ui.panelHeader} {...(win.mode === 'expanded' ? {} : d.handle)}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <h2 className={ui.panelTitle}>{sc.name}</h2>
            <span className={ui.faint}>EPANET · {sc.eventLabel} · executado em {new Date(sc.runAt!).toLocaleString('pt-BR')}{sc.status === 'desatualizado' ? ' · DESATUALIZADO' : ''}</span>
          </div>
          <WinButtons mode={win.mode} setMode={win.setMode} />
          <button className={ui.iconBtn} onClick={() => setClosed(`${sc.id}:${sc.runAt}`)} aria-label="Fechar resultados"><X size={18} /></button>
        </header>
        <HydResults key={sc.id} sc={sc} r={sc.result} footer={<button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => buildScenarioReport(sc.id, ref?.totals ? ref.id : undefined)}><Printer size={15} /> Relatório hidráulico (HTML / PDF)</button>} />
      </section>
    );
  }
  const r = sc.result as ScenarioResult;
  const assets = Object.values(r.assets);
  const sectors = assets.filter((a) => a.kind === 'setor');
  const affected = r.explanation.affectedSectors;
  const affectedConsumers = affected.reduce((t, x) => t + x.consumers, 0);
  const totalConsumers = sectors.reduce((t, x) => t + (r.consumers[x.id]?.total ?? 0), 0);
  const changes = describeChanges(sc, data.assets.features.map((f) => f.properties as { id: string; name: string }));
  const limiting = r.links.filter((l) => l.alerts.some((a) => a.code === 'conexao_no_limite' || a.code === 'conexao_indisponivel'));
  const nameOf = (id: string) => String(data.assets.features.find((f) => f.properties?.id === id)?.properties?.name ?? id);
  const ref = byId(sc.reference_id);
  const t = r.totals;
  return (
    <section ref={d.ref} className={`${ui.panel} ${s.rightPanel} ${win.cls}`} aria-label="Resultados da simulação" style={win.mode === 'expanded' ? { zIndex: d.style.zIndex } : d.style} onPointerDownCapture={d.front}>
      <header className={ui.panelHeader} {...(win.mode === 'expanded' ? {} : d.handle)}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 className={ui.panelTitle}>{sc.name}</h2>
          <span className={ui.faint}>{sc.eventLabel} · executado em {new Date(sc.runAt!).toLocaleString('pt-BR')}{sc.status === 'desatualizado' ? ' · DESATUALIZADO' : ''}</span>
        </div>
        <WinButtons mode={win.mode} setMode={win.setMode} />
        <button className={ui.iconBtn} onClick={() => setClosed(`${sc.id}:${sc.runAt}`)} aria-label="Fechar resultados"><X size={18} /></button>
      </header>
      <div className={`${ui.panelBody} ${x.body}`}>
        <div className={s.section}>
          <h3 className={s.sectionTitle}>Resumo</h3>
          <div className={s.kv}><span>Evento</span><span>{sc.eventLabel}</span></div>
          <div className={s.kv}><span>Mudanças</span><span>{changes.length ? changes.join(' · ') : 'nenhuma (cadastro)'}</span></div>
        </div>
        <div className={s.section}>
          <h3 className={s.sectionTitle}>Abastecimento</h3>
          <div className={x.kpis}>
            <Kpi label="Demanda atendida" value={F.pct(t.servedPct)} unit="%" />
            <Kpi label="Oferta disponível" value={F.ls(t.sourcesAvailableLs)} unit="L/s" />
            <Kpi label="Necessidade" value={F.ls(t.requiredLs)} unit="L/s" />
            <Kpi label="Déficit" value={F.ls(t.deficitLs)} unit="L/s" />
          </div>
        </div>
        <div className={s.section}>
          <h3 className={s.sectionTitle}>Território <Help title="Matrículas potencialmente afetadas">Matrículas dentro de um setor com déficit. Um setor com 78% da necessidade atendida não significa que cada imóvel recebe 78%: o abastecimento individual não é modelado.</Help></h3>
          <table className={ui.table} style={{ fontSize: 12 }}>
            <thead><tr><th>Setor</th><th style={{ textAlign: 'right' }}>Atendido</th><th style={{ textAlign: 'right' }}>Déficit</th><th style={{ textAlign: 'right' }}>Matrículas</th></tr></thead>
            <tbody>{sectors.map((a) => (
              <tr key={a.id}><td><span className={s.legendRow}><i style={{ background: COLORS[(a.state ?? 'atendido') as keyof typeof COLORS] }} />{a.name}</span></td>
                <td style={{ textAlign: 'right' }}>{n(a.servedPct)}%</td><td style={{ textAlign: 'right' }}>{n(a.deficitLs)} L/s</td><td style={{ textAlign: 'right' }}>{n(r.consumers[a.id]?.total)}</td></tr>
            ))}</tbody>
          </table>
          <div className={s.kv}><span>Matrículas potencialmente afetadas</span><span>{n(affectedConsumers)} de {n(totalConsumers)}</span></div>
        </div>
        <div className={s.section}>
          <h3 className={s.sectionTitle}>Ativos</h3>
          {ALERT_GROUPS.map(([label, codes]) => {
            const xs = assets.filter((a) => a.kind !== 'setor' && a.alerts.some((x) => codes.includes(x.code)));
            return <div key={label} className={s.kv}><span>{label}</span><span>{xs.length ? xs.map((a) => a.name.replace(/ \(demonstrativ[oa]\)/, '')).join('; ') : '—'}</span></div>;
          })}
          <div className={s.kv}><span>Conexões limitantes</span><span>{limiting.length ? limiting.map((l) => `${nameOf(l.source)} → ${nameOf(l.target)} (${l.available ? `${n(l.utilizationPct)}%` : 'indisponível'})`).join('; ') : '—'}</span></div>
          <table className={ui.table} style={{ fontSize: 12 }}>
            <thead><tr><th>Fonte / ativo</th><th style={{ textAlign: 'right' }}>Em uso (L/s)</th><th style={{ textAlign: 'right' }}>Disponível</th></tr></thead>
            <tbody>{assets.filter((a) => a.kind !== 'setor' && a.usedLs != null).map((a) => (
              <tr key={a.id} title={a.alerts.map((x) => x.label).join('\n')}><td>{a.name}{!a.on ? ' (desligado)' : ''}</td><td style={{ textAlign: 'right' }}>{n(a.usedLs)}</td><td style={{ textAlign: 'right' }}>{n(a.availableLs ?? a.capacityLs)}</td></tr>
            ))}</tbody>
          </table>
        </div>
        {ref?.totals && ref.id !== sc.id && (
          <div className={s.section}>
            <h3 className={s.sectionTitle}>Comparado com “{ref.name}”</h3>
            <div className={s.kv}><span>Atendido</span><span>{n(ref.totals.servedPct)}% → {n(t.servedPct)}% ({pts(t.servedPct - ref.totals.servedPct)})</span></div>
            <div className={s.kv}><span>Déficit</span><span>{n(ref.totals.deficitLs)} → {n(t.deficitLs)} L/s</span></div>
            <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => compareScenarios(ref.id, sc.id)}>Comparar no mapa</button>
          </div>
        )}
        <div className={s.section}>
          <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => buildScenarioReport(sc.id, ref?.totals ? ref.id : undefined)}><Printer size={15} /> Relatório deste cenário (HTML / PDF)</button>
        </div>
      </div>
    </section>
  );
}

/** Changes of the scenario against the register, in words (no repeated numbers). */
export function describeChanges(sc: Scenario, assets: { id: string; name: string }[]) {
  const p = sc.params;
  const name = (id: string) => assets.find((a) => a.id === id)?.name.replace(/ \(demonstrativ[oa]\)/, '') ?? id;
  const out: string[] = [];
  if (p.drought_pct) out.push(`estiagem: −${n(p.drought_pct)}% na vazão superficial`);
  if (p.demand_change_pct) out.push(`demanda ${p.demand_change_pct > 0 ? '+' : ''}${n(p.demand_change_pct)}%`);
  if (p.real_loss_reduction_pct) out.push(`perdas reais −${n(p.real_loss_reduction_pct)}%`);
  if (p.pattern && p.pattern !== 'residencial') out.push(`padrão horário ${p.pattern.replace('_', ' ')}`);
  for (const [id, o] of Object.entries(p.links ?? {})) if (o.on != null) out.push(`${id} ${o.on ? 'aberta' : 'fechada'}`);
  for (const [id, o] of Object.entries(p.pumps ?? {})) if (o.speed) out.push(`${id} a ${n(o.speed, 2)} da rotação`);
  for (const [id, o] of Object.entries(p.assets ?? {})) {
    if (o.on === false) out.push(`${name(id)} desligado`);
    else if (o.on === true) out.push(`${name(id)} ligado`);
    if (o.intensive) out.push(`${name(id)} em regime intensivo`);
    if (o.capacity_ls != null) out.push(`${name(id)} limitado a ${n(o.capacity_ls)} L/s`);
  }
  return out;
}

/** Movable window: two scenarios side by side, the differences, and the map mode (A, B or differences). */
export function ScenarioCompare() {
  const cmp = useScenarios((x) => x.compare);
  const d = useDraggable<HTMLElement>('comparacao');
  const win = useWinMode();
  const [tab, setTab] = useState<'ambiental' | 'abastecimento' | 'ativos'>('ambiental');
  if (!cmp) return null;
  const { a, b, delta, sectors, assets, warnings, indicators: ind, environment: env } = cmp.data;
  const ra = byId(a.id)?.result;
  const rb = byId(b.id)?.result;
  const ha = isHyd(ra) ? ra : undefined;
  const hb = isHyd(rb) ? rb : undefined;
  const hrs = (h: number | null | undefined) => (h == null ? '—' : `${n(h, 1)} h`);
  const row = (label: string, va: string, vb: string, dv: string) => <tr key={label}><td>{label}</td><td>{va}</td><td>{vb}</td><td>{dv}</td></tr>;
  const servedA = ind?.a.servedVolPct ?? a.totals.servedPct;
  const servedB = ind?.b.servedVolPct ?? b.totals.servedPct;
  const na = ha ? networkFlows(ha) : null;
  const nb = hb ? networkFlows(hb) : null;
  return (
    <section ref={d.ref} className={`${ui.panel} ${s.rightPanel} ${win.cls}`} aria-label="Comparação de cenários" style={win.mode === 'expanded' ? { zIndex: d.style.zIndex } : d.style} onPointerDownCapture={d.front}>
      <header className={ui.panelHeader} {...(win.mode === 'expanded' ? {} : d.handle)}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 className={ui.panelTitle}>Comparação</h2>
          <span className={ui.faint}>Base: {a.name} · Alternativa: {b.name}</span>
        </div>
        <WinButtons mode={win.mode} setMode={win.setMode} />
        <button className={ui.iconBtn} onClick={() => (useScenarios.setState({ compare: null }), renderScenarios())} aria-label="Fechar comparação"><X size={18} /></button>
      </header>
      <div className={ui.panelBody}>
        <div className={x.body}>
          {env ? <EnvSummary e={env} servedA={servedA} servedB={servedB} /> : (
            <div className={`${s.section} ${x.wide}`}>
              <div className={x.kpis}>
                <CmpCard label="Demanda atendida" a={servedA} b={servedB} unit="%" d={2} main="b" />
                <CmpCard label="Déficit médio" a={a.totals.deficitLs} b={b.totals.deficitLs} unit="L/s" d={1} main="b" />
                <CmpCard label="Matrículas afetadas" a={a.affectedConsumers} b={b.affectedConsumers} unit="" main="b" />
                {a.totals.leakLs != null && b.totals.leakLs != null && <CmpCard label="Perdas reais" a={a.totals.leakLs} b={b.totals.leakLs} unit="L/s" d={1} main="b" />}
                {a.totals.minPressure != null && b.totals.minPressure != null && <CmpCard label="Pressão mínima" a={a.totals.minPressure} b={b.totals.minPressure} unit="mca" d={1} main="b" />}
              </div>
            </div>
          )}
          <div className={`${s.section} ${x.wide}`}>
            {warnings?.map((z) => <div key={z} className={x.flag}><span className={x.chip}>Comparação</span>{z}</div>)}
            <div className={ui.row} style={{ gap: 8, flexWrap: 'wrap' }}>
              <div className={ui.segmented} role="group" aria-label="Mapa">
                <button aria-pressed={cmp.mode === 'a'} onClick={() => setCompareMode('a')} title={a.name}>Mapa: base</button>
                <button aria-pressed={cmp.mode === 'b'} onClick={() => setCompareMode('b')} title={b.name}>Mapa: alternativa</button>
                <button aria-pressed={cmp.mode === 'diff'} onClick={() => setCompareMode('diff')}>Diferenças</button>
              </div>
              {cmp.mode === 'diff' && (
                <div className={x.legend}>
                  <span><i style={{ background: COLORS.aumento }} />aumento do atendimento</span>
                  <span><i style={{ background: COLORS.reducao }} />redução</span>
                  <span><i style={{ background: COLORS.igual }} />sem diferença</span>
                </div>
              )}
            </div>
          </div>
        </div>
        <Tabs tabs={[['ambiental', 'Ambiental'], ['abastecimento', 'Abastecimento'], ['ativos', 'Ativos']]} value={tab} onChange={setTab} />
        <div className={x.body}>
          {tab === 'ambiental' && (env ? <EnvCompare e={env} ha={ha} hb={hb} nameA={a.name} nameB={b.name} /> : (
            <div className={`${s.section} ${x.wide}`}>
              {na && nb ? (
                <>
                  <h3 className={x.subTitle}>Caminho da água na rede — base × alternativa <Help title="Diagrama">Mesma escala nos dois cenários; resíduos escritos abaixo de cada diagrama.</Help></h3>
                  <div className={x.pair}><FlowNode f={na} max={flowMax(na, nb)} caption={`Base: ${a.name}.`} /><FlowNode f={nb} max={flowMax(na, nb)} caption={`Alternativa: ${b.name}.`} /></div>
                </>
              ) : <span className={x.note}>Comparação ambiental indisponível: os cenários não têm balanço do manancial nem resultado hidráulico completo.</span>}
            </div>
          ))}
          {tab === 'abastecimento' && (
            <>
              <div className={s.section}>
                <table className={`${ui.table} ${x.tableTight}`}>
                  <thead><tr><th>Indicador</th><th title={a.name}>Base</th><th title={b.name}>Altern.</th><th>Δ</th></tr></thead>
                  <tbody>
                    {ind && row('Atendimento (volume)', `${F.pct(ind.a.servedVolPct)}%`, `${F.pct(ind.b.servedVolPct)}%`, pts(ind.b.servedVolPct - ind.a.servedVolPct))}
                    {ind && row('Não atendida (m³)', F.m3(ind.a.unmetM3), F.m3(ind.b.unmetM3), signed(ind.b.unmetM3 - ind.a.unmetM3))}
                    {ind && row('1ª falha', hrs(ind.a.firstDeficitH), hrs(ind.b.firstDeficitH), '')}
                    {ind && row('Tempo médio insuficiente', hrs(ind.a.nodeInsufficientMeanH), hrs(ind.b.nodeInsufficientMeanH), signed(ind.b.nodeInsufficientMeanH - ind.a.nodeInsufficientMeanH, 1))}
                    {ind && row('Maior interrupção contínua', hrs(ind.a.longestContinuousH), hrs(ind.b.longestContinuousH), signed(ind.b.longestContinuousH - ind.a.longestContinuousH, 1))}
                    {row('Oferta disponível (L/s)', F.ls(a.totals.sourcesAvailableLs), F.ls(b.totals.sourcesAvailableLs), signed(delta.sourcesAvailableLs, 1))}
                    {row('Necessidade (L/s)', F.ls(a.totals.requiredLs), F.ls(b.totals.requiredLs), signed(delta.requiredLs, 1))}
                    {row('Déficit (L/s)', F.ls(a.totals.deficitLs), F.ls(b.totals.deficitLs), signed(delta.deficitLs, 1))}
                    {row('Matrículas afetadas', n(a.affectedConsumers), n(b.affectedConsumers), signed(delta.affectedConsumers))}
                    {a.totals.minPressure != null && b.totals.minPressure != null && row('Pressão mínima (mca)', F.p(a.totals.minPressure), F.p(b.totals.minPressure), signed(b.totals.minPressure - a.totals.minPressure, 1))}
                    {a.totals.lowPressureNodes != null && b.totals.lowPressureNodes != null && row('Nós abaixo de 10 mca', n(a.totals.lowPressureNodes), n(b.totals.lowPressureNodes), signed(b.totals.lowPressureNodes - a.totals.lowPressureNodes))}
                    {a.totals.leakLs != null && b.totals.leakLs != null && row('Perdas reais (L/s)', F.ls(a.totals.leakLs), F.ls(b.totals.leakLs), signed(b.totals.leakLs - a.totals.leakLs, 1))}
                  </tbody>
                </table>
              </div>
              <div className={s.section}>
                <h3 className={x.subTitle}>Setores</h3>
                <table className={`${ui.table} ${x.tableTight}`}>
                  <thead><tr><th>Setor</th><th>Base</th><th>Altern.</th><th>Δ</th></tr></thead>
                  <tbody>{sectors.map((z) => (
                    <tr key={z.id}><td>{z.name}</td><td>{F.pct(z.servedA)}%</td><td>{F.pct(z.servedB)}%</td>
                      <td>{pts(z.deltaPts)}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            </>
          )}
          {tab === 'ativos' && (
            <div className={s.section}>
              <table className={`${ui.table} ${x.tableTight}`}>
                <thead><tr><th>Ativo</th><th>Base (L/s)</th><th>Altern. (L/s)</th></tr></thead>
                <tbody>{assets.filter((z) => z.usedA != null || z.usedB != null).map((z) => (
                  <tr key={z.id}><td>{z.name}</td><td>{z.onA ? F.ls(z.usedA) : 'desligado'}</td><td>{z.onB ? F.ls(z.usedB) : 'desligado'}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}
          <div className={`${s.section} ${x.wide}`}>
            <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => buildScenarioReport(b.id, a.id)}><Printer size={15} /> Relatório da alternativa comparada com a base</button>
          </div>
        </div>
      </div>
    </section>
  );
}
