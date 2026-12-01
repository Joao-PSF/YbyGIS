import { useRef, useState } from 'react';
import { Send, Sparkles, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from '../water/water.module.scss';
import { api } from '../lib/api';
import { categoryLabel, CATEGORIES } from '../lib/categories';
import { fitGeometry, mapRef } from '../map/controller';
import { useUI, useWorkspace } from '../store';
import { selectBasin } from '../water/AguasPanel';
import { openAguas } from '../water/open';
import { useWater } from '../water/store';
import { openStudy, simulate, useStudy } from './study';

/**
 * YbyGIS AI — first version: predefined, deterministic commands over the existing APIs. No language model is connected;
 * a sentence that matches no command says so instead of improvising an answer.
 */
interface Msg { who: 'user' | 'bot'; text: string; detail?: string[] }
interface Command { label: string; example: string; match: RegExp; run: (m: RegExpMatchArray, text: string) => Promise<Msg> }

const norm = (t: string) => t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
const fmt = (v: number | null | undefined, d = 0) => (v == null ? '—' : v.toLocaleString('pt-BR', { maximumFractionDigits: d }));
export const lastScenarios: { a: { current: Record<string, number>; scenario: Record<string, number>; effects: { waterSavedLs: number; billedGainLs: number } } | null; b: typeof lastScenarios.a } = { a: null, b: null };

function selectedBasin() {
  const sel = useWater.getState().selection;
  return sel?.kind === 'basin' ? sel.code : null;
}
function zoneFrom(text: string) {
  const zs = useWorkspace.getState().zones;
  const byName = zs.find((z) => norm(text).includes(norm(z.name)));
  const sel = useUI.getState().selectedZoneIds[0];
  return byName ?? zs.find((z) => z.id === sel) ?? null;
}

const COMMANDS: Command[] = [
  {
    label: 'Abrir um estudo (Quixadá ou Italuís)', example: 'Abra o estudo de Quixadá', match: /quixada|italuis|estudo|sistema de abastecimento/,
    run: async (_, text) => {
      const d = await openStudy(/italuis/.test(norm(text)) ? 'italuis' : /quixada/.test(norm(text)) ? 'quixada' : undefined);
      if (!d) return { who: 'bot', text: 'Não foi possível abrir o estudo: servidor YbyGIS indisponível.' };
      const kinds = d.assets.features.map((f) => String(f.properties?.kind));
      return { who: 'bot', text: `${d.name}: ${kinds.filter((k) => k === 'captacao').length} captação, ${kinds.filter((k) => k === 'poco').length} poços, ${kinds.filter((k) => k === 'eta').length} ETA, ${kinds.filter((k) => k === 'reservatorio').length} reservatório e ${kinds.filter((k) => k === 'setor').length} setores, ligados por ${d.links.features.length} conexões. Dados operacionais DEMONSTRATIVOS.` };
    },
  },
  {
    label: 'Simular estiagem e falha', example: 'Simule a estiagem com falha de poço e compare com a mitigação', match: /estiagem|simul|falha|mitiga/,
    run: async () => {
      const d = useStudy.getState().data ?? (await openStudy());
      if (!d) return { who: 'bot', text: 'Abra um estudo primeiro (Quixadá ou Italuís).' };
      useUI.setState({ panel: 'analise', analysisTab: 'simulacao' });
      if (d.system === 'quixada') {  // the EPANET scenarios already computed (no re-run, no inference)
        const { useScenarios } = await import('./scenarios');
        const list = useScenarios.getState().list.filter((x) => x.result && 'reservoir' in (x.result as object));
        if (!list.length) return { who: 'bot', text: 'Nenhum cenário de Quixadá calculado: use Simulações › Cenários A–I de Quixadá.' };
        return { who: 'bot', text: 'Cenários EPANET de Quixadá já calculados (resultado do modelo, não inferido por IA):', detail: list.map((x) => {
          const r = x.result as unknown as { indicators: { balance: { servedVolPct: number } }; reservoir: { indicators: { storage: { supplyHm3: number; finalHm3: number } } } };
          return `${x.name}: ${fmt(r.indicators.balance.servedVolPct)}% atendido; ${fmt(r.reservoir.indicators.storage.supplyHm3 * 1e6)} m³ captados; açude no fim ${fmt(r.reservoir.indicators.storage.finalHm3)} hm³`; }) };
      }
      const out = [];
      for (const p of d.presets) {
        const r = await simulate(p.key, p.body, d.system);
        out.push(`${p.label}: ${fmt(r.totals.servedPct)}% da necessidade atendida, déficit de ${fmt(r.totals.deficitLs)} L/s; ${r.explanation.affectedSectors.reduce((a, x) => a + x.consumers, 0)} matrículas em setores com déficit`);
      }
      return { who: 'bot', text: 'Resultado do modelo de fluxo no grafo operacional (cálculo determinístico, não inferido por IA):', detail: out };
    },
  },
  {
    label: 'Bacias associadas ao Maranhão', example: 'Mostre as bacias associadas ao Maranhão', match: /bacias?.*(maranhao|ma\b)/,
    run: async () => {
      useWater.setState({ level: 2, tab: 'hidrografia' });
      useWater.getState().toggle('basins', true);
      openAguas(false);
      const all = await api<{ code: string; name: string; level: number; maShare: number; states: string[]; areaKm2: number }[]>('/water/basins?level=2');
      const ma = all.filter((b) => !b.code.startsWith('6') && b.maShare > 0.005);
      return { who: 'bot', text: `${ma.length} bacias de nível 2 da BHO 6 têm área no Maranhão, além do Tocantins-Araguaia (nível 1). Mostradas com a extensão completa:`,
        detail: ma.map((b) => `${b.name} (${b.code}) — ${fmt(b.areaKm2)} km², ${Math.round(b.maShare * 100)}% no MA, estados ${b.states.join(', ')}`) };
    },
  },
  {
    label: 'Estações nesta bacia', example: 'Quais estações estão nesta bacia?', match: /estac(ao|oes).*(bacia)|bacia.*estac/,
    run: async (_, text) => {
      const code = text.match(/\b(\d{1,4})\b/)?.[1] ?? selectedBasin();
      if (!code) return { who: 'bot', text: 'Selecione uma bacia no mapa (ou informe o código, ex.: "estações da bacia 732").' };
      const b = await api<{ name: string; stations: { kind: string; n: number; vazao: number; with_series: number; telem: number }[] }>(`/water/basins/${code}`);
      useWater.getState().toggle('stations', true);
      if (selectedBasin() !== code) selectBasin(code);
      return { who: 'bot', text: `${b.name}: ${b.stations.reduce((a, x) => a + x.n, 0)} estações do inventário HidroWeb.`,
        detail: b.stations.map((x) => `${x.kind === 'fluviometrica' ? 'Fluviométricas' : 'Pluviométricas'}: ${x.n} (${x.vazao} medem vazão, ${x.telem} telemétricas, ${x.with_series} com série salva)`) };
    },
  },
  {
    label: 'Histórico de vazão de uma estação', example: 'Mostre o histórico de vazão da estação 33680000', match: /(historico|serie).*(vazao|nivel|cota)|vazao.*estac/,
    run: async (_, text) => {
      const sel = useWater.getState().selection;
      const code = Number(text.match(/\b(\d{6,8})\b/)?.[1] ?? (sel?.kind === 'station' ? sel.code : NaN));
      if (!code) return { who: 'bot', text: 'Informe o código da estação (ex.: 33680000) ou selecione uma estação no mapa.' };
      const st = await api<{ name: string; lon: number; lat: number; series: Record<string, { first: string; last: string; lastValue: number; staleness: { state: string; days: number } }> }>(`/water/stations/${code}`);
      useWater.setState({ selection: { kind: 'station', code } });
      mapRef.map?.flyTo({ center: [st.lon, st.lat], zoom: 10 });
      const v = st.series.vazao;
      return { who: 'bot', text: v ? `Estação ${code} — ${st.name}: vazão de ${v.first} a ${v.last}. Último registro ${fmt(v.lastValue, 1)} m³/s, ${v.staleness.state} (há ${v.staleness.days} dias). O gráfico está na ficha.` :
        `Estação ${code} — ${st.name}: sem série de vazão salva. Use "Consultar fonte oficial" na ficha.` };
    },
  },
  {
    label: 'Seca na zona', example: 'Quais áreas da zona apresentam seca?', match: /seca/,
    run: async (_, text) => {
      const z = zoneFrom(text);
      const maps = await api<{ maps: { year: number; month: number; stored: boolean }[] }>('/water/drought/maps');
      const latest = maps.maps.find((m) => m.stored);
      if (!latest) return { who: 'bot', text: 'Nenhum mapa do Monitor de Secas armazenado: abra Águas › Secas.' };
      useWater.setState({ drought: { year: latest.year, month: latest.month } });
      useWater.getState().toggle('drought', true);
      if (!z) return { who: 'bot', text: `Camada do Monitor de Secas de ${String(latest.month).padStart(2, '0')}/${latest.year} ligada. Selecione uma zona para o percentual por classe.` };
      const pr = await api<{ areas: { id: string; droughtS1plus: number | null }[] }>('/analysis/priorities', { method: 'POST', json: {} });
      const a = pr.areas.find((x) => x.id === z.id);
      fitGeometry(z.geometry, 14);
      return { who: 'bot', text: `Zona ${z.name}: ${fmt(100 * (a?.droughtS1plus ?? 0), 1)}% da área em seca moderada ou pior (S1-S4) no mapa de ${String(latest.month).padStart(2, '0')}/${latest.year}. Condição observada, não disponibilidade de água.` };
    },
  },
  {
    label: 'Listar imóveis por categoria', example: 'Liste imóveis comerciais', match: /(liste|listar|mostre).*(imove|categoria)|imoveis\s+\w+/,
    run: async (_, text) => {
      const t = norm(text);
      const cat = CATEGORIES.find((c) => t.includes(norm(c.label).slice(0, 6)) || t.includes(c.key.toLowerCase()));
      const z = zoneFrom(text);
      const q = new URLSearchParams({ limit: '15', ...(cat ? { cat: cat.key } : {}), ...(z ? { zone: z.id } : {}) });
      const r = await api<{ total: number; items: { matricula: string; cat: string; consumo?: number }[] }>(`/properties?${q}`);
      return { who: 'bot', text: `${fmt(r.total)} imóveis${cat ? ` da categoria ${categoryLabel(cat.key)}` : ''}${z ? ` na zona ${z.name}` : ''}. Primeiros 15:`,
        detail: r.items.map((i) => `Matrícula ${i.matricula} — ${categoryLabel(i.cat as never)}${i.consumo != null ? `, ${i.consumo} m³` : ''}`) };
    },
  },
  {
    label: 'Comparar cenários', example: 'Compare a demanda dos dois cenários', match: /compar.*cenario|cenario/,
    run: async () => {
      useUI.setState({ panel: 'analise' });
      const { a, b } = lastScenarios;
      if (!a || !b) return { who: 'bot', text: 'Calcule os cenários A e B em Análises Integradas; depois peça a comparação novamente.' };
      return { who: 'bot', text: 'Comparação dos cenários (L/s):', detail: [
        `Consumo: A ${fmt(a.scenario.consumptionLs)} · B ${fmt(b.scenario.consumptionLs)}`,
        `Produção necessária: A ${fmt(a.scenario.productionLs)} · B ${fmt(b.scenario.productionLs)}`,
        `Água evitada por redução de perdas reais: A ${fmt(a.effects.waterSavedLs)} · B ${fmt(b.effects.waterSavedLs)}`,
        `Ganho de volume faturado: A ${fmt(a.effects.billedGainLs)} · B ${fmt(b.effects.billedGainLs)}`] };
    },
  },
];

export function AssistantPanel() {
  const [msgs, setMsgs] = useState<Msg[]>([{ who: 'bot', text: 'Assistente com comandos predefinidos: executo consultas e ações do YbyGIS a partir das frases abaixo. Nenhum modelo de linguagem está conectado.' }]);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  async function ask(q: string) {
    if (!q.trim()) return;
    setMsgs((m) => [...m, { who: 'user', text: q }]);
    setText('');
    const cmd = COMMANDS.find((c) => c.match.test(norm(q)));
    let reply: Msg;
    if (!cmd) reply = { who: 'bot', text: 'Não reconheço esse pedido entre os comandos predefinidos. Tente um dos exemplos.' };
    else {
      setBusy(true);
      try {
        reply = await cmd.run(norm(q).match(cmd.match)!, q);
      } catch (e) {
        reply = { who: 'bot', text: `Não foi possível executar "${cmd.label}": ${(e as Error).message}` };
      } finally {
        setBusy(false);
      }
    }
    setMsgs((m) => [...m, { ...reply, detail: reply.detail, text: `${reply.text}` }]);
    setTimeout(() => end.current?.scrollIntoView({ behavior: 'smooth' }), 50);
  }
  return (
    <section className={`${ui.panel} ${s.leftPanel}`} aria-label="YbyGIS AI">
      <header className={ui.panelHeader}>
        <Sparkles size={18} color="var(--accent)" />
        <h2 className={ui.panelTitle}>YbyGIS AI <span className={ui.badge}>comandos predefinidos</span></h2>
        <button className={ui.iconBtn} onClick={() => useUI.setState({ panel: null })} aria-label="Fechar"><X size={18} /></button>
      </header>
      <div className={ui.panelBody}>
        <div className={s.section}>
          {msgs.map((m, i) => (
            <div key={i} style={{ alignSelf: m.who === 'user' ? 'flex-end' : 'flex-start', maxWidth: '92%', background: m.who === 'user' ? 'var(--accent-soft)' : 'var(--surface-2)', padding: '8px 10px', borderRadius: 10, fontSize: 14 }}>
              {m.text}
              {m.detail && <ul className={w.small} style={{ margin: '6px 0 0', paddingLeft: 18 }}>{m.detail.map((d) => <li key={d}>{d}</li>)}</ul>}
            </div>
          ))}
          <div ref={end} />
        </div>
        <div className={s.section}>
          <div className={w.chips}>
            {COMMANDS.map((c) => <button key={c.label} className={`${ui.btn} ${ui.sm}`} onClick={() => ask(c.example)} title={c.example}>{c.label}</button>)}
          </div>
        </div>
      </div>
      <form className={ui.panelFooter} onSubmit={(e) => (e.preventDefault(), ask(text))}>
        <input className={ui.input} style={{ flex: 1 }} value={text} onChange={(e) => setText(e.target.value)} placeholder="Ex.: estações da bacia 732" aria-label="Pedido ao assistente" />
        <button className={`${ui.btn} ${ui.primary}`} disabled={busy} aria-label="Enviar"><Send size={16} /></button>
      </form>
    </section>
  );
}
