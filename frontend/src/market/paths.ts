import { MARKET_BASE } from "../lib/moduleNavigation";

export const SCANNER_PATH = MARKET_BASE;
export const MACHINE_PARAM = "machine";
/** Radar, état de la machine déplié. */
export const MACHINE_PATH = `${MARKET_BASE}?${MACHINE_PARAM}=1`;
export const DEFAULT_PAIR = "BTC_USDT";
export const PAIR_PARAM = "paire";
export const VENUE_PARAM = "exchange";
export const INTERVAL_PARAM = "intervalle";
export const VIEW_PARAM = "vue";
export const TRADERS_PATH = MARKET_BASE + "/traders";
const PAIR = /^[A-Z0-9]{1,24}_USDT$/;
export const validPair = (value: string | null | undefined): value is string => !!value && PAIR.test(value);
export const scannerPath = (pair?: string | null) => pair ? `${SCANNER_PATH}?${PAIR_PARAM}=${pair}` : SCANNER_PATH;
/** Style du graphique des Dérivés ; absent : bougies japonaises. */
export const STYLE_PARAM = "style";
/** Début UTC, en ms, de la bougie suivie d'un écran à l'autre. */
export const INSTANT_PARAM = "instant";
export const WEIGHTS_PARAM = "ponderation";
/** Market Pulse : le panier entier, ou un seul actif. */
export const PULSE_PATH = MARKET_BASE + "/pulse";
export const pulsePath = (pair?: string | null) => pair ? `${PULSE_PATH}/${pair}` : PULSE_PATH;
/** Mémoire de la visite : fin de l'adresse de Market Pulse à retrouver depuis Dérivés (actif, durée, pondération). Position et zoom sont gardés par le graphique. */
export const RETURN_KEY = "cat.market.pulse.retour";
/** Sans actif : la page demande lequel, elle n'en choisit pas un. */
export const derivativesPath = (pair?: string | null) => `${MARKET_BASE}/derives${pair ? `/${pair}` : ""}`;
export const BOOKS = "carnets";
export const exchangesPath = (pair: string) => `${MARKET_BASE}/exchanges/${pair}`;

/** Carnets en direct des huit exchanges : ils remplacent la page MEO séparée. */
export const booksPath = (pair: string) => `${exchangesPath(pair)}?${VIEW_PARAM}=${BOOKS}`;

/** Réglages lisibles par l'autre écran, repris tels quels ; le reste de l'adresse ne suit pas. */
export function carried(search: string, more: Record<string, string | null> = {}): string {
  const from = new URLSearchParams(search), next = new URLSearchParams();
  for (const name of [INTERVAL_PARAM, VENUE_PARAM]) if (from.get(name)) next.set(name, from.get(name)!);
  for (const [name, value] of Object.entries(more)) if (value === null) next.delete(name); else next.set(name, value);
  return next.size ? `?${next}` : "";
}
/** Heure gardée dans l'adresse : un nombre entier de minutes, sinon rien. */
export const instantOf = (params: URLSearchParams): number | null => {
  const value = Number(params.get(INSTANT_PARAM) ?? NaN);
  return Number.isSafeInteger(value) && value > 0 && value % 60_000 === 0 ? value : null;
};

/** Toutes les vues du Marché partagent le même cadre. */
export const isMarketScreen = (pathname: string): boolean => pathname === MARKET_BASE || pathname.startsWith(MARKET_BASE + "/");
