import { useEffect, useState } from 'react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api } from '../lib/api';
import { Help } from '../components/Help';
import { SeriesChart } from '../water/Chart';
import x from './results.module.scss';
import { COL, CmpCard, F, FlowNode, Kpi, flowMax, networkFlows, num, reservoirFlows, signed, type Tone } from './ResultsUI';
import type { HydScenarioResult } from './scenarios';

const n = (v: number | null | undefined, d = 2) => (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));
const LEVEL: Record<string, string> = { ok: 'Dentro dos parâmetros', atencao: 'Atenção', restricao: 'Restrição relevante', insuficiente: 'Dados insuficientes' };

interface Profile {
  name: string; capacityHm3: number; source: string; institution: string; latest: { date: string; cota: number; volumeHm3: number; pct: number };
  series: [string, number | null, number | null, number | null][]; days: number; from: string; to: string;
  curve: { cota: number[]; volume: number[]; areaKm2: number[]; label: string };
  validation: { seasons: { year: number; observedEndHm3: number; simulatedEndHm3: number; rmseHm3: number; biasEndPct: number }[]; verdict: string;
    fit: { evapMmDay: number; constHm3d: number; otherHm3d: number; r2: number; months: number; excludedMonths: string[]; label: string } };
  notes: string[]; supplyRefHm3d: number;
}

/** Card of the storage reservoir (asset card of the "manancial"): observed storage, derived curve, retrospective test. */
export function ReservoirCard() {
  const [p, setP] = useState<Profile | null>(null);
  useEffect(() => {
    api<Profile>('/reservoir/pedras-brancas').then(setP, () => setP(null));
  }, []);
  if (!p) return null;
  const f = p.validation.fit;
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>Armazenamento observado <Help title="Fonte">{p.source}. Medição diária declarada no SAR (cota e volume). Não confundir volume armazenado com volume utilizável.</Help></h3>
      <div className={w.stats}>
        <div><span>Volume ({p.latest.date})</span><strong>{n(p.latest.volumeHm3)} hm³</strong></div>
        <div><span>Capacidade</span><strong>{n(p.capacityHm3)} hm³</strong></div>
        <div><span>Percentual</span><strong>{n(p.latest.pct, 1)}%</strong></div>
        <div><span>Cota</span><strong>{n(p.latest.cota)} m</strong></div>
      </div>
      <SeriesChart kind="line" unit="%" color="#0891b2" points={p.series.map((r) => [r[0], r[3]] as [string, number | null])} />
      <span className={ui.faint} style={{ fontSize: 12 }}>Última medição armazenada <Help title="Série usada" kind="sim">Série ANA SAR {p.from} a {p.to} ({p.days} dias com medição; observado). A última medição armazenada não é necessariamente a condição atual.</Help></span>
      <strong style={{ fontSize: 13 }}>Balanço — parâmetros derivados <Help title="Como foram obtidos">{f.label}. Meses excluídos (liberações elevadas): {f.excludedMonths.join(', ') || 'nenhum'}.</Help></strong>
      <div className={s.kv}><span>Evaporação equivalente</span><span>{n(f.evapMmDay)} mm/dia × área do espelho (derivado)</span></div>
      <div className={s.kv}><span>Saídas constantes</span><span>{n(f.constHm3d, 4)} hm³/dia, das quais {n(p.supplyRefHm3d, 4)} = produção CAGECE (SINISA) e {n(f.otherHm3d, 4)} = outros usos + liberações (derivado)</span></div>
      <div className={s.kv}><span>Ajuste</span><span>R² {n(f.r2, 2)} em {f.months} meses secos (até 2019)</span></div>
      <table className={ui.table} style={{ fontSize: 12 }}>
        <thead><tr><th>Estiagem (jul–dez)</th><th style={{ textAlign: 'right' }}>Observado no fim</th><th style={{ textAlign: 'right' }}>Simulado</th><th style={{ textAlign: 'right' }}>Erro final</th><th style={{ textAlign: 'right' }}>RMSE</th></tr></thead>
        <tbody>{p.validation.seasons.map((x) => <tr key={x.year}><td>{x.year}</td><td style={{ textAlign: 'right' }}>{n(x.observedEndHm3)} hm³</td><td style={{ textAlign: 'right' }}>{n(x.simulatedEndHm3)} hm³</td>
          <td style={{ textAlign: 'right' }}>{n(x.biasEndPct, 1)}%</td><td style={{ textAlign: 'right' }}>{n(x.rmseHm3)} hm³</td></tr>)}</tbody>
      </table>
      <span className={ui.faint} style={{ fontSize: 12 }}>Teste retrospectivo: volume observado em 1º de julho como condição inicial, sem afluência, parâmetros ajustados até 2019 (os volumes observados depois não entram como dado). {p.validation.verdict}.</span>
      <ul className={w.small} style={{ margin: 0, paddingLeft: 16 }}>{p.notes.map((x) => <li key={x}>{x}</li>)}</ul>
    </div>
  );
}

type R = Record<string, unknown>;
/** Simulation editor (Quixadá): conditions of the lake for the coupled balance. Every value states its origin. */
export function ReservoirCondition({ value, set }: { value: R | null | undefined; set: (v: R | null) => void }) {
  const v = value ?? {};
  const up = (k: string, x: unknown) => set({ ...v, [k]: x === '' || x == null ? undefined : x });
  const num = (k: string, label: string, unit: string, origin: string, ph = '') => (
    <label className={ui.field}><span>{label} <span className={ui.faint}>({unit}) · {origin}</span></span>
      <input className={ui.input} inputMode="decimal" placeholder={ph} value={(v[k] as number | undefined) ?? ''} onChange={(e) => up(k, e.target.value === '' ? undefined : Number(e.target.value.replace(',', '.')))} /></label>
  );
  return (
    <>
      <strong style={{ fontSize: 13 }}>Açude Pedras Brancas — balanço hídrico acoplado <Help title="Acoplamento">1) O balanço diário do açude (volume inicial, afluência, evaporação, outros usos, liberações) define antes da execução em que dia o volume cruza a referência operacional; a partir dele a captação fica limitada. 2) O EPANET calcula a operação. 3) As retiradas diárias que o EPANET calculou alimentam o balanço até o horizonte. Sem iteração (documentado). O nível do açude define a carga da captação no EPANET.</Help></strong>
      <label className={ui.row} style={{ gap: 6, fontSize: 13 }}><input type="checkbox" checked={value != null} onChange={(e) => set(e.target.checked ? {} : null)} /> Incluir o balanço do açude neste cenário</label>
      {value != null && (
        <div className={w.form}>
          {num('initial_pct', 'Armazenamento inicial', '% da capacidade', 'hipótese; vazio = última medição ANA SAR')}
          <label className={ui.field}><span>ou volume observado na data <span className={ui.faint}>(ANA SAR)</span></span><input className={ui.input} type="date" value={(v.start_date as string) ?? ''} onChange={(e) => up('start_date', e.target.value)} /></label>
          {num('inflow_hm3_day', 'Afluência', 'hm³/dia', 'hipótese — não observada', '0')}
          <label className={ui.field}><span>Evaporação</span>
            <select className={ui.select} value={(v.evaporation as string) ?? 'derivada'} onChange={(e) => up('evaporation', e.target.value)}>
              <option value="derivada">Derivada da série (equivalente, regressão)</option><option value="informada">Informada (mm/dia)</option><option value="nenhuma">Não considerar (balanço parcial)</option>
            </select></label>
          {v.evaporation === 'informada' && num('evap_mm_day', 'Evaporação informada', 'mm/dia', 'usuário')}
          <label className={ui.field}><span>Outros usos e liberações</span>
            <select className={ui.select} value={(v.others as string) ?? 'derivada'} onChange={(e) => up('others', e.target.value)}>
              <option value="derivada">Derivados da série (juntos, sem dupla contagem)</option><option value="explicita">Informar separadamente (hipótese)</option>
            </select></label>
          {v.others === 'explicita' && num('other_withdrawals_hm3_day', 'Retiradas de outros usuários', 'hm³/dia', 'hipótese')}
          {v.others === 'explicita' && num('release_hm3_day', 'Liberação a jusante', 'hm³/dia', 'hipótese')}
          {num('release_reference_hm3_day', 'Referência de liberação a conferir', 'hm³/dia', 'documento oficial ou HIPÓTESE')}
          {num('treatment_loss_pct', 'Perda entre captação e produção', '%, de 0 a 30', 'hipótese; não declarada no SINISA — reduz a produção máxima da captação', '0')}
          {num('ref_min_pct', 'Referência operacional mínima', '% da capacidade', 'HIPÓTESE demonstrativa', '5')}
          {num('restricted_fraction', 'Captação abaixo da referência', 'fração do limite', 'hipótese', '0,6')}
          {num('horizon_days', 'Horizonte do balanço', 'dias', 'extensão condicional após a simulação', '365')}
        </div>
      )}
    </>
  );
}

export interface ReservoirRes {
  name: string; origin: string; refHm3: number; withdrawalLink: string; coupling: string; params?: Record<string, unknown>;
  /** raw water from the lake = water EPANET takes to the ETA ÷ (1 − treatment loss); absent in older results */
  treatment?: { lossPct: number; rawM3: number; producedM3: number; lossM3: number; note: string };
  couplingPasses?: { restrictionDay: number | null; crossingDay: number | null }[]; couplingConsistent?: boolean; rates: { evapMmDay: number; otherHm3d: number; releaseHm3d: number };
  days: { day: number; volumeHm3: number; pct: number; supply: number; evap: number; other: number; release: number; inflow: number; spill: number; unmet: number; simulated: boolean }[];
  indicators: {
    storage: { initialHm3: number; finalHm3: number; deltaHm3: number; finalPct: number; inflowHm3: number; outflowHm3: number; supplyHm3: number; otherHm3: number; releaseHm3: number; evapHm3: number; spillHm3: number; remainingAboveRefHm3: number; acceleratedDays: number[] };
    autonomy: { daysAboveRef: number | null; horizonDays: number; text: string; nature: string };
    otherUses: { marginHm3: number; marginDaysAtCurrentOutflow: number | null; mode: string; note: string };
    alerts: { level: string; text: string; method: string; demonstrative: boolean }[];
  };
}

/** Horizontal bars with one shared scale (same unit), for side-by-side volumes. */
export function Bars({ rows, unit }: { rows: [string, number, string?][]; unit: string }) {
  const max = Math.max(...rows.map((r) => Math.abs(r[1])), 1e-9);
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
      {rows.map(([l, v, c]) => (
        <div key={l} style={{ display: 'grid', gridTemplateColumns: '42% 1fr auto', gap: 6, alignItems: 'center', fontSize: 12 }}>
          <span>{l}</span>
          <span style={{ background: 'var(--border)', borderRadius: 3, height: 10 }}><span style={{ display: 'block', height: 10, borderRadius: 3, width: `${(100 * Math.abs(v)) / max}%`, background: c ?? '#0891b2' }} /></span>
          <span style={{ textAlign: 'right', minWidth: 74 }}>{n(v, 0)} {unit}</span>
        </div>
      ))}
    </div>
  );
}


/** Results tab "Ambiental": storage of the lake (simulated, not observed), daily intake, the whole-horizon balance and the alerts. */
export function ReservoirResult({ r }: { r: ReservoirRes }) {
  const i = r.indicators;
  const st = i.storage;
  const run = r.days.filter((d) => d.simulated);
  const restricted = run.filter((d) => d.volumeHm3 < r.refHm3).length;
  const step = Math.max(1, Math.round(r.days.length / 200));
  const days = r.days.filter((_, k) => k % step === 0 || k === r.days.length - 1);
  const lastSim = run.length ? run[run.length - 1] : null;
  const dV = lastSim ? lastSim.volumeHm3 - st.initialHm3 : null;
  return (
    <>
      <div className={s.section}>
        <h3 className={x.subTitle}>Açude {r.name.replace(/^Açude /, '')} <Help title="Como o açude é simulado">{r.coupling} Retirada: {r.withdrawalLink}. Volume inicial: {r.origin}. Evaporação {num(r.rates.evapMmDay, 2)} mm/dia; outros usos {num(r.rates.otherHm3d, 4)} hm³/dia; liberação {num(r.rates.releaseHm3d, 4)} hm³/dia. Referência operacional {F.hm3(r.refHm3)} hm³ (hipótese demonstrativa).</Help></h3>
        <div className={x.kpis}>
          <Kpi label="Armazenamento final" value={F.hm3(st.finalHm3)} unit="hm³" tone="water" sub={`${F.pct(st.finalPct)}% da capacidade · início ${F.hm3(st.initialHm3)}`} />
          {dV != null && <Kpi label="Variação no período" value={signed(dV * 1e6)} unit="m³" tone={dV < 0 ? 'bad' : 'good'} sub={`${run.length} dias simulados`} help="Volume no fim do último dia simulado menos o volume inicial, no balanço diário do cenário." />}
          <Kpi label="Dias com captação restrita" value={`${restricted}`} unit={`de ${run.length}`} tone={restricted ? 'warn' : 'good'} help={`Dias em que o volume ficou abaixo da referência operacional (${F.hm3(r.refHm3)} hm³, hipótese) e a captação foi limitada.`} />
          <Kpi label="Autonomia" value={i.autonomy.daysAboveRef == null ? `> ${i.autonomy.horizonDays}` : `${i.autonomy.daysAboveRef}`} unit="dias" sub="condicional" help={`${i.autonomy.text} (${i.autonomy.nature}).`} />
        </div>
        <h3 className={x.subTitle}>Armazenamento simulado</h3>
        <SeriesChart kind="line" unit="hm³" color={COL.storage} label="Período hidráulico (EPANET)"
          points={days.map((d) => [`dia ${d.day}`, d.simulated ? d.volumeHm3 : null] as [string, number | null])}
          second={{ values: days.map((d, k) => (!d.simulated || days[k + 1]?.simulated === false ? d.volumeHm3 : null)), color: 'var(--text-muted)', label: 'Extensão condicional', dashed: true }}
          refLine={{ value: r.refHm3, label: 'referência operacional (hipótese)' }} gaps={false} />
        <span className={x.note}>Simulado, não é série observada (a série ANA SAR está na ficha do açude). Após o período hidráulico, extensão com a retirada média do período.</span>
        <h3 className={x.subTitle}>Captação diária</h3>
        <SeriesChart kind="bar" unit="m³" color={COL.intake} points={run.map((d) => [`dia ${d.day}`, Math.round(d.supply * 1e6)] as [string, number])}
          highlight={{ on: run.map((d) => d.volumeHm3 < r.refHm3), label: 'captação restrita', color: 'var(--warning)' }} />
      </div>
      <div className={s.section}>
        <h3 className={x.subTitle}>Alertas do manancial <Help title="Margem">Volume acima da referência operacional no fim do período: {F.hm3(st.remainingAboveRefHm3)} hm³. As classes vêm do balanço diário com as hipóteses do cenário.</Help></h3>
        {i.alerts.map((a, k) => (
          <div key={k} className={x.flag} style={{ fontWeight: 400, color: 'var(--text)' }}>
            <span className={x.chip} data-tone={a.level === 'ok' ? 'muted' : undefined}>{LEVEL[a.level] ?? a.level}</span>
            <span style={{ flex: 1, minWidth: 160 }}>{a.text}</span>
            <Help title="Método">{a.method}{a.demonstrative ? ' · usa parâmetro DEMONSTRATIVO' : ''}</Help>
          </div>
        ))}
        <span className={x.note}>Efeitos ecológicos não são calculados <Help title="Limite da análise">Peixes, habitats, qualidade da água e aquíferos não são modelados: o YbyGIS mostra pressões hídricas e a necessidade de investigação. {i.otherUses.note}</Help></span>
      </div>
    </>
  );
}

export interface EnvCmp {
  withdrawalA_m3: number; withdrawalB_m3: number; leakA_m3: number; leakB_m3: number; deliveredA_m3: number; deliveredB_m3: number; potentialSavingM3: number; effectiveSavingM3: number;
  storageFinalA_hm3: number; storageFinalB_hm3: number; storageBenefitHm3: number; marginA_hm3: number; marginB_hm3: number; withdrawnPerDeliveredA: number | null; withdrawnPerDeliveredB: number | null;
  unmetAvoidedM3: number; verdict: string; notComparable: string[]; definitions: Record<string, string>;
}

/** Short conclusion from the deterministic verdict of the backend (never counts lower supply as a saving). */
export function verdictOf(e: EnvCmp, servedA?: number, servedB?: number): { tone: Tone; title: string; sub: string } {
  const better = servedA != null && servedB != null ? servedB - servedA >= 0.05 : e.deliveredB_m3 - e.deliveredA_m3 > 0.001 * e.deliveredA_m3;
  if (e.verdict.startsWith('economia efetiva'))
    return better ? { tone: 'good', title: 'Menos captação, melhor abastecimento.', sub: `${F.m3(e.effectiveSavingM3)} m³ a menos retirados do açude e mais água entregue.` }
      : { tone: 'good', title: 'Economia de água sem reduzir o atendimento.', sub: `${F.m3(e.effectiveSavingM3)} m³ a menos retirados do açude.` };
  if (e.verdict.startsWith('retirada menor'))
    return { tone: 'bad', title: 'Menor captação, mas com redução do atendimento.', sub: 'Não é economia: parte da água deixou de chegar aos consumidores.' };
  if (e.verdict.startsWith('melhoria de eficiência'))
    return { tone: 'warn', title: 'Menos perdas, mesma captação.', sub: 'A água poupada na rede foi usada para atender mais; o açude não ganhou volume.' };
  return { tone: undefined, title: 'Intervenção sem benefício significativo.', sub: 'A captação muda menos de 1% entre os cenários.' };
}

const CRITERIA = 'Economia efetiva: a captação cai mais de 1% e a água entregue não diminui (tolerância 0,1%). Captação menor com menos água entregue é desabastecimento, não economia. Perdas menores sem queda da captação: melhoria de eficiência, sem água preservada no açude. Abaixo de 1%: sem benefício significativo.';
const DEF_LABEL: Record<string, string> = { potential: 'Economia potencial', effective: 'Economia efetiva', environmental: 'Benefício no armazenamento' };

/** Top of the comparison: conclusion + six before/after cards (all values from the stored results). */
export function EnvSummary({ e, servedA, servedB }: { e: EnvCmp; servedA?: number; servedB?: number }) {
  const v = verdictOf(e, servedA, servedB);
  const real = e.verdict.startsWith('economia efetiva');
  const short = e.verdict.startsWith('retirada menor');
  const red = e.withdrawalA_m3 ? (100 * (e.withdrawalA_m3 - e.withdrawalB_m3)) / e.withdrawalA_m3 : null;
  return (
    <div className={`${s.section} ${x.wide}`}>
      <div className={x.verdict} data-tone={v.tone}>
        <div style={{ flex: 1 }}><strong>{v.title}</strong><span>{v.sub}</span></div>
        <Help title="Como a conclusão é calculada">{CRITERIA}{Object.entries(e.definitions).map(([k, d]) => <span key={k} style={{ display: 'block' }}>{DEF_LABEL[k] ?? k}: {d}.</span>)}<span style={{ display: 'block' }}>Resultado do motor: {e.verdict}.</span></Help>
      </div>
      {e.notComparable.length > 0 && <div className={x.flag}><span className={x.chip}>Comparação com ressalvas</span>{e.notComparable.join('; ')}</div>}
      <div className={x.kpis}>
        <Kpi label={real ? 'Economia de água' : 'Captação a menos'} value={F.m3(e.effectiveSavingM3)} unit="m³" tone={real ? 'good' : short ? 'bad' : undefined}
          sub={real ? 'economia efetiva (captação a menos)' : short ? 'com desabastecimento: não é economia' : 'abaixo de 1%: não é economia'} help={e.definitions.effective} />
        <Kpi label="Redução da captação" value={red == null ? '—' : num(red, 2)} unit="%" tone={real ? 'good' : undefined} sub={`${F.m3(e.withdrawalA_m3)} → ${F.m3(e.withdrawalB_m3)} m³`} />
        <Kpi label="Perdas evitadas" value={F.m3(e.potentialSavingM3)} unit="m³" tone={e.potentialSavingM3 > 0.5 ? 'good' : undefined} sub={`economia potencial · ${F.m3(e.leakA_m3)} → ${F.m3(e.leakB_m3)}`} help={e.definitions.potential} />
        <Kpi label="Benefício no armazenamento" value={signed(e.storageBenefitHm3 * 1e6)} unit="m³" tone={real && e.storageBenefitHm3 > 0 ? 'water' : undefined} sub={`açude no fim: ${F.hm3(e.storageFinalA_hm3)} → ${F.hm3(e.storageFinalB_hm3)} hm³`} help={e.definitions.environmental} />
        {servedA != null && servedB != null && <CmpCard label="Demanda atendida" a={servedA} b={servedB} unit="%" d={2} better="up" main="b" />}
        <CmpCard label="Água adicional entregue" a={e.deliveredA_m3} b={e.deliveredB_m3} unit="m³" better="up" />
      </div>
    </div>
  );
}

/** Tab "Ambiental" of the comparison: volumes on one scale and the two water paths side by side (same scale). */
export function EnvCompare({ e, ha, hb, nameA, nameB }: { e: EnvCmp; ha?: HydScenarioResult; hb?: HydScenarioResult; nameA: string; nameB: string }) {
  const ra = reservoirFlows(ha?.reservoir);
  const rb = reservoirFlows(hb?.reservoir);
  const na = ha ? networkFlows(ha) : null;
  const nb = hb ? networkFlows(hb) : null;
  const row = (l: string, a: string, b: string, d = '') => <tr key={l}><td>{l}</td><td>{a}</td><td>{b}</td><td>{d}</td></tr>;
  return (
    <>
      <div className={s.section}>
        <h3 className={x.subTitle}>Água captada, perdida e entregue <Help title="Escala">Mesmo período e mesma escala para as seis barras.</Help></h3>
        <Bars unit="m³" rows={[['Captada — base', e.withdrawalA_m3, '#93c5fd'], ['Captada — alternativa', e.withdrawalB_m3, COL.intake], ['Perdas — base', e.leakA_m3, '#fca5a5'],
          ['Perdas — alternativa', e.leakB_m3, COL.loss], ['Entregue — base', e.deliveredA_m3, '#86efac'], ['Entregue — alternativa', e.deliveredB_m3, COL.delivered]]} />
        <details>
          <summary style={{ fontSize: 12, cursor: 'pointer' }}>Tabela</summary>
          <table className={`${ui.table} ${x.tableTight}`} style={{ tableLayout: 'fixed' }}>
            <thead><tr><th style={{ width: '40%' }}>Indicador</th><th>Base</th><th>Altern.</th><th>Dif.</th></tr></thead>
            <tbody>
              {row('Captada (m³)', F.m3(e.withdrawalA_m3), F.m3(e.withdrawalB_m3), signed(e.withdrawalB_m3 - e.withdrawalA_m3))}
              {row('Perdas físicas (m³)', F.m3(e.leakA_m3), F.m3(e.leakB_m3), signed(e.leakB_m3 - e.leakA_m3))}
              {row('Entregue (m³)', F.m3(e.deliveredA_m3), F.m3(e.deliveredB_m3), signed(e.deliveredB_m3 - e.deliveredA_m3))}
              {row('Captado por m³ entregue', num(e.withdrawnPerDeliveredA, 3), num(e.withdrawnPerDeliveredB, 3))}
              {row('Açude no fim (hm³)', F.hm3(e.storageFinalA_hm3), F.hm3(e.storageFinalB_hm3), signed(e.storageBenefitHm3, 3))}
              {row('Margem acima da ref. (hm³)', F.hm3(e.marginA_hm3), F.hm3(e.marginB_hm3))}
              {row('Não atendida evitada (m³)', '', '', F.m3(e.unmetAvoidedM3))}
            </tbody>
          </table>
        </details>
      </div>
      {(na || nb) && (
        <div className={`${s.section} ${x.wide}`}>
          <h3 className={x.subTitle}>Caminho da água — base × alternativa <Help title="Diagrama">Largura das faixas proporcional ao volume no período; cada etapa usa a mesma escala nos dois cenários. Valores dos resultados armazenados; resíduos e dados indisponíveis aparecem escritos, nunca como fluxo inventado.</Help></h3>
          {(ra || rb) && <div className={x.pair}>{ra && <FlowNode f={ra} max={flowMax(ra, rb)} caption={`Base: ${nameA}.`} />}{rb && <FlowNode f={rb} max={flowMax(ra, rb)} caption={`Alternativa: ${nameB}.`} />}</div>}
          <div className={x.pair}>{na && <FlowNode f={na} max={flowMax(na, nb)} caption={`Base: ${nameA}.`} />}{nb && <FlowNode f={nb} max={flowMax(na, nb)} caption={`Alternativa: ${nameB}.`} />}</div>
        </div>
      )}
    </>
  );
}
