import React, { useEffect, useRef, useState } from "react";
import { Link, matchPath, NavLink, useLocation } from "react-router-dom";
import { AppIcon } from "../components/AppIcon";
import { AppearanceSettings } from "../components/AppearanceSettings";
import { MARKET_BASE, MODULES } from "../lib/moduleNavigation";
import { Icon } from "./icons";
import { DEFAULT_PAIR, MEO_PATH, microPath, PAIR_PARAM, scannerPath, validPair } from "./paths";
import { useMarketSources } from "./sources";
import "./market.css";

/** Cadre plein écran du domaine Marché. Il remplace la barre commune, le titre de module et le bandeau
 *  d'écarts sur cette seule page ; son thème sombre reste porté par `.mk-frame` et ne modifie pas l'application. */
export const MarketFrame: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { demo, initialPair } = useMarketSources();
  const { pathname, search } = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const closer = useRef<HTMLButtonElement>(null);
  useEffect(() => setMenuOpen(false), [pathname]);
  useEffect(() => { if (menuOpen) closer.current?.focus(); }, [menuOpen]);
  const close = () => { setMenuOpen(false); toggle.current?.focus(); };
  const inMicro = matchPath(MARKET_BASE + "/microstructure/:symbol", pathname)?.params.symbol;
  const asked = inMicro ?? new URLSearchParams(search).get(PAIR_PARAM);
  const pair = validPair(asked) ? asked : initialPair;
  return <div className="mk-frame" data-testid="market-frame" onKeyDown={event => { if (event.key === "Escape" && menuOpen) close(); }}>
    <a className="mk-skip" href="#app-content">Aller au contenu</a>
    <header className="mk-header">
      <div className="mk-bar">
        <button ref={toggle} type="button" className="mk-icon-button" aria-label="Ouvrir les modules" aria-expanded={menuOpen} aria-controls="module-sidebar"
          onClick={() => setMenuOpen(true)}><Icon name="menu" size={25} stroke={2.5} /></button>
        <h1>Marché</h1>
        {demo && <span className="mk-demo">DÉMO</span>}
        <Link className="mk-icon-button mk-bell" to="/paper-live/events" aria-label="Journal des événements"><Icon name="bell" size={25} stroke={1.7} /></Link>
      </div>
      <nav className="mk-tabs" aria-label="Vues du marché">
        <Link to={scannerPath(pair)} aria-current={inMicro === undefined ? "page" : undefined}>Scanner Radar</Link>
        <Link to={microPath(pair ?? DEFAULT_PAIR)} aria-current={inMicro === undefined ? undefined : "page"}>Microstructure</Link>
      </nav>
    </header>
    <div className="mk-drawer" hidden={!menuOpen}>
      <button type="button" className="mk-drawer-shade" tabIndex={-1} aria-hidden="true" onClick={close} />
      <aside id="module-sidebar">
        <div className="mk-drawer-head"><strong>Modules</strong>
          <AppearanceSettings />
          <button ref={closer} type="button" className="mk-icon-button" aria-label="Fermer les modules" onClick={close}><Icon name="close" size={22} /></button></div>
        <nav aria-label="Modules de la machine">
          {MODULES.map(module => <NavLink key={module.to} to={module.to} data-testid={module.testId} className="mk-module"
            aria-current={module.to === MARKET_BASE ? "page" : undefined} onClick={() => setMenuOpen(false)}><AppIcon name={module.icon} /><span>{module.label}</span></NavLink>)}
        </nav>
        <Link className="mk-module mk-module-secondary" to={MEO_PATH}><span>Diagnostic du carnet (MEO)</span></Link>
      </aside>
    </div>
    <main className="mk-content" id="app-content" tabIndex={-1}>{children}</main>
  </div>;
};
