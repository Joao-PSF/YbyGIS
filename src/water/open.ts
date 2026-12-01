import { mapRef } from '../map/controller';
import { useUI } from '../store';
import { useWater, type WaterTab } from './store';

/** Maranhão as the first view of the monitoring; navigation beyond the state border is never limited. */
const MARANHAO: [[number, number], [number, number]] = [[-48.76, -10.27], [-41.79, -1.04]];

/** Opens Análises Integradas › Monitoramento (the former Águas panel). */
export function openAguas(close: boolean, tab?: WaterTab) {
  useUI.setState({ page: 'mapa', panel: close ? null : 'analise', analysisTab: 'monitoramento' });
  if (tab) useWater.setState({ tab });
  if (!close) mapRef.map?.fitBounds(MARANHAO, { padding: { top: 60, bottom: 60, left: 480, right: 60 }, duration: 800 });
}
