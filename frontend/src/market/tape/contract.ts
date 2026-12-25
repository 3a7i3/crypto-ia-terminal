/** EX-MKT-10 · vues calculées par le serveur (docs/contracts/EX_MKT_10_TRANSACTIONS.md). L'écran met en forme, sans recalcul. */
import type { Venue } from "../radarContract";

export const TAPE_URL = "/api/operator/v1/market/tape/";
export const TAPE_INTERVALS = ["1m", "5m", "15m", "1h", "4h"] as const;
export type TapeInterval = (typeof TAPE_INTERVALS)[number];
export const TAPE_INTERVAL_LABEL: Record<TapeInterval, string> = { "1m": "1 min", "5m": "5 min", "15m": "15 min", "1h": "1 h", "4h": "4 h" };
/** Actifs lus en continu : `live`, chaque vue publie la liste exacte. */
export const TAPE_ASSETS = ["BTC", "ETH", "SOL", "XRP", "DOGE", "SUI", "ADA", "TAO", "HYPE", "LINK"].map(asset => `${asset}_USDT`);
export type Source = "ALL" | Venue;

interface Head {
  symbol: string; symbols: string[]; source: Source; sources: Venue[]; listed: Venue[]; reference: Venue;
  /** Dernière minute close prise en compte. */
  until_ms: number; since_ms: number | null; late: boolean; served_ms: number;
}
interface Bars { interval: TapeInterval; step_ms: number; start_ms: number; end_ms: number }
export interface Ohlc { at: number; o: number | null; h: number | null; l: number | null; c: number | null; /** Exchanges non lus sans trou : montants minimums. */ gaps: Venue[] }
/** heure, exchange, prix, montant USDT, achat (1) ou vente (0) */
export type Execution = [number, Venue, number, number, 0 | 1];

export interface LiveDoc {
  symbol: string; source: Source; late: boolean; reference: Venue; written_ms: number; served_ms: number;
  price: { value: number; venue: Venue; at_ms: number } | null; recent: Execution[];
  venues: { venue: Venue; listed: boolean; contract: string | null; trades_ms: number | null; read_ms: number | null; derivatives_ms: number | null }[];
}
export interface FlowWindow { minutes: number; buy: number; sell: number; count: number; price_pct: number | null; rate: number | null; gaps: Venue[] }
export interface MicroBar extends Ohlc { buy: number; sell: number; delta: number; count: number; big: [number, number, number, 0 | 1, Venue] | null }
export interface MicroTape extends Head, Bars {
  bars: MicroBar[]; flow: FlowWindow[]; largest: Execution[];
  zones: { step: number; gaps: Venue[]; rows: { level: number; sell: number; buy: number; share_pct: number }[] };
}
export interface ExecutionsDoc extends Head { start_ms: number; end_ms: number; buy: number; sell: number; count: number; gaps: Venue[]; largest: Execution[] }

/** rang de prix, ventes, achats : le bas du niveau vaut rang × price_step */
export type Level = [number, number, number];
export interface FootBar extends Ohlc {
  buy: number; sell: number; delta: number; max: number; min: number; count: number; cvd: number; vwap: number | null; sigma: number | null;
  poc: number | null; oi_delta: number | null; levels: Level[]; /** rang, côté vente, côté achat */ imbalance: Level[];
}
export interface Readings {
  zones: { bar: number; side: "buy" | "sell"; low: number; high: number; until: number | null }[];
  unfinished: { bar: number; level: number; side: "high" | "low" }[];
  naked_poc: { bar: number; level: number }[];
  absorption: { bar: number; level: number; side: "buyers" | "sellers" }[];
  divergence: { bar: number; delta: "positive" | "negative" }[];
}
export interface Area { poc: number; vah: number; val: number }
export interface Landmark { level: number; why: string[]; distance_pct: number }
export interface FootDoc extends Head, Bars {
  price_step: number; ratio: number; bars: FootBar[]; readings: Readings; profile: [number, number][]; area: Area | null;
  day: { from_ms: number; gaps: Venue[] }; landmarks: { above: Landmark | null; below: Landmark | null }; oi_sources: Venue[];
}
export interface ProfileColumn {
  name: string; start_ms: number; end_ms: number; running: boolean; /** rang, ventes, achats, longueur */ rows: [number, number, number, number][];
  area: Area | null; total: number; delta: number; first_hour: [number, number] | null; high_nodes: number; low_nodes: number; gaps: Venue[];
}
export interface ProfileDoc extends Head { kind: "volume" | "tpo" | "delta"; range: string; price_step: number; columns: ProfileColumn[] }
export interface DerivBar extends Ohlc { oi_usdt: number | null; long_liq: number; short_liq: number; liq_known: boolean }
export interface DerivVenue {
  venue: Venue; read_ms: number | null; price: number | null; oi_usdt: number | null; oi_day_pct: number | null; rate_pct: number | null;
  hours: number | null; next_ms: number | null; per_day_pct: number | null; liquidations: boolean;
}
export interface DerivDoc extends Head, Bars {
  bars: DerivBar[]; venues: DerivVenue[]; price_change_pct: number | null; leverage: number | null;
  oi: { sources: Venue[]; usdt: number | null; missing: Venue[]; window_pct: number | null; changes_pct: Record<"1" | "4" | "24", number | null>; sampled_ms: number | null };
  funding: { per_day_pct: number | null; history: [number, Partial<Record<Venue, number | null>>][] };
  liquidations: { venues: Venue[]; long: number; short: number; known: boolean; largest: [number, Venue, 0 | 1, number, number][] };
  map: { low: number; high: number; columns: number[][]; longs: number[]; shorts: number[] } | null;
  hypotheses: { shares: Record<string, number>; maintenance: number };
}
export interface VenueRow {
  venue: Venue; contract: string | null; price: number | null; volume: number | null; complete: boolean; share_pct: number | null; oi_usdt: number | null;
  rate_pct: number | null; hours: number | null; per_day_pct: number | null; from_low_bp: number | null; from_middle_bp: number | null;
}
export interface VenuesDoc extends Head {
  rows: VenueRow[];
  carry: { capital: number; fee: number; slip: number; days: number; cost: number; pairs: { long: Venue; short: Venue; per_day_bp: number; gross: number; net: number }[] };
}
export interface TapeDocs {
  live: LiveDoc; micro: MicroTape; executions: ExecutionsDoc; footprint: FootDoc; profile: ProfileDoc; derivatives: DerivDoc; venues: VenuesDoc;
}
export type TapeView = keyof TapeDocs;
const LISTS: Record<TapeView, string[]> = {
  live: ["recent", "venues"], micro: ["bars", "flow", "largest"], executions: ["largest"], footprint: ["bars", "profile"],
  profile: ["columns"], derivatives: ["bars", "venues"], venues: ["rows"],
};
/** Contrôle d'entrée : version, actif demandé, heure et tableaux attendus. */
export function isTape<V extends TapeView>(body: unknown, view: V, symbol: string): body is TapeDocs[V] {
  const doc = body as Record<string, unknown> | null;
  return !!doc && doc.schema === `market-tape-${view}/1` && doc.symbol === symbol && Number.isFinite(doc.served_ms) && typeof doc.late === "boolean"
    && LISTS[view].every(name => Array.isArray(doc[name]));
}
