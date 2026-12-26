import React from "react";
import { Link, matchPath, useLocation } from "react-router-dom";
import { MARKET_BASE } from "../lib/moduleNavigation";
import { MachineLine } from "../views/HomeView";
import { Icon } from "./icons";
import { DEFAULT_PAIR, FAVOURITES, derivativesPath, exchangesPath, favouritesPath, footprintPath, HISTORY_PATH, MACHINE_PATH, microPath, PAIR_PARAM, scannerPath, TRADERS_PATH, validPair, VIEW_PARAM } from "./paths";
import { useMarketSources } from "./sources";
import "./market.css";

/** Titre et onglets du domaine Marché, dans le cadre commun de l'application (barre, modules, thème de l'engrenage). */
export const MarketFrame: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { demo, initialPair } = useMarketSources();
  const { pathname, search } = useLocation();
  const inside = matchPath(MARKET_BASE + "/:domain/:symbol", pathname)?.params;
  const history = matchPath(HISTORY_PATH, pathname) !== null, traders = matchPath(TRADERS_PATH, pathname) !== null;
  const machine = matchPath(MACHINE_PATH, pathname) !== null;
  const favourites = !history && !machine && new URLSearchParams(search).get(VIEW_PARAM) === FAVOURITES;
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
    {domain === "radar" && <nav className="mk-subtabs" aria-label="Vues du radar">
      <Link to={scannerPath(pair)} aria-current={!history && !machine && !favourites ? "page" : undefined}>Classement</Link>
      <Link to={HISTORY_PATH} aria-current={history ? "page" : undefined}>Historique</Link>
      <Link to={favouritesPath(pair)} aria-current={favourites ? "page" : undefined}>Favoris</Link>
      {!demo && <Link to={MACHINE_PATH} aria-current={machine ? "page" : undefined}>Machine</Link>}
    </nav>}
    {matchPath(MARKET_BASE, pathname) && !demo && <MachineLine />}
    {children}
  </div>;
};
