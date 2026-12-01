import { useState } from 'react';
import { Hash, Hexagon, LoaderCircle, MapPin, Navigation, Search, X } from 'lucide-react';
import s from '../App.module.scss';
import ui from '../styles/ui.module.scss';
import { selectZone, toast, useUI, useWorkspace } from '../store';
import { fitGeometry, flyTo, placeMarker } from '../map/controller';
import { api } from '../lib/api';
import type { PropertyRecord } from '../types';

interface Result {
  group: 'Coordenada' | 'Zonas' | 'Matrículas' | 'Endereços';
  title: string;
  sub?: string;
  go: () => void;
}

const COORD = /^\s*(-?\d{1,3}(?:\.\d+)?)\s*[,;\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*$/;
const COORD_BR = /^\s*(-?\d{1,3}(?:,\d+)?)\s*;\s*(-?\d{1,3}(?:,\d+)?)\s*$/;

export function SearchBox() {
  const [q, setQ] = useState('');
  const [results, setResults] = useState<Result[] | null>(null);
  const [busy, setBusy] = useState(false);

  async function run() {
    const text = q.trim();
    if (!text) return;
    const out: Result[] = [];
    const m = COORD.exec(text) ?? COORD_BR.exec(text);
    if (m) {
      const lat = Number(m[1].replace(',', '.'));
      const lon = Number(m[2].replace(',', '.'));
      if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180)
        out.push({ group: 'Coordenada', title: `${lat}, ${lon}`, sub: 'Latitude, longitude (WGS84)', go: () => flyTo([lon, lat], 17, true) });
    }
    const { zones, datasets } = useWorkspace.getState();
    const low = text.toLowerCase();
    for (const z of zones.filter((z) => z.name.toLowerCase().includes(low)).slice(0, 4))
      out.push({
        group: 'Zonas',
        title: z.name,
        go: () => {
          selectZone(z.id);
          fitGeometry(z.geometry);
        },
      });
    const hits: { dsId: string; r: PropertyRecord }[] = [];
    for (const ds of datasets)
      for (const r of ds.records) if (hits.length < 6 && r.matricula.toLowerCase().startsWith(low)) hits.push({ dsId: ds.id, r });
    if (datasets.some((d) => d.remote)) {
      try {
        // bases in PostGIS: indexed prefix search on the server
        const res = await api<{ items: (PropertyRecord & { datasetId: string })[] }>(`/properties?q=${encodeURIComponent(text)}&limit=6`);
        for (const { datasetId, ...r } of res.items) hits.push({ dsId: datasetId, r });
      } catch {
        toast('Pesquisa de matrículas no servidor indisponível.', 'erro');
      }
    }
    for (const { dsId, r } of hits.slice(0, 6)) {
      const ds = datasets.find((d) => d.id === dsId);
      if (!ds) continue;
      out.push({
        group: 'Matrículas',
        title: r.matricula,
        sub: `${ds.name}${r.lat == null ? ' · sem coordenada' : ''}`,
        go: () => {
          if (r.lat != null && r.lon != null) flyTo([r.lon, r.lat], 18);
          if (!ds.visible) useWorkspace.getState().updateDataset(ds.id, { visible: true });
          useUI.setState({ selectedProperty: { datasetId: ds.id, matricula: r.matricula }, page: 'mapa' });
        },
      });
    }
    setResults(out);
    if (m) return;
    setBusy(true);
    try {
      const url = `https://nominatim.openstreetmap.org/search?format=jsonv2&limit=6&accept-language=pt-BR&q=${encodeURIComponent(text)}`;
      const res = await fetch(url);
      if (!res.ok) throw new Error(String(res.status));
      const data = (await res.json()) as { display_name: string; lat: string; lon: string; boundingbox: string[]; type: string }[];
      for (const d of data) {
        const [s1, n1, w1, e1] = d.boundingbox.map(Number);
        const [first, ...rest] = d.display_name.split(', ');
        out.push({
          group: 'Endereços',
          title: first,
          sub: rest.join(', '),
          go: () => {
            fitGeometry({ type: 'Polygon', coordinates: [[[w1, s1], [e1, s1], [e1, n1], [w1, n1], [w1, s1]]] }, 17);
            placeMarker([+d.lon, +d.lat]);
          },
        });
      }
      setResults([...out]);
    } catch {
      toast('Pesquisa de endereços indisponível no momento (sem conexão com o serviço).', 'erro');
    } finally {
      setBusy(false);
    }
  }

  const groups = [...new Set(results?.map((r) => r.group))];
  return (
    <div className={s.search}>
      <form
        className={s.searchBox}
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          run();
        }}
      >
        {busy ? <LoaderCircle size={19} className="spin" /> : <Search size={19} />}
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === 'Escape' && setResults(null)}
          placeholder="Pesquisar endereço, matrícula ou coordenada"
          aria-label="Pesquisar endereço, matrícula ou coordenada"
        />
        {q && (
          <button
            type="button"
            className={ui.iconBtn}
            onClick={() => {
              setQ('');
              setResults(null);
            }}
            aria-label="Limpar pesquisa"
          >
            <X size={16} />
          </button>
        )}
      </form>
      {results && (
        <div className={s.results}>
          {!results.length && !busy && <div className={ui.empty}>Nenhum resultado. Pressione Enter para pesquisar.</div>}
          {groups.map((g) => (
            <div key={g}>
              <div className={s.resultGroup}>{g}</div>
              {results
                .filter((r) => r.group === g)
                .map((r, i) => (
                  <button
                    key={i}
                    onClick={() => {
                      r.go();
                      setResults(null);
                    }}
                  >
                    {{ Coordenada: <Navigation size={16} />, Zonas: <Hexagon size={16} />, Matrículas: <Hash size={16} />, Endereços: <MapPin size={16} /> }[g]}
                    <span>
                      <div style={{ fontWeight: 600 }}>{r.title}</div>
                      {r.sub && <div className={ui.faint}>{r.sub}</div>}
                    </span>
                  </button>
                ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
