import { MARKET_BASE, MARKET_MEO_PATH } from "../lib/moduleNavigation";

export const SCANNER_PATH = MARKET_BASE;
export const MEO_PATH = MARKET_MEO_PATH;
export const HISTORY_PATH = MARKET_BASE + "/historique";
export const DEFAULT_PAIR = "BTC_USDT";
export const PAIR_PARAM = "paire";
export const VENUE_PARAM = "exchange";
export const INTERVAL_PARAM = "intervalle";
export const VIEW_PARAM = "vue";
export const TRADERS_PATH = MARKET_BASE + "/traders";
const PAIR = /^[A-Z0-9]{1,24}_USDT$/;
export const validPair = (value: string | null | undefined): value is string => !!value && PAIR.test(value);
export const scannerPath = (pair?: string | null) => pair ? `${SCANNER_PATH}?${PAIR_PARAM}=${pair}` : SCANNER_PATH;
export const microPath = (pair: string) => `${MARKET_BASE}/microstructure/${pair}`;
export const footprintPath = (pair: string) => `${MARKET_BASE}/footprint/${pair}`;
export const derivativesPath = (pair: string) => `${MARKET_BASE}/derives/${pair}`;
export const exchangesPath = (pair: string) => `${MARKET_BASE}/exchanges/${pair}`;

export const FAVOURITES = "favoris";
export const favouritesPath = (pair?: string | null) => `${scannerPath(pair)}${pair ? "&" : "?"}${VIEW_PARAM}=${FAVOURITES}`;

/** Toutes les vues du Marché ; le diagnostic MEO garde sa propre présentation. */
export function isMarketScreen(pathname: string): boolean {
  if (pathname !== MARKET_BASE && !pathname.startsWith(MARKET_BASE + "/")) return false;
  return !["meo", "venues", "flow"].includes(pathname.slice(MARKET_BASE.length + 1).split("/")[0]);
}
