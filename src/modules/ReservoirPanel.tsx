import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { Help } from '../components/Help';
import { SeriesChart } from '../water/Chart';
import x from './results.module.scss';
import { COL, CmpCard, F, FlowNode, Kpi, flowMax, networkFlows, num, reservoirFlows, signed } from './ResultsUI';
import type { HydScenarioResult } from './scenarios';

const n = (v: number | null | undefined, d = 2) => (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));

type R = Record<string, unknown>;
/** Scenario editor: conditions of the registered reservoir for the coupled balance. Every value states its origin. */
export function ReservoirCondition({ value, set }: { value: R | null | undefined; set: (v: R | null) => void }) {
  const v = value ?? {};
  const up = (k: string, x: unknown) => set({ ...v, [k]: x === '' || x == null ? undefined : x });
  const num = (k: string, label: string, unit: string, origin: string, ph = '') => (
    <label className={ui.field}><span>{label} <span className={ui.faint}>({unit}) · {origin}</span></span>
      <input className={ui.input} inputMode="decimal" placeholder={ph} value={(v[k] as number | undefined) ?? ''} onChange={(e) => up(k, e.target.value === '' ? undefined : Number(e.target.value.replace(',', '.')))} /></label>
  );
  return (
    <>
      <strong style={{ fontSize: 13 }}>Balanço do manancial <Help title="Acoplamento">1) O balanço diário do manancial (volume inicial, afluência, evaporação, outros usos, liberações) define antes da execução em que dia o volume cruza a referência operacional; a partir dele a captação fica limitada. 2) O EPANET calcula a operação. 3) As retiradas diárias que o EPANET calculou alimentam o balanço até o horizonte. Sem iteração (documentado). O nível do manancial define a carga da captação no EPANET.</Help></strong>
      <label className={ui.row} style={{ gap: 6, fontSize: 13 }}><input type="checkbox" checked={value != null} onChange={(e) => set(e.target.checked ? {} : null)} /> Incluir o balanço do manancial neste cenário</label>
      {value != null && (
        <div className={w.form}>
          {num('initial_pct', 'Armazenamento inicial', '% da capacidade', 'vazio = volume cadastrado')}
          {num('inflow_hm3_day', 'Afluência', 'hm³/dia', 'entrada do cenário', '0')}
          <label className={ui.field}><span>Evaporação</span>
            <select className={ui.select} value={(v.evaporation as string) ?? 'derivada'} onChange={(e) => up('evaporation', e.target.value)}>
              <option value="derivada">Cadastrada no manancial</option><option value="informada">Informada (mm/dia)</option><option value="nenhuma">Não considerar (balanço parcial)</option>
            </select></label>
          {v.evaporation === 'informada' && num('evap_mm_day', 'Evaporação informada', 'mm/dia', 'usuário')}
          <label className={ui.field}><span>Outros usos e liberações</span>
            <select className={ui.select} value={(v.others as string) ?? 'derivada'} onChange={(e) => up('others', e.target.value)}>
              <option value="derivada">Cadastrados no manancial</option><option value="explicita">Informar separadamente</option>
            </select></label>
          {v.others === 'explicita' && num('other_withdrawals_hm3_day', 'Retiradas de outros usuários', 'hm³/dia', 'hipótese')}
          {v.others === 'explicita' && num('release_hm3_day', 'Liberação a jusante', 'hm³/dia', 'hipótese')}
          {num('release_reference_hm3_day', 'Referência de liberação a conferir', 'hm³/dia', 'valor a conferir')}
          {num('treatment_loss_pct', 'Perda entre captação e produção', '%, de 0 a 30', 'reduz a produção máxima da captação', '0')}
          {num('ref_min_pct', 'Referência operacional mínima', '% da capacidade', 'regra do cenário', '5')}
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
    storage: { initialHm3: number; finalHm3: number; deltaHm3: number; finalPct: number; inflowHm3: number; outflowHm3: number; supplyHm3: number; otherHm3: number; releaseHm3: number; evapHm3: number; spillHm3: number; remainingAboveRefHm3: number; };
    autonomy: { daysAboveRef: number | null; horizonDays: number };
    otherUses: { marginHm3: number; marginDaysAtCurrentOutflow: number | null; mode: string };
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
        <h3 className={x.subTitle}>{r.name} <Help title="Balanço">{r.coupling} Retirada: {r.withdrawalLink}. Volume inicial: {r.origin}. Evaporação {num(r.rates.evapMmDay, 2)} mm/dia; outros usos {num(r.rates.otherHm3d, 4)} hm³/dia; liberação {num(r.rates.releaseHm3d, 4)} hm³/dia. Referência operacional {F.hm3(r.refHm3)} hm³.</Help></h3>
        <div className={x.kpis}>
          <Kpi label="Armazenamento final" value={F.hm3(st.finalHm3)} unit="hm³" sub={`${F.pct(st.finalPct)}% da capacidade · início ${F.hm3(st.initialHm3)}`} />
          {dV != null && <Kpi label="Variação no período" value={signed(dV * 1e6)} unit="m³" sub={`${run.length} dias simulados`} help="Volume no fim do último dia simulado menos o volume inicial, no balanço diário do cenário." />}
          <Kpi label="Dias com captação restrita" value={`${restricted}`} unit={`de ${run.length}`} help={`Dias em que o volume ficou abaixo da referência operacional (${F.hm3(r.refHm3)} hm³) e a captação foi limitada.`} />
          <Kpi label="Dias acima da referência" value={i.autonomy.daysAboveRef == null ? `> ${i.autonomy.horizonDays}` : `${i.autonomy.daysAboveRef}`} unit="dias" help={`No horizonte de ${i.autonomy.horizonDays} dias, com as entradas do cenário.`} />
        </div>
        <h3 className={x.subTitle}>Armazenamento simulado</h3>
        <SeriesChart kind="line" unit="hm³" color={COL.storage} label="Período hidráulico (EPANET)"
          points={days.map((d) => [`dia ${d.day}`, d.simulated ? d.volumeHm3 : null] as [string, number | null])}
          second={{ values: days.map((d, k) => (!d.simulated || days[k + 1]?.simulated === false ? d.volumeHm3 : null)), color: 'var(--text-muted)', label: 'Extensão condicional', dashed: true }}
          refLine={{ value: r.refHm3, label: 'referência operacional' }} gaps={false} />
        <span className={x.note}>Após o período hidráulico, extensão com a retirada média do período.</span>
        <h3 className={x.subTitle}>Captação diária</h3>
        <SeriesChart kind="bar" unit="m³" color={COL.intake} points={run.map((d) => [`dia ${d.day}`, Math.round(d.supply * 1e6)] as [string, number])}
          highlight={{ on: run.map((d) => d.volumeHm3 < r.refHm3), label: 'captação restrita', color: 'var(--warning)' }} />
      </div>
      <div className={s.section}>
        <h3 className={x.subTitle}>Registros do balanço <Help title="Margem">Volume acima da referência operacional no fim do período: {F.hm3(st.remainingAboveRefHm3)} hm³.</Help></h3>
        {i.alerts.length ? i.alerts.map((a, k) => <div key={k} className={x.flag}><span style={{ flex: 1, minWidth: 160 }}>{a.text}</span><Help title="Método">{a.method}</Help></div>) : <span className={x.note}>Nenhum.</span>}
      </div>
    </>
  );
}

export interface EnvCmp {
  withdrawalA_m3: number; withdrawalB_m3: number; leakA_m3: number; leakB_m3: number; deliveredA_m3: number; deliveredB_m3: number; unmetA_m3: number; unmetB_m3: number;
  storageFinalA_hm3: number; storageFinalB_hm3: number; marginA_hm3: number; marginB_hm3: number; withdrawnPerDeliveredA: number | null; withdrawnPerDeliveredB: number | null;
  notComparable: string[];
}

/** Top of the comparison: base, alternative and difference, from the stored results. */
export function EnvSummary({ e, servedA, servedB }: { e: EnvCmp; servedA?: number; servedB?: number }) {
  return (
    <div className={`${s.section} ${x.wide}`}>
      {e.notComparable.length > 0 && <div className={x.flag}><span className={x.chip}>Entradas não comparáveis</span>{e.notComparable.join('; ')}</div>}
      <div className={x.kpis}>
        <CmpCard label="Manancial no fim" a={e.storageFinalA_hm3} b={e.storageFinalB_hm3} unit="hm³" d={3} main="b" />
        <CmpCard label="Captação" a={e.withdrawalA_m3} b={e.withdrawalB_m3} unit="m³" main="b" />
        <CmpCard label="Volume entregue" a={e.deliveredA_m3} b={e.deliveredB_m3} unit="m³" main="b" />
        <CmpCard label="Déficit" a={e.unmetA_m3} b={e.unmetB_m3} unit="m³" main="b" />
        {servedA != null && servedB != null && <CmpCard label="Atendimento" a={servedA} b={servedB} unit="%" d={2} main="b" />}
        <CmpCard label="Perdas físicas" a={e.leakA_m3} b={e.leakB_m3} unit="m³" main="b" />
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
              {row('Manancial no fim (hm³)', F.hm3(e.storageFinalA_hm3), F.hm3(e.storageFinalB_hm3), signed(e.storageFinalB_hm3 - e.storageFinalA_hm3, 3))}
              {row('Margem acima da ref. (hm³)', F.hm3(e.marginA_hm3), F.hm3(e.marginB_hm3))}
              {row('Não atendida (m³)', F.m3(e.unmetA_m3), F.m3(e.unmetB_m3), signed(e.unmetB_m3 - e.unmetA_m3))}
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
