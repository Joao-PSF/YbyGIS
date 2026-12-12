import { useEffect, useState } from 'react';
import { Minimize } from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import s from './App.module.scss';
import ui from './styles/ui.module.scss';
import { DEFAULT_VIEW, useUI, useWorkspace } from './store';
import { connect } from './lib/sync';
import { MapView } from './map/MapView';
import { setTool } from './map/controller';
import { Dialogs, MapControls, Sidebar, StatusBar, ToolHint, Toolbar } from './components/Shell';
import { CbersTimeline } from './components/CbersTimeline';
import { OpsPanel } from './modules/OpsPanel';
import { AnalysisPanel } from './modules/AnalysisPanel';
import { ScenarioCompare, ScenarioResults } from './modules/SystemSim';
import { loadScenarios } from './modules/scenarios';
import { loadStudyQuiet, openStudy } from './modules/study';
import { DEMO_CENTER } from './lib/demo';
import { AssistantPanel } from './modules/Assistant';
import { WaterDetail } from './water/WaterDetail';
import { useWater } from './water/store';
import { SearchBox } from './components/SearchBox';
import { LayersPanel } from './components/LayersPanel';
import { ZoneDetail } from './components/ZoneDetail';
import { PropertyCard } from './components/PropertyCard';
import { DataPage } from './components/DataPage';
import { SettingsPage } from './components/SettingsPage';
import { FEATURES } from './lib/features';

export function App() {
  const [hydrated, setHydrated] = useState(useWorkspace.persist.hasHydrated());
  const theme = useWorkspace((w) => w.theme);
  const { page, panel, fullscreen, collapsed } = useUI(useShallow((u) => ({ page: u.page, panel: u.panel, fullscreen: u.fullscreen, collapsed: u.sidebarCollapsed })));
  const waterSel = useWater((w) => w.selection);

  useEffect(() => {
    const done = () => {
      setHydrated(true);
      // server first; offline it falls back to this browser's copy (and seeds the example base on first run)
      connect();
      // first opening (no study remembered in this browser): load the main study, Quixadá, framed on the map
      if (localStorage.getItem('ybygis-study') === 'italuis') localStorage.removeItem('ybygis-study'); // study removed: browsers that kept it reopen Quixadá
      if (!localStorage.getItem('ybygis-study')) void openStudy('quixada', { panel: false });
      else {
        loadStudyQuiet();
        loadScenarios();
      }
      const hv = useWorkspace.getState().homeView;  // the old default view was São Luís (Cohama): move it to the main study
      if (Math.abs(hv.center[0] - DEMO_CENTER[0]) < 0.01 && Math.abs(hv.center[1] - DEMO_CENTER[1]) < 0.01) useWorkspace.getState().set({ homeView: DEFAULT_VIEW });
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
      if (u.selectedProperty) useUI.setState({ selectedProperty: null });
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
    <div className={s.app} data-sb={fullscreen ? 'none' : collapsed ? 'collapsed' : 'open'}>
      {!fullscreen && <Sidebar />}
      <main className={s.main}>
        <MapView />
        {onMap && !fullscreen && (
          <>
            <Toolbar />
            <SearchBox />
            <ToolHint />
            {panel === 'camadas' && <LayersPanel />}
            {panel === 'ops' && <OpsPanel />}
            {panel === 'analise' && <AnalysisPanel />}
            <ScenarioResults />
            <ScenarioCompare />
            {panel === 'ai' && <AssistantPanel />}
            {waterSel ? <WaterDetail /> : <ZoneDetail />}
            <PropertyCard />
            {FEATURES.cbers && <CbersTimeline />}
            <StatusBar />
          </>
        )}
        {onMap && fullscreen && (
          <button className={`${ui.btn} ${s.exitFull}`} onClick={() => (document.fullscreenElement ? document.exitFullscreen() : useUI.setState({ fullscreen: false }))}>
            <Minimize size={16} /> Sair da tela cheia
          </button>
        )}
        {onMap && <MapControls />}
        {page !== 'mapa' && <div className={s.pageWrap}>{page === 'dados' ? <DataPage /> : <SettingsPage />}</div>}
      </main>
      <Dialogs />
    </div>
  );
}
