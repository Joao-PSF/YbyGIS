import type { Dataset, PropertyRecord } from '../types';
import type { CategoryKey } from './categories';

/** Deterministic PRNG so the synthetic base is the same on every machine. */
function mulberry32(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Stable id: every browser generates the same synthetic base, the server must keep one copy. */
export const DEMO_ID = 'exemplo-cohama';

export const DEMO_CENTER: [number, number] = [-44.252, -2.507]; // Cohama, São Luís — MA

export function demoDataset(): Dataset {
  const rnd = mulberry32(2026);
  const pick = <T,>(pairs: [T, number][]) => {
    let x = rnd();
    for (const [v, w] of pairs) if ((x -= w) <= 0) return v;
    return pairs[pairs.length - 1][0];
  };
  const range = (a: number, b: number) => a + (b - a) * rnd();
  const records: PropertyRecord[] = [];
  for (let n = 0; n < 1800; n++) {
    const cat = pick<CategoryKey>([['RESIDENCIAL', 0.726], ['COMERCIAL', 0.181], ['INDUSTRIAL', 0.035], ['PUBLICO', 0.021], ['SEM_DEFINICAO', 0.037]]);
    const consumo = { RESIDENCIAL: range(6, 26), COMERCIAL: range(14, 95), INDUSTRIAL: range(60, 420), PUBLICO: range(30, 220), SEM_DEFINICAO: range(5, 30) }[cat];
    const noCoord = n % 180 === 7; // a few records without location, kept as non-georeferenced
    records.push({
      matricula: `${String(Math.floor(rnd() * 9000) + 1000).padStart(4, '0')}.${String(n + 1000).padStart(4, '0')}`,
      lat: noCoord ? null : +(DEMO_CENTER[1] + range(-0.013, 0.013)).toFixed(6),
      lon: noCoord ? null : +(DEMO_CENTER[0] + range(-0.016, 0.016)).toFixed(6),
      cat,
      categoria: cat === 'SEM_DEFINICAO' ? undefined : cat,
      economias: cat === 'RESIDENCIAL' ? pick([[1, 0.85], [2, 0.11], [3, 0.04]]) : pick([[1, 0.8], [2, 0.15], [4, 0.05]]),
      situacao: pick([['ATIVA', 0.88], ['CORTADA', 0.07], ['SUSPENSA', 0.05]]),
      consumo: +consumo.toFixed(1),
      competencia: '202610',
      extra: { endereco: `Rua ${Math.floor(rnd() * 40) + 1}, ${Math.floor(rnd() * 400) + 1}`, bairro: 'Cohama' },
    });
  }
  const now = new Date().toISOString();
  return {
    id: DEMO_ID,
    name: 'Imóveis — exemplo sintético',
    source: 'exemplo',
    origin: 'Gerado localmente (dados fictícios)',
    importedAt: now,
    updatedAt: now,
    records,
    visible: true,
    opacity: 1,
    colorMode: 'categoria',
    color: '#2f7cf6',
    scope: 'mapa',
  };
}
