/** Mise en forme seulement : aucune valeur n'est recalculée ici. */
const NBSP = "\u00a0";
const MINUS = "\u2212";

/** Groupe les milliers d'un nombre décimal en gardant toutes ses décimales natives. */
export function nativeDecimal(value: string): string {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value);
  if (!match) return value;
  const [, sign, whole, fraction] = match;
  return (sign ? MINUS : "") + whole.replace(/\B(?=(\d{3})+$)/g, NBSP) + (fraction ? "," + fraction : "");
}
const fixed = (value: number, digits: number) => nativeDecimal(Math.abs(value).toFixed(digits));
export const multiple = (value: number) => "×" + fixed(value, 1);
/** Un écart qui s'arrondit à zéro n'a pas de signe. */
export function signedPct(value: number, digits = 2): string {
  const text = fixed(value, digits);
  return (/[1-9]/.test(text) ? (value > 0 ? "+" : MINUS) : "") + text + NBSP + "%";
}
/** Montant abrégé en milliers ou millions ; la valeur exacte reste dans l'infobulle. */
export function shortAmount(value: number): string {
  const size = Math.abs(value);
  const [scaled, unit] = size >= 999_500 ? [size / 1e6, NBSP + "M"] : size >= 1000 ? [size / 1e3, NBSP + "k"] : [size, ""];
  const digits = scaled >= 100 || Number.isInteger(Number(scaled.toFixed(1))) ? 0 : 1;
  return (value < 0 ? MINUS : "") + fixed(scaled, digits) + unit;
}
export const signedAmount = (value: number) => (value > 0 ? "+" : "") + shortAmount(value);
export const pairLabel = (symbol: string) => symbol.replace("_", "/");
export const baseOf = (symbol: string) => symbol.split("_")[0];
export const utcTime = (ms: number) => new Date(ms).toISOString().slice(11, 16);
export const plural = (count: number, one: string, many: string) => `${count}${NBSP}${count > 1 ? many : one}`;
