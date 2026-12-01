import { useEffect, useRef, useState } from 'react';
import {
  Check,
  ChevronDown,
  Circle,
  Crosshair,
  Database,
  Droplet,
  Expand,
  Hexagon,
  House,
  Layers,
  Map as MapIcon,
  Minimize,
  Minus,
  MousePointer2,
  PanelLeft,
  Pencil,
  Plus,
  Ruler,
  Satellite,
  Settings,
  Sparkles,
  Square,
  SquareStack,
  X,
  LoaderCircle,
  Droplets,
  Factory,
  ChartNoAxesCombined,
} from 'lucide-react';
import { useShallow } from 'zustand/react/shallow';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { useUI, useWorkspace, type Page, type Panel } from '../store';
import { dms, fmtArea, fmtDistance } from '../lib/geo';
import { finishEdit, locateMe, mapRef, resetView, setTool } from '../map/controller';
import { fmtDay } from '../map/cbersSelect';
import type { Tool } from '../types';
import { FEATURES } from '../lib/features';
import { ZoneMenu } from './ZoneMenu';
import { openStudy, STUDIES, useStudy } from '../modules/study';

export function Sidebar() {
  const { collapsed, page, panel } = useUI(useShallow((u) => ({ collapsed: u.sidebarCollapsed, page: u.page, panel: u.panel })));
  const zoneCount = useWorkspace((w) => w.zones.length);
  const study = useStudy((x) => x.data?.system);
  const [zonesOpen, setZonesOpen] = useState(false);
  const go = (p: Page, pn: Panel = null) => useUI.setState({ page: p, panel: pn });
  const items: { label: string; icon: React.ReactNode; active: boolean; onClick: () => void; after?: React.ReactNode }[] = [
    { label: 'Mapa', icon: <MapIcon size={20} />, active: page === 'mapa' && !panel, onClick: () => go('mapa') },
    {
      label: 'Zonas', icon: <Hexagon size={20} />, active: page === 'mapa' && zonesOpen,
      onClick: () => {
        if (collapsed) useUI.setState({ sidebarCollapsed: false });
        if (page !== 'mapa') go('mapa', panel);
        setZonesOpen(collapsed || !zonesOpen);
      },
      after: <span className={s.navCount}>{zoneCount}<ChevronDown size={15} style={{ transform: zonesOpen ? 'rotate(180deg)' : undefined }} /></span>,
    },
    { label: 'Camadas', icon: <Layers size={20} />, active: page === 'mapa' && panel === 'camadas', onClick: () => go('mapa', panel === 'camadas' ? null : 'camadas') },
    { label: 'Ativos', icon: <Factory size={20} />, active: page === 'mapa' && panel === 'ops', onClick: () => go('mapa', panel === 'ops' ? null : 'ops') },
    { label: 'Simulações', icon: <ChartNoAxesCombined size={20} />, active: page === 'mapa' && panel === 'analise', onClick: () => go('mapa', panel === 'analise' ? null : 'analise') },
    { label: 'Dados', icon: <Database size={20} />, active: page === 'dados', onClick: () => go('dados') },
    { label: 'Configurações', icon: <Settings size={20} />, active: page === 'config', onClick: () => go('config') },
  ];
  return (
    <nav className={s.sidebar} data-collapsed={collapsed} aria-label="Navegação principal">
      <div className={s.brand}>
        <Droplet className={s.logo} size={26} fill="currentColor" aria-hidden />
        <span className={s.brandName}>YbyGIS</span>
        <button
          className={ui.iconBtn}
          onClick={() => useUI.setState({ sidebarCollapsed: !collapsed })}
          aria-label={collapsed ? 'Expandir menu' : 'Recolher menu'}
          title={collapsed ? 'Expandir menu' : 'Recolher menu'}
        >
          <PanelLeft size={19} />
        </button>
      </div>
      <div className={s.navScroll}>
        {items.map((it) => (
          <div key={it.label}>
            <button className={s.navItem} aria-current={it.active} aria-expanded={it.label === 'Zonas' ? zonesOpen && !collapsed : undefined} onClick={it.onClick} title={collapsed ? it.label : undefined}>
              {it.icon}
              <span className={s.label}>{it.label}</span>
              {!collapsed && it.after}
            </button>
            {it.label === 'Zonas' && zonesOpen && !collapsed && <ZoneMenu />}
          </div>
        ))}
        {Object.entries(STUDIES).map(([k, st]) => (
          <button key={k} className={s.study} aria-pressed={study === k} onClick={() => openStudy(k)}
            title={k === 'quixada' ? 'Estudo principal — Quixadá/CE: SINISA 2024, Açude Pedras Brancas (ANA SAR), rede EPANET demonstrativa, balanço hídrico' : 'Estudo Italuís — São Luís/MA: rede demonstrativa, Rio Itapecuru, cenários anteriores'}>
            <Droplets size={18} />
            <span className={s.label}>{st.label}</span>
            <span className={s.soon}>{k === 'quixada' ? 'principal' : 'demonstrativo'}</span>
          </button>
        ))}
      </div>
      <button className={s.ai} aria-pressed={panel === 'ai'} onClick={() => go('mapa', panel === 'ai' ? null : 'ai')} title="YbyGIS AI — comandos predefinidos (sem modelo de linguagem)" aria-label="YbyGIS AI">
        <Sparkles size={18} />
        <span className={s.label}>YbyGIS AI</span>
        <span className={s.soon}>comandos</span>
      </button>
    </nav>
  );
}

const TOOLS: { tool: Tool; label: string; icon: React.ReactNode }[] = [
  { tool: 'selecionar', label: 'Selecionar', icon: <MousePointer2 size={18} /> },
  { tool: 'desenhar', label: 'Desenhar', icon: <Pencil size={18} /> },
  { tool: 'poligono', label: 'Polígono', icon: <Hexagon size={18} /> },
  { tool: 'retangulo', label: 'Retângulo', icon: <Square size={18} /> },
  { tool: 'circulo', label: 'Círculo', icon: <Circle size={18} /> },
];

export function Toolbar() {
  const { tool, multi } = useUI(useShallow((u) => ({ tool: u.tool, multi: u.multiSelect })));
  const [menu, setMenu] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setMenu(false);
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
  }, [menu]);
  const measuring = tool.startsWith('medir');
  return (
    <div className={s.toolbar} role="toolbar" aria-label="Ferramentas do mapa">
      {TOOLS.map((t) => (
        <button key={t.tool} className={s.tool} aria-pressed={tool === t.tool} onClick={() => setTool(t.tool)} title={t.label}>
          {t.icon}
          <span className={s.toolLabel}>{t.label}</span>
        </button>
      ))}
      <button
        className={s.tool}
        aria-pressed={multi}
        onClick={() => {
          useUI.setState({ multiSelect: !multi });
          setTool('selecionar');
        }}
        title="Clique em várias zonas para selecioná-las juntas (ou use Shift + clique)"
      >
        <SquareStack size={18} />
        <span className={s.toolLabel}>Múltiplas áreas</span>
      </button>
      <span className={s.sep} />
      <div ref={ref}>
        <button className={s.tool} aria-pressed={measuring} aria-haspopup="menu" aria-expanded={menu} onClick={() => setMenu(!menu)}>
          <Ruler size={18} />
          <span className={s.toolLabel}>Medir</span>
          <ChevronDown size={15} />
        </button>
        {menu && (
          <div className={s.menu} role="menu" style={{ marginTop: 6 }}>
            {(['medir-distancia', 'medir-area'] as const).map((t) => (
              <button
                key={t}
                role="menuitem"
                onClick={() => {
                  setTool(t);
                  setMenu(false);
                }}
              >
                {t === 'medir-distancia' ? <Ruler size={16} /> : <Square size={16} />}
                {t === 'medir-distancia' ? 'Distância' : 'Área'}
                {tool === t && <Check size={15} style={{ marginLeft: 'auto' }} />}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

const HINTS: Partial<Record<Tool, string>> = {
  desenhar: 'Clique e mova o mouse para traçar livremente · clique de novo para fechar',
  poligono: 'Clique para adicionar vértices · clique no primeiro ponto para fechar · Esc cancela',
  retangulo: 'Clique em um canto e depois no canto oposto',
  circulo: 'Clique no centro e depois defina o raio',
  'medir-distancia': 'Clique para adicionar pontos · duplo clique para terminar',
  'medir-area': 'Clique para adicionar vértices · feche no primeiro ponto',
};

export function ToolHint() {
  const { tool, measure, editing } = useUI(useShallow((u) => ({ tool: u.tool, measure: u.measure, editing: u.editingZoneId })));
  const zone = useWorkspace((w) => w.zones.find((z) => z.id === editing));
  if (editing && zone)
    return (
      <div className={s.hint} role="status">
        Editando <strong>{zone.name}</strong> — arraste vértices, pontos médios ou a zona inteira
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => finishEdit(false)}>
          Cancelar
        </button>
        <button className={`${ui.btn} ${ui.sm} ${ui.primary}`} onClick={() => finishEdit(true)}>
          <Check size={15} /> Concluir
        </button>
      </div>
    );
  const hint = HINTS[tool];
  if (!hint) return null;
  return (
    <div className={s.hint} role="status">
      {measure ? (
        <span>
          {measure.kind === 'distancia' ? 'Distância' : 'Área'}: <strong>{measure.kind === 'distancia' ? fmtDistance(measure.value) : fmtArea(measure.value)}</strong>
        </span>
      ) : (
        <span>{hint}</span>
      )}
      <button className={ui.iconBtn} onClick={() => setTool('selecionar')} aria-label="Sair da ferramenta" title="Sair (Esc)">
        <X size={16} />
      </button>
    </div>
  );
}

export function MapControls() {
  const basemap = useWorkspace((w) => w.basemap);
  const fullscreen = useUI((u) => u.fullscreen);
  const zoom = (d: number) => mapRef.map?.easeTo({ zoom: mapRef.map.getZoom() + d, duration: 250 });
  const toggleFull = () => {
    if (fullscreen) document.fullscreenElement && document.exitFullscreen();
    else document.documentElement.requestFullscreen?.().catch(() => undefined);
    useUI.setState({ fullscreen: !fullscreen, panel: null });
  };
  return (
    <div className={s.controls}>
      {FEATURES.cbers && <div className={s.ctrlGroup}>
        <button
          onClick={() => useWorkspace.getState().set({ basemap: basemap === 'ruas' ? 'satelite' : 'ruas' })}
          aria-label={basemap === 'ruas' ? 'Mudar para imagem CBERS-4A' : 'Mudar para ruas'}
          title={basemap === 'ruas' ? 'Mapa base: Ruas (clique para CBERS-4A — INPE)' : 'Mapa base: CBERS-4A — INPE (clique para Ruas)'}
        >
          {basemap === 'ruas' ? <Satellite size={19} /> : <MapIcon size={19} />}
        </button>
      </div>}
      <div className={s.ctrlGroup}>
        <button onClick={() => zoom(1)} aria-label="Aproximar" title="Aproximar">
          <Plus size={19} />
        </button>
        <button onClick={() => zoom(-1)} aria-label="Afastar" title="Afastar">
          <Minus size={19} />
        </button>
      </div>
      <div className={s.ctrlGroup}>
        <button onClick={locateMe} aria-label="Minha localização" title="Centralizar na minha localização">
          <Crosshair size={19} />
        </button>
        <button onClick={resetView} aria-label="Visualização inicial" title="Restaurar visualização inicial">
          <House size={19} />
        </button>
        <button onClick={toggleFull} aria-pressed={fullscreen} aria-label="Tela cheia" title={fullscreen ? 'Sair da tela cheia' : 'Tela cheia'}>
          {fullscreen ? <Minimize size={19} /> : <Expand size={19} />}
        </button>
      </div>
    </div>
  );
}

const NICE = [1, 2, 5];
export function StatusBar() {
  const { cursor, ready, cbers } = useUI(useShallow((u) => ({ cursor: u.cursor, ready: u.mapReady, cbers: u.cbers })));
  const basemap = useWorkspace((w) => w.basemap);
  const [, tick] = useState(0);
  useEffect(() => {
    const map = mapRef.map;
    const on = () => tick((n) => n + 1);
    map?.on('move', on);
    return () => void map?.off('move', on);
  }, [ready]);
  const map = mapRef.map;
  if (!map) return null;
  const lat = map.getCenter().lat;
  const mpp = (40075016.686 * Math.cos((lat * Math.PI) / 180)) / (512 * 2 ** map.getZoom());
  const target = mpp * 110;
  const pow = 10 ** Math.floor(Math.log10(target));
  const meters = NICE.map((n) => n * pow).reduce((a, b) => (b <= target ? b : a), pow);
  const px = meters / mpp;
  return (
    <div className={s.status}>
      <div className={s.scale} aria-label={`Escala: ${fmtDistance(meters)}`}>
        <span style={{ display: 'flex', justifyContent: 'space-between', width: px }}>
          <span>0</span>
          <span>{fmtDistance(meters)}</span>
        </span>
        <div className={s.scaleBar} style={{ width: px }} />
      </div>
      {cursor && (
        <span className={s.coords}>
          {dms(cursor[1], 'N', 'S')} · {dms(cursor[0], 'E', 'W')}
        </span>
      )}
      {FEATURES.cbers && basemap === 'satelite' && (
        <span className={s.coords} title={cbers.shown.map((x) => x.id).join('\n')}>
          {(cbers.progress && cbers.progress.done < cbers.progress.requested) || cbers.status === 'consultando' ? (
            <LoaderCircle size={13} className="spin" style={{ verticalAlign: -2, marginRight: 4 }} />
          ) : null}
          {cbers.status === 'pronto'
            ? `CBERS-4A · WPM 2 m · ${cbers.dates.map(fmtDay).join(' + ')} · INPE`
            : {
                aproxime: 'CBERS-4A: aproxime o mapa',
                consultando: 'CBERS-4A: consultando o INPE',
                erro: 'CBERS-4A: indisponível',
                'sem-cobertura': 'CBERS-4A: sem cena nesta área',
                'fora-da-data': 'CBERS-4A: data escolhida fora desta área',
                inativo: 'CBERS-4A',
              }[cbers.status]}
        </span>
      )}
    </div>
  );
}

export function Dialogs() {
  const { confirm, toast } = useUI(useShallow((u) => ({ confirm: u.confirm, toast: u.toast })));
  const okRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    okRef.current?.focus();
  }, [confirm]);
  const close = () => useUI.setState({ confirm: null });
  return (
    <>
      {confirm && (
        <div className={s.backdrop} onMouseDown={close} onKeyDown={(e) => e.key === 'Escape' && close()}>
          <div className={`${ui.panel} ${s.dialog}`} role="alertdialog" aria-modal="true" aria-labelledby="dlg-t" onMouseDown={(e) => e.stopPropagation()}>
            <h2 id="dlg-t">{confirm.title}</h2>
            <p>{confirm.message}</p>
            <div className={ui.row} style={{ justifyContent: 'flex-end', marginTop: 6 }}>
              <button className={ui.btn} onClick={close}>
                Cancelar
              </button>
              <button
                ref={okRef}
                className={`${ui.btn} ${ui.primary}`}
                onClick={() => {
                  confirm.onOk();
                  close();
                }}
              >
                {confirm.okLabel}
              </button>
            </div>
          </div>
        </div>
      )}
      {toast && (
        <div className={s.toast} data-kind={toast.kind} role={toast.kind === 'erro' ? 'alert' : 'status'}>
          {toast.msg}
        </div>
      )}
    </>
  );
}
