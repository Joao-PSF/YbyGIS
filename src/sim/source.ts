/** Text of the source panel → values of the contract. */
export const n = (x: string) => Number(x.trim().replace(',', '.'));
/** "110:0; 120:40" → [[110, 0], [120, 40]] */
export function parseCurve(text: string, format = 'cota:volume, por exemplo 110:0; 120:40'): [number, number][] {
  const pts = text.split(';').filter((p) => p.trim()).map((p) => p.split(':').map(n));
  if (pts.length < 2 || pts.some((p) => p.length !== 2 || p.some((v) => !Number.isFinite(v)))) throw new Error(`Curva: use pontos separados por ponto e vírgula, no formato ${format}.`);
  return pts as [number, number][];
}
/** One constant value, or one for each day separated by spaces, semicolons or lines. */
export function parseDaily(text: string): number[] {
  const xs = text.split(/[\s;]+/).filter(Boolean).map(n);
  if (!xs.length || xs.some((v) => !Number.isFinite(v) || v < 0)) throw new Error('Use um valor ou um valor por dia, separados por espaço ou ponto e vírgula.');
  return xs;
}
/** Like parseDaily, with negative readings allowed and "-" for a day without one. */
export function parseReadings(text: string): (number | null)[] {
  const xs = text.split(/[\s;]+/).filter(Boolean).map((x) => (x === '-' ? null : n(x)));
  if (!xs.length || xs.some((v) => v !== null && !Number.isFinite(v))) throw new Error('Use um valor ou um valor por dia, separados por espaço, e - no dia sem leitura.');
  return xs;
}
/** The text that gives the same series back. */
export const seriesText = (x: { values: (number | null)[] } | null | undefined) => (x?.values ?? []).map((v) => (v === null ? '-' : String(v).replace('.', ','))).join(' ');
/** Empty is "not informed", not zero. */
export function opt(x: string): number | null {
  if (!x.trim()) return null;
  const v = n(x);
  if (!Number.isFinite(v)) throw new Error(`Número inválido: ${x}`);
  return v;
}
/** Which limit of a river intake is the lowest on a day (not why the river is low), in the order of the codes of river_restriction. */
export const RESTRICTION: Record<string, string> = {
  none: 'sem restrição', flow: 'vazão disponível', level: 'nível', pumping: 'capacidade das bombas', no_structure: 'nenhuma estrutura em operação', maintenance: 'manutenção', energy: 'falta de energia', quality: 'qualidade da água',
  other: 'outra parada', licence: 'outorga', rule: 'regra de operação', plant: 'limite da ETA', several: 'mais de um limite igual',
};
