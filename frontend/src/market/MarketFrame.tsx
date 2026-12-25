import React from "react";
import { Link, matchPath, useLocation } from "react-router-dom";
import { MARKET_BASE } from "../lib/moduleNavigation";
import { Icon } from "./icons";
import { DEFAULT_PAIR, HISTORY_PATH, microPath, PAIR_PARAM, scannerPath, validPair } from "./paths";
import { useMarketSources } from "./sources";
import "./market.css";

/** Titre et onglets du domaine Marché, dans le cadre commun de l'application (barre, modules, thème de l'engrenage). */
export const MarketFrame: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { demo, initialPair } = useMarketSources();
  const { pathname, search } = useLocation();
  const inMicro = matchPath(MARKET_BASE + "/microstructure/:symbol", pathname)?.params.symbol;
  const history = matchPath(HISTORY_PATH, pathname) !== null;
  const asked = inMicro ?? new URLSearchParams(search).get(PAIR_PARAM);
  const pair = validPair(asked) ? asked : initialPair;
  return <div className="mk-frame" data-testid="market-frame">
    <header className="module-heading mk-heading">
      <h1>Marché{demo && <span className="mk-demo">DÉMO</span>}</h1>
      <Link className="mk-icon-button" to="/paper-live/events" aria-label="Journal des événements"><Icon name="bell" size={22} stroke={1.8} /></Link>
    </header>
    <nav className="module-subnav mk-tabs" aria-label="Vues du marché">
      <Link to={scannerPath(pair)} aria-current={inMicro === undefined && !history ? "page" : undefined}>Scanner Radar</Link>
      <Link to={microPath(pair ?? DEFAULT_PAIR)} aria-current={inMicro === undefined ? undefined : "page"}>Microstructure</Link>
      <Link to={HISTORY_PATH} aria-current={history ? "page" : undefined}>Historique</Link>
    </nav>
    {children}
  </div>;
};
