/** Fenêtre visible du graphique, en numéros de bougie absolus : une mise à jour ne déplace pas la vue. */
export const DEFAULT_BARS = 60, MIN_BARS = 15, MAX_BARS = 240;
/** `end` = numéro qui suit la dernière bougie visible ; `null` : la vue suit la plus récente. */
export interface View { count: number; end: number | null }
export interface Extent { first: number; end: number }

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

export function resolve(view: View, extent: Extent): { start: number; end: number; count: number } {
  const total = extent.end - extent.first;
  const count = clamp(Math.round(view.count), Math.min(MIN_BARS, total), Math.min(MAX_BARS, total));
  const end = view.end === null ? extent.end : clamp(Math.round(view.end), extent.first + count, extent.end);
  return { start: end - count, end, count };
}
const settle = (count: number, end: number, extent: Extent): View => {
  const seen = resolve({ count, end }, extent);
  return { count: seen.count, end: seen.end === extent.end ? null : seen.end };
};
/** Déplacement en bougies : positif vers le récent. */
export function pan(view: View, bars: number, extent: Extent): View {
  const seen = resolve(view, extent);
  return settle(seen.count, seen.end + bars, extent);
}
/** `factor` > 1 montre plus de bougies ; `anchor` (0 à gauche, 1 à droite) reste sous le doigt. */
export function zoom(view: View, factor: number, anchor: number, extent: Extent): View {
  const seen = resolve(view, extent);
  const { count } = resolve({ count: seen.count * factor, end: null }, extent);
  return settle(count, seen.end + (count - seen.count) * (1 - clamp(anchor, 0, 1)), extent);
}
/** Vue minimale déplacée pour contenir une bougie donnée. */
export function reveal(view: View, bar: number, extent: Extent): View {
  const seen = resolve(view, extent);
  return bar < seen.start ? pan(view, bar - seen.start, extent) : bar >= seen.end ? pan(view, bar + 1 - seen.end, extent) : view;
}
