import { useEffect, useState } from 'react';
import { ChevronDown, LoaderCircle, Play, Plus, RotateCcw, Trash2 } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api, ApiError } from '../lib/api';
import { toast, useUI, useWorkspace } from '../store';
import { Help } from '../components/Help';
import { KIND_LABEL } from './AssetCard';
import { useStudy, type Override, type SimBody, type SimEvent } from './study';
import { runScenario, saveParams, showScenario, type Scenario } from './scenarios';
import { DEMO_MODEL, loadModel, useHyd } from './hydraulic';
import { METHOD } from './SystemSim';
import { HydroCondition } from './HydroPanel';
import { ReservoirCondition } from './ReservoirPanel';

const n = (v: number | null | undefined, d = 1) => (v == null || !Number.isFinite(v) ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));
const num = (v: string) => (v.trim() === '' ? undefined : Number(v.replace(',', '.')));
const STATUS: Record<string, string> = { aguardando: 'aguardando cálculo', calculado: 'calculado', desatualizado: 'desatualizado' };
export const DURATIONS: [number, string][] = [[24, '24 horas'], [72, '72 horas'], [168, '7 dias'], [720, '30 dias']];
const HORIZONS: [number, string][] = [[1, '1 mês'], [6, '6 meses'], [12, '1 ano'], [24, '2 anos'], [36, '3 anos'], [48, '4 anos'], [60, '5 anos']];
const ORIGINS: [string, string, string][] = [
  ['consumo', 'Crescimento do consumo existente', 'Mesmo conjunto de imóveis; o consumo médio de cada matrícula cresce à taxa anual.'],
  ['matriculas', 'Novas matrículas', 'Mais imóveis atendidos, com o consumo médio atual; a nova demanda vai para a área escolhida.'],
  ['desmembramento', 'Desmembramento', 'Imóveis divididos em novas unidades; cada nova unidade consome uma fração do consumo médio (editável).'],
  ['combinado', 'Combinado', 'Crescimento cadastral e aumento do consumo por unidade, com taxas distintas (sem aplicar a mesma taxa duas vezes).'],
];
const ACTIONS: [SimEvent['action'], string][] = [['off', 'desligar'], ['on', 'religar'], ['capacity', 'disponibilidade (L/s)'], ['close', 'fechar trecho'], ['open', 'abrir trecho']];
const open = new Set<string>(['geral']);

/** One collapsible group of parameters: summary when closed, "changed" mark, restore defaults. Children stay mounted. */
function Acc({ id, title, summary, changed, onReset, help, children }: {
  id: string; title: string; summary: string; changed: boolean; onReset?: () => void; help?: React.ReactNode; children: React.ReactNode;
}) {
  const [o, setO] = useState(open.has(id));
  const toggle = () => (o ? open.delete(id) : open.add(id), setO(!o));
  return (
    <div className={s.acc} data-open={o} data-changed={changed}>
      <div className={s.accHead}>
        <button type="button" className={s.accBtn} aria-expanded={o} onClick={toggle}>
          <ChevronDown size={15} style={{ transform: o ? undefined : 'rotate(-90deg)' }} />
          <strong>{title}</strong>
          {changed && <span className={w.chip} data-tone="warn" title="Diferente do padrão">alterado</span>}
        </button>
        {help}
        {onReset && changed && <button type="button" className={ui.iconBtn} onClick={onReset} title="Restaurar padrões desta seção" aria-label={`Restaurar padrões: ${title}`}><RotateCcw size={14} /></button>}
      </div>
      {!o && <span className={s.accSum}>{summary}</span>}
      <div hidden={!o} className={s.accBody}>{children}</div>
    </div>
  );
}

function Num({ label, unit, value, onChange, min, max, placeholder, origin }: {
  label: string; unit: string; value: number | null | undefined; onChange: (v: number | undefined) => void; min?: number; max?: number; placeholder?: string; origin?: string;
}) {
  const bad = value != null && ((min != null && value < min) || (max != null && value > max) || !Number.isFinite(value));
  return (
    <label className={ui.field}>
      <span>{label} <span className={ui.faint}>({unit})</span>{origin && <span className={ui.faint}> · {origin}</span>}</span>
      <input className={ui.input} inputMode="decimal" value={value ?? ''} placeholder={placeholder} aria-invalid={bad} onChange={(e) => onChange(num(e.target.value))} />
      {bad && <span className={ui.faint} style={{ color: 'var(--danger)', fontSize: 11 }}>Use {min ?? '…'}–{max ?? '…'} {unit}</span>}
    </label>
  );
}

/** Parameters of one scenario, grouped (general, environment, demand, sources, network, failures, mitigation, results). */
export function ScenarioEditor({ sc }: { sc: Scenario }) {
  const data = useStudy((x) => x.data)!;
  const zones = useWorkspace((x) => x.zones);
  const [p, setP] = useState<SimBody>(sc.params);
  const [busy, setBusy] = useState(false);
  const [runError, setRunError] = useState<string[] | null>(null);
  const [exposure, setExposure] = useState<FloodExposure | null>(null);
  const hyd = p.method === 'hidraulica';
  const mid = p.model_id ?? DEMO_MODEL;
  const m = useHyd((x) => x.models[mid]);
  useEffect(() => {
    if (hyd && !m?.elements) loadModel(mid).catch(() => null);
  }, [hyd, mid]); // eslint-disable-line react-hooks/exhaustive-deps
  const feats = data.assets.features.map((f) => f.properties as Record<string, unknown> & { id: string; kind: string; name: string });
  const sectors = feats.filter((a) => a.kind === 'setor');
  const ov = (id: string): Override => p.assets?.[id] ?? {};
  const setOv = (id: string, o: Override) => setP((b) => ({ ...b, assets: { ...b.assets, [id]: { ...b.assets?.[id], ...o } } }));
  const isOn = (a: { id: string; situacao?: unknown }) => ov(a.id).on ?? !['desligado', 'manutenção'].includes(String(a.situacao ?? ''));
  const set = (patch: Partial<SimBody>) => setP((b) => ({ ...b, ...patch }));
  const drop = (...keys: (keyof SimBody)[]) => setP((b) => { const c = { ...b }; for (const k of keys) delete c[k]; return c; });
  const dirty = JSON.stringify({ ...p, label: '' }) !== JSON.stringify({ ...sc.params, label: '' });
  const dur = p.duration_h ?? 24;
  const links = m?.elements ? Object.entries(m.elements.links) : [];
  const tanks = m?.elements ? Object.entries(m.elements.nodes).filter(([, e]) => e.type === 'Tank') : [];
  const baseOpen = (id: string) => !String(m?.elements?.links[id]?.initialStatus ?? '').toLowerCase().includes('closed');
  const isOpen = (id: string) => p.links?.[id]?.on ?? baseOpen(id);
  const setLink = (id: string, on: boolean) => setP((b) => { const next = { ...(b.links ?? {}) }; if (on === baseOpen(id)) delete next[id]; else next[id] = { on }; return { ...b, links: next }; });
  const sources = feats.filter((a) => a.kind === 'captacao' || a.kind === 'poco');
  const plants = feats.filter((a) => a.kind !== 'setor' && a.kind !== 'captacao' && a.kind !== 'poco');
  const pick = (ids: string[]) => Object.fromEntries(Object.entries(p.assets ?? {}).filter(([k]) => !ids.includes(k)));
  const proj = p.projection;
  const fl = p.flood;
  const invalid: string[] = [];
  for (const e of p.events ?? []) if (!(e.t_h >= 0 && e.t_h <= dur)) invalid.push(`evento em ${e.t_h} h fora do período (0–${dur} h)`);
  if (proj?.area === 'zona' && !proj.zone_geometry) invalid.push('escolha a zona da expansão');
  if (fl && !fl.areas?.length) invalid.push('escolha a área inundada');

  async function save(run: boolean) {
    if (invalid.length) return setRunError(invalid);
    setBusy(true);
    setRunError(null);
    try {
      if (dirty) await saveParams(sc.id, p);
      if (run) await runScenario(sc.id);
    } catch (e) {
      const d = e instanceof ApiError ? (e.detail as { message?: string; errors?: string[]; detail?: string } | string) : null;
      setRunError(typeof d === 'object' && d ? [d.message ?? '', ...(d.errors ?? []), typeof d.detail === 'string' ? d.detail : ''].filter(Boolean) : [typeof d === 'string' ? d : (e as Error).message]);
    } finally {
      setBusy(false);
    }
  }
  async function floodAreas(src: string, level?: number, depth?: number) {
    if (src === 'demo') {
      const r = await api<{ areas: FloodArea[] }>('/flood/demo-areas');
      return r.areas;
    }
    const z = zones.find((x) => x.id === src);
    return z ? [{ name: z.name, geometry: z.geometry, water_level_m: level ?? null, depth_m: depth ?? null, source: 'zona do usuário' }] : [];
  }
  async function checkExposure() {
    if (!fl?.areas?.length) return;
    try {
      setExposure(await api<FloodExposure>('/flood/italuis/exposure', { method: 'POST', json: fl }));
    } catch (e) {
      toast((e as Error).message, 'erro');
    }
  }
  const evTargets: [string, string][] = [...feats.filter((a) => a.kind !== 'setor').map((a) => [a.id, a.name] as [string, string]), ...links.filter(([, e]) => e.type === 'Pipe').map(([id]) => [id, `trecho ${id}`] as [string, string])];

  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>{sc.name} <span className={ui.faint}>{hyd ? 'EPANET' : 'operacional'} · {sc.eventLabel} · {STATUS[sc.status]}</span></h3>
      {sc.status === 'desatualizado' && <div className={`${ui.notice} ${ui.warn}`}>Resultado desatualizado{sc.staleReason ? ` (${sc.staleReason})` : ''}: execute novamente.</div>}
      <span className={ui.faint} style={{ fontSize: 12 }}>Origem dos valores: <b>cadastro</b> (ficha do ativo, demonstrativo neste estudo) · <b>modelo</b> (rede EPANET demonstrativa) · <b>usuário</b> (hipótese deste cenário). Nada aqui altera o cadastro.</span>

      <Acc id="geral" title="1. Configuração geral" changed={hyd && (dur !== 24 || !!p.ref_date)} onReset={() => drop('duration_h', 'ref_date')}
        summary={`${METHOD[p.method ?? 'operacional']}${hyd ? ` · ${DURATIONS.find(([h]) => h === dur)?.[1]}` : ''}${p.ref_date ? ` · início ${new Date(p.ref_date + 'T12:00').toLocaleDateString('pt-BR')}` : ''}`}>
        <div className={s.kv}><span>Nome</span><span>{sc.name} <span className={ui.faint}>(renomeie em Camadas)</span></span></div>
        <div className={s.kv}><span>Sistema</span><span>{data.name}</span></div>
        <div className={s.kv}><span>Tipo de simulação</span><span>{METHOD[p.method ?? 'operacional']} · {sc.eventLabel}</span></div>
        {hyd && (
          <div className={w.form}>
            <label className={ui.field}><span>Duração <Help title="Período simulado">O EPANET simula o período estendido com passo hidráulico de 15 min (e passos extras nos eventos de controle e de tanques). Os indicadores (primeira falha, duração, volumes) são calculados em instantes de 1 min (5 min em 7 e 30 dias), para não perder os ciclos das bombas; o mapa e os gráficos guardam os valores de hora em hora.</Help></span>
              <select className={ui.select} value={dur} onChange={(e) => set({ duration_h: Number(e.target.value) as SimBody['duration_h'] })}>
                {DURATIONS.map(([h, l]) => <option key={h} value={h}>{l}</option>)}
              </select>
            </label>
            <label className={ui.field}><span>Data de referência <span className={ui.faint}>(dia 1)</span></span>
              <input className={ui.input} type="date" value={p.ref_date ?? ''} onChange={(e) => set({ ref_date: e.target.value || null })} />
            </label>
          </div>
        )}
        {hyd && m && <div className={s.kv}><span>Modelo</span><span>{m.name}{m.synthetic ? ' · DEMONSTRATIVO' : ''} · {m.summary.junctions} nós, {m.summary.pipes} tubulações, {m.summary.pumps} bombas</span></div>}
      </Acc>

      <Acc id="ambiente" title="2. Condições ambientais" changed={hyd ? !!(p.source_ramps?.length || fl || p.hydro || (p.reservoir && Object.keys(p.reservoir).length)) : !!p.drought_pct} onReset={() => drop('drought_pct', 'source_ramps', 'flood', 'hydro')}
        help={<Help title="Ambiente × operação">A vazão do rio não é traduzida automaticamente em capacidade: a estiagem entra como hipótese de disponibilidade da captação. As condições observadas dos mananciais (estações, séries, seca) ficam em Simulações › Monitoramento. A inundação vem de uma área (demonstrativa ou zona desenhada) com cota ou profundidade da água; o EPANET não calcula a inundação, só recebe os ativos que ela deixa indisponíveis.</Help>}
        summary={hyd ? [p.reservoir ? `açude: ${p.reservoir.initial_pct != null ? `${p.reservoir.initial_pct}% (hipótese)` : 'volume observado'}` : '', p.hydro ? `condição hidrológica: ${p.hydro.mode === 'historico' ? `histórico desde ${p.hydro.start ?? '?'}` : p.hydro.mode}` : 'sem condição hidrológica', p.source_ramps?.length ? `estiagem progressiva até ${p.source_ramps[0].end_ls} L/s` : 'sem estiagem progressiva', fl ? `inundação (${fl.areas.length} área(s), início ${fl.start_h} h)` : 'sem inundação'].join(' · ') : `estiagem ${p.drought_pct ?? 0}%`}>
        {!hyd && <Num label="Redução da vazão superficial (estiagem)" unit="%" min={0} max={100} value={p.drought_pct ?? 0} onChange={(v) => set({ drought_pct: v ?? 0 })} />}
        {hyd && data.system === 'quixada' && <ReservoirCondition value={p.reservoir} set={(v) => set({ reservoir: v })} />}
        {hyd && data.system !== 'quixada' && <HydroCondition p={p} set={set} dur={dur} />}
        {hyd && (
          <>
            <strong style={{ fontSize: 13 }}>Evolução hipotética da estiagem</strong>
            <span className={ui.faint} style={{ fontSize: 12 }}>A disponibilidade da captação cai linearmente, um passo por dia, da disponibilidade inicial (seção 4) até o valor final.</span>
            <Num label="Disponibilidade da captação no fim do período" unit="L/s" min={0} max={2000} placeholder="sem evolução" origin="usuário"
              value={p.source_ramps?.[0]?.end_ls} onChange={(v) => set({ source_ramps: v == null ? [] : [{ asset: 'demo-captacao-0', end_ls: v }] })} />
            <strong style={{ fontSize: 13 }}>Inundação</strong>
            <label className={ui.row} style={{ gap: 6, fontSize: 13 }}>
              <input type="checkbox" checked={!!fl} onChange={async (e) => set({ flood: e.target.checked ? { areas: await floodAreas('demo'), start_h: 6, protection_extra_m: 0, src: 'demo' } : null })} />
              Incluir inundação neste cenário
            </label>
            {fl && (
              <div className={w.form}>
                <label className={`${ui.field} ${w.full}`}><span>Área inundada</span>
                  <select className={ui.select} value={fl.src ?? 'demo'} onChange={async (e) => set({ flood: { ...fl, src: e.target.value, areas: await floodAreas(e.target.value, fl.level, fl.depth) } })}>
                    <option value="demo">Áreas DEMONSTRATIVAS (Itapecuru na captação, baixada do Vinhais)</option>
                    {zones.map((z) => <option key={z.id} value={z.id}>Zona desenhada: {z.name}</option>)}
                  </select>
                </label>
                {fl.src && fl.src !== 'demo' && (
                  <>
                    <Num label="Cota da lâmina d'água" unit="m" min={-20} max={200} origin="usuário" value={fl.level} onChange={async (v) => set({ flood: { ...fl, level: v, areas: await floodAreas(fl.src!, v, fl.depth) } })} />
                    <Num label="ou profundidade sobre o terreno" unit="m" min={0} max={30} origin="usuário" value={fl.depth} onChange={async (v) => set({ flood: { ...fl, depth: v, areas: await floodAreas(fl.src!, fl.level, v) } })} />
                  </>
                )}
                <Num label="Início da inundação" unit="h do período" min={0} max={dur} value={fl.start_h} onChange={(v) => set({ flood: { ...fl, start_h: v ?? 0 } })} />
                <Num label="Proteção adicional (mitigação)" unit="m" min={0} max={10} origin="usuário" value={fl.protection_extra_m} onChange={(v) => set({ flood: { ...fl, protection_extra_m: v ?? 0 } })} />
                <button type="button" className={`${ui.btn} ${ui.sm}`} onClick={checkExposure}>Ver ativos expostos</button>
              </div>
            )}
            {fl && exposure && <ExposureList e={exposure} />}
          </>
        )}
      </Acc>

      <Acc id="demanda" title="3. Demanda" changed={!!(p.demand_change_pct || p.demand_basis === 'efetiva' || (p.pattern && p.pattern !== 'residencial') || (p.weekend_factor && p.weekend_factor !== 1) || p.day_factors?.length || p.condition === 'elevado' || proj)}
        onReset={() => drop('demand_change_pct', 'demand_basis', 'pattern', 'weekend_factor', 'day_factors', 'condition', 'peak_day_factor', 'projection')}
        help={<Help title="Demanda">Consumo dos setores = cadastro do setor (demonstrativo), distribuído nos nós de demanda do modelo. Perdas reais ficam à parte (demanda de perdas de cada nó). Períodos acima de 24 h repetem o padrão horário a cada dia — repetição assumida, não previsão — salvo os fatores por dia informados aqui.</Help>}
        summary={[`variação ${p.demand_change_pct ?? 0}%`, hyd ? `padrão ${p.pattern ?? 'residencial'}` : '', p.condition === 'elevado' ? `dia elevado ×${p.peak_day_factor ?? 1.2}` : '', proj ? `projeção ${HORIZONS.find(([h]) => h === proj.horizon_months)?.[1]} a ${proj.rate_pct ?? 2}% a.a.` : ''].filter(Boolean).join(' · ')}>
        <div className={w.form}>
          <Num label="Variação da demanda de consumo" unit="%" min={-50} max={100} origin="usuário" value={p.demand_change_pct ?? 0} onChange={(v) => set({ demand_change_pct: v ?? 0 })} />
          {hyd && (
            <label className={ui.field}><span>Leitura da expansão territorial <Help title="Duas leituras, nunca misturadas">Cadastral (padrão): as 20 mil matrículas representam a mesma demanda agregada de 285 L/s, repartida por matrícula entre os 6 setores. Efetiva: os bairros novos são população nova — cada setor com 0,0356 L/s por matrícula (Cohama 150 e Vinhais 135 L/s como antes, +427,5 L/s nos setores novos; 712,5 L/s no total).</Help></span>
              <select className={ui.select} value={p.demand_basis ?? 'cadastral'} onChange={(e) => set({ demand_basis: e.target.value as SimBody['demand_basis'] })}>
                <option value="cadastral">Cadastral — mesma demanda agregada (285 L/s)</option>
                <option value="efetiva">Efetiva — população nova nos bairros ampliados (712,5 L/s)</option>
              </select>
            </label>
          )}
          {hyd && (
            <label className={ui.field}><span>Padrão horário de consumo <span className={ui.faint}>· modelo</span></span>
              <select className={ui.select} value={p.pattern ?? 'residencial'} onChange={(e) => set({ pattern: e.target.value as SimBody['pattern'] })}>
                <option value="residencial">Residencial (picos manhã e noite)</option>
                <option value="pico_acentuado">Pico acentuado</option>
                <option value="plano">Plano (sem variação horária)</option>
              </select>
            </label>
          )}
          {hyd && (
            <label className={ui.field}><span>Condição representativa</span>
              <select className={ui.select} value={p.condition ?? 'tipico'} onChange={(e) => set({ condition: e.target.value as SimBody['condition'] })}>
                <option value="tipico">Dia típico</option>
                <option value="elevado">Dia de demanda elevada</option>
              </select>
            </label>
          )}
          {hyd && p.condition === 'elevado' && <Num label="Fator do dia de demanda elevada" unit="× consumo" min={1} max={2} origin="usuário (demonstrativo 1,2)" value={p.peak_day_factor ?? 1.2} onChange={(v) => set({ peak_day_factor: v ?? 1.2 })} />}
          {hyd && dur > 24 && <Num label="Fator de fim de semana" unit="× consumo" min={0.3} max={2} origin="usuário" value={p.weekend_factor ?? 1} onChange={(v) => set({ weekend_factor: v ?? 1 })} />}
          {hyd && dur > 24 && (
            <label className={`${ui.field} ${w.full}`}><span>Fatores por dia <span className={ui.faint}>(× consumo; ex.: 1; 1,1; 1,2 — repetem em ciclo)</span></span>
              <input className={ui.input} value={(p.day_factors ?? []).join('; ')} placeholder="vazio = todos os dias iguais"
                onChange={(e) => set({ day_factors: e.target.value.split(';').map((x) => Number(x.trim().replace(',', '.'))).filter((x) => x > 0).slice(0, 30) })} />
            </label>
          )}
        </div>
        {hyd && (
          <>
            <label className={ui.row} style={{ gap: 6, fontSize: 13 }}>
              <input type="checkbox" checked={!!proj} onChange={(e) => set({ projection: e.target.checked ? { horizon_months: 60, rate_pct: 2, origin: 'consumo', area: 'setores' } : null })} />
              <strong>Projeção de demanda futura</strong>
              <Help title="Projeção condicional">Crescimento composto: demanda futura = demanda inicial × (1 + taxa anual)^anos; abaixo de 1 ano usa a fração do período. 2% a.a. é um valor DEMONSTRATIVO editável, não a taxa real de São Luís. É um cenário condicional, não uma previsão estatística. A rede e a capacidade continuam as atuais (sem obras), salvo o que você mudar nas outras seções. Não se simula continuamente o horizonte: o EPANET roda a duração escolhida acima sob a demanda projetada.</Help>
            </label>
            {proj && (
              <div className={w.form}>
                <label className={ui.field}><span>Horizonte</span>
                  <select className={ui.select} value={proj.horizon_months} onChange={(e) => set({ projection: { ...proj, horizon_months: Number(e.target.value) } })}>
                    {HORIZONS.map(([h, l]) => <option key={h} value={h}>{l}</option>)}
                  </select>
                </label>
                <label className={ui.field}><span>Origem do crescimento</span>
                  <select className={ui.select} value={proj.origin} onChange={(e) => set({ projection: { ...proj, origin: e.target.value } })}>
                    {ORIGINS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                  </select>
                </label>
                <span className={`${ui.faint} ${w.full}`} style={{ fontSize: 12 }}>{ORIGINS.find(([k]) => k === proj.origin)?.[2]}</span>
                {proj.origin === 'combinado' ? (
                  <>
                    <Num label="Crescimento cadastral" unit="% a.a." min={-10} max={30} origin="usuário" value={proj.rate_units_pct ?? 1} onChange={(v) => set({ projection: { ...proj, rate_units_pct: v ?? 0 } })} />
                    <Num label="Consumo por unidade" unit="% a.a." min={-10} max={30} origin="usuário" value={proj.rate_per_unit_pct ?? 1} onChange={(v) => set({ projection: { ...proj, rate_per_unit_pct: v ?? 0 } })} />
                  </>
                ) : (
                  <Num label="Taxa anual" unit="% a.a." min={-10} max={30} origin="demonstrativo, editável" value={proj.rate_pct ?? 2} onChange={(v) => set({ projection: { ...proj, rate_pct: v ?? 0 } })} />
                )}
                {proj.origin === 'desmembramento' && <Num label="Consumo de cada nova unidade" unit="× média atual" min={0.1} max={1.5} value={proj.split_ratio ?? 0.6} onChange={(v) => set({ projection: { ...proj, split_ratio: v ?? 0.6 } })} />}
                {sectors.map((sec) => (
                  <Num key={sec.id} label={`Taxa em ${sec.name.replace('Setor demonstrativo ', '')}`} unit="% a.a." min={-10} max={30} placeholder="mesma taxa"
                    value={proj.sector_rates?.[sec.id]} onChange={(v) => { const r = { ...(proj.sector_rates ?? {}) }; if (v == null) delete r[sec.id]; else r[sec.id] = v; set({ projection: { ...proj, sector_rates: r } }); }} />
                ))}
                <label className={`${ui.field} ${w.full}`}><span>Onde a expansão ocorre</span>
                  <select className={ui.select} value={proj.area === 'zona' ? `z:${proj.zone_id}` : proj.area} onChange={(e) => {
                    const v = e.target.value;
                    if (v.startsWith('z:')) { const z = zones.find((x) => x.id === v.slice(2)); set({ projection: { ...proj, area: 'zona', zone_id: z?.id, zone_geometry: z?.geometry ?? null } }); } else set({ projection: { ...proj, area: v as 'setores' | 'expansao', zone_geometry: null, zone_id: undefined } });
                  }}>
                    <option value="setores">Dentro dos setores existentes (proporcional)</option>
                    <option value="expansao">Área de expansão DEMONSTRATIVA (noroeste do Cohama)</option>
                    {zones.map((z) => <option key={z.id} value={`z:${z.id}`}>Zona desenhada: {z.name}</option>)}
                  </select>
                </label>
              </div>
            )}
          </>
        )}
      </Acc>

      <Acc id="fontes" title="4. Fontes e captações" changed={sources.some((a) => p.assets?.[a.id])} onReset={() => set({ assets: pick(sources.map((a) => a.id)) })}
        help={<Help title="Fontes">Capacidade e atributos vêm da ficha de cada ativo (cadastro). Aqui só a hipótese do cenário: ligado/desligado, disponibilidade operacional e regime intensivo dos poços (capacidade máxima cadastrada).{hyd ? ' No EPANET a disponibilidade vira o ajuste da válvula de controle de vazão (FCV) do ativo.' : ''}</Help>}
        summary={sources.map((a) => `${a.name.split(' — ')[0].replace(' (demonstrativo)', '')}: ${isOn(a) ? (ov(a.id).capacity_ls != null ? `${ov(a.id).capacity_ls} L/s` : ov(a.id).intensive ? 'intensivo' : 'cadastro') : 'desligado'}`).join(' · ')}>
        {sources.map((a) => <AssetRow key={a.id} a={a} o={ov(a.id)} on={isOn(a)} setOv={setOv} hyd={hyd} />)}
      </Acc>

      {hyd && (
        <Acc id="rede" title="5. Rede hidráulica" changed={!!(Object.keys(p.links ?? {}).length || Object.keys(p.pumps ?? {}).length || Object.keys(p.tank_init ?? {}).length)}
          onReset={() => drop('links', 'pumps', 'tank_init')}
          help={<Help title="Rede">Abrir ou fechar tubulações e registros, rotação relativa das bombas e nível inicial dos tanques valem só para este cenário: o modelo e o cadastro não mudam. Os controles do modelo (liga/desliga por nível) continuam ativos.</Help>}
          summary={`${Object.keys(p.links ?? {}).length} trecho(s) alterado(s) · ${Object.keys(p.pumps ?? {}).length} bomba(s) · ${Object.keys(p.tank_init ?? {}).length} nível(is) inicial(is)${m ? ` · ${m.summary.controls} controles do modelo` : ''}`}>
          {!m?.elements ? <span className={ui.faint}><LoaderCircle size={14} className="spin" /> Carregando o modelo…</span> : (
            <>
              <div style={{ maxHeight: 160, overflow: 'auto', border: '1px solid var(--line)', borderRadius: 6, padding: 6 }}>
                {links.filter(([, e]) => e.type !== 'Pump').map(([id, e]) => (
                  <label key={id} className={ui.row} style={{ gap: 6, fontSize: 12, padding: '2px 0' }}>
                    <input type="checkbox" checked={isOpen(id)} onChange={(ev) => setLink(id, ev.target.checked)} />
                    <span style={{ flex: 1 }}>{id}</span>
                    <span className={ui.faint}>{e.type === 'Valve' ? String(e.valveType) : `${n(e.diameterMm as number, 0)} mm · ${n(e.lengthM as number, 0)} m`}{!baseOpen(id) ? ' · normalmente fechada' : ''}</span>
                  </label>
                ))}
              </div>
              <span className={ui.faint} style={{ fontSize: 12 }}>Marcado = aberta no cenário.</span>
              <div className={w.form}>
                {links.filter(([, e]) => e.type === 'Pump').map(([id]) => (
                  <Num key={id} label={`Rotação ${id}`} unit="× nominal" min={0.5} max={1.3} placeholder="1,0" value={p.pumps?.[id]?.speed}
                    onChange={(v) => set({ pumps: { ...(p.pumps ?? {}), [id]: { speed: v ?? null } } })} />
                ))}
                {tanks.map(([id, e]) => (
                  <Num key={id} label={`Nível inicial ${id}`} unit="m" min={Number(e.minLevel)} max={Number(e.maxLevel)} placeholder={`${n(e.initLevel as number, 2)} (modelo)`} value={p.tank_init?.[id]}
                    onChange={(v) => { const t = { ...(p.tank_init ?? {}) }; if (v == null) delete t[id]; else t[id] = v; set({ tank_init: t }); }} />
                ))}
              </div>
            </>
          )}
        </Acc>
      )}

      <Acc id="falhas" title={`${hyd ? 6 : 5}. Falhas e eventos programados`} changed={plants.some((a) => p.assets?.[a.id]) || !!p.events?.length}
        onReset={() => setP((b) => ({ ...b, assets: pick(plants.map((a) => a.id)), events: [] }))}
        help={<Help title="Falhas">Ativos indisponíveis desde o início e, no método hidráulico, eventos em horários do período: desligar ou religar um ativo, mudar a disponibilidade de uma fonte, fechar ou abrir um trecho (controles EPANET 'AT TIME').</Help>}
        summary={`${plants.filter((a) => !isOn(a)).length} ativo(s) desligado(s) · ${p.events?.length ?? 0} evento(s) programado(s)`}>
        {plants.map((a) => <AssetRow key={a.id} a={a} o={ov(a.id)} on={isOn(a)} setOv={setOv} hyd={hyd} />)}
        {hyd && (
          <>
            {(p.events ?? []).map((e, i) => (
              <div key={i} className={ui.row} style={{ gap: 4, flexWrap: 'wrap' }}>
                <input className={ui.input} style={{ width: 62, height: 28 }} inputMode="decimal" value={e.t_h} aria-label="Hora do evento" aria-invalid={!(e.t_h >= 0 && e.t_h <= dur)}
                  onChange={(ev) => set({ events: p.events!.map((x, k) => (k === i ? { ...x, t_h: num(ev.target.value) ?? 0 } : x)) })} /> <span className={ui.faint}>h</span>
                <select className={ui.select} style={{ width: 120, height: 28 }} value={e.action} onChange={(ev) => set({ events: p.events!.map((x, k) => (k === i ? { ...x, action: ev.target.value as SimEvent['action'] } : x)) })}>
                  {ACTIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select>
                <select className={ui.select} style={{ flex: 1, minWidth: 120, height: 28 }} value={e.target} onChange={(ev) => set({ events: p.events!.map((x, k) => (k === i ? { ...x, target: ev.target.value } : x)) })}>
                  {evTargets.map(([id, l]) => <option key={id} value={id}>{l}</option>)}
                </select>
                {e.action === 'capacity' && <input className={ui.input} style={{ width: 62, height: 28 }} inputMode="decimal" value={e.value ?? ''} placeholder="L/s" aria-label="Disponibilidade"
                  onChange={(ev) => set({ events: p.events!.map((x, k) => (k === i ? { ...x, value: num(ev.target.value) ?? null } : x)) })} />}
                <button type="button" className={ui.iconBtn} onClick={() => set({ events: p.events!.filter((_, k) => k !== i) })} aria-label="Remover evento"><Trash2 size={14} /></button>
              </div>
            ))}
            <button type="button" className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => set({ events: [...(p.events ?? []), { t_h: Math.min(12, dur), action: 'off', target: 'ita-poco-cohama' }] })}><Plus size={14} /> Evento programado</button>
          </>
        )}
      </Acc>

      <Acc id="mitigacao" title={`${hyd ? 7 : 6}. Mitigação`} changed={!!p.real_loss_reduction_pct} onReset={() => drop('real_loss_reduction_pct')}
        help={<Help title="Mitigação">{hyd ? 'Redução das perdas reais (demanda de perdas de cada nó), reativação de fontes (seção 4), regime intensivo de poço, abrir a interligação entre setores (seção 5), proteção adicional contra inundação (seção 2) e reforço de rede (edite o modelo em Ativos: novo trecho, reservatório ou poço).' : 'Redução das perdas reais e reativação de ativos; a redistribuição entre as fontes é feita pelo cálculo, seguindo as conexões cadastradas.'}</Help>}
        summary={`perdas reais −${p.real_loss_reduction_pct ?? 0}%`}>
        <Num label="Redução das perdas reais" unit="%" min={0} max={100} origin="usuário" value={p.real_loss_reduction_pct ?? 0} onChange={(v) => set({ real_loss_reduction_pct: v ?? 0 })} />
        {hyd && (
          <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
            <button type="button" className={`${ui.btn} ${ui.sm}`} aria-pressed={isOpen('VR-INTERLIG')} onClick={() => setLink('VR-INTERLIG', !isOpen('VR-INTERLIG'))}>Interligação entre setores: {isOpen('VR-INTERLIG') ? 'aberta' : 'fechada'}</button>
            <button type="button" className={`${ui.btn} ${ui.sm}`} aria-pressed={!!ov('ita-poco-cohama').intensive} onClick={() => setOv('ita-poco-cohama', { intensive: !ov('ita-poco-cohama').intensive })}>Poço P1 em regime intensivo: {ov('ita-poco-cohama').intensive ? 'sim' : 'não'}</button>
          </div>
        )}
      </Acc>

      <Acc id="resultados" title={`${hyd ? 8 : 7}. Resultados`} changed={false} summary={sc.totals ? `${n(sc.totals.servedPct, 1)}% do volume atendido · ${STATUS[sc.status]}` : 'ainda não executado'}>
        <span className={ui.faint} style={{ fontSize: 12 }}>Indicadores, linha do tempo, impactos e comparação abrem na janela de resultados; o relatório imprimível sai de lá. Cada cenário é uma camada em Camadas › Cenários de Simulação.</span>
        {sc.totals && <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => showScenario(sc.id)}>Ver resultados e linha do tempo</button>}
      </Acc>

      {invalid.length > 0 && <div className={`${ui.notice} ${ui.warn}`}>Corrija antes de executar: {invalid.join(' · ')}</div>}
      {runError && <div className={`${ui.notice} ${ui.warn}`} role="alert">Execução não concluída: {runError.join(' · ')}</div>}
      {busy && hyd && <span className={ui.faint}><LoaderCircle size={14} className="spin" /> Executando o EPANET ({DURATIONS.find(([h]) => h === dur)?.[1]})…</span>}
      <div className={ui.row} style={{ gap: 6, flexWrap: 'wrap' }}>
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} disabled={busy || invalid.length > 0} onClick={() => save(true)}>{busy ? <LoaderCircle size={14} className="spin" /> : <Play size={14} />} {sc.status === 'aguardando' ? 'Executar' : 'Salvar e reexecutar'}</button>
        {dirty && <button className={`${ui.btn} ${ui.sm}`} disabled={busy} onClick={() => save(false)}>Só salvar parâmetros</button>}
        {dirty && <button className={`${ui.btn} ${ui.sm}`} disabled={busy} onClick={() => setP(sc.params)}>Descartar edições</button>}
      </div>
    </div>
  );
}

function AssetRow({ a, o, on, setOv, hyd }: { a: Record<string, unknown> & { id: string; kind: string; name: string }; o: Override; on: boolean; setOv: (id: string, o: Override) => void; hyd: boolean }) {
  const nominal = (a.capacidade_nominal_ls ?? a.capacidade_transferencia_ls ?? a.capacidade_ls) as number | undefined;
  return (
    <div className={s.simAsset} data-off={!on}>
      <label className={ui.row} style={{ gap: 8 }}>
        <input type="checkbox" checked={on} onChange={(e) => setOv(a.id, { on: e.target.checked })} aria-label={`${a.name} ligado no cenário`} />
        <strong style={{ fontSize: 13 }}>{a.name}</strong>
      </label>
      <span className={ui.faint} style={{ fontSize: 12 }}>{KIND_LABEL[a.kind] ?? a.kind}{nominal != null ? ` · cadastro: ${n(nominal, 0)} L/s` : ''}{a.capacidade_maxima_ls != null ? ` (máx. ${n(a.capacidade_maxima_ls as number, 0)})` : ''}</span>
      {a.kind === 'eta' && on && hyd && <Expansion a={a} o={o} setOv={setOv} />}
      {(a.kind === 'captacao' || a.kind === 'poco') && on && (
        <div className={ui.row} style={{ gap: 8, flexWrap: 'wrap' }}>
          <label className={ui.row} style={{ gap: 4, fontSize: 12 }}>
            {hyd ? 'disponibilidade operacional' : 'capacidade no cenário'}
            <input className={ui.input} style={{ width: 70, height: 28 }} inputMode="decimal" placeholder={String(nominal ?? '')} value={o.capacity_ls ?? ''}
              onChange={(e) => setOv(a.id, { capacity_ls: num(e.target.value) ?? null })} aria-label={`Capacidade de ${a.name} no cenário`} /> L/s{o.capacity_ls != null && <span className={ui.faint}> · usuário</span>}
          </label>
          {a.kind === 'poco' && <label className={ui.row} style={{ gap: 4, fontSize: 12 }}><input type="checkbox" checked={!!o.intensive} onChange={(e) => setOv(a.id, { intensive: e.target.checked })} /> regime intensivo</label>}
          {hyd && <Expansion a={a} o={o} setOv={setOv} />}
        </div>
      )}
    </div>
  );
}

/** Hypothetical works (reinforcement scenario): the only way to go above the registered capacity, always labelled. */
function Expansion({ a, o, setOv }: { a: { id: string; name: string }; o: Override; setOv: (id: string, o: Override) => void }) {
  return (
    <label className={ui.row} style={{ gap: 4, fontSize: 12 }}>
      ampliação hipotética (obra)
      <input className={ui.input} style={{ width: 70, height: 28 }} inputMode="decimal" placeholder="—" value={o.expansion_ls ?? ''}
        onChange={(e) => setOv(a.id, { expansion_ls: num(e.target.value) ?? null })} aria-label={`Ampliação hipotética de ${a.name}`} /> L/s{o.expansion_ls != null && <span className={ui.faint}> · hipótese</span>}
    </label>
  );
}

export interface FloodArea { name: string; geometry: unknown; water_level_m?: number | null; depth_m?: number | null; source?: string }
export interface FloodExposure {
  assets: { id: string; kind: string; name: string; area: string; depthM: number | null; clearanceM: number; state: 'indisponivel' | 'exposto' | 'dados_insuficientes'; reason: string; recoveryH: number | null; quality: string }[];
  lines: { id: string; name: string; insideM: number; alert: string }[]; note: string; areas: FloodArea[];
}
const FSTATE: Record<string, string> = { indisponivel: 'indisponível', exposto: 'exposto, operação mantida', dados_insuficientes: 'exposto — dados insuficientes' };

export function ExposureList({ e }: { e: FloodExposure }) {
  return (
    <div className={w.rows} style={{ gap: 4 }}>
      {!e.assets.length && !e.lines.length && <span className={ui.faint}>Nenhum ativo do sistema dentro das áreas.</span>}
      {e.assets.map((a) => (
        <div key={a.id + a.area} className={s.kv} style={{ alignItems: 'flex-start' }}>
          <span><strong>{a.name}</strong><br /><span className={ui.faint}>{a.reason}{a.recoveryH ? ` · recuperação hipotética ${a.recoveryH} h` : ''}</span></span>
          <span className={w.chip} data-tone={a.state === 'indisponivel' ? 'warn' : undefined}>{FSTATE[a.state]}</span>
        </div>
      ))}
      {e.lines.map((l) => <div key={l.id} className={s.kv}><span>{l.name} <span className={ui.faint}>({l.insideM} m na área)</span></span><span className={w.chip}>exposta</span></div>)}
      <span className={ui.faint} style={{ fontSize: 11 }}>{e.note} Sobreposição não indica contaminação: é alerta de exposição e necessidade de investigação.</span>
    </div>
  );
}

export const openSimulations = () => useUI.setState({ page: 'mapa', panel: 'analise', analysisTab: 'simulacao' });
