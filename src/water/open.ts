import { mapRef } from '../map/controller';
import { useUI } from '../store';
import { useWater, type WaterTab } from './store';

/** The Açude Pedras Brancas and Quixadá as the first view of the monitoring; navigation is never limited. */
const QUIXADA: [[number, number], [number, number]] = [[-39.25, -5.25], [-38.85, -4.9]];

/** Opens Análises Integradas › Monitoramento (the former Águas panel). */
export function openAguas(close: boolean, tab?: WaterTab) {
  useUI.setState({ page: 'mapa', panel: close ? null : 'analise', analysisTab: 'monitoramento' });
  if (tab) useWater.setState({ tab });
  if (!close) mapRef.map?.fitBounds(QUIXADA, { padding: { top: 60, bottom: 60, left: 480, right: 60 }, duration: 800 });
}
