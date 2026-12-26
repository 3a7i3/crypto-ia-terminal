import React from "react";
import { Link, matchPath, useLocation } from "react-router-dom";
import { MARKET_BASE } from "../lib/moduleNavigation";
import { Icon } from "./icons";
import { DEFAULT_PAIR, derivativesPath, exchangesPath, footprintPath, microPath, PAIR_PARAM, scannerPath, TRADERS_PATH, validPair } from "./paths";
import { useMarketSources } from "./sources";
import "./market.css";

/** Titre et onglets du domaine Marché, dans le cadre commun de l'application (barre, modules, thème de l'engrenage). */
export const MarketFrame: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { demo, initialPair } = useMarketSources();
  const { pathname, search } = useLocation();
  const inside = matchPath(MARKET_BASE + "/:domain/:symbol", pathname)?.params;
  const traders = matchPath(TRADERS_PATH, pathname) !== null;
  const domain = traders ? "traders" : inside?.domain ?? "radar";
  const asked = inside?.symbol ?? new URLSearchParams(search).get(PAIR_PARAM);
  const pair = validPair(asked) ? asked : initialPair;
  const go = pair ?? DEFAULT_PAIR;
  const tabs: [string, string, string][] = [["radar", "Radar", scannerPath(pair)], ["microstructure", "Microstructure", microPath(go)], ["footprint", "Footprint", footprintPath(go)],
    ["derives", "Dérivés", derivativesPath(go)], ["traders", "Traders", `${TRADERS_PATH}?${PAIR_PARAM}=${go}`], ["exchanges", "Exchanges", exchangesPath(go)]];
  return <div className="mk-frame" data-testid="market-frame">
    <header className="module-heading mk-heading">
      <h1>Marché{demo && <span className="mk-demo">DÉMO</span>}</h1>
      <Link className="mk-icon-button" to="/paper-live/events" aria-label="Journal des événements"><Icon name="bell" size={22} stroke={1.8} /></Link>
    </header>
    <nav className="module-subnav mk-tabs" aria-label="Vues du marché">
      {tabs.map(([key, label, to]) => <Link key={key} to={to} aria-current={key === domain ? "page" : undefined}>{label}</Link>)}
    </nav>
    {children}
  </div>;
};
