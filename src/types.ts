import type { FeatureCollection, Polygon } from 'geojson';
import type { CategoryKey } from './lib/categories';

export interface Zone {
  id: string;
  name: string;
  color: string;
  geometry: Polygon;
  visible: boolean;
  version: number;
  createdAt: string;
  updatedAt: string;
  /** server revision this copy is based on (absent: never confirmed by the server) */
  rev?: number;
  /** changed in this browser and not yet confirmed by the server */
  dirty?: boolean;
}

/** A deletion made in this browser, kept until the server confirms it (survives reloads and offline periods). */
export interface PendingDelete {
  kind: 'zone' | 'dataset' | 'layer';
  id: string;
  name: string;
  /** zones: the revision that was deleted, so a newer server edit is not discarded */
  rev?: number;
}

export interface PropertyRecord {
  matricula: string;
  lat: number | null;
  lon: number | null;
  cat: CategoryKey;
  categoria?: string;
  economias?: number;
  situacao?: string;
  consumo?: number;
  faturamento?: number;
  competencia?: string;
  extra?: Record<string, string>;
}

export interface Dataset {
  id: string;
  name: string;
  source: 'arquivo' | 'api' | 'exemplo' | 'postgresql';
  origin?: string;
  importedAt: string;
  updatedAt: string;
  records: PropertyRecord[];
  visible: boolean;
  opacity: number;
  colorMode: 'categoria' | 'unica';
  color: string;
  scope: 'mapa' | 'zonas';
  /** points grouped into counted circles when zoomed out (default), or always drawn one by one */
  display?: 'agrupar' | 'pontos';
  /** Set when the records live in the YbyGIS server (PostGIS); `records` is then empty in the browser. */
  remote?: { count: number; noGeo: number; rev: number };
  /** hash of the records as first uploaded (server bases), to recognise the same base from another origin */
  fingerprint?: string | null;
}

export interface GeoLayer {
  id: string;
  name: string;
  data: FeatureCollection;
  visible: boolean;
  opacity: number;
  color: string;
  /** stored in the server */
  remote?: boolean;
}

export interface MapViewState {
  center: [number, number];
  zoom: number;
}

export type Tool =
  | 'selecionar'
  | 'desenhar'
  | 'poligono'
  | 'retangulo'
  | 'circulo'
  | 'medir-distancia'
  | 'medir-area'
  | 'editar';

/** Zone indicators computed by the server over every base (same rules as zoneStats). */
export interface ServerZoneStats {
  total: number;
  byCat: Record<string, number>;
  economias: number | null;
  consumo: { value: number; competencia?: string; mixed: boolean } | null;
  faturamento: { value: number; competencia?: string; mixed: boolean } | null;
}

export interface CbersScene {
  id: string;
  datetime: string | null;
  bbox: [number, number, number, number];
  geometry: import('geojson').Polygon;
  cloudCover: number | null;
  thumbnail?: string;
  sizeBytes?: number;
  collection: string;
  platform: string;
  instrument: string;
  gsd: number;
  product: string;
  source: string;
}
