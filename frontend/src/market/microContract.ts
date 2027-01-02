/** EX-MKT-04 · contrat de lecture de Microstructure. Chaque bloc a sa source, sa durée et son motif d'absence. */
import type { Venue } from "./radarContract";
export const INTERVALS = ["1m", "5m", "15m", "30m", "1h"] as const;
export type Interval = (typeof INTERVALS)[number];
export const INTERVAL_LABEL: Record<Interval, string> = { "1m": "1 min", "5m": "5 min", "15m": "15 min", "30m": "30 min", "1h": "1 h" };
export const isInterval = (value: string | null): value is Interval => INTERVALS.includes(value as Interval);

/** Bougie du contrat perpétuel. `amount_usdt` = montant exécuté en USDT (jamais des milieux de carnet). */
export interface PerpCandle {
  open_ms: number;
  open: number;
  high: number;
  low: number;
  close: number;
  amount_usdt: number | null;
  closed: boolean;
  /** Valeurs publiées, chiffre pour chiffre ; les nombres ne servent qu'au dessin. */
  text?: { open: string; high: string; low: string; close: string; amount: string };
}
export type Side = "buy" | "sell";
export type Sourced<T> = { ok: true; value: T } | { ok: false; reason: string };

export interface CandleBlock {
  rows: PerpCandle[];
  /** Pas des bougies : une bougie absente laisse alors un vide à sa place. */
  step_ms?: number;
  /** Repères horaires imposés par la source ; absents, ils sont calculés depuis `open_ms`. */
  ticks?: { index: number; label: string }[];
  /** Vrai seulement si la couleur du volume vient du côté agresseur des transactions. */
  aggressorColours: boolean;
}
export interface FlowBlock { minutes: number; total_usdt: number; buy_pct: number; sell_pct: number; unknown_pct: number; delta_usdt: number; price_change_pct: number }
export interface ZoneBlock { minutes: number; rows: { low: number; high: number; volume_usdt: number; side: Side; from_index?: number }[] }
export interface LargeTrade { index: number; side: Side; volume_usdt: number }

export interface MicroDoc {
  symbol: string;
  /** Exchange des bougies ; absent dans la démo. */
  venue?: Venue;
  /** `minute_ms` : minute dont ce prix est la clôture. L'heure exacte du dernier échange n'est pas publiée. */
  price: { value: string; minute_ms?: number } | null;
  change_24h_pct: Sourced<number>;
  candles: Sourced<CandleBlock>;
  flow: Sourced<FlowBlock>;
  zones: Sourced<ZoneBlock>;
  largeTrades: Sourced<LargeTrade[]>;
}
/** Lecture et prix ont chacun leur heure et leur retard. */
export interface MicroFreshness { read_ms: number; late: boolean; interrupted: boolean; price_minute_ms: number; price_late: boolean }
export type MicroState =
  | { kind: "loading" }
  | { kind: "unavailable"; title: string; detail: string }
  | { kind: "ready"; doc: MicroDoc; freshness?: MicroFreshness };
