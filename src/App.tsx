import { lazy, Suspense, useEffect, useState } from 'react';
import { Minimize } from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import s from './App.module.scss';
import ui from './styles/ui.module.scss';
import { connect } from './lib/sync';
import { MapView } from './map/MapView';
import { setTool } from './map/controller';
import { Dialogs, MapControls, Sidebar, StatusBar, ToolHint, Toolbar } from './components/Shell';
import { useWater } from './water/store';
import { SearchBox } from './components/SearchBox';
import { ZoneDetail } from './components/ZoneDetail';
import { PropertyCard } from './components/PropertyCard';
import { FEATURES } from './lib/features';
import { useUI, useWorkspace } from './store';
import { renderScenarios, useScenarios } from './modules/scenarios';
import { SimBar } from './sim/SimBar';
import { startProject, useProject } from './sim/project';
import { activeRun, useSim } from './sim/store';

// panels and pages load when first opened
const named = <K extends string>(load: () => Promise<Record<K, React.ComponentType>>, k: K) => lazy(() => load().then((m) => ({ default: m[k] })));
const OpsPanel = named(() => import('./modules/OpsPanel'), 'OpsPanel');
const AnalysisPanel = named(() => import('./modules/AnalysisPanel'), 'AnalysisPanel');
const ScenarioResults = named(() => import('./modules/SystemSim'), 'ScenarioResults');
const ScenarioCompare = named(() => import('./modules/SystemSim'), 'ScenarioCompare');
const WaterDetail = named(() => import('./water/WaterDetail'), 'WaterDetail');
const LayersPanel = named(() => import('./components/LayersPanel'), 'LayersPanel');
const DataPage = named(() => import('./components/DataPage'), 'DataPage');
const SettingsPage = named(() => import('./components/SettingsPage'), 'SettingsPage');
const CbersTimeline = named(() => import('./components/CbersTimeline'), 'CbersTimeline');
const ProjectDialog = named(() => import('./sim/ProjectDialog'), 'ProjectDialog');
const SimDock = named(() => import('./sim/SimDock'), 'SimDock');
const ElementPanel = named(() => import('./sim/ElementPanel'), 'ElementPanel');

export function App() {
  const [hydrated, setHydrated] = useState(useWorkspace.persist.hasHydrated());
  const theme = useWorkspace((w) => w.theme);
  const { page, panel, fullscreen, collapsed } = useUI(useShallow((u) => ({ page: u.page, panel: u.panel, fullscreen: u.fullscreen, collapsed: u.sidebarCollapsed })));
  const waterSel = useWater((w) => w.selection);
  const dialog = useProject((p) => p.dialog);
  const { hasRun, dock, element } = useSim(useShallow((x) => ({ hasRun: !!activeRun(x), dock: x.dock, element: !!x.selected && !x.covered })));
  // one result at a time: the simulation or, in its own section, a scenario of the register
  const register = useUI((u) => u.analysisTab === 'cadastro');
  const scenarios = useScenarios((x) => !!x.activeId || !!x.compare) && register;
  const run = hasRun && !scenarios;
  useEffect(() => {
    if (register || !hydrated) return;
    useScenarios.setState({ activeId: null, compare: null, visible: {} });
    renderScenarios();
  }, [register, hydrated]);
  useEffect(() => useSim.setState({ covered: scenarios }), [scenarios]);

  useEffect(() => {
    const done = () => {
      setHydrated(true);
      // server first; offline it falls back to this browser's copy
      connect();
      void startProject(); // the last valid project, or the selector: no project is chosen for the user
    };
    if (useWorkspace.persist.hasHydrated()) done();
    return useWorkspace.persist.onFinishHydration(done);
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  useEffect(() => {
    const onFs = () => !document.fullscreenElement && useUI.setState({ fullscreen: false });
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || (e.target as HTMLElement).closest('input, select, textarea, [role=alertdialog]')) return;
      const u = useUI.getState();
      if (useSim.getState().selected) useSim.setState({ selected: null });
      else if (u.selectedProperty) useUI.setState({ selectedProperty: null });
      else if (u.tool !== 'selecionar' && u.tool !== 'editar') setTool('selecionar');
    };
    document.addEventListener('fullscreenchange', onFs);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('fullscreenchange', onFs);
      document.removeEventListener('keydown', onKey);
    };
  }, []);

  if (!hydrated) return null;
  const onMap = page === 'mapa';
  return (
    <div className={s.app} data-sb={fullscreen ? 'none' : collapsed ? 'collapsed' : 'open'} data-panel={(page === 'mapa' && !fullscreen && panel) || undefined} data-dock={page === 'mapa' && run ? (dock ? 'open' : 'head') : undefined}>
      {!fullscreen && <Sidebar />}
      <main className={s.main}>
        <MapView />
        {onMap && !fullscreen && (
          <>
            <Toolbar />
            <SearchBox />
            <SimBar />
            <ToolHint />
            <Suspense fallback={null}>
              {panel === 'camadas' && <LayersPanel />}
              {panel === 'ops' && <OpsPanel />}
              {panel === 'analise' && <AnalysisPanel />}
              {scenarios && <><ScenarioResults /><ScenarioCompare /></>}
              {run && <SimDock />}
              {element ? <ElementPanel /> : waterSel ? <WaterDetail /> : <ZoneDetail />}
              {FEATURES.cbers && <CbersTimeline />}
            </Suspense>
            <PropertyCard />
            <StatusBar />
          </>
        )}
        {onMap && fullscreen && (
          <button className={`${ui.btn} ${s.exitFull}`} onClick={() => (document.fullscreenElement ? document.exitFullscreen() : useUI.setState({ fullscreen: false }))}>
            <Minimize size={16} /> Sair da tela cheia
          </button>
        )}
        {onMap && <MapControls />}
        {page !== 'mapa' && <div className={s.pageWrap}><Suspense fallback={null}>{page === 'dados' ? <DataPage /> : <SettingsPage />}</Suspense></div>}
        {dialog && <Suspense fallback={null}><ProjectDialog /></Suspense>}
      </main>
      <Dialogs />
    </div>
  );
}
