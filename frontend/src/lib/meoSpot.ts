/** MEO multi-exchange (Kraken × MEXC spot): types, GET clients and pure presentation helpers.
 * The frontend filters, sorts and formats the producer's values; it never recomputes a gap. */

export const MEO_SPOT_REFRESH_MS = 15_000;
export const VENUES = ["Kraken", "MEXC"] as const;
export type Venue = typeof VENUES[number];

export type SpotObservation = {
  last: string | null; spread_bp: number | null; volume_base_24h: string | null;
  range_pct_24h: number | null; missing: string[];
  bbo_qty?: [string | null, string | null]; volume_quote_24h?: string | null; volume_quote_method?: string | null;
  source_time_ms?: number | null;
};
export type StateSummary = {
  comparable: number; mexc_above?: number; mexc_above_pct?: number; median_mid_diff_bp?: number;
  p90_abs_mid_diff_bp?: number; positive_gaps?: number; persistent_gaps?: number; identity_checks?: number;
};
export type MarketState = {
  overall: StateSummary; sentence: string; persistent_streak: number; identity_check_bp: number;
  by_quote: Record<string, StateSummary>;
};
export type FlowSummary = { method: string; min_history: number; pair_venues_ranked: number; sentence: string;
  highest_volume_change_rank: { pair: string; venue: string; volume_change_rank_24h: number | string }[] };
export type SealedState = { bucket_start_ms: number; file: string; sha256: string; verified: boolean; state: MarketState | null; comparable?: number | null; flow_summary?: FlowSummary | null };
export type SealedStates = { schema: "meo-market-states/1"; states: SealedState[] };
export type SpotRow = {
  pair: string;
  books: Partial<Record<Venue, [string, string] | null>>;
  observations?: Partial<Record<Venue, SpotObservation>>;
  gap_bp?: number;
  direction?: string;
  streak?: number;
  mid_diff_bp?: number;
  top_qty_base?: string | null;
  top_notional_quote?: string | null;
};
export type SpotOverview = {
  schema: "meo-spot-overview/1";
  comparable: number;
  receipt_skew_ms: number | null;
  coverage?: Partial<Record<Venue, { listed: number; valid_bbo: number }>>;
  source_errors?: Record<string, string>;
  received_ms: number;
  aligned?: boolean;
  catalogue?: string;
  state?: MarketState;
  rows: SpotRow[];
};
export type SpotHistoryPoint = [number, number, "K>M" | "M>K"];
export type SpotHistory = { schema: "meo-spot-history/1"; pair: string; window_ms: number; updated_ms: number; points: SpotHistoryPoint[] };

// 2026-12-10 (fluidité) : dernière vue reçue gardée en mémoire (la bande du bas la relit toutes les 15 s),
// pour que Marché s'affiche tout de suite à l'ouverture puis se rafraîchisse. Jamais plus vieille que 90 s.
let lastOverview: { at: number; data: SpotOverview } | null = null;
export const SPOT_CACHE_MAX_MS = 90_000;
export function peekSpotOverview(now = Date.now()): SpotOverview | null {
  return lastOverview && now - lastOverview.at <= SPOT_CACHE_MAX_MS ? lastOverview.data : null;
}
export function resetSpotOverviewCache() { lastOverview = null; }

export async function fetchSpotOverview(signal?: AbortSignal): Promise<SpotOverview> {
  const response = await fetch("/api/operator/v1/meo/spot-overview", { signal, cache: "no-store" });
  if (!response.ok) { await response.body?.cancel().catch(() => undefined); throw new Error("unavailable"); }
  const next = await response.json();
  if (next?.schema !== "meo-spot-overview/1" || !Array.isArray(next.rows)) throw new Error("schema");
  lastOverview = { at: Date.now(), data: next as SpotOverview };
  return next as SpotOverview;
}

export async function fetchSpotHistory(pair: string, signal?: AbortSignal): Promise<SpotHistory> {
  const response = await fetch(`/api/operator/v1/meo/spot-history?pair=${encodeURIComponent(pair)}`, { signal, cache: "no-store" });
  if (!response.ok) { await response.body?.cancel().catch(() => undefined); throw new Error("unavailable"); }
  const next = await response.json();
  if (next?.schema !== "meo-spot-history/1" || !Array.isArray(next.points)) throw new Error("schema");
  return next as SpotHistory;
}

export const quoteOf = (pair: string) => pair.split("/")[1] ?? "";
export const baseOf = (pair: string) => pair.split("/")[0] ?? pair;
export const venuesOf = (row: SpotRow) => VENUES.filter(venue => venue in row.books);
export const comparable = (row: SpotRow) => row.gap_bp !== undefined;

/** Quote currencies by number of pairs, most frequent first. Never merged (USD ≠ USDT). */
export function quoteCurrencies(rows: SpotRow[]): string[] {
  const counts = new Map<string, number>();
  for (const row of rows) counts.set(quoteOf(row.pair), (counts.get(quoteOf(row.pair)) ?? 0) + 1);
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([quote]) => quote);
}

export type SortKey = "gap" | "streak" | "range" | "spread" | "pair";
export type Filters = { query: string; venue: "Toutes" | Venue; quote: string; comparableOnly: boolean };

function rangeOf(row: SpotRow, venue: Filters["venue"]) {
  const values = Object.entries(row.observations ?? {})
    .filter(([name]) => venue === "Toutes" || name === venue)
    .map(([, obs]) => obs?.range_pct_24h).filter((v): v is number => typeof v === "number");
  return values.length ? Math.max(...values) : undefined;
}
function spreadOf(row: SpotRow, venue: Filters["venue"]) {
  const values = Object.entries(row.observations ?? {})
    .filter(([name]) => venue === "Toutes" || name === venue)
    .map(([, obs]) => obs?.spread_bp).filter((v): v is number => typeof v === "number");
  return values.length ? Math.min(...values) : undefined;
}

/** Filter then sort. Unknown values always go last, whatever the direction. */
export function selectRows(rows: SpotRow[], filters: Filters, sort: SortKey, descending: boolean): SpotRow[] {
  const query = filters.query.trim().toUpperCase();
  const kept = rows.filter(row => (!query || row.pair.includes(query))
    && (filters.venue === "Toutes" || filters.venue in row.books)
    && (!filters.quote || quoteOf(row.pair) === filters.quote)
    && (!filters.comparableOnly || comparable(row)));
  const value = (row: SpotRow): number | string | undefined => sort === "pair" ? row.pair
    : sort === "gap" ? row.gap_bp : sort === "streak" ? (comparable(row) ? row.streak : undefined)
    : sort === "range" ? rangeOf(row, filters.venue) : spreadOf(row, filters.venue);
  return kept.sort((a, b) => {
    const x = value(a), y = value(b);
    if (x === undefined || y === undefined) return x === y ? a.pair.localeCompare(b.pair) : x === undefined ? 1 : -1;
    const order = typeof x === "string" ? x.localeCompare(String(y)) : x - (y as number);
    return (descending ? -order : order) || a.pair.localeCompare(b.pair);
  });
}

/** N2 · « À approfondir » (L1): comparable pairs whose gross gap is positive, the most persistent
 * first. A fact list with its limits, not a recommendation; thresholds come with L3. */
export function shortlist(rows: SpotRow[], size = 10): SpotRow[] {
  return rows.filter(row => (row.gap_bp ?? 0) > 0)
    .sort((a, b) => (b.streak ?? 0) - (a.streak ?? 0) || (b.gap_bp ?? 0) - (a.gap_bp ?? 0) || a.pair.localeCompare(b.pair))
    .slice(0, size);
}

export type Coverage = "COMPLETE" | "PARTIAL" | "ABSENT";
export function coverageOf(row: SpotRow): Coverage {
  const obs = venuesOf(row).map(venue => row.observations?.[venue]);
  if (!obs.length || obs.every(o => !o || o.missing.includes("BBO_UNAVAILABLE"))) return "ABSENT";
  return obs.every(o => o && o.missing.length === 0) ? "COMPLETE" : "PARTIAL";
}

const fr = (digits: number) => new Intl.NumberFormat("fr-FR", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const formatBp = (value: number) => fr(1).format(value);
export const formatPct = (value: number) => fr(2).format(value) + " %";
/** Abbreviated quantity for the table; the exact string stays available in the title. */
export function formatQuantity(exact: string): string {
  const value = Number(exact);
  if (!Number.isFinite(value)) return exact;
  const units: [number, string][] = [[1e9, " Md"], [1e6, " M"], [1e3, " k"]];
  for (const [size, suffix] of units) if (Math.abs(value) >= size) return fr(1).format(value / size) + suffix;
  return new Intl.NumberFormat("fr-FR", { maximumSignificantDigits: 6 }).format(value);
}
export function ageLabel(receivedMs: number, nowMs: number): string {
  const seconds = Math.max(0, Math.round((nowMs - receivedMs) / 1000));
  return seconds < 60 ? `${seconds} s` : `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
}
export const utcTime = (ms: number) => new Date(ms).toISOString().slice(11, 19) + " UTC";

export const MISSING_LABEL: Record<string, string> = {
  BBO_UNAVAILABLE: "meilleurs prix absents",
  LAST_UNAVAILABLE: "dernier prix absent",
  VOLUME_UNAVAILABLE: "volume absent",
  RANGE_UNAVAILABLE: "amplitude absente",
};

/** Single-detailed-observer registry: today only Kraken spot BTC/USDT has the A01–A06 trade chain. */
export const DETAILED_OBSERVATION: Record<string, Venue> = { "BTC/USDT": "Kraken" };

export async function fetchSealedStates(signal?: AbortSignal): Promise<SealedStates> {
  const response = await fetch("/api/operator/v1/meo/market-states", { signal, cache: "no-store" });
  if (!response.ok) { await response.body?.cancel().catch(() => undefined); throw new Error("unavailable"); }
  const next = await response.json();
  if (next?.schema !== "meo-market-states/1" || !Array.isArray(next.states)) throw new Error("schema");
  return next as SealedStates;
}
export const formatSignedBp = (value: number) => (value > 0 ? "+" : "") + formatBp(value);
