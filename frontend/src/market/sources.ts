import { createContext, useContext } from "react";
import { useLiveMicro } from "./candlesClient";
import { useLiveContext, type ContextState } from "./contextClient";
import type { Interval, MicroState } from "./microContract";
import { useLiveRadar } from "./radarClient";
import type { RadarState } from "./radarContract";
import { useLiveSignals, type SignalsState } from "./signalsClient";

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
  useMarketContext: () => ContextState;
  useSignals: (radar: RadarState) => SignalsState;
}

export const LIVE_SOURCES: MarketSources = {
  demo: false,
  initialPair: null,
  useRadar: useLiveRadar,
  useMicro: useLiveMicro,
  useMarketContext: useLiveContext,
  useSignals: useLiveSignals,
};
export const MarketSourcesContext = createContext<MarketSources>(LIVE_SOURCES);
export const useMarketSources = () => useContext(MarketSourcesContext);
