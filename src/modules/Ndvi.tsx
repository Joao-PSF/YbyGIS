import { useEffect, useRef, useState } from 'react';
import { Leaf, LoaderCircle } from 'lucide-react';
import { bbox } from '@turf/turf';
import type { ImageSource } from 'maplibre-gl';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { api } from '../lib/api';
import { fmtNum } from '../lib/geo';
import { fitGeometry, mapRef } from '../map/controller';
import { useUI } from '../store';
import type { Zone } from '../types';

interface Ndvi {
  scene: string; date: string; coverage: { clear: number; cloud: number; noData: number };
  stats: { mean: number; p10: number; median: number; p90: number } | null;
  classes: { label: string; share: number }[]; image: string; coordinates: [number, number][]; method: string; source: string;
}
const pct = (v: number) => `${fmtNum(v * 100, v < 0.1 ? 1 : 0)}%`;

function overlay(r: Ndvi | null) {
  const map = mapRef.map;
  if (!map) return;
  if (map.getLayer('ndvi')) map.removeLayer('ndvi');
  if (map.getSource('ndvi')) map.removeSource('ndvi');
  if (!r) return;
  map.addSource('ndvi', { type: 'image', url: r.image, coordinates: r.coordinates as ImageSource['coordinates'] });
  map.addLayer({ id: 'ndvi', type: 'raster', source: 'ndvi', paint: { 'raster-opacity': 0.85, 'raster-resampling': 'nearest' } });
}

/** NDVI of the zone from CBERS-4A MUX red + near-infrared (surface reflectance); never from the RGB WPM product. */
export function ZoneNdvi({ zone }: { zone: Zone }) {
  const server = useUI((u) => u.server);
  const [st, setSt] = useState<{ busy?: boolean; r?: Ndvi; scenes?: { id: string; date: string }[]; error?: string }>({});
  const seq = useRef(0); // only the latest request may update the panel (a slow, older one can finish after it)
  const box = () => bbox(zone.geometry).map((v) => Math.round(v * 1e4) / 1e4).join(',');
  useEffect(() => {
    setSt({});
    return () => {
      seq.current++;
      overlay(null);
    };
  }, [zone.id, zone.version]);
  if (server !== 'online') return null;
  async function run(scene?: string) {
    const me = ++seq.current;
    setSt((x) => ({ ...x, busy: true, error: undefined }));
    try {
      // the scene list is optional: if the catalogue fails on it, the result still shows with its own scene only
      const list = st.scenes ? Promise.resolve(st.scenes) : api<{ scenes: { id: string; date: string }[] }>(`/cbers/ndvi/scenes?bbox=${box()}`).then((x) => x.scenes, () => undefined);
      const r = await api<Ndvi>('/cbers/ndvi', { method: 'POST', json: { geometry: zone.geometry, scene } });
      const scenes = await list;
      if (me !== seq.current) return;
      overlay(r);
      fitGeometry(zone.geometry);
      setSt({ r, scenes });
    } catch (e) {
      if (me === seq.current) setSt((x) => ({ ...x, busy: false, error: (e as Error).message }));
    }
  }
  const r = st.r;
  return (
    <div className={s.section}>
      <h3 className={s.sectionTitle}>
        NDVI <span className={ui.faint}>CBERS-4A · MUX 16 m · vermelho + infravermelho</span>
      </h3>
      {st.error && <div className={`${ui.notice} ${ui.warn}`}>{st.error}</div>}
      {!r ? (
        <button className={`${ui.btn} ${ui.sm}`} onClick={() => run()} disabled={st.busy} style={{ alignSelf: 'flex-start' }}>
          {st.busy ? <LoaderCircle size={15} className="spin" /> : <Leaf size={15} />} Calcular NDVI (cena mais recente)
        </button>
      ) : (
        <>
          <select className={ui.select} value={r.scene} disabled={st.busy} onChange={(e) => run(e.target.value)} aria-label="Cena MUX">
            {(st.scenes ?? [{ id: r.scene, date: r.date }]).map((x) => <option key={x.id} value={x.id}>{x.date.split('-').reverse().join('/')} — {x.id}</option>)}
          </select>
          <div className={s.kv}><span>Pixels da zona sem nuvem</span><span>{pct(r.coverage.clear)} (nuvem {pct(r.coverage.cloud)}, sem dado {pct(r.coverage.noData)})</span></div>
          {r.stats && r.coverage.clear >= 0.2 ? (
            <>
              <div className={s.kv}><span>NDVI mediano</span><span>{fmtNum(r.stats.median, 2)} (P10 {fmtNum(r.stats.p10, 2)} · P90 {fmtNum(r.stats.p90, 2)})</span></div>
              <span className={ui.faint}>Classes, em % dos pixels sem nuvem:</span>
              {r.classes.map((c) => <div key={c.label} className={s.kv}><span>{c.label}</span><span>{pct(c.share)}</span></div>)}
            </>
          ) : (
            <div className={`${ui.notice} ${ui.warn}`}>Menos de 20% da zona sem nuvem nesta cena: escolha outra data.</div>
          )}
          <span className={ui.faint} style={{ fontSize: 12 }}>{r.method} Fonte: {r.source}.</span>
          <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => (overlay(null), setSt({ scenes: st.scenes }))}>Remover do mapa</button>
        </>
      )}
    </div>
  );
}
