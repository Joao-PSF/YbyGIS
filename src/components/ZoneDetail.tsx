import { useEffect, useState } from 'react';
import { Check, Copy, Droplet, Eye, EyeOff, House, Layers, LoaderCircle, Pencil, Play, Receipt, Satellite, Sparkles, SquarePen, Trash2, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { useUI, useWorkspace } from '../store';
import { CATEGORIES, ZONE_PALETTE } from '../lib/categories';
import { bbox } from '@turf/turf';
import { fmtArea, fmtComp, fmtInt, fmtMoney, fmtNum, zoneArea, type Measured } from '../lib/geo';
import { statsFor } from '../lib/sync';
import { api } from '../lib/api';
import { fitGeometry, flyTo, startEdit } from '../map/controller';
import type { CbersScene, Dataset, PropertyRecord, Zone } from '../types';
import { searchScenes, selectDate } from '../map/cbers';
import { fmtDay, timeline, type DateEntry } from '../map/cbersSelect';
import { deleteZone, duplicateZone } from './zoneActions';
import { ZoneNdvi } from '../modules/Ndvi';
import { FEATURES } from '../lib/features';
import { useDraggable } from '../lib/useDraggable';

const NA = 'não disponível';
const comp = (m: Measured | null) => (m?.competencia ? fmtComp(m.competencia) : m ? 'sem competência' : NA);

export function ZoneDetail() {
  const ids = useUI((u) => u.selectedZoneIds);
  const zones = useWorkspace((w) => w.zones);
  const picked = ids.map((id) => zones.find((z) => z.id === id)).filter((z): z is Zone => !!z);
  if (!picked.length) return null;
  return picked.length === 1 ? <OneZone key={picked[0].id} zone={picked[0]} /> : <Compare zones={picked} />;
}

function OneZone({ zone }: { zone: Zone }) {
  const drag = useDraggable<HTMLElement>('zona');
  const datasets = useWorkspace((w) => w.datasets);
  const updateZone = useWorkspace((w) => w.updateZone);
  const editing = useUI((u) => u.editingZoneId === zone.id);
  const [tab, setTab] = useState<'resumo' | 'imoveis'>('resumo');
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState(zone.name);
  const [palette, setPalette] = useState(false);
  const serverStats = useUI((u) => u.zoneStats);
  const st = statsFor(zone, datasets, serverStats); // null while the server computes it
  const close = () => useUI.setState({ selectedZoneIds: [] });
  const saveName = () => {
    if (name.trim()) updateZone(zone.id, { name: name.trim() });
    setNaming(false);
  };

  return (
    <section ref={drag.ref} className={`${ui.panel} ${s.rightPanel}`} aria-label={`Zona ${zone.name}`} style={drag.style} onPointerDownCapture={drag.front}>
      <div className={s.zoneHead} {...drag.handle}>
        <button
          className={s.zoneSwatch}
          style={{ background: `${zone.color}40`, borderColor: zone.color }}
          onClick={() => setPalette(!palette)}
          aria-label="Alterar cor da zona"
          title="Alterar cor"
        />
        <div style={{ flex: 1, minWidth: 0 }}>
          {naming ? (
            <form
              className={ui.row}
              onSubmit={(e) => {
                e.preventDefault();
                saveName();
              }}
            >
              <input className={`${ui.input} ${s.nameInput}`} value={name} onChange={(e) => setName(e.target.value)} autoFocus aria-label="Nome da zona" onKeyDown={(e) => e.key === 'Escape' && setNaming(false)} />
              <button className={ui.iconBtn} aria-label="Salvar nome">
                <Check size={17} />
              </button>
            </form>
          ) : (
            <h2 className={s.zoneName} title={zone.name}>
              {zone.name}
            </h2>
          )}
          <div className={ui.faint}>
            {fmtArea(zoneArea(zone))} · versão {zone.version}
          </div>
        </div>
        {!naming && (
          <button
            className={ui.iconBtn}
            onClick={() => {
              setName(zone.name);
              setNaming(true);
            }}
            aria-label="Renomear zona"
            title="Renomear"
          >
            <Pencil size={17} />
          </button>
        )}
        <button className={ui.iconBtn} onClick={() => updateZone(zone.id, { visible: !zone.visible })} aria-label={zone.visible ? 'Ocultar zona' : 'Mostrar zona'} title={zone.visible ? 'Ocultar' : 'Mostrar'}>
          {zone.visible ? <Eye size={17} /> : <EyeOff size={17} />}
        </button>
        <button className={ui.iconBtn} onClick={close} aria-label="Fechar resumo" title="Fechar">
          <X size={18} />
        </button>
      </div>
      {palette && (
        <div className={s.palette} role="group" aria-label="Cor da zona">
          {ZONE_PALETTE.map((c) => (
            <button key={c} style={{ background: c }} aria-pressed={zone.color === c} aria-label={`Cor ${c}`} onClick={() => updateZone(zone.id, { color: c })} />
          ))}
          <input type="color" value={zone.color} onChange={(e) => updateZone(zone.id, { color: e.target.value })} aria-label="Cor personalizada" style={{ width: 30, height: 26 }} />
        </div>
      )}
      <div className={ui.tabs} role="tablist">
        <button className={ui.tab} role="tab" aria-selected={tab === 'resumo'} onClick={() => setTab('resumo')}>
          Resumo
        </button>
        <button className={ui.tab} role="tab" aria-selected={tab === 'imoveis'} onClick={() => setTab('imoveis')}>
          Imóveis {datasets.length > 0 && st && <span className={ui.faint}>({fmtInt(st.total)})</span>}
        </button>
      </div>
      <div className={ui.panelBody}>
        {tab === 'resumo' ? (
          <>
            <div className={s.kpis}>
              <div>
                <House size={18} />
                <strong>{datasets.length && st ? fmtInt(st.total) : '—'}</strong>
                Imóveis
                <span className={ui.faint}>{!datasets.length ? NA : st ? (st.economias != null ? `${fmtInt(st.economias)} economias` : 'economias: n/d') : 'calculando…'}</span>
              </div>
              <div>
                <Droplet size={18} />
                <strong>{st?.consumo ? fmtNum(st.consumo.value, st.consumo.value >= 1000 ? 0 : 1) : '—'}</strong>
                m³ consumo
                <span className={ui.faint}>{comp(st?.consumo ?? null)}</span>
              </div>
              <div>
                <Receipt size={18} />
                <strong>{st?.faturamento ? fmtMoney(st.faturamento.value) : '—'}</strong>
                Faturamento
                <span className={ui.faint}>{comp(st?.faturamento ?? null)}</span>
              </div>
            </div>
            <div className={s.section}>
              <h3 className={s.sectionTitle}>
                Distribuição por categoria <span className={ui.faint}>{datasets.length && st ? `${fmtInt(st.total)} imóveis` : ''}</span>
              </h3>
              {!datasets.length ? (
                <div className={ui.notice}>
                  <Layers size={16} /> Importe uma base de imóveis em Dados para ver os indicadores desta zona.
                </div>
              ) : !st ? (
                <div className={ui.notice}>
                  <LoaderCircle size={16} className="spin" /> Calculando indicadores no servidor…
                </div>
              ) : !st.total ? (
                <div className={ui.notice}>Nenhum imóvel georreferenciado dentro desta zona.</div>
              ) : (
                CATEGORIES.map((c) => {
                  const pct = (st.byCat[c.key] / st.total) * 100;
                  return (
                    <div key={c.key} className={s.dist}>
                      <span>{c.label}</span>
                      <span className={s.bar} title={`${fmtInt(st.byCat[c.key])} imóveis`}>
                        <i style={{ width: `${pct}%`, background: c.color }} />
                      </span>
                      <span>{fmtNum(pct, 1)}%</span>
                    </div>
                  );
                })
              )}
              {(st?.consumo?.mixed || st?.faturamento?.mixed) && st?.consumo?.competencia && (
                <span className={ui.faint}>Valores somam apenas a competência mais recente; registros de outros períodos ou sem o campo não entram.</span>
              )}
            </div>
            {FEATURES.cbers && <ZoneScenes zone={zone} />}
            {FEATURES.cbers && <ZoneNdvi zone={zone} />}
          </>
        ) : (
          <PropertyList zone={zone} datasets={datasets} />
        )}
      </div>
      <div className={s.actions}>
        <button className={ui.btn} onClick={() => (editing ? undefined : startEdit(zone.id))} disabled={editing || !zone.visible} title={!zone.visible ? 'Mostre a zona para editá-la' : undefined}>
          <SquarePen size={16} /> Editar
        </button>
        <button className={ui.btn} onClick={() => duplicateZone(zone.id)}>
          <Copy size={16} /> Duplicar
        </button>
        <button className={ui.btn} disabled title="Disponível em etapa futura (P1)">
          <Play size={16} /> Geoprocessar
        </button>
        <button className={ui.btn} disabled title="Disponível em etapa futura (P2)">
          <Sparkles size={16} /> Geoproc. + Analisar
        </button>
        <button className={`${ui.btn} ${ui.danger}`} style={{ gridColumn: 'span 2' }} onClick={() => deleteZone(zone.id)}>
          <Trash2 size={16} /> Excluir zona
        </button>
      </div>
    </section>
  );
}

type Row = { datasetId: string; r: PropertyRecord };

function PropertyList({ zone, datasets }: { zone: Zone; datasets: Dataset[] }) {
  const remote = datasets.some((d) => d.remote);
  const [page, setPage] = useState<{ total: number; rows: Row[] } | null | 'erro'>(null);
  const version = datasets.map((d) => d.remote?.rev ?? d.records.length).join();
  useEffect(() => {
    if (!remote) return;
    const ctrl = new AbortController();
    setPage(null);
    // only the first 300 of this zone travel to the browser
    api<{ total: number; items: (PropertyRecord & { datasetId: string })[] }>(`/zones/${zone.id}/properties?limit=300`, { signal: ctrl.signal })
      .then((d) => setPage({ total: d.total, rows: d.items.map(({ datasetId, ...r }) => ({ datasetId, r })) }))
      .catch(() => !ctrl.signal.aborted && setPage('erro'));
    return () => ctrl.abort();
  }, [remote, zone.id, zone.version, version]);
  const local = remote ? null : statsFor(zone, datasets, null)!;
  const data = local ? { total: local.items.length, rows: local.items.slice(0, 300).map(({ ds, i }) => ({ datasetId: ds.id, r: ds.records[i] })) } : page;
  if (data === 'erro') return <div className={ui.empty}>Não foi possível consultar os imóveis no servidor.</div>;
  if (!data) return <div className={ui.empty}>Consultando imóveis…</div>;
  if (!data.total) return <div className={ui.empty}>Nenhum imóvel nesta zona.</div>;
  const shown = data.rows;
  return (
    <>
      <table className={ui.table}>
        <thead>
          <tr>
            <th>Matrícula</th>
            <th>Categoria</th>
            <th style={{ textAlign: 'right' }}>Consumo</th>
          </tr>
        </thead>
        <tbody>
          {shown.map(({ datasetId, r }) => {
            return (
              <tr
                key={`${datasetId}-${r.matricula}`}
                style={{ cursor: 'pointer' }}
                tabIndex={0}
                onClick={() => {
                  flyTo([r.lon!, r.lat!], 18);
                  useUI.setState({ selectedProperty: { datasetId, matricula: r.matricula } });
                }}
                onKeyDown={(e) => e.key === 'Enter' && (e.currentTarget as HTMLElement).click()}
              >
                <td>{r.matricula}</td>
                <td>
                  <span className={ui.row} style={{ gap: 6 }}>
                    <span className={ui.swatch} style={{ borderRadius: 99, background: CATEGORIES.find((c) => c.key === r.cat)!.color }} />
                    {r.categoria ?? 'Sem definição'}
                  </span>
                </td>
                <td style={{ textAlign: 'right' }}>{r.consumo != null ? `${fmtNum(r.consumo)} m³` : '—'}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {data.total > shown.length && <div className={ui.empty}>Mostrando {shown.length} de {fmtInt(data.total)}.</div>}
    </>
  );
}

/** CBERS-4A scenes that cover this zone, from the INPE catalogue (through the API). */
function ZoneScenes({ zone }: { zone: Zone }) {
  const server = useUI((u) => u.server);
  const sel = useUI((u) => u.cbers.selection);
  const basemap = useWorkspace((w) => w.basemap);
  const [state, setState] = useState<{ busy?: boolean; dates?: DateEntry[]; error?: string }>({});
  useEffect(() => setState({}), [zone.id, zone.version]);
  async function load() {
    setState({ busy: true });
    try {
      const [w, s, e, n] = bbox(zone.geometry).map((v) => Math.round(v * 1e4) / 1e4);
      // only dates whose scenes really cover part of the zone's area, with the share they cover
      setState({ dates: timeline(await searchScenes([w, s, e, n]), [w, s, e, n]) });
    } catch (err) {
      setState({ error: (err as Error).message });
    }
  }
  const active = (d: DateEntry) => basemap === 'satelite' && sel.mode === 'data' && sel.date === d.date;
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>
        Imagens CBERS-4A <span className={ui.faint}>INPE · WPM 2 m</span>
      </h3>
      {server !== 'online' ? (
        <div className={ui.notice}>As imagens CBERS-4A são lidas pelo servidor YbyGIS, que está indisponível.</div>
      ) : state.error ? (
        <div className={`${ui.notice} ${ui.warn}`}>{state.error}</div>
      ) : !state.dates ? (
        <button className={`${ui.btn} ${ui.sm}`} onClick={load} disabled={state.busy} style={{ alignSelf: 'flex-start' }}>
          {state.busy ? <LoaderCircle size={15} className="spin" /> : <Satellite size={15} />} Consultar cenas desta zona
        </button>
      ) : !state.dates.length ? (
        <div className={ui.notice}>Nenhuma cena CBERS-4A/WPM do catálogo do INPE cobre esta zona.</div>
      ) : (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {state.dates.map((d) => (
            <button
              key={d.date}
              className={`${ui.btn} ${ui.sm}`}
              aria-pressed={active(d)}
              style={active(d) ? { borderColor: 'var(--accent)', color: 'var(--accent)' } : undefined}
              title={`${d.scenes.map((x) => x.id).join('\n')}\nCobre ${Math.round(d.coverage * 100)}% da área da zona`}
              onClick={() => {
                selectDate(d.date);
                fitGeometry(zone.geometry);
              }}
            >
              {fmtDay(d.date)}
              {d.coverage < 0.99 ? ` · ${Math.round(d.coverage * 100)}%` : ''}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Compare({ zones }: { zones: Zone[] }) {
  const drag = useDraggable<HTMLElement>('zona');
  const datasets = useWorkspace((w) => w.datasets);
  const serverStats = useUI((u) => u.zoneStats);
  return (
    <section ref={drag.ref} className={`${ui.panel} ${s.rightPanel}`} aria-label="Comparação de zonas" style={drag.style} onPointerDownCapture={drag.front}>
      <header className={ui.panelHeader} {...drag.handle}>
        <h2 className={ui.panelTitle}>{zones.length} zonas selecionadas</h2>
        <button className={ui.iconBtn} onClick={() => useUI.setState({ selectedZoneIds: [] })} aria-label="Limpar seleção" title="Limpar seleção">
          <X size={18} />
        </button>
      </header>
      <div className={ui.panelBody}>
        <table className={ui.table}>
          <thead>
            <tr>
              <th>Zona</th>
              <th style={{ textAlign: 'right' }}>Área</th>
              <th style={{ textAlign: 'right' }}>Imóveis</th>
              <th style={{ textAlign: 'right' }}>Comerc.</th>
            </tr>
          </thead>
          <tbody>
            {zones.map((z) => {
              const st = statsFor(z, datasets, serverStats);
              return (
                <tr key={z.id} style={{ cursor: 'pointer' }} onClick={() => useUI.setState({ selectedZoneIds: [z.id] })}>
                  <td>
                    <span className={ui.row} style={{ gap: 7 }}>
                      <span className={ui.swatch} style={{ background: z.color }} />
                      {z.name}
                    </span>
                  </td>
                  <td style={{ textAlign: 'right' }}>{fmtArea(zoneArea(z))}</td>
                  <td style={{ textAlign: 'right' }}>{datasets.length && st ? fmtInt(st.total) : '—'}</td>
                  <td style={{ textAlign: 'right' }}>{st?.total ? `${fmtNum((st.byCat.COMERCIAL / st.total) * 100)}%` : '—'}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <div style={{ padding: 14 }} className={ui.faint}>
          Zonas sobrepostas contam o mesmo imóvel em cada uma. Comparações detalhadas chegam com o Geoprocessamento.
        </div>
      </div>
      <footer className={ui.panelFooter}>
        <button
          className={`${ui.btn} ${ui.sm}`}
          onClick={() => fitGeometry({ type: 'GeometryCollection', geometries: zones.map((z) => z.geometry) })}
        >
          Enquadrar seleção
        </button>
      </footer>
    </section>
  );
}
