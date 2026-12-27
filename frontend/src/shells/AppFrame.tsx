import React, { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { AppIcon } from "../components/AppIcon";
import { MarketClocks } from "../components/MarketClocks";
import { MarketMovesBar } from "../components/MarketMovesBar";
import { AppearanceSettings } from "../components/AppearanceSettings";
import { useDisplayLayout } from "../lib/useDisplayLayout";
import { MODULES } from "../lib/moduleNavigation";
import { useDomainSwipe } from "../lib/useDomainSwipe";
import "../components/domain-drawer.css";
import { MarketFrame } from "../market/MarketFrame";
import { isMarketScreen } from "../market/paths";

export const AppFrame: React.FC = () => {
  useDisplayLayout();
  const { pathname } = useLocation();
  const [menuOpen, setMenuOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  // 2026-12-26 (Mathieu) : la liste s'ouvre à gauche ; glisser le doigt vers la droite au milieu de l'écran l'ouvre aussi.
  useDomainSwipe(menuOpen, setMenuOpen);
  useEffect(() => {
    setMenuOpen(false);
    document.getElementById("app-content")?.focus({ preventScroll: true });
  }, [pathname]);
  const active = MODULES.find(
    (m) =>
      m.to === pathname ||
      (m.testId === "tab-market" && pathname.startsWith("/paper-live/market/")) ||
      (m.to === "/research" && pathname.startsWith("/research/")) ||
      (m.testId === "tab-system" && pathname.startsWith("/paper-live/system/")) ||
      (m.to.endsWith("/portfolio") && (pathname.endsWith("/lifecycle") || pathname.endsWith("/order-history") ||
        pathname.endsWith("/decisions") || pathname.endsWith("/finance") || pathname.endsWith("/advisor-archive"))),
  );
  // Marché : même cadre que les autres pages, avec ses onglets et le bandeau des gros mouvements.
  const market = isMarketScreen(pathname);
  return (
    <div
      className="app-frame operator-shell"
      onKeyDown={(e) => {
        if (e.key === "Escape" && menuOpen) {
          setMenuOpen(false);
          toggle.current?.focus();
        }
      }}
    >
      <a className="app-skip" href="#app-content">
        Aller au contenu
      </a>
      <header className="app-topbar">
        <button
          className="icon-button mobile-menu-toggle"
          ref={toggle}
          aria-label={menuOpen ? "Fermer les modules" : "Ouvrir les modules"}
          aria-expanded={menuOpen}
          aria-controls="module-sidebar"
          onClick={() => setMenuOpen(!menuOpen)}
        >
          <AppIcon name={menuOpen ? "close" : "menu"} />
        </button>
        <span className="app-current">
          {active?.label ?? "Exploration"}
        </span>
        <MarketClocks />
        <AppearanceSettings />
      </header>
      {menuOpen && <div className="domain-veil" aria-hidden="true" onClick={() => setMenuOpen(false)} />}
      <aside
        id="module-sidebar"
        className={`app-sidebar ${menuOpen ? "is-open" : ""}`}
      >
        <button type="button" className="icon-button drawer-close" aria-label="Fermer la liste" onClick={() => { setMenuOpen(false); toggle.current?.focus(); }}><AppIcon name="close" /></button>
        <nav aria-label="Modules de la machine">
          {MODULES.map((m) => (
            <NavLink
              key={m.to}
              to={m.to}
              data-testid={m.testId}
              data-domain={m.icon}
              aria-current="page"
              className={({ isActive }) =>
                `module-link ${isActive || (m.to.endsWith("/portfolio") && (pathname.endsWith("/lifecycle") || pathname.endsWith("/order-history") ||
        pathname.endsWith("/decisions") || pathname.endsWith("/finance") || pathname.endsWith("/advisor-archive"))) ? "is-active" : ""}`
              }
            >
              <AppIcon name={m.icon} />
              <span>{m.label}</span>
            </NavLink>
          ))}
        </nav>
      </aside>
      <main className="app-content" id="app-content" tabIndex={-1}>
        {market ? <MarketFrame><Outlet /></MarketFrame> : <Outlet />}
      </main>
      {import.meta.env.MODE !== "test" && market && <MarketMovesBar />}
    </div>
  );
};
