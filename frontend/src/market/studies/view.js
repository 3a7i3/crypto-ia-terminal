// Gestes et axes du graphique commun : calcul pur, sans DOM, testé à part (MarketChartView.test.ts).
export const LEAST = 8,
  MOST = 600,
  DAY = 86400000;
const clamp = (x, a, b) => Math.min(Math.max(x, a), b);

/** Fenêtre réelle : au moins 8 bougies, au plus tout l'historique chargé ; une série courte reste calée à droite. */
export function settle(view, count) {
  const total = Math.max(count, 12),
    span = clamp(view.span, Math.min(LEAST, total), Math.min(MOST, total)),
    right = view.right === null ? count : clamp(view.right, Math.min(span, count), count);
  return { span, right, left: right - span, following: right >= count - 1e-6 };
}
const hold = (span, right, count) => {
  const seen = settle({ span, right }, count);
  return { span: seen.span, right: seen.following ? null : seen.right };
};
/** `bars` > 0 : vers le passé. */
export const panned = (view, bars, count) => {
  const seen = settle(view, count);
  return hold(seen.span, seen.right - bars, count);
};
/** Élargit les bougies de `factor` ; la bougie à `ratio` (0 à gauche, 1 à droite) suit le doigt, déplacé de `shift` bougies. */
export function widened(view, factor, ratio, shift, count) {
  const seen = settle(view, count),
    { span } = settle({ span: seen.span / factor, right: null }, count),
    anchor = seen.left + ratio * seen.span;
  return hold(span, anchor + (1 - ratio) * span - shift, count);
}
/** Échelle des prix : `factor` > 1 agrandit ; le prix à la hauteur `at` (0 en haut, 1 en bas) ne bouge pas. */
export function squeezed({ lo, hi }, factor, at) {
  const size = (hi - lo) / clamp(factor, 0.02, 50),
    aimed = hi - at * (hi - lo);
  return { hi: aimed + at * size, lo: aimed - (1 - at) * size };
}
/** Sens d'un geste à deux doigts, choisi une fois l'écart assez grand : presque droit, un seul axe bouge. */
export function pinchAxis(from, to) {
  const x = Math.abs(to.dx - from.dx),
    y = Math.abs(to.dy - from.dy);
  if (Math.max(x, y) < 9) return null;
  return x > 1.8 * y ? "time" : y > 1.8 * x ? "price" : "both";
}
/** Doigts presque alignés sur l'autre axe : l'écart de départ est trop petit pour servir de diviseur. */
export const spreadRatio = (from, to) => (from >= 56 ? Math.max(to, 12) / from : Math.exp((to - from) / 110));

const iso = (ms) => new Date(ms).toISOString();
export const dayOf = (ms) => iso(ms).slice(8, 10) + "/" + iso(ms).slice(5, 7);
const clock = (ms) => iso(ms).slice(11, 16);
/** Réticule : date entière, avec l'année. Toujours UTC. */
export const fullDate = (ms) => dayOf(ms) + "/" + iso(ms).slice(0, 4) + " " + clock(ms);
/** Intervalle UTC ; les deux dates quand il passe minuit. Une fin à 00:00 pile appartient encore à la veille, mais se date. */
export const spanText = (from, to) =>
  dayOf(from) + " " + clock(from) + " – " + (dayOf(to) === dayOf(from) ? "" : dayOf(to) + " ") + clock(to) + " UTC";

const STEPS = [1, 5, 10, 15, 30, 60, 120, 180, 240, 360, 720, 1440, 2880, 5760, 11520, 23040].map((m) => m * 60000);
/** Repères aux heures UTC rondes. Chaque minuit est gardé avec sa date ; sans minuit, la date est au début. */
export function timeTicks(from, to, pxPerMs, step) {
  if (!(to > from) || !(pxPerMs > 0)) return [];
  const every = STEPS.find((s) => s >= step && s * pxPerMs >= 58) ?? STEPS.at(-1),
    days = Math.max(1, Math.ceil(46 / (DAY * pxPerMs))),
    out = [];
  for (let at = Math.ceil(from / DAY) * DAY; at < to; at += DAY)
    out.push({ at, label: Math.round(at / DAY) % days ? "" : dayOf(at), midnight: true });
  if (!out.length) out.push({ at: from, label: dayOf(from), midnight: false });
  if (every < DAY)
    for (let at = Math.ceil(from / every) * every; at < to; at += every)
      if (out.every((t) => t.at !== at && Math.abs(t.at - at) * pxPerMs >= 44)) out.push({ at, label: clock(at), midnight: false });
  return out.sort((a, b) => a.at - b.at);
}

/** Noms posés près des mèches, du plus important au moins important ; un nom qui en toucherait un autre n'est pas écrit. */
export function placeTags(items, { width, height }, most = 7) {
  const held = [];
  for (const { item, index } of items.map((item, index) => ({ item, index })).sort((a, b) => b.item.size - a.item.size)) {
    if (held.length >= most) break;
    const w = item.text.length * 7 + 12,
      h = 17,
      x = clamp(item.x - w / 2, 2, width - w - 2),
      // Au-dessus d'une bougie qui monte, en dessous d'une qui baisse ; l'autre côté si la place manque ou touche une bougie.
      spots = item.up ? [item.top - h - 5, item.bottom + 5] : [item.bottom + 5, item.top - h - 5];
    const free = (y) =>
      y >= 2 &&
      y + h <= height - 2 &&
      held.every((o) => x + w + 6 < o.x || o.x + o.w + 6 < x || y + h + 4 < o.y || o.y + o.h + 4 < y) &&
      items.every((o) => o.x < x - 2 || o.x > x + w + 2 || y + h < o.top - 1 || y > o.bottom + 1);
    const y = spots.find(free);
    if (y !== undefined) held.push({ x, y, w, h, text: item.text, index });
  }
  return held;
}
