/** market-pulse/1 (docs/contracts/MKT_PULSE_01.md). Le serveur calcule ; l'écran met en forme et ne complète rien. */
import { INTERVALS, type Interval } from "../microContract";
import { isVenue, type Venue } from "../radarContract";

export const PULSE_URL = "/api/operator/v1/market/pulse";
export const WEIGHTS = [["equal", "Poids égaux"], ["volume", "Poids selon le volume"]] as const;
export type Weights = (typeof WEIGHTS)[number][0];
export const isWeights = (value: string | null): value is Weights => WEIGHTS.some(([key]) => key === value);

export interface PulseBase { at_ms: number; retrospective: boolean; prices: (string | null)[]; weights: (number | null)[]; missing: Record<string, string> }
export interface PulseSource { asset: string; symbol: string; venue: Venue; contract: string; collector_read_ms: number | null; published_ms: number | null; observed_ms: number | null; last_close_ms: number | null; fault: string | null }
export interface PulseBar {
  start_ms: number; end_ms: number; base_ms: number; state: "COMPLETE" | "INCOMPLETE";
  /** Nul : une clôture manque, l'indice est inconnu. */ ohlc: [number, number, number, number] | null;
  volume_usdt: number | null; /** minimum quand le volume est incomplet */ volume_read_usdt: number;
  up: number; down: number; flat: number; unknown: number;
  /** même ordre que le panier */ contributions_pts: (number | null)[]; leader: string | null;
  top3: string[]; top3_share_pct: number | null; usable: number; reasons: Record<string, string>; /** Seul instant à partir duquel cette version peut servir ; nul : ne pas s'en servir. */ available_at_ms: number | null; /** Provenance : heures de la valeur arrivée en dernier, nulles si une valeur manque. L'évènement, lui, finit à end_ms. */
  collector_read_ms: number | null; published_ms: number | null; first_observed_ms: number | null; observed_at_start: boolean | null; corrected_ms: number | null;
}
export interface PulseDoc {
  schema: "market-pulse/1"; decision_allowed: false; interval: Interval; step_ms: number; resolution_s: number; weights: Weights;
  basket: { id: string; version: number; product: string; defined_ms: number; instruments: string[]; weight_rule: string; bases: PulseBase[] };
  sources: PulseSource[]; bars: PulseBar[]; end_ms: number; served_ms: number; late: boolean;
}

const number = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const maybe = (v: unknown) => v === null || number(v);
const count = (v: unknown): v is number => Number.isSafeInteger(v) && (v as number) >= 0;
const record = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

function goodBar(bar: unknown, step: number, assets: string[], bases: Set<number>, served: number): bar is PulseBar {
  if (!record(bar) || !number(bar.start_ms) || bar.start_ms % step || bar.end_ms !== bar.start_ms + step || !bases.has(bar.base_ms as number)) return false;
  const o = bar.ohlc as number[] | null, parts = bar.contributions_pts as unknown[], top = bar.top3 as unknown[], all = [bar.up, bar.down, bar.flat, bar.unknown];
  if (o !== null && !(Array.isArray(o) && o.length === 4 && o.every(number) && o[2] > 0 && o[2] <= Math.min(o[0], o[3]) && o[1] >= Math.max(o[0], o[3]))) return false;
  return (bar.state === "COMPLETE" || bar.state === "INCOMPLETE") && !(bar.state === "COMPLETE" && (o === null || bar.volume_usdt === null))
    && Array.isArray(parts) && parts.length === assets.length && parts.every(maybe) && all.every(count) && (all as number[]).reduce((a, b) => a + b, 0) === assets.length
    && maybe(bar.volume_usdt) && number(bar.volume_read_usdt) && maybe(bar.top3_share_pct) && Array.isArray(top) && top.every(name => assets.includes(name as string))
    && (bar.leader === null || assets.includes(bar.leader as string)) && count(bar.usable) && record(bar.reasons) && [bar.collector_read_ms, bar.published_ms, bar.first_observed_ms, bar.corrected_ms].every(maybe)
    && (bar.first_observed_ms === null ? bar.observed_at_start === null && bar.state === "INCOMPLETE" : typeof bar.observed_at_start === "boolean")
    && (bar.available_at_ms === null || number(bar.available_at_ms) && bar.state === "COMPLETE" && bar.available_at_ms <= served && [bar.end_ms, bar.first_observed_ms, bar.corrected_ms].every(at => at === null || (at as number) <= (bar.available_at_ms as number)));
}
/** Une réponse qui s'écarte du contrat est refusée entière : rien n'est réparé à l'écran. */
export function parsePulse(body: unknown, interval: Interval, weights: Weights): PulseDoc | null {
  if (!record(body) || body.schema !== "market-pulse/1" || body.decision_allowed !== false || body.interval !== interval || !INTERVALS.includes(interval)
    || body.weights !== weights || !number(body.step_ms) || !(body.step_ms > 0) || !number(body.served_ms) || !number(body.end_ms) || typeof body.late !== "boolean" || !number(body.resolution_s)) return null;
  const { basket, sources, bars } = body;
  if (!record(basket) || !Array.isArray(basket.instruments) || !basket.instruments.length || !basket.instruments.every(name => typeof name === "string")
    || !Array.isArray(basket.bases) || !basket.bases.every(base => record(base) && number(base.at_ms) && Array.isArray(base.weights) && base.weights.every(maybe) && record(base.missing))) return null;
  const assets = basket.instruments as string[], known = new Set((basket.bases as PulseBase[]).map(base => base.at_ms));
  if (!Array.isArray(sources) || sources.length !== assets.length || !sources.every((row, i) => record(row) && row.asset === assets[i] && isVenue(row.venue) && typeof row.symbol === "string")) return null;
  if (!Array.isArray(bars) || !bars.every(bar => goodBar(bar, body.step_ms as number, assets, known, body.served_ms as number)) || bars.some((bar, i) => i > 0 && bar.start_ms !== bars[i - 1].end_ms)) return null;
  return body as unknown as PulseDoc;
}
