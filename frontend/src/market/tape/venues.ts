import { VENUE_LABEL as RADAR_LABEL, VENUES as RADAR } from "../radarContract";

/** Exchanges des transactions, carnets et dérivés : les six du Radar, plus trois lus depuis EX-MKT-24.
 * Les contrats perpétuels de Coinbase se négocient chez Deribit depuis octobre 2026 : c'est ce carnet qui est lu. */
export const VENUES = [...RADAR, "HYPERLIQUID", "COINBASE", "KRAKEN"] as const;
export type Venue = (typeof VENUES)[number];
export const VENUE_LABEL: Record<Venue, string> = { ...RADAR_LABEL, HYPERLIQUID: "Hyperliquid", COINBASE: "Coinbase", KRAKEN: "Kraken" };
export const isVenue = (value: unknown): value is Venue => VENUES.includes(value as Venue);
