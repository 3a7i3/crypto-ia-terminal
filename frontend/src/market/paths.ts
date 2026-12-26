import { MARKET_BASE } from "../lib/moduleNavigation";

export const SCANNER_PATH = MARKET_BASE;
export const MACHINE_PATH = MARKET_BASE + "/machine";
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
export const BOOKS = "carnets";
export const exchangesPath = (pair: string) => `${MARKET_BASE}/exchanges/${pair}`;

export const FAVOURITES = "favoris";
export const favouritesPath = (pair?: string | null) => `${scannerPath(pair)}${pair ? "&" : "?"}${VIEW_PARAM}=${FAVOURITES}`;

/** Carnets en direct des huit exchanges : ils remplacent la page MEO séparée. */
export const booksPath = (pair: string) => `${exchangesPath(pair)}?${VIEW_PARAM}=${BOOKS}`;

/** Toutes les vues du Marché partagent le même cadre. */
export const isMarketScreen = (pathname: string): boolean => pathname === MARKET_BASE || pathname.startsWith(MARKET_BASE + "/");
