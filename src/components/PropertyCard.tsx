import { FacadeSection } from '../modules/Facades';
import { ConsumerCondition } from '../modules/HydraulicView';
import { useEffect, useMemo, useState } from 'react';
import { Copy, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { toast, useUI, useWorkspace } from '../store';
import { categoryLabel } from '../lib/categories';
import { fmtComp, fmtInt, fmtMoney, fmtNum } from '../lib/geo';
import { mapRef } from '../map/controller';
import { api } from '../lib/api';
import type { PropertyRecord } from '../types';
import { useDraggable } from '../lib/useDraggable';

export function PropertyCard() {
  const sel = useUI((u) => u.selectedProperty);
  const ds = useWorkspace((w) => w.datasets.find((d) => d.id === sel?.datasetId));
  const [fetched, setFetched] = useState<PropertyRecord | null>(null);
  const local = useMemo(() => (sel && ds && !ds.remote ? ds.records.find((x) => x.matricula === sel.matricula) : undefined), [sel, ds]);
  const r = ds?.remote ? (fetched?.matricula === sel?.matricula ? fetched : null) : local;
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const drag = useDraggable<HTMLElement>('matricula');

  // bases kept in PostGIS: the card asks the server for this one record
  useEffect(() => {
    if (!sel || !ds?.remote) return;
    const ctrl = new AbortController();
    api<PropertyRecord>(`/properties/${encodeURIComponent(sel.datasetId)}/${encodeURIComponent(sel.matricula)}`, { signal: ctrl.signal })
      .then(setFetched)
      .catch((e: Error) => !ctrl.signal.aborted && toast(`Não foi possível abrir a ficha: ${e.message}`, 'erro'));
    return () => ctrl.abort();
  }, [sel?.datasetId, sel?.matricula, !!ds?.remote]);

  useEffect(() => {
    const map = mapRef.map;
    if (!map || !r || r.lat == null || r.lon == null) return setPos(null);
    const at: [number, number] = [r.lon, r.lat];
    const update = () => {
      const p = map.project(at);
      setPos({ x: p.x, y: p.y });
    };
    update();
    map.on('move', update);
    return () => void map.off('move', update);
  }, [r]);

  if (!r || !ds) return null;
  const close = () => useUI.setState({ selectedProperty: null });
  const rows: [string, string][] = [];
  if (r.categoria) rows.push(['Categoria', r.categoria.charAt(0) + r.categoria.slice(1).toLowerCase()]);
  else rows.push(['Categoria', `${categoryLabel(r.cat)} (não informada)`]);
  if (r.economias != null) rows.push(['Economias', fmtInt(r.economias)]);
  if (r.situacao) rows.push(['Situação da ligação', r.situacao]);
  if (r.consumo != null) rows.push([`Consumo${r.competencia ? ` ${fmtComp(r.competencia)}` : ''}`, `${fmtNum(r.consumo)} m³`]);
  if (r.faturamento != null) rows.push([`Faturamento${r.competencia ? ` ${fmtComp(r.competencia)}` : ''}`, fmtMoney(r.faturamento)]);
  if (r.consumo == null && r.competencia) rows.push(['Competência', fmtComp(r.competencia)]);
  rows.push(['Coordenadas', r.lat != null ? `${r.lat.toFixed(6)}, ${r.lon!.toFixed(6)}` : 'sem coordenada válida']);
  for (const [k, v] of Object.entries(r.extra ?? {})) rows.push([k, v]);

  const style = pos ? { left: pos.x, top: pos.y } : { left: '50%', top: 360 };
  const below = !!pos && pos.y < 400; // not enough room above the point
  return (
    <section ref={drag.ref} className={`${ui.panel} ${s.card}`} data-below={below} aria-label={`Matrícula ${r.matricula}`} onKeyDown={(e) => e.key === 'Escape' && close()}
      style={{ ...style, zIndex: drag.style.zIndex, transform: `${below ? 'translate(-50%, 18px)' : 'translate(-50%, calc(-100% - 18px))'} ${drag.style.transform}` }}>
      <div className={ui.panelHeader} style={{ borderBottom: 'none', paddingBottom: 4, ...drag.handle.style }} onPointerDown={drag.handle.onPointerDown}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 className={ui.panelTitle}>Matrícula {r.matricula}</h2>
          <div className={ui.faint}>
            {ds.name}
            {ds.source === 'exemplo' && ' · dados fictícios'}
          </div>
        </div>
        <button
          className={ui.iconBtn}
          onClick={() => navigator.clipboard?.writeText(r.matricula).then(() => toast('Matrícula copiada.'))}
          aria-label="Copiar matrícula"
          title="Copiar matrícula"
        >
          <Copy size={16} />
        </button>
        <button className={ui.iconBtn} onClick={close} aria-label="Fechar ficha" autoFocus>
          <X size={18} />
        </button>
      </div>
      <div className={s.cardBody}>
        {rows.map(([k, v]) => (
          <div key={k} className={s.kv}>
            <span>{k}</span>
            <span>{v}</span>
          </div>
        ))}
      </div>
      {r.lat != null && r.lon != null && <ConsumerCondition lon={r.lon} lat={r.lat} />}
      {ds?.remote && sel && <FacadeSection datasetId={sel.datasetId} matricula={sel.matricula} />}
      <div style={{ height: 12 }} />
    </section>
  );
}
