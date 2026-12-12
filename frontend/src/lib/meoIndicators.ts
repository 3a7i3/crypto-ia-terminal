// MEO-INST-01 I3 : lecture de GET /api/operator/v1/meo/indicators (meo-indicators-view/1).
// Aucun calcul ici : consensus (médiane des plateformes vérifiées) et valeurs par plateforme viennent du producteur.
export type Cell = { state: "OK" | "NOT_AVAILABLE"; value?: string; reason?: string };
export type Consensus = Cell & { method?: string; venues_used?: number; dispersion?: string };
export type Row = { name: string; compared: boolean; consensus: Consensus; by_venue: Record<string, Cell> };
export type Category = { id: string; label: string; scope: "timeframe" | "snapshot"; rows: Row[] };
export type VenueInfo = { id: string; exchange: string; kind: "spot" | "perp"; check: string;
  series_check?: string | null; series_reason?: string | null; book_check?: string | null; book_reason?: string | null };
export type IndicatorsView = { schema: "meo-indicators-view/1"; base: string; as_of: string; status: string;
  timeframe: string; group: string; code_sha: string; fixture?: string | null; venues: VenueInfo[];
  categories: Category[]; failures: number; assets: string[] };

export const TIMEFRAMES = ["5m", "15m", "1h", "4h", "1d"] as const;
export const GROUPS = [["all", "Toutes"], ["perp", "Perpétuels"], ["spot", "Spot"]] as const;

export async function fetchIndicators(asset: string, timeframe: string, group: string, signal?: AbortSignal): Promise<IndicatorsView> {
  const q = new URLSearchParams({ asset, timeframe, group });
  const res = await fetch(`/api/operator/v1/meo/indicators?${q}`, { cache: "no-store", signal });
  const body = await res.json().catch(() => ({}));
  if (!res.ok || body?.schema !== "meo-indicators-view/1") throw new Error(body?.error_code ?? `HTTP ${res.status}`);
  return body as IndicatorsView;
}

export const LABELS: Record<string, string> = {
  rsi_14: "RSI 14", adx_14: "ADX 14", di_plus_14: "DI+ 14", di_minus_14: "DI− 14",
  macd_pct: "MACD (% du prix)", macd_signal_pct: "Signal MACD (%)", macd_hist_pct: "Histogramme MACD (%)",
  roc_10_pct: "Variation 10 barres (%)", ema20_slope_pct: "Pente EMA 20 (%)", ema50_slope_pct: "Pente EMA 50 (%)",
  ema20_dist_pct: "Distance EMA 20 (%)", ema50_dist_pct: "Distance EMA 50 (%)", vwap_session_dist_pct: "Distance VWAP du jour (%)",
  atr14_pct: "ATR 14 (% du prix)", volume_rel_20: "Volume relatif 20", delta_pct_volume: "Delta (% du volume)",
  cvd_session: "CVD du jour", fib_position_pct: "Position dans le swing (%)", fib_nearest_level: "Niveau Fibonacci proche",
  fib_level_dist_pct: "Distance au niveau (%)", fib_range_pct: "Amplitude du swing (%)", fib_swing_high: "Haut du swing",
  fib_swing_low: "Bas du swing", spread_bps: "Spread (pb)", imb_top10: "Déséquilibre top 10",
  funding_rate: "Funding", oi_change_pct: "Variation OI (%)",
};

export const VENUE_LABELS: Record<string, string> = {
  binanceusdm: "Binance", bitfinex: "Bitfinex", bitget: "Bitget", gate: "Gate", htx: "HTX",
  kucoinfutures: "KuCoin", mexc: "MEXC", okx: "OKX", kraken: "Kraken",
};

export const REASONS: Record<string, string> = {
  NOT_LISTED: "non listé", SOURCE_MISSING: "pas de donnée", STALE_BARS: "bougies en retard", BAR_GAP: "bougie manquante",
  BAR_MISALIGNED: "bougie décalée", PRICE_INCOHERENT: "prix incohérent", BOOK_REJECTED: "carnet refusé",
  BOOK_UNRESOLVED: "pas de carnet", INSUFFICIENT_BARS: "historique court", FLAT_SERIES: "série plate",
  INPUT_MISSING: "non fourni", NOT_DEFINED_FOR_TIMEFRAME: "sans objet ici", NOT_DEFINED_FOR_KIND: "sans objet (spot)",
  FEWER_THAN_TWO_VENUES: "moins de 2 plateformes", ZERO_VOLUME: "volume nul", NOT_COMPARED: "non comparé",
  SOURCE_EMPTY: "vide",
};

/** Affichage abrégé ; la valeur exacte reste dans title. */
export function short(value: string | undefined): string {
  if (value === undefined) return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return value;
  const abs = Math.abs(n);
  const digits = abs >= 1000 ? 0 : abs >= 10 ? 2 : abs >= 0.01 ? 4 : 6;
  return n.toLocaleString("fr-FR", { maximumFractionDigits: digits });
}

export const reasonLabel = (r?: string | null) => (r ? REASONS[r] ?? r : "indisponible");
export const venueLabel = (v: VenueInfo) => `${VENUE_LABELS[v.exchange] ?? v.exchange} ${v.kind === "perp" ? "perp" : "spot"}`;
