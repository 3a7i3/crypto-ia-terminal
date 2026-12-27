import { VENUE_LABEL as RADAR_LABEL, VENUES as RADAR } from "../radarContract";

/** Exchanges des transactions, carnets et dérivés : les six du Radar, plus trois lus depuis EX-MKT-24.
 * Les contrats perpétuels de Coinbase se négocient chez Deribit depuis octobre 2026 : c'est ce carnet qui est lu. */
export const VENUES = [...RADAR, "HYPERLIQUID", "COINBASE", "KRAKEN"] as const;
export type Venue = (typeof VENUES)[number];
/** Reçus par le service Coinalyze, si une clé est installée : positions, coût et liquidations, ni transactions ni carnets. */
export const SHARED = ["BINANCE", "BYBIT"] as const;
export type AnyVenue = Venue | (typeof SHARED)[number];
export const isShared = (value: AnyVenue): boolean => (SHARED as readonly string[]).includes(value);
export const VENUE_LABEL: Record<AnyVenue, string> = { ...RADAR_LABEL, BINANCE: "Binance", BYBIT: "Bybit", HYPERLIQUID: "Hyperliquid", COINBASE: "Coinbase", KRAKEN: "Kraken" };
export const isVenue = (value: unknown): value is Venue => VENUES.includes(value as Venue);
