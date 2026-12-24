import { createContext, useContext } from "react";
import type { Interval, MicroState } from "./microContract";
import type { RadarState } from "./radarContract";

/** Sources du domaine Marché. La démo n'est fournie que par une entrée de démonstration séparée ;
 *  l'application réelle ne contient pas ses valeurs et ne peut donc jamais y basculer. */
export interface MarketSources {
  demo: boolean;
  /** Marqueur de fixture, cherché dans le bundle de production par `check:no-legacy-proof`. */
  marker?: string;
  /** Paire proposée à l'ouverture ; `null` : première du classement reçu. */
  initialPair: string | null;
  useRadar: () => RadarState;
  useMicro: (symbol: string, interval: Interval) => MicroState;
}

const RADAR_PENDING: RadarState = {
  kind: "unavailable",
  title: "Scanner pas encore branché",
  detail: "Le classement des perpétuels MEXC n’est pas encore publié par l’application.",
};
const MICRO_PENDING: MicroState = {
  kind: "unavailable",
  title: "Microstructure pas encore branchée",
  detail: "Les bougies et les transactions de ce contrat ne sont pas encore publiées par l’application.",
};
export const LIVE_SOURCES: MarketSources = {
  demo: false,
  initialPair: null,
  useRadar: () => RADAR_PENDING,
  useMicro: () => MICRO_PENDING,
};
export const MarketSourcesContext = createContext<MarketSources>(LIVE_SOURCES);
export const useMarketSources = () => useContext(MarketSourcesContext);
