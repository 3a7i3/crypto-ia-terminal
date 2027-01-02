import React, { useLayoutEffect, useRef } from "react";
import { Link, matchPath, useLocation } from "react-router-dom";
import { MARKET_BASE } from "../lib/moduleNavigation";
import { Icon } from "./icons";
import { carried, DEFAULT_PAIR, derivativesPath, exchangesPath, PAIR_PARAM, PULSE_PATH, pulsePath, scannerPath, STYLE_PARAM, TRADERS_PATH, validPair, WEIGHTS_PARAM } from "./paths";
import { useMarketSources } from "./sources";
import "./market.css";

/** Titre et onglets du domaine Marché, dans le cadre commun de l'application (barre, modules, thème de l'engrenage). */
export const MarketFrame: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { demo, initialPair } = useMarketSources();
  const { pathname, search } = useLocation();
  const inside = matchPath(MARKET_BASE + "/:domain/:symbol", pathname)?.params;
  const single = matchPath(MARKET_BASE + "/:domain", pathname)?.params.domain;
  const domain = inside?.domain ?? (single && ["traders", "pulse", "derives"].includes(single) ? single : "radar");
  const query = new URLSearchParams(search), asked = inside?.symbol ?? query.get(PAIR_PARAM);
  const pair = validPair(asked) ? asked : initialPair, go = pair ?? DEFAULT_PAIR;
  // Un onglet sans durée ni exchange (Radar, Traders) ne fait pas perdre ceux qu'on regardait : ils reviennent avec Market Pulse et Dérivés.
  const kept = useRef({ pulse: "", derives: "" });
  if (domain === "pulse" || domain === "derives") {
    const shared = carried(search), before = (key: "pulse" | "derives", name: string) => new URLSearchParams(kept.current[key]).get(name);
    kept.current = { pulse: carried(shared, { [WEIGHTS_PARAM]: domain === "pulse" ? query.get(WEIGHTS_PARAM) : before("pulse", WEIGHTS_PARAM) }),
      derives: carried(shared, { [STYLE_PARAM]: domain === "derives" ? query.get(STYLE_PARAM) : before("derives", STYLE_PARAM) }) };
  }
  // Market Pulse s'ouvre sur tout le marché et retient l'actif ; sans actif choisi, Dérivés demande lequel au lieu d'ouvrir BTC.
  const pulse = PULSE_PATH + carried(kept.current.pulse, { [WEIGHTS_PARAM]: new URLSearchParams(kept.current.pulse).get(WEIGHTS_PARAM), [PAIR_PARAM]: validPair(asked) ? asked : null });
  const derives = derivativesPath(pair ?? (demo ? go : null)) + kept.current.derives;
  const tabs: [string, string, string][] = [["radar", "Radar", scannerPath(pair)], ["pulse", "Market Pulse", demo ? pulsePath(go) : pulse], ["derives", "Dérivés", derives],
    ["traders", "Traders", `${TRADERS_PATH}?${PAIR_PARAM}=${go}`], ["exchanges", "Exchanges", exchangesPath(go)]];
  // Cinq onglets sur une ligne : celui qu'on regarde reste visible quand la ligne déborde. La page, elle, ne bouge pas.
  const line = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const nav = line.current, tab = nav?.querySelector<HTMLElement>("[aria-current=page]");
    if (nav && tab) nav.scrollLeft = tab.offsetLeft - nav.offsetLeft - (nav.clientWidth - tab.offsetWidth) / 2;
  }, [domain]);
  return <div className="mk-frame" data-testid="market-frame">
    <header className="module-heading mk-heading">
      <h1>Marché{demo && <span className="mk-demo">DÉMO</span>}</h1>
      <Link className="mk-icon-button" to="/paper-live/events" aria-label="Journal des événements"><Icon name="bell" size={22} stroke={1.8} /></Link>
    </header>
    <nav ref={line} className="module-subnav mk-tabs" aria-label="Vues du marché">
      {tabs.map(([key, label, to]) => <Link key={key} to={to} aria-current={key === domain ? "page" : undefined}>{label}</Link>)}
    </nav>
    {children}
  </div>;
};
