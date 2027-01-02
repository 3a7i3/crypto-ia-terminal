/** EX-MKT-10 · vues calculées par le serveur (docs/contracts/EX_MKT_10_TRANSACTIONS.md). L'écran met en forme, sans recalcul. */
import type { AnyVenue, Venue } from "./venues";

export const TAPE_URL = "/api/operator/v1/market/tape/";
export const TAPE_INTERVALS = ["1m", "5m", "15m", "30m", "1h", "4h"] as const;
export type TapeInterval = (typeof TAPE_INTERVALS)[number];
export const TAPE_INTERVAL_LABEL: Record<TapeInterval, string> = { "1m": "1 min", "5m": "5 min", "15m": "15 min", "30m": "30 min", "1h": "1 h", "4h": "4 h" };
/** Actifs toujours lus ; `assets` publie la liste du moment, avec ceux que le Radar a fait entrer. */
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
  price: { value: number; venue: Venue; at_ms: number } | null; recent: Execution[]; per_second: number | null;
  venues: { venue: Venue; listed: boolean; contract: string | null; trades_ms: number | null; read_ms: number | null; derivatives_ms: number | null }[];
}
export interface FlowWindow { minutes: number; buy: number; sell: number; count: number; price_pct: number | null; rate: number | null; gaps: Venue[] }
/** Quantités `null` : bougie jamais lue, donc inconnue et non nulle. */
export interface MicroBar extends Ohlc { buy: number | null; sell: number | null; delta: number | null; count: number | null; big: [number, number, number, 0 | 1, Venue] | null }
export interface MicroTape extends Head, Bars {
  bars: MicroBar[]; flow: FlowWindow[]; largest: Execution[];
  zones: { step: number; gaps: Venue[]; rows: { level: number; sell: number; buy: number; share_pct: number }[] };
}
export interface ExecutionsDoc extends Head { start_ms: number; end_ms: number; buy: number; sell: number; count: number; gaps: Venue[]; largest: Execution[]; /** au moins `min_usd`, de la plus récente à la plus ancienne */ latest: Execution[] }

/** rang de prix, ventes, achats : le bas du niveau vaut rang × price_step */
export type Level = [number, number, number];
export type OiKind = "new_longs" | "new_shorts" | "short_cover" | "long_exit";
export interface FootBar extends Ohlc {
  buy: number | null; sell: number | null; delta: number | null; max: number | null; min: number | null; count: number | null; cvd: number | null; vwap: number | null; sigma: number | null;
  poc: number | null; oi_delta: number | null; /** lecture usuelle : sens des positions et de la bougie */ oi_kind: OiKind | null; /** cumul depuis la première bougie */ net_longs: number | null; net_shorts: number | null;
  long_liq: number; short_liq: number; liq_known: boolean; levels: Level[]; /** rang, côté vente, côté achat */ imbalance: Level[];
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
  /** price_step en pas du carnet */ group: number; price_step: number; ratio: number; bars: FootBar[]; readings: Readings; /** rang, volume, achats */ profile: [number, number, number][]; area: Area | null;
  profile_delta: number | null; /** rangs très échangés, peu échangés */ nodes: { high: number[]; low: number[] };
  day: { from_ms: number; gaps: Venue[] }; landmarks: { above: Landmark | null; below: Landmark | null }; oi_sources: Venue[]; /** exchanges choisis qui publient leurs liquidations */ liq_sources: Venue[];
  /** Volume de la dernière bougie contre la médiane des précédentes ; null si une lecture manque. */ activity: { relative_volume: number; bars: number } | null;
}
export interface ProfileColumn {
  name: string; start_ms: number; end_ms: number; running: boolean; /** rang, ventes, achats, longueur */ rows: [number, number, number, number][];
  area: Area | null; total: number; delta: number; first_hour: [number, number] | null; high_nodes: number; low_nodes: number; gaps: Venue[];
  /** TPO seulement : forme usuelle, et prix le plus fréquenté jamais revu depuis (null : on ne sait pas) */ shape: "P" | "D" | "b" | null; poc_open?: boolean | null;
}
export interface ProfileDoc extends Head { kind: "volume" | "tpo" | "delta"; range: string; price_step: number; columns: ProfileColumn[] }
export interface DerivBar extends Ohlc { oi_usdt: number | null; /** ouvert ou fermé pendant la bougie, en dollars */ oi_flow: number | null; long_liq: number; short_liq: number; liq_known: boolean; delta: number | null; /** delta cumulé depuis la première bougie */ cvd: number | null }
export type RateKind = "PREDICTED" | "SETTLED" | "OBSERVED";
export interface DerivVenue {
  venue: AnyVenue; read_ms: number | null; price: number | null; oi_usdt: number | null; oi_day_pct: number | null; rate_pct: number | null; /** prévu, réglé, ou seulement observé */ rate_kind?: RateKind | null;
  hours: number | null; next_ms: number | null; per_day_pct: number | null; liquidations: boolean;
}
export type Camp = "long" | "short";
export interface DerivDoc extends Head, Bars {
  bars: DerivBar[]; venues: DerivVenue[];
  /** Sens lu par le serveur ; 0 : moins de la moitié du mouvement habituel. */ reading: { price: 1 | 0 | -1; oi: 1 | 0 | -1 } | null; usual_pct: Record<"price" | "oi", number | null>;
  price_change_pct: number | null;
  oi: { sources: AnyVenue[]; usdt: number | null; missing: AnyVenue[]; window_pct: number | null; changes_pct: Record<"1" | "4" | "24", number | null>; sampled_ms: number | null };
  /** `per_day_pct` : taux connu étendu à une journée, jamais un coût payé */ funding: { per_day_pct: number | null; level: "tiny" | "usual" | "raised" | "high" | null; base_pct: number; history: [number, Partial<Record<AnyVenue, number | null>>][] };
  liquidations: { venues: AnyVenue[]; long: number; short: number; known: boolean; largest: [number, AnyVenue, 0 | 1, number, number][] };
  /** `zones` : estimation, côté, levier, bas, haut, depuis, force de 0 à 1. `real` : prix de liquidation publiés d'adresses Hyperliquid, avec montant, adresses et levier moyen. */
  levers: { step: number; zones: [Camp, number, number, number, number, number][]; real: [Camp, number, number, number, number, number][]; real_read_ms: number | null } | null;
  hypotheses: { shares: Record<string, number>; maintenance: number };
}
/** Début, premier rang, achats, ventes, nombre d'exchanges qui publient ce prix (0 : inconnu) ; rang × `price_step` = bas du niveau. */
export type BookColumn = [number, number, number[], number[], number[]];
/** Coût en % par jour : médiane, le plus bas et son exchange, le plus haut et le sien. */
export type FundingPoint = [number, number, AnyVenue, number, AnyVenue];
export interface BookmapDoc {
  symbol: string; source: Source; sources: Venue[]; interval: TapeInterval; step_ms: number; start_ms: number; end_ms: number; late: boolean; served_ms: number;
  price_step: number; group: number; /** nul : aucun relevé */ columns: (BookColumn | null)[]; now: BookColumn | null; read: Venue[];
  /** heure, exchange, long (1) ou short (0), prix, dollars */ exits: [number, Venue, 0 | 1, number, number][]; exits_total: number; exits_venues: Venue[];
  /** un point par bougie de `columns` */ funding: (FundingPoint | null)[]; funding_venues: AnyVenue[];
}
/** début, o, h, l, c, paris en dollars, ouvert ou fermé, longs et shorts sortis de force, tous les exchanges lus */
/** … puis, depuis le 2026-12-28, le volume en USDT de l'exchange des bougies seul (absent d'une réponse plus ancienne). */
export type PastRow = [number, number | null, number | null, number | null, number | null, number | null, number | null, number | null, number | null, boolean, (number | null)?];
export interface HistoryDoc {
  symbol: string; source: Source; interval: TapeInterval; step_ms: number; late: boolean; served_ms: number;
  /** Exchange des bougies ; nul : passé pas encore lu. */ price_venue: Venue | null; past_sources: Venue[]; bars: PastRow[];
}
export interface VenueRow {
  venue: Venue; contract: string | null; price: number | null; volume: number | null; complete: boolean; share_pct: number | null; oi_usdt: number | null;
  rate_pct: number | null; hours: number | null; per_day_pct: number | null; from_low_bp: number | null; from_middle_bp: number | null;
}
export interface VenuesDoc extends Head {
  rows: VenueRow[];
  carry: { capital: number; fee: number; slip: number; days: number; cost: number; pairs: { long: Venue; short: Venue; per_day_bp: number; gross: number; net: number }[] };
}
/** Rang, achats, ventes, nombre d'exchanges qui ne publient pas cette tranche. */
export type BookRow = [number, number, number, number];
export interface OrdersDoc {
  symbol: string; symbols: string[]; source: Source; sources: Venue[]; listed: Venue[]; reference: Venue; until_ms: number; late: boolean; served_ms: number;
  price_step: number; unit: number; middle: number | null; missing: Venue[]; strength: number;
  read: { venue: Venue; at_ms: number; bid: number; ask: number; low: number; high: number }[];
  /** rang, achats et ventes cumulés depuis le prix, 1 si minimum */ depth: BookRow[]; spread: { venue: Venue; price: number; bps: number } | null; /** part des achats jusqu'à `pct` % du prix */ balance: { pct: number; buy_pct: number } | null;
  rows: BookRow[]; bands: { pct: number; buy: number; sell: number; buy_pct: number | null; venues: Venue[] }[];
  /** minute, prix du milieu, tranches [rang, achats, ventes] */ minutes: [number, number | null, [number, number, number][]][];
  walls: { venue: Venue; side: "buy" | "sell"; price: number; usdt: number; minutes: number; distance_pct: number }[];
}
export type TraderEvent = "open" | "increase" | "reduce" | "flip" | "close";
export interface TraderRow {
  address: string; read_ms: number; since_ms: number; equity: number | null; /** null : position fermée */ side: "long" | "short" | null;
  quantity: number; entry: number; usd: number; pnl: number | null; leverage: number; cross: boolean; margin: number | null;
  liquidation: number | null; distance_pct: number | null; /** rouge à 2 % de la liquidation, ambre à 5 % */ tone: Signal["tone"]; /** heure de la lecture, dollars achetés (+) ou vendus (−) */ event: [TraderEvent, number, number | null] | null;
  /** toutes les positions du compte divisées par sa valeur */ real_leverage: number | null;
  /** résultat publié sur les contrats perpétuels ; montants absents : réponse illisible */ record: { at: number; week?: number | null; month?: number | null; all?: number | null } | null;
  /** volume d'un mois divisé par les positions du moment */ turnover: number | null; fast: boolean | null;
}
/** Exécutions d'une minute réunies : heure, crypto, sens publié, quantité, prix moyen, PnL réalisé avant frais, nombre, liquidation subie. */
export type Fill = [number, string, string, number, number, number, number, boolean];
/** heure, genre, crypto (nulle : tout le compte), seuil franchi, valeur, dollars */
export type TraderAlert = [number, "liquidation" | "margin" | "open" | "close" | "flip", string | null, number | null, number | null, number | null];
/** Un constat court du serveur, le même pour l'écran et pour un agent. `value` : % long ou acheté, distance à la liquidation, chemin parcouru vers elle, ou part des montants à 5 % d'elle. */
export interface Signal {
  key: "bias" | "flow" | "winners" | "margin" | "liquidation" | "exposure"; state: "long" | "short" | "buy" | "sell" | "split" | "none" | "unknown" | "ok" | "watch" | "danger"; tone: "green" | "amber" | "red" | null; value: number | null; count: number | null;
  hours?: number | null; net_usd?: number | null; side?: "long" | "short" | null; coin?: string | null;
}
export interface PortfolioPosition { coin: string; side: "long" | "short" | null; quantity: number; entry: number; usd: number; pnl: number | null; leverage: number; cross: boolean; liquidation: number | null; price: number | null; distance_pct: number | null; event: TraderRow["event"]; share_pct?: number | null; tone?: Signal["tone"];
  /** sorties posées : genre, prix, dollars (nul : toute la position) ; nul : ordres pas encore lus */ exits?: ["tp" | "sl", number, number | null][] | null }
/** Ordres en attente d'une crypto. `rows` : genre, achat, prix, dollars (nul : toute la position), ne fait que réduire. */
export interface WaitingCoin { coin: string; count: number; buy: number; sell: number; stops: number; rows: ["limit" | "stop" | "take", boolean, number, number | null, boolean][] }
/** Bougies d'une heure d'Hyperliquid : début, o, h, l, c. */
export interface WalletChart { coin: string; at: number; step_ms: number; bars: [number, number, number, number, number][] }
export interface PortfolioDoc {
  /** nul : pas encore lues */ chart?: WalletChart | null;
  symbol: string; address: string; read_ms: number; since_ms: number; served_ms: number; late: boolean; stale: boolean; equity: number | null;
  margin: { free: number | null; used: number | null; maintenance: number | null; cross: number | null } | null;
  /** valeur divisée par la marge de maintien ; 1 : liquidation */ health: number | null; /** l'inverse, en % ; 100 : liquidation */ danger_pct: number | null; real_leverage: number | null; turnover: number | null;
  /** nul : pas encore lus */ waiting?: { at: number; count: number; coins: WaitingCoin[] } | null; /** marché XYZ : actions, matières premières ; marge séparée */ third?: PortfolioPosition[] | null;
  signals: Signal[]; camps: TraderCamps; positions: PortfolioPosition[]; closed: PortfolioPosition[]; record: { week: number | null; month: number | null; all: number | null } | null; curve: [number, number][];
  alerts: TraderAlert[]; fills: Fill[]; limits: { distance_pct: number[]; health: number[] };
  /** durée nulle : pas couverte par les exécutions lues */ realized: { day: number | null; week: number | null; month: number | null; covered: number; from_ms: number | null; at: number; bars: [number, number][] } | null;
}
export interface TraderBand { side: 1 | -1; from_pct: number; to_pct: number | null; usd: number; count: number; near: number; far: number | null }
export interface TraderCamp { usd: number; count: number; largest_usd: number; entry: number | null; pnl: number; winning: number }
/** 1 : 60 % ou plus d’un côté (longs, achats) ; −1 : de l’autre ; 0 : partagé. */
export type Lean = 1 | 0 | -1 | null;
export interface TraderCamps { long: TraderCamp; short: TraderCamp; long_pct: number | null; count: number; lean: Lean; long_count_pct: number | null; largest_pct: number | null }
/** `slow_net` : sans les adresses qui renouvellent sans cesse leurs positions. */
export interface TraderSpan { buy: number; sell: number; moves: number; lean: Lean; net: number; slow_net: number }
export interface TradersDoc extends Head, Bars {
  bars: Ohlc[]; price: number; max_leverage: number; maintenance_pct: number; read_ms: number; collected_since_ms: number | null; stale: boolean; oldest_ms: number | null; read_accounts: number;
  smallest_usd: number; accounts: number; held: number; rows: TraderRow[]; bands: TraderBand[]; unliquidated: number;
  entries: { low: number; high: number; long: number[]; short: number[]; above: number; below: number; outside: number } | null;
  signals: Signal[]; /** les plus proches de leur liquidation, à 5 % au plus */ fragile: TraderRow[];
  /** prix moyen, montant, adresses */ zones: Record<"long" | "short", [number, number, number][]>; camps: TraderCamps;
  groups: Record<"winners" | "losers" | "fast" | "slow", TraderCamps> & { unknown: number }; fast_from: number;
  /** montants liquidés à moins de `pct` % du prix */ near: { pct: number; long: number; short: number; lean: Lean }; open_interest_usd: number | null; read_pct: Record<"long" | "short", number | null>;
  /** début, achats, ventes, mouvements, achats et ventes des adresses rapides */ flows: { since_ms: number; step_ms: number; spans: Record<"1" | "4" | "24", TraderSpan | null>; bars: [number, number, number, number, number, number][] } | null;
}
/** `since_ms` : entrée dans la lecture ; `seen_ms` : fin du dernier quart d'heure en tête du Radar, au rang `rank`. */
export interface Followed { symbol: string; since_ms: number; seen_ms: number; rank: number }
export interface AssetsDoc { fixed: string[]; followed: Followed[]; top: number; multiple: number; stay_ms: number; radar_read: boolean; late: boolean; served_ms: number }
export interface TapeDocs {
  assets: AssetsDoc;
  orders: OrdersDoc; traders: TradersDoc; portfolio: PortfolioDoc;
  live: LiveDoc; micro: MicroTape; executions: ExecutionsDoc; footprint: FootDoc; profile: ProfileDoc; derivatives: DerivDoc; bookmap: BookmapDoc; history: HistoryDoc; venues: VenuesDoc;
}
export type TapeView = keyof TapeDocs;
const LISTS: Record<TapeView, string[]> = {
  assets: ["fixed", "followed"],
  live: ["recent", "venues"], micro: ["bars", "flow", "largest"], executions: ["largest"], footprint: ["bars", "profile"],
  orders: ["rows", "bands", "minutes", "walls"], traders: ["rows", "bars", "bands", "fragile", "signals"], portfolio: ["signals", "positions", "closed", "alerts", "fills", "curve"], profile: ["columns"], derivatives: ["bars", "venues"], bookmap: ["columns", "exits", "funding"], history: ["bars", "past_sources"], venues: ["rows"],
};
/** Contrôle d'entrée : version, actif demandé, heure et tableaux attendus. */
export function isTape<V extends TapeView>(body: unknown, view: V, symbol: string): body is TapeDocs[V] {
  const doc = body as Record<string, unknown> | null;
  return !!doc && doc.schema === `market-tape-${view}/1` && (view === "assets" || doc.symbol === symbol) && Number.isFinite(doc.served_ms) && typeof doc.late === "boolean"
    && LISTS[view].every(name => Array.isArray(doc[name]));
}
