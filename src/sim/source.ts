/** Text of the source panel → values of the contract. */
export const n = (x: string) => Number(x.trim().replace(',', '.'));
/** "110:0; 120:40" → [[110, 0], [120, 40]] */
export function parseCurve(text: string): [number, number][] {
  const pts = text.split(';').filter((p) => p.trim()).map((p) => p.split(':').map(n));
  if (pts.length < 2 || pts.some((p) => p.length !== 2 || p.some((v) => !Number.isFinite(v)))) throw new Error('Curva: use cota:volume separados por ponto e vírgula, por exemplo 110:0; 120:40.');
  return pts as [number, number][];
}
/** One constant value, or one for each day separated by spaces, semicolons or lines. */
export function parseDaily(text: string): number[] {
  const xs = text.split(/[\s;]+/).filter(Boolean).map(n);
  if (!xs.length || xs.some((v) => !Number.isFinite(v) || v < 0)) throw new Error('Use um valor ou um valor por dia, separados por espaço ou ponto e vírgula.');
  return xs;
}
