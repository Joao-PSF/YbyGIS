export const CATEGORIES = [
  { key: 'RESIDENCIAL', label: 'Residencial', color: '#3b82f6' },
  { key: 'COMERCIAL', label: 'Comercial', color: '#a66cf0' },
  { key: 'INDUSTRIAL', label: 'Industrial', color: '#f08a24' },
  { key: 'PUBLICO', label: 'Público', color: '#e8c33a' },
  { key: 'SEM_DEFINICAO', label: 'Sem definição', color: '#8b929c' },
] as const;

export type CategoryKey = (typeof CATEGORIES)[number]['key'];

export const categoryLabel = (k: CategoryKey) => CATEGORIES.find((c) => c.key === k)!.label;

export function normalizeCategory(v?: string): CategoryKey {
  if (!v) return 'SEM_DEFINICAO';
  const s = v.normalize('NFD').replace(/[̀-ͯ]/g, '').trim().toUpperCase();
  if (s.startsWith('RES') || s === 'R') return 'RESIDENCIAL';
  if (s.startsWith('COM') || s === 'C') return 'COMERCIAL';
  if (s.startsWith('IND') || s === 'I') return 'INDUSTRIAL';
  if (s.startsWith('PUB') || s === 'P') return 'PUBLICO';
  return 'SEM_DEFINICAO';
}

export const ZONE_PALETTE = ['#2f7cf6', '#12a37a', '#d9922e', '#a66cf0', '#e05d6f', '#22b8cf', '#c9a227', '#ec6fb0'];
