import { useEffect, useState } from 'react';
import { FileUp, LoaderCircle } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import w from './water.module.scss';
import { api } from '../lib/api';
import { mapRef } from '../map/controller';
import { toast, useUI } from '../store';
import { useWater, type WaterLayer } from './store';

function Toggle({ layer, label }: { layer: WaterLayer; label: string }) {
  const on = useWater((x) => x.layers[layer].visible);
  return (
    <label className={ui.row} style={{ gap: 8, fontSize: 14 }}>
      <input type="checkbox" checked={on} onChange={() => useWater.getState().toggle(layer)} /> {label}
    </label>
  );
}

interface Muni { name: string; uf: string; wells: number }

export function Groundwater() {
  const [munis, setMunis] = useState<Muni[] | null>(null);
  const [mun, setMun] = useState('');
  const [totals, setTotals] = useState<{ origin: string; uf: string | null; count: number; synthetic: boolean; coverage: string }[] | null>(null);
  const [found, setFound] = useState<{ total: number; items: { id: string; name: string | null; depth_m: number | null; situation: string | null; lon: number; lat: number; origin: string }[] } | null>(null);
  useEffect(() => {
    api<Muni[]>('/ground/municipalities').then(setMunis, () => setMunis([]));
    api<typeof totals>('/ground/summary').then(setTotals, () => setTotals(null));
  }, []);
  useEffect(() => {
    if (!mun) return setFound(null);
    api<typeof found>(`/ground/wells?municipality=${encodeURIComponent(mun)}&limit=300`).then(setFound, () => setFound(null));
  }, [mun]);
  const fit = () => {
    const it = found?.items ?? [];
    if (!it.length) return;
    const xs = it.map((i) => i.lon), ys = it.map((i) => i.lat);
    mapRef.map?.fitBounds([[Math.min(...xs) - 0.02, Math.min(...ys) - 0.02], [Math.max(...xs) + 0.02, Math.max(...ys) + 0.02]], { padding: 40, maxZoom: 13 });
    useWater.getState().toggle('wells', true);
  };
  return (
    <>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Águas subterrâneas <span className={ui.faint}>SGB</span></h3>
        <Toggle layer="units" label="Domínios hidrogeológicos (SGB)" />
        <Toggle layer="wells" label="Poços (SIAGAS, RIMAS e cadastro próprio)" />
        <div className={w.legend}>
          <span><i style={{ background: '#a16207' }} /> SIAGAS</span>
          <span><i style={{ background: '#f97316' }} /> RIMAS (monitoramento)</span>
          <span><i style={{ background: '#22d3ee' }} /> Cadastro próprio</span>
        </div>
        {totals && (
          <table className={ui.table} style={{ fontSize: 12 }}>
            <thead><tr><th>Origem</th><th>UF</th><th style={{ textAlign: 'right' }}>Poços</th><th>Cobertura</th></tr></thead>
            <tbody>{totals.map((t) => <tr key={t.origin + t.uf}><td>{t.origin.toUpperCase()}{t.synthetic ? ' (demonstrativo)' : ''}</td><td>{t.uf ?? '—'}</td><td style={{ textAlign: 'right' }}>{t.count.toLocaleString('pt-BR')}</td><td>{t.coverage}</td></tr>)}</tbody>
          </table>
        )}
        <p className={w.small}>SIAGAS carregado no retângulo do Maranhão: MA completo (17.391, igual à contagem do serviço do SGB); estados vizinhos só na parte que cai no retângulo. A camada pública do RIMAS no geoportal do SGB tem 63 poços (BA e MG), nenhum no MA. Dados do SIAGAS são observados uma vez, no cadastro do poço; não são monitoramento.</p>
        <p className={w.small}>Os poços aparecem a partir do zoom 7. Situação "equipado" ou "abandonado" é a do cadastro: não indica que o poço opera hoje. Clique num domínio para registrar o balanço.</p>
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Filtrar por município</h3>
        <select className={ui.select} value={mun} onChange={(e) => setMun(e.target.value)} aria-label="Município">
          <option value="">Escolha…</option>
          {(munis ?? []).map((m) => <option key={`${m.name}${m.uf}`} value={m.name}>{m.name} — {m.uf} ({m.wells})</option>)}
        </select>
        {found && (
          <>
            <span className={ui.faint}>{found.total} poço(s) · {found.items.filter((i) => i.depth_m).length} com profundidade</span>
            <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={fit}>Ver no mapa</button>
            <div className={w.rows} style={{ maxHeight: 220, overflow: 'auto' }}>
              {found.items.slice(0, 60).map((i) => (
                <button key={i.id} onClick={() => (useWater.setState({ selection: { kind: 'well', id: i.id } }), mapRef.map?.flyTo({ center: [i.lon, i.lat], zoom: 13 }))}>
                  <span>{i.name || i.id}<br /><span className={ui.faint}>{i.depth_m ? `${i.depth_m} m` : 'sem profundidade'} · {i.situation || 'situação não informada'}</span></span>
                </button>
              ))}
            </div>
          </>
        )}
      </div>
      <div className={s.section}>
        <h3 className={s.sectionTitle}>Poços da concessionária</h3>
        <p className={w.small}>Poços operados, com capacidade, profundidade e níveis de cada um, são importados em Dados › Recursos Hídricos (modelo de arquivo disponível lá).</p>
        <button className={`${ui.btn} ${ui.sm}`} style={{ alignSelf: 'flex-start' }} onClick={() => useUI.setState({ page: 'dados' })}><FileUp size={15} /> Importar em Dados</button>
      </div>
    </>
  );
}
