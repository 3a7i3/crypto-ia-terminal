// EX-MKT-04 · valeurs FICTIVES des deux maquettes validées par Mathieu. Importé par l'entrée de démonstration
// seulement (src/demo/main.tsx) ; `check:no-legacy-proof` vérifie l'absence de ce marqueur en production.
import type { MicroDoc, MicroState, Interval, PerpCandle } from "../market/microContract";
import type { RadarDoc, RadarRow } from "../market/radarContract";
import type { MarketSources } from "../market/sources";

export const MARKET_DEMO_MARKER = "MARKET_DEMO_FIXTURE_NOT_RUNTIME";
const END = Date.UTC(2026, 11, 23, 14, 30);
const at = { observed_ms: END };
const row = (symbol: string, rank: number | null, multiple: number | null, price: string, change: number | null,
  closes: number[], observation: RadarRow["observation"]): RadarRow => ({
  symbol, base: symbol.split("_")[0], quote: "USDT", rank, multiple, price: { value: price, ...at }, change_pct: change,
  volume_usdt: null, usual_usdt: null, median_7d_usdt: null, open: closes[0] ?? null, closes, observation,
  status: rank === null ? "EXCLUDED" : "RANKED", reason: rank === null ? "FEED_INTERRUPTED" : null,
  lead: null, venues: [], left_out: [], positions: null,
});
export const RADAR_DEMO: RadarDoc = {
  schema: "market-radar/4", product: "PERP",
  window: { start_ms: END - 15 * 60_000, end_ms: END, minutes: 15 }, reference_windows: 672, same_hour_windows: 63, generated_ms: END,
  coverage: { contracts: 5, read: 4, ranked: 4, unclassified: 0 }, venues: [],
  rows: [
    row("SOL_USDT", 1, 4.8, "142.60", 2.1, [139.72, 139.95, 139.81, 140.12, 140.05, 140.55, 140.98, 140.86, 141.12, 141.45, 141.38, 141.62, 141.95, 141.88, 142.6], { kind: "large_trades", side: "buy", count: 3 }),
    row("BTC_USDT", 2, 3.2, "50250.0", 0.04, [50231, 50238, 50226, 50240, 50229, 50222, 50234, 50229, 50243, 50252, 50236, 50242, 50230, 50244, 50250], { kind: "aggressor_share", side: "buy", pct: 60 }),
    row("ETH_USDT", 3, 2.6, "2840.50", -1.2, [2874, 2869.5, 2871, 2864, 2860.5, 2861.5, 2858, 2861, 2856, 2853, 2854, 2848, 2846, 2843, 2840.5], { kind: "large_trades", side: "sell", count: 4 }),
    row("DOGE_USDT", 4, 1.7, "0.1452", -0.48, [0.1459, 0.14578, 0.14582, 0.14562, 0.14565, 0.14552, 0.1455, 0.14556, 0.14544, 0.14536, 0.1454, 0.14532, 0.1453, 0.14522, 0.1452], { kind: "aggressor_share", side: "sell", pct: 68 }),
    row("SUI_USDT", null, null, "2.18", null, [], null),
  ],
};

// Ordonnées relevées sur la maquette : ouverture, clôture, haut, bas (écart à 50 000) puis hauteur du volume.
const SHAPE = `331 300 349 272 17|302 316 319 285 11|317 338 371 314 13|338 292 350 252 27|294 221 312 203 34|221 191 230 166 35|191 205 242 160 20
205 181 215 173 16|175 133 189 117 16|153 132 160 119 18|132 148 155 130 14|148 107 158 90 37|109 83 111 63 48|83 105 105 66 19|99 143 176 99 41|135 149 163 125 24
145 164 183 123 16|164 187 205 155 17|187 202 221 180 27|200 211 221 197 16|211 201 234 183 22|206 188 218 168 11|188 203 215 179 23|205 231 238 201 16|229 281 305 218 44
281 259 295 252 24|259 291 298 245 26|288 331 347 277 19|330 311 348 288 36|311 322 326 305 23|322 332 340 311 26|331 374 390 321 49|374 387 398 362 62|377 392 420 367 35
392 345 392 320 47|345 324 358 291 27|331 300 339 283 22|301 254 311 241 19|264 245 277 213 25|247 265 266 215 32|258 282 304 254 31|282 264 291 255 22|264 219 277 199 16
219 203 230 169 20|206 247 255 191 36|250 236 288 223 19|236 216 239 206 13|217 239 270 212 16|239 255 281 233 29|254 280 287 248 18|281 264 308 256 17|264 242 282 218 12|243 250 253 225 12`;
const candle = (open_ms: number, o: number, c: number, h: number, l: number, amount: number): PerpCandle =>
  ({ open_ms, open: o, close: c, high: Math.max(h, o, c), low: Math.min(l, o, c), amount_usdt: amount, closed: true });
const MINUTES: Record<Interval, number> = { "1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60 };
const REFERENCE = SHAPE.split(/[|\n]/).map((part, i, all) => {
  const [o, c, h, l, v] = part.split(" ").map(Number);
  return candle(END - (all.length - i) * 5 * 60_000, 50_000 + o, 50_000 + c, 50_000 + h, 50_000 + l, v * 60_000);
});
/** Marche pseudo-aléatoire reproductible, terminée au prix de la démo. */
function walk(seed: number, last: number, minutes: number): PerpCandle[] {
  let state = seed;
  const random = () => { state = (state * 48271) % 2147483647; return state / 2147483647 - 0.5; };
  const size = last * 0.0011 * Math.sqrt(minutes / 5), rows: PerpCandle[] = [];
  let close = last;
  for (let i = 0; i < 53; i++) {
    const open = close + random() * size * 2, wick = () => Math.abs(random()) * size;
    rows.unshift(candle(END - (i + 1) * minutes * 60_000, open, close, Math.max(open, close) + wick(), Math.min(open, close) - wick(), (0.6 + random()) * 2e6));
    close = open;
  }
  return rows;
}
const NONE = { ok: false as const, reason: "seul BTC est illustré dans la démo" };
export function microDemo(symbol: string, interval: Interval): MicroState {
  const card = RADAR_DEMO.rows.find(r => r.symbol === symbol);
  if (!card?.price) return { kind: "unavailable", title: "Paire absente de la démo", detail: "Choisis une des cinq paires du Scanner." };
  const btc = symbol === "BTC_USDT", reference = btc && interval === "5m";
  const doc: MicroDoc = {
    symbol, price: card.price, change_24h_pct: btc ? { ok: true, value: 1.24 } : NONE,
    candles: { ok: true, value: {
      rows: reference ? REFERENCE : walk(MINUTES[interval] * 7919 + symbol.charCodeAt(0), Number(card.price.value), MINUTES[interval]),
      // La maquette place environ 16 bougies par heure : ses repères sont repris tels quels, pour la démo seulement.
      ticks: reference ? [{ index: 8.9, label: "12:00" }, { index: 25.2, label: "13:00" }, { index: 41.5, label: "14:00" }] : undefined,
      aggressorColours: true,
    } },
    flow: btc ? { ok: true, value: { minutes: 15, total_usdt: 10e6, buy_pct: 60, sell_pct: 35, unknown_pct: 5, delta_usdt: 2.5e6, price_change_pct: 0.04 } } : NONE,
    zones: btc ? { ok: true, value: { minutes: 60, rows: [
      { low: 50_380, high: 50_420, volume_usdt: 8.2e6, side: "sell", from_index: reference ? 19.6 : undefined },
      { low: 50_080, high: 50_120, volume_usdt: 6.4e6, side: "buy", from_index: reference ? 3 : undefined },
    ] } } : NONE,
    largeTrades: reference ? { ok: true, value: [{ index: 33, side: "sell", volume_usdt: 2.4e6 }, { index: 13, side: "buy", volume_usdt: 1.2e6 }] } : NONE,
  };
  return { kind: "ready", doc };
}

/** Le scénario « sources indisponibles » de la démo ne montre aucune valeur de repli. */
export function demoSources(scenario: string): MarketSources {
  const missing = { kind: "unavailable" as const, title: "Source simulée indisponible", detail: "Aucune valeur de repli n’est affichée." };
  return {
    marker: MARKET_DEMO_MARKER, demo: true, initialPair: "BTC_USDT",
    useRadar: () => scenario === "missing" ? missing : { kind: "ready", doc: RADAR_DEMO, asOf: END, ...(scenario === "stale" ? { interrupted: "Mise à jour interrompue · dernière lecture 14:30 UTC" } : {}) },
    useMicro: (symbol, interval) => scenario === "missing" ? missing : microDemo(symbol, interval),
    useMarketContext: () => ({ kind: "unavailable", detail: "non illustré dans la démo" }),
    useSignals: () => ({ doc: null, detail: null }),
  };
}
