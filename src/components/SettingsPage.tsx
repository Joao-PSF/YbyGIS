import { useEffect, useRef, useState } from 'react';
import { Database, FolderOpen, Map as MapIcon, Moon, Satellite, Save, Sun, X } from 'lucide-react';
import p from './Pages.module.scss';
import ui from '../styles/ui.module.scss';
import { confirmAction, DEFAULT_VIEW, toast, useUI, useWorkspace } from '../store';
import { mapRef, resetView } from '../map/controller';
import { download } from './DataPage';
import { connect, fetchAllRecords, readBackup } from '../lib/sync';
import { FEATURES } from '../lib/features';

export function SettingsPage() {
  const w = useWorkspace();
  const server = useUI((u) => u.server);
  const readOnly = useUI((u) => u.readOnly);
  const file = useRef<HTMLInputElement>(null);
  const [backup, setBackup] = useState<string>();
  const [saving, setSaving] = useState(false);
  useEffect(() => void readBackup().then(setBackup), []);
  const where = server === 'online' ? 'no servidor YbyGIS (PostgreSQL/PostGIS)' : 'neste navegador';

  async function saveProject() {
    setSaving(true);
    try {
      const proj = w.exportProject();
      // bases kept in PostGIS are fetched so the file is complete on its own
      const datasets = await Promise.all(proj.datasets.map(async (d) => (d.remote ? { ...d, records: await fetchAllRecords(d.id) } : d)));
      download(`projeto-ybygis-${new Date().toISOString().slice(0, 10)}.json`, JSON.stringify({ ...proj, datasets }), 'application/json');
    } catch (e) {
      toast(`Não foi possível ler as bases do servidor: ${(e as Error).message}`, 'erro');
    } finally {
      setSaving(false);
    }
  }

  async function openProject(f?: File) {
    if (!f) return;
    try {
      const data = JSON.parse(await f.text());
      confirmAction('Abrir projeto', 'As zonas, bases e camadas atuais serão substituídas pelas do arquivo.', 'Abrir projeto', () => {
        try {
          useWorkspace.getState().loadProject(data);
          useUI.setState({ selectedZoneIds: [], selectedProperty: null, page: 'mapa' });
          setTimeout(resetView, 50);
          toast('Projeto carregado.');
        } catch (e) {
          toast((e as Error).message, 'erro');
        }
      });
    } catch {
      toast('Arquivo inválido: não é um JSON.', 'erro');
    } finally {
      if (file.current) file.current.value = '';
    }
  }

  return (
    <div className={p.page}>
      <div className={p.head}>
        <div style={{ flex: 1 }}>
          <h1>Configurações</h1>
          <p>Preferências de visualização e do projeto. Não há contas nem login. Os dados do projeto ficam {where}; tema e preferências, sempre neste navegador.</p>
        </div>
        <button className={ui.iconBtn} onClick={() => useUI.setState({ page: 'mapa' })} aria-label="Voltar ao mapa">
          <X size={20} />
        </button>
      </div>

      <section className={p.card}>
        <h2>Visualização</h2>
        <div className={p.settingRow}>
          <div>
            <strong>Tema</strong>
            <span>Interface escura ou clara. O mapa de ruas acompanha o tema.</span>
          </div>
          <div className={ui.segmented} role="group" aria-label="Tema">
            <button aria-pressed={w.theme === 'escuro'} onClick={() => w.set({ theme: 'escuro' })}>
              <Moon size={15} /> Escuro
            </button>
            <button aria-pressed={w.theme === 'claro'} onClick={() => w.set({ theme: 'claro' })}>
              <Sun size={15} /> Claro
            </button>
          </div>
        </div>
        <div className={p.settingRow}>
          <div>
            <strong>Mapa base</strong>
            <span>{FEATURES.cbers ? 'Ruas: OpenStreetMap. Satélite: somente CBERS-4A/WPM do INPE (2 m), lido sob demanda pelo servidor.' : 'Ruas: OpenStreetMap.'}</span>
          </div>
          <div className={ui.segmented} role="group" aria-label="Mapa base">
            <button aria-pressed={w.basemap === 'ruas'} onClick={() => w.set({ basemap: 'ruas' })}>
              <MapIcon size={15} /> Ruas
            </button>
            {FEATURES.cbers && <button aria-pressed={w.basemap === 'satelite'} onClick={() => w.set({ basemap: 'satelite' })}>
              <Satellite size={15} /> CBERS-4A — INPE
            </button>}
          </div>
        </div>
        <div className={p.settingRow}>
          <div>
            <strong>Visualização inicial</strong>
            <span>Para onde o botão “Restaurar visualização inicial” leva o mapa.</span>
          </div>
          <div className={ui.row}>
            <button className={ui.btn} onClick={() => w.set({ homeView: DEFAULT_VIEW })}>
              Padrão
            </button>
            <button
              className={ui.btn}
              onClick={() => {
                const m = mapRef.map;
                if (!m) return;
                const c = m.getCenter();
                w.set({ homeView: { center: [c.lng, c.lat], zoom: m.getZoom() } });
                toast('Visualização atual definida como inicial.');
              }}
            >
              Usar a atual
            </button>
          </div>
        </div>
      </section>

      <section className={p.card}>
        <h2>Projeto</h2>
        <div className={p.settingRow}>
          <div>
            <strong>
              <Database size={15} style={{ verticalAlign: -2 }} /> Servidor YbyGIS
            </strong>
            <span>
              {server === 'online' && readOnly
                ? 'Conectado em modo somente leitura (demonstração pública ou outro computador). Suas alterações ficam neste navegador.'
                : server === 'online'
                ? 'Conectado. Zonas, bases de imóveis e camadas ficam no PostgreSQL/PostGIS.'
                : server === 'verificando'
                  ? 'Verificando conexão…'
                  : 'Indisponível. O projeto continua salvo neste navegador e é enviado ao servidor quando ele voltar.'}
            </span>
          </div>
          <span className={ui.row}>
            <span className={ui.badge}>{server === 'online' && readOnly ? 'somente leitura' : server}</span>
            {server === 'offline' && (
              <button className={ui.btn} onClick={() => connect()}>
                Tentar novamente
              </button>
            )}
          </span>
        </div>
        <div className={p.settingRow}>
          <div>
            <strong>Salvamento automático</strong>
            <span>
              {w.zones.length} zona(s), {w.datasets.length} base(s) e {w.geoLayers.length} camada(s) salvas automaticamente {where}.
            </span>
          </div>
        </div>
        <div className={p.settingRow}>
          <div>
            <strong>Arquivo de projeto</strong>
            <span>Salve uma cópia (.json) para levar a outro computador ou recuperar depois.</span>
          </div>
          <div className={ui.row}>
            <input ref={file} type="file" accept=".json,application/json" hidden onChange={(e) => openProject(e.target.files?.[0])} />
            <button className={ui.btn} onClick={() => file.current?.click()}>
              <FolderOpen size={16} /> Abrir
            </button>
            <button className={`${ui.btn} ${ui.primary}`} onClick={saveProject} disabled={saving}>
              <Save size={16} /> {saving ? 'Preparando…' : 'Salvar arquivo'}
            </button>
          </div>
        </div>
        {backup && (
          <div className={p.settingRow}>
            <div>
              <strong>Cópia anterior ao servidor</strong>
              <span>O projeto deste navegador foi guardado intacto antes de os dados irem para o PostgreSQL. Baixe-o como arquivo de projeto.</span>
            </div>
            <button className={ui.btn} onClick={() => download('projeto-ybygis-copia-navegador.json', backup, 'application/json')}>
              <Save size={16} /> Baixar cópia
            </button>
          </div>
        )}
        <div className={p.settingRow}>
          <div>
            <strong>Limpar seleção</strong>
            <span>Desmarca zonas e fecha a ficha aberta, sem excluir nada.</span>
          </div>
          <button className={ui.btn} onClick={() => useUI.setState({ selectedZoneIds: [], selectedProperty: null })}>
            Limpar seleção
          </button>
        </div>
        <div className={p.settingRow}>
          <div>
            <strong>Novo projeto</strong>
            <span>Apaga zonas, bases e camadas do projeto ({where}). Salve um arquivo antes se quiser guardar.</span>
          </div>
          <button
            className={`${ui.btn} ${ui.danger}`}
            onClick={() =>
              confirmAction('Começar novo projeto', `Todas as zonas, bases e camadas do projeto serão apagadas ${where}. Esta ação não pode ser desfeita.`, 'Apagar tudo', () => {
                useWorkspace.getState().loadProject({ app: 'ybygis', zones: [], datasets: [], theme: w.theme, basemap: w.basemap, homeView: w.homeView });
                useUI.setState({ selectedZoneIds: [], selectedProperty: null });
                toast('Projeto vazio criado.');
              })
            }
          >
            Apagar tudo
          </button>
        </div>
      </section>
    </div>
  );
}
