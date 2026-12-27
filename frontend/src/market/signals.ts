import type { Venue } from "./radarContract";

/** market-signals/1 : valeurs calculées par le producteur (observability/scanner_radar/signals.py), jamais ici. */
export type Phase = "NEW" | "RISING" | "STEADY" | "FADING";
export interface VenueSignal { venue: Venue; state: "ACTIVE" | "QUIET" | "TOO_SMALL"; multiple: number | null; since_ms: number | null }
export interface Episode { since_ms: number; since_known: boolean; quarters: number; phase: Phase; peak: number; peak_ms: number }
export interface AssetSignal {
  excess_usdt: string; rank_excess: number; rank_recent: number | null;
  spread: "ONE" | "SEVERAL" | "ALL" | "NONE" | "UNKNOWN"; venues: VenueSignal[];
  episode: Episode | null; episodes_24h: number; history: (number | null)[];
}
export interface Signals {
  schema: "market-signals/1"; window_end_ms: number; basis: string; unusual: number; venue_usual_usdt: number;
  market: { ranked: number; unusual: number; new: number; up: number; down: number; flat: number; unknown: number; volume_usdt: string; usual_usdt: string; multiple: number | null };
  assets: Record<string, AssetSignal>;
}
