import { ChartNoAxesCombined, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { useUI } from '../store';
import { ForecastView } from './ForecastView';
import { AguasBody } from '../water/AguasPanel';
import { useDraggable } from '../lib/useDraggable';
import { Projections } from './Projections';
import { ElNinoView } from './ElNino';

type Tab = 'elnino' | 'monitoramento' | 'previsao' | 'simulacao' | 'projecoes' | 'abastecimento' | 'prioridades';
/** Tabs still shown; the others (old scenarios, supply, priorities) were removed and open El Niño 2027 instead. */
const SHOWN: Tab[] = ['elnino', 'projecoes', 'previsao', 'monitoramento'];

export interface Supply {
  intake?: { name: string; synthetic: boolean; lon: number; lat: number };
  water?: { basins: { code: string; name: string; level: number }[]; stations: { code: number; name: string; relation: { kind: string; validated?: boolean; validation?: string }; series: Record<string, { last: string; lastValue: number; staleness: { state: string; days: number } }> }[];
    drought: { atIntake: { year: number; month: number; category: string | null; label: string | null }[] }; diagnosis: { summary: string[]; alerts: { text: string }[]; gaps: string[]; disclaimer: string };
    upstream: { segmentAreaKm2?: number; validation?: { validated: boolean; label: string } };
    availability?: { available: boolean; note?: string; q95M3s?: number; demandAccM3s?: number; balancePct?: number; classe?: string; river?: string | null; matched?: boolean; validation?: string } };
  sector?: { name: string; synthetic: boolean; attrs: Record<string, unknown> };
  demand?: { properties: number; consumptionLs: number | null; consumptionM3Month: number | null; competencia: string | null; note: string; synthetic?: boolean; scope?: string };
  groundwater?: { count: number; monitored: number; medianDepthM: number | null; units: { name: string; domain: string }[] };
  officialLayers?: Record<string, { available: boolean; features?: Record<string, unknown>[]; label?: string }>;
  losses: { leakEvents: number; leakEventsLastYear: number; synthetic: boolean; lossIndexPct: number | null };
  suggested: { demandLs: number | null; lossIndexPct: number | null; realLossFraction: number | null; capturedLs: number | null; referenceLs?: number | null; referenceBasis?: string | null; origin: string };
  gaps: string[];
}
export interface ScenarioResult {
  params: Record<string, unknown>; label: string; conclusions: string[]; hypotheses: string[];
  current: Record<string, number>; scenario: Record<string, number>; effects: { waterSavedLs: number; billedGainLs: number; note: string };
}

const TABS: [Tab, string][] = [['elnino', 'El Niño 2027'], ['projecoes', 'Projeções'], ['previsao', 'Previsibilidade'], ['monitoramento', 'Monitoramento']];

export function AnalysisPanel() {
  const raw = useUI((u) => u.analysisTab);
  const tab: Tab = SHOWN.includes(raw) ? raw : 'elnino';
  const setTab = (t: Tab) => useUI.setState({ analysisTab: t });
  const drag = useDraggable<HTMLElement>('painel-simulacoes');
  return (
    <section ref={drag.ref} className={`${ui.panel} ${s.leftPanel}`} aria-label="Simulações" style={{ width: 420, ...drag.style }}>
      <header className={ui.panelHeader} {...drag.handle}>
        <ChartNoAxesCombined size={18} color="var(--accent)" />
        <h2 className={ui.panelTitle}>Simulações</h2>
        <button className={ui.iconBtn} onClick={() => useUI.setState({ panel: null })} aria-label="Fechar"><X size={18} /></button>
      </header>
      <div style={{ padding: '10px 12px 0' }}>
        <div className={ui.segmented} role="tablist" style={{ width: '100%', flexWrap: 'wrap' }}>
          {TABS.map(([k, l]) => <button key={k} role="tab" aria-pressed={tab === k} onClick={() => setTab(k)} style={{ flex: 1, justifyContent: 'center', padding: '0 4px', fontSize: 13 }}>{l}</button>)}
        </div>
      </div>
      <div className={ui.panelBody}>
        {tab === 'elnino' ? <ElNinoView /> : tab === 'projecoes' ? <Projections /> : tab === 'previsao' ? <ForecastView /> : <AguasBody />}
      </div>
    </section>
  );
}

