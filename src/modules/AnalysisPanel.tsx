import { lazy, Suspense } from 'react';
import { ChartNoAxesCombined, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { useUI } from '../store';
import { SimPanel } from '../sim/SimPanel';

const SystemSim = lazy(() => import('./SystemSim').then((m) => ({ default: m.SystemSim })));
const Projections = lazy(() => import('./Projections').then((m) => ({ default: m.Projections })));
const Monitoring = lazy(() => import('../water/AguasPanel').then((m) => ({ default: m.AguasBody })));
const ForecastView = lazy(() => import('./ForecastView').then((m) => ({ default: m.ForecastView })));

const TABS = [['simulacao', 'Simulação'], ['cadastro', 'Cenários do cadastro'], ['projecoes', 'Projeções'], ['monitoramento', 'Monitoramento'], ['previsao', 'Previsibilidade']] as const;

export function AnalysisPanel() {
  const tab = useUI((u) => u.analysisTab);
  return (
    <section className={`${ui.panel} ${s.leftPanel}`} aria-label="Simulações">
      <header className={ui.panelHeader}>
        <ChartNoAxesCombined size={18} color="var(--accent)" />
        <select className={ui.select} style={{ flex: 1, fontWeight: 700 }} value={tab} onChange={(e) => useUI.setState({ analysisTab: e.target.value as typeof tab })} aria-label="Seção">
          {TABS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <button className={ui.iconBtn} onClick={() => useUI.setState({ panel: null })} aria-label="Fechar"><X size={18} /></button>
      </header>
      <div className={ui.panelBody}>
        <Suspense fallback={null}>
          {tab === 'simulacao' ? <SimPanel /> : tab === 'cadastro' ? <SystemSim /> : tab === 'projecoes' ? <Projections /> : tab === 'previsao' ? <ForecastView /> : <Monitoring />}
        </Suspense>
      </div>
    </section>
  );
}
